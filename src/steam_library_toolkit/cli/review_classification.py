"""Triage frozen classifications offline, optionally showing advisory evidence."""
import argparse
from collections import Counter
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import tempfile

from steam_library_toolkit.classification.overrides import MAIN_TO_PRIMARY, read_rules
from steam_library_toolkit.web.view_model import normalized_games
from steam_library_toolkit.storage.runs import manifest_path, resolve_artifact
from steam_library_toolkit.storage.schema import validate_artifacts
from steam_library_toolkit.sources.reconcile import select_for_classification

from steam_library_toolkit.paths import ROOT, BUILTIN_RULES_FILE
RESERVED_OUTPUTS = {ROOT / name for name in ('config_local.json', 'classification_overrides.json',
                                            'classification_overrides.local.json')}
RESERVED_OUTPUTS.add(BUILTIN_RULES_FILE)

REASONS = {
    'primary_disagreement': '表格与 picker 主类不同',
    'primary_unknown': '主类未知',
    'evidence_missing': '主类依据缺失或旧格式',
    'name_heuristic': '主类依赖名称规则',
    'primary_unreviewed': '主类尚未人工确认',
}


def primary_evidence(game, field):
    evidence = game.get('classification_evidence')
    fields = evidence.get('fields') if isinstance(evidence, dict) else None
    result = fields.get(field) if isinstance(fields, dict) else None
    return result if isinstance(result, dict) else {}


def build_review(source, *, descriptions=None):
    """Use saved values and optional versioned signals, never current names or local overrides."""
    source = Path(source).resolve()
    pointer = source if source.name.endswith('.current.json') else manifest_path(source)
    if not pointer.is_file():
        raise ValueError('REVIEW_VERIFIED_RUN_REQUIRED')
    before = pointer.read_bytes()
    manifest = json.loads(before)
    directory = resolve_artifact(pointer).parent

    def read(name):
        raw = (directory / name).read_bytes()
        if hashlib.sha256(raw).hexdigest() != manifest['files'].get(name):
            raise ValueError('REVIEW_GENERATION_CHANGED')
        return json.loads(raw)

    rows = read('steam_library.json')
    audit = read('steam_library.audit.json')
    table = read('classified.json')
    games = normalized_games(read('steam_library_classified.json'))
    read('classification_overrides.json')
    rules = read_rules(directory / 'classification_overrides.json')
    validate_artifacts(rows, audit)
    client = audit.get('sources', {}).get('client_library', {})
    from steam_library_toolkit.sources.membership import trusted_current_membership, verified_membership_row
    if (not trusted_current_membership(audit) or audit.get('status') not in ('ok', 'degraded')
            or any(not verified_membership_row(r, audit) for r in rows)):
        raise ValueError('REVIEW_UNVERIFIED_MEMBERSHIP')
    if manifest.get('steam_id') != audit.get('steam_id'):
        raise ValueError('REVIEW_ACCOUNT_MISMATCH')
    run = manifest['run_id']
    if not isinstance(table, list) or any(not isinstance(r, dict) for r in table):
        raise ValueError('REVIEW_TABLE_INVALID')
    if audit['run_id'] != run or any(r.get('run_id') != run for r in rows + table + games):
        raise ValueError('REVIEW_RUN_MISMATCH')
    selected = {r['appid']: r for r in select_for_classification(rows)}
    if (any(type(r.get('appid')) is not int or r.get('main_category') not in MAIN_TO_PRIMARY for r in table)
            or len(table) != len(selected) or {r['appid'] for r in table} != set(selected)
            or {int(g['appid']) for g in games} != set(selected)
            or not set(rules) <= {str(a) for a in selected}):
        raise ValueError('REVIEW_MEMBERSHIP_MISMATCH')
    tables = {r['appid']: r for r in table}
    items = []
    for game in games:
        aid = int(game['appid'])
        row, tab = selected[aid], tables[aid]
        table_primary = MAIN_TO_PRIMARY[tab['main_category']]
        five_evidence = primary_evidence(game, 'primary')
        table_evidence = primary_evidence(tab, 'main_category')
        reasons = []
        if game['analysis']['primary'] != table_primary:
            reasons.append('primary_disagreement')
        if ((game['analysis']['primary'] == '其他' and five_evidence.get('state') != 'reviewed')
                or (tab['main_category'] == '其他' and table_evidence.get('state') != 'reviewed')
                or any(e.get('state') == 'unknown' for e in (five_evidence, table_evidence))):
            reasons.append('primary_unknown')
        if any(e.get('state') not in ('reviewed', 'inferred', 'unknown') or not e.get('source')
               for e in (five_evidence, table_evidence)):
            reasons.append('evidence_missing')
        if five_evidence.get('source') == 'known_name':
            reasons.append('name_heuristic')
        if any(e.get('state') != 'reviewed' for e in (five_evidence, table_evidence)):
            reasons.append('primary_unreviewed')
        if not reasons:
            continue
        urgent = any(r in reasons for r in ('primary_disagreement', 'primary_unknown', 'evidence_missing'))
        priority = 1 if urgent else 2 if 'name_heuristic' in reasons else 3
        items.append({'appid': aid, 'name': row['name'], 'priority': priority, 'reasons': reasons,
                      'genres': deepcopy(row.get('genres', [])),
                      'table': {'main_category': tab['main_category'], 'mapped_primary': table_primary,
                                'primary_evidence': deepcopy(table_evidence)},
                      'picker': {'analysis': deepcopy(game['analysis']),
                                 'evidence': deepcopy(game['classification_evidence'])},
                      'applied_override': deepcopy(rules.get(str(aid)))})
    items.sort(key=lambda item: (item['priority'], item['appid']))
    report = {'schema_version': 1, 'kind': 'classification_review_queue', 'scope': 'primary_classification',
              'run_id': run, 'source_manifest_sha256': hashlib.sha256(before).hexdigest(),
              'source_producer': audit.get('producer'), 'membership_observed_at': client.get('fetched_at'),
              'membership': audit.get('membership'),
              'membership_sources': {name: s.get('fetched_at') for name, s in audit.get('sources', {}).items()
                                     if name in ('client_library', 'family_library')},
              'summary': {'games': len(games), 'queued': len(items), 'not_queued': len(games) - len(items),
                          'reason_counts': dict(Counter(r for item in items for r in item['reasons']))},
              'reason_labels': REASONS.copy(), 'items': items}
    if descriptions is not None:
        from steam_library_toolkit.classification.description_preview import attach_previews
        attach_previews(report, audit.get('metadata'), descriptions, tables=tables)
    if pointer.read_bytes() != before:
        raise ValueError('REVIEW_GENERATION_CHANGED')
    return report, pointer, before, directory


def export_review(output, report, pointer, before, directory):
    output = Path(output).resolve()
    from steam_library_toolkit.storage.output_paths import validate_output_paths
    validate_output_paths([output], sources=[pointer], error_code='REVIEW_OUTPUT_CONFLICT')
    library = pointer.with_name(pointer.name.removesuffix('.current.json') + '.json')
    if (output.exists() or output == library or output in RESERVED_OUTPUTS or output.name.endswith('.current.json')
            or output.is_relative_to(directory.parent)):
        raise ValueError('REVIEW_OUTPUT_CONFLICT')
    if pointer.read_bytes() != before:
        raise ValueError('REVIEW_GENERATION_CHANGED')
    output.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(prefix=output.name + '.', suffix='.tmp', dir=output.parent)
    try:
        with os.fdopen(handle, 'w', encoding='utf-8') as stream:
            json.dump(report, stream, ensure_ascii=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        if pointer.read_bytes() != before:
            raise ValueError('REVIEW_GENERATION_CHANGED')
        # Publish complete bytes without replacing an entry created after our precheck.
        # Keep the temporary on the same filesystem; unsupported hard links fail closed.
        os.link(temporary, output)
    finally:
        os.unlink(temporary)


def main(argv=None):
    parser = argparse.ArgumentParser(description='只读分析已保存分类，生成主类待复核清单；不修改库或规则')
    parser.add_argument('--input', required=True, type=Path)
    parser.add_argument('-o', '--output', type=Path, help='可选导出到全新的本地 JSON；不覆盖已有文件')
    parser.add_argument('--limit', type=int, default=20, help='终端最多展示多少项；导出始终包含完整队列')
    parser.add_argument('--descriptions', nargs='?', choices=('short', 'full'), const='full',
                        help='离线预览开发者描述建议，short 仅简介，full 含长说明。不会应用分类')
    args = parser.parse_args(argv)
    if args.limit < 0:
        parser.error('--limit 必须为非负整数')
    try:
        report, pointer, before, directory = build_review(args.input, descriptions=args.descriptions)
        if args.output:
            export_review(args.output, report, pointer, before, directory)
    except (OSError, ValueError, KeyError, TypeError):
        parser.exit(1, '复核清单失败：请检查完整运行、成员证据和全新的输出路径。\n')
    summary = report['summary']
    print(f"主类待复核：{summary['queued']}/{summary['games']}；运行 {report['run_id']}")
    print('原因可重叠；差异不等于错误，未入队也不代表全部字段已审核。')
    for reason, count in summary['reason_counts'].items():
        print(f'  {REASONS[reason]}：{count}')
    display = report['items']
    if args.descriptions:
        counts = report['description_preview']['decisions']
        levels = report['description_preview']['suggestion_confidence']
        print(f"描述预览（仅待复核项）：建议 {counts.get('suggest', 0)}，冲突 {counts.get('conflict', 0)}，"
              f"原类相符 {counts.get('unchanged', 0)}，受限 {counts.get('guarded', 0)}，已校正 {counts.get('reviewed', 0)}，"
              f"未命中 {counts.get('no_signal', 0)}，无描述 {counts.get('unavailable', 0)}，"
              f"历史 {counts.get('historical', 0)}，无效或版本不符 {counts.get('invalid', 0) + counts.get('version_mismatch', 0)}")
        print(f"建议置信度：高 {levels.get('high', 0)}，中 {levels.get('medium', 0)}，低 {levels.get('low', 0)}")
        if counts.get('version_mismatch'):
            print('有旧版描述依据。用 enrich --descriptions-only 另存新运行，可复用有效的描述缓存。')
        display = [item for item in display if item['description_preview']['candidate']]
    for item in display[:args.limit]:
        name = json.dumps(item['name'], ensure_ascii=False)
        table = json.dumps(item['table']['main_category'], ensure_ascii=False)
        primary = json.dumps(item['picker']['analysis']['primary'], ensure_ascii=False)
        print(f"P{item['priority']} AppID {item['appid']} {name}：表格 {table} / picker {primary}")
        if args.descriptions:
            suggestion = item['description_preview']
            terms = '、'.join(hit['term'] for hit in suggestion['hits'])
            level = {'high': '高', 'medium': '中', 'low': '低'}[suggestion['confidence']]
            labels = {'short_description': '简介', 'about_the_game': '长说明', 'genre': '商店类型',
                      'title': '名称', 'action_genre': '动作类型'}
            basis = '、'.join('标签 ' + k[4:] if k.startswith('tag:') else labels[k]
                             for k in suggestion['support'])
            print(f"  建议 {suggestion['candidate']}，对应核心玩法 {suggestion['picker_primary']}，"
                  f"命中「{terms}」，依据为{basis}，置信度{level}（未应用）")
    if args.output:
        print(f'完整清单已导出：{args.output}（含个人游戏清单，请保存在本地）')
    print('核对后编辑 classification_overrides.local.json，再用 steam-library reclassify（源码也可用 steam_reclassify.py）发布独立运行并重新检查。')


if __name__ == '__main__':
    main()
