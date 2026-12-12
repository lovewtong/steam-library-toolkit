"""Triage frozen classifications offline, optionally showing advisory evidence."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import tempfile

from steam_library_toolkit.classification.overrides import validated_rules
from steam_library_toolkit.classification.review_queue import REASONS, primary_evidence, review_queue
from steam_library_toolkit.sources.metadata import inherit_field_evidence
from steam_library_toolkit.web.view_model import normalized_games
from steam_library_toolkit.storage.runs import manifest_path, read_generation

from steam_library_toolkit.paths import ROOT, BUILTIN_RULES_FILE
RESERVED_OUTPUTS = {ROOT / name for name in ('config_local.json', 'classification_overrides.json',
                                            'classification_overrides.local.json')}
RESERVED_OUTPUTS.add(BUILTIN_RULES_FILE)


def build_review(source, *, descriptions=None, appinfo=None):
    """Use saved values and optional versioned signals, never current names or local overrides."""
    source = Path(source).resolve()
    pointer = source if source.name.endswith('.current.json') else manifest_path(source)
    if not pointer.is_file():
        raise ValueError('REVIEW_VERIFIED_RUN_REQUIRED')
    before = pointer.read_bytes()
    directory, payloads = read_generation(pointer, 'classified.json', 'steam_library_classified.json',
                                          'classification_overrides.json', expected_pointer=before)
    rows, audit = payloads['steam_library.json'], payloads['steam_library.audit.json']
    table = payloads['classified.json']
    saved_games = payloads['steam_library_classified.json']
    games = normalized_games(saved_games)
    rules = validated_rules(payloads['classification_overrides.json'])
    client = audit.get('sources', {}).get('client_library', {})
    parent, classification = audit.get('parent_run') or {}, audit.get('classification') or {}
    if not isinstance(parent, dict) or not isinstance(classification, dict):
        raise ValueError('REVIEW_RUN_MISMATCH')
    run = audit['run_id']
    report = {'schema_version': 1, 'kind': 'classification_review_queue', 'scope': 'primary_classification',
              'run_id': run, 'source_manifest_sha256': hashlib.sha256(before).hexdigest(),
              'operation': audit.get('operation'), 'parent_run_id': parent.get('run_id'),
              'description_policy': audit.get('description_policy'),
              'description_inferred': classification.get('description_inferred'),
              'source_producer': audit.get('producer'), 'membership_observed_at': client.get('fetched_at'),
              'membership': audit.get('membership'),
              'membership_sources': {name: s.get('fetched_at') for name, s in audit.get('sources', {}).items()
                                     if name in ('client_library', 'family_library')},
              **review_queue(rows, audit, table, games, rules, run, descriptions=descriptions, appinfo=appinfo)}
    if audit.get('description_policy'):
        # The browser model intentionally omits details. For offline comparison use
        # the saved picker proof independently of the table, plus the genre observation.
        proofs = {int(g['appid']): primary_evidence(g, 'primary') for g in saved_games}
        effective = inherit_field_evidence(rows, audit.get('metadata'))
        for item in report['items']:
            proof = proofs[item['appid']]
            table_proof = item['table']['primary_evidence']
            if 'description_rules' in (proof.get('source'), table_proof.get('source')):
                if proof != table_proof:
                    raise ValueError('REVIEW_DESCRIPTION_MISMATCH')
                item['picker']['evidence']['fields']['primary'] = proof
                genre = effective[str(item['appid'])]['genres']
                item['genre_evidence'] = {k: genre.get(k) for k in (
                    'state', 'source', 'fetched_at', 'read_at', 'identity_state', 'requested_appid', 'returned_appid')}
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
    parser.add_argument('--appinfo', type=Path, metavar='FILE',
                        help='只读 Steam 的 appcache/appinfo.vdf，结合完整描述预览玩法标签建议')
    args = parser.parse_args(argv)
    if args.appinfo and args.descriptions == 'short':
        parser.error('--appinfo 仅支持完整描述预览，请去掉 --descriptions short')
    if args.limit < 0:
        parser.error('--limit 必须为非负整数')
    try:
        report, pointer, before, directory = build_review(args.input, descriptions=args.descriptions,
                                                         appinfo=args.appinfo)
        if args.output:
            if args.appinfo:
                from steam_library_toolkit.storage.output_paths import protect_input_file
                protect_input_file(args.appinfo, [args.output])
            export_review(args.output, report, pointer, before, directory)
    except (OSError, ValueError, KeyError, TypeError):
        parser.exit(1, '复核清单失败：请检查完整运行、成员证据和全新的输出路径。\n')
    summary = report['summary']
    print(f"主类待复核：{summary['queued']}/{summary['games']}；运行 {report['run_id']}")
    print('原因可重叠；差异不等于错误，未入队也不代表全部字段已审核。')
    for reason, count in summary['reason_counts'].items():
        print(f'  {REASONS[reason]}：{count}')
    display = report['items']
    if args.appinfo:
        tags = report['tag_preview']
        counts = tags['decisions']
        print(f"标签与描述预览（未应用）：建议 {counts.get('suggest', 0)}，冲突 {counts.get('conflict', 0)}，"
              f"原类相符 {counts.get('unchanged', 0)}，受限 {counts.get('guarded', 0)}")
        print('标签缓存状态', tags['states'])
        if tags['scope'] and not tags['states'].get('present'):
            print('没有可用标签，请核对 appinfo.vdf 路径、缓存时间与格式（仅支持 v41）。')
        display = [item for item in display if item['tag_preview']['decision'] in ('suggest', 'conflict')]
    elif args.descriptions:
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
        if args.appinfo:
            suggestion = item['tag_preview']
            matches = '、'.join(f"#{m['rank']} {m['name']} → {m['category']}" for m in suggestion['matches'])
            terms = '、'.join(h['term'] for h in item['description_preview']['hits'])
            print(f"  前五位匹配（{suggestion['state']}）{matches or '无'}，描述命中「{terms or '无'}」")
            print(f"  {suggestion['candidate'] or '待核对'}（{suggestion['confidence']}），{suggestion['reason']}")
        elif args.descriptions:
            suggestion = item['description_preview']
            terms = '、'.join(hit['term'] for hit in suggestion['hits'])
            level = {'high': '高', 'medium': '中', 'low': '低'}[suggestion['confidence']]
            labels = {'short_description': '简介', 'about_the_game': '长说明', 'genre': '商店类型',
                      'title': '名称', 'action_genre': '动作类型'}
            basis = '、'.join('标签 ' + k[4:] if k.startswith('tag:') else labels[k]
                             for k in suggestion['support'])
            primary_label = '射击' if suggestion['candidate'] == '射击' else suggestion['picker_primary']
            print(f"  建议 {suggestion['candidate']}，对应核心玩法 {primary_label}，"
                  f"命中「{terms}」，依据为{basis}，置信度{level}（未应用）")
            print(f"  {suggestion['reason']} 描述视角为{suggestion['perspective']}。")
    if args.output:
        print(f'完整清单已导出：{args.output}（含个人游戏清单，请保存在本地）')
    print('核对后编辑 classification_overrides.local.json，再用 steam-library reclassify（源码也可用 steam_reclassify.py）发布独立运行并重新检查。')


if __name__ == '__main__':
    main()
