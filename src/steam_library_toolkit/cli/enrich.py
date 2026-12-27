"""Enrich an existing verified generation without authenticating or changing membership."""
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
import json
import time
import threading
from pathlib import Path

from steam_library_toolkit.sources.store import cached_store_details
from steam_library_toolkit.paths import CACHE_DIR, library_target
from steam_library_toolkit.storage.lock import collection_lock
from steam_library_toolkit.storage.browser_rules import BrowserRulesConflict, prepare_derived_rules
from steam_library_toolkit.storage.runs import (check_previous, manifest_path, new_run_metadata, publish_run,
                        resolve_artifact, read_generation)
from steam_library_toolkit.sources.reconcile import utc_now, select_for_classification
from steam_library_toolkit.sources.metadata import apply_observation, coverage, inherit_field_evidence


def _frozen_rules(rows, payloads, audit, *, descriptions_only):
    """Keep the source rules for inference runs and reproduce backfills exactly."""
    from steam_library_toolkit.classification.pipeline import classify_run
    from steam_library_toolkit.classification.overrides import validated_rules
    if 'classification_overrides.json' not in payloads:
        raise ValueError('ENRICH_SOURCE_INVALID：推断库缺少已核验的校正规则')
    rules = validated_rules(payloads['classification_overrides.json'])
    selected = select_for_classification(rows)
    ids = {str(row['appid']) for row in selected}
    original = payloads['steam_library.audit.json'].get('browser_rules', {}).get('apps', {})
    if not rules.keys() <= ids or any(rules.get(k) != v for k, v in original.items() if k in ids):
        raise ValueError('ENRICH_REBUILD_REQUIRED' if descriptions_only else 'ENRICH_SOURCE_INVALID')
    if not descriptions_only:
        # publish_run applies the merged browser rules. Leaving source edits
        # in the baseline here would resurrect a deletion accepted by the merge.
        return {k: v for k, v in rules.items() if k not in original}
    table, five = classify_run(selected, rules, audit)
    if (audit['browser_rules']['apps'] != original
            or table != payloads['classified.json'] or five != payloads['steam_library_classified.json']):
        raise ValueError('ENRICH_REBUILD_REQUIRED：请先重建分类或使用新的输出路径')
    return rules


def _retain_description_history(previous_output, metadata, rows):
    """Keep newer evidence and failed refreshes when retrying the same input."""
    from steam_library_toolkit.classification.description_preview import record_issue
    from steam_library_toolkit.classification.descriptions import RULE_VERSION
    if not previous_output or previous_output.get('operation') != 'metadata_enrichment':
        return
    prior = previous_output.get('metadata')
    if not isinstance(prior, dict):
        return
    records, failures = prior.get('description_evidence', {}), prior.get('description_failures', {})
    if not isinstance(records, dict) or not isinstance(failures, dict):
        return
    retained = metadata['description_failures']
    now = time.time()
    for row in rows:
        key = str(row['appid'])
        record = metadata['description_evidence'].get(key)
        candidate = records.get(key)
        # A cache replay can upgrade the vocabulary without changing fetched_at.
        # Keep this upgrade on subsequent partial runs. Evidence from an earlier
        # rule version still blocks older responses, but cannot produce a preview.
        if (record_issue(row['appid'], candidate, allow_previous=True) is None
                and candidate['fetched_at'] <= now
                and (not record or candidate['fetched_at'] > record['fetched_at']
                     or (candidate['fetched_at'] == record['fetched_at']
                         and candidate['rule_version'] == RULE_VERSION
                         and record.get('rule_version') in ('description-v1', 'description-v2')))):
            record = metadata['description_evidence'][key] = deepcopy(candidate)
        # A failure may have reached the published audit even if writing the
        # cache failed. Only strictly newer verified evidence supersedes it.
        failed_at = failures.get(key)
        if type(failed_at) in (int, float) and 0 < failed_at <= now:
            retained[key] = max(failed_at, retained.get(key, 0))
        if record and key in retained:
            if record['fetched_at'] <= retained[key]:
                record['historical'] = True
            elif not record['historical']:
                del retained[key]


def enrich(source, output, *, cache_dir=None, refresh=False, appids=(), workers=2, descriptions_only=False):
    if type(workers) is not int or not 1 <= workers <= 4:
        raise ValueError('ENRICH_WORKERS_INVALID：并发数必须在 1 到 4 之间')
    source, output = library_target(source), library_target(output)
    if source == output:
        raise ValueError('ENRICH_OUTPUT_CONFLICT：补全结果必须使用独立输出路径')
    from steam_library_toolkit.storage.output_paths import validate_cache_path, validate_publication_paths
    validate_cache_path(cache_dir or CACHE_DIR)
    validate_publication_paths(output, sources=[source], error_code='ENRICH_OUTPUT_CONFLICT')
    with collection_lock(output, extra_paths=(source,)):
        if not manifest_path(source).exists():
            raise ValueError('ENRICH_SOURCE_INVALID：需要带 current.json 指针的已核验运行')
        frozen = ('classified.json', 'steam_library_classified.json', 'classification_overrides.json')
        directory, payloads = read_generation(source, *(frozen if descriptions_only else ()),
                                              optional=('classification_overrides.json',))
        library_path = directory / 'steam_library.json'
        rows = payloads['steam_library.json']
        audit = dict(payloads['steam_library.audit.json'])
        from steam_library_toolkit.sources.membership import trusted_current_membership
        if (not trusted_current_membership(audit) or audit['status'] == 'suspicious_change'
                or any(r.get('run_id') != audit['run_id'] for r in rows)):
            raise ValueError('ENRICH_SOURCE_INVALID：需要可信客户端成员运行')
        eligible = {r['appid'] for r in (select_for_classification(rows) if descriptions_only else rows)}
        selected = set(appids) if appids else eligible
        if not selected <= eligible:
            raise ValueError('ENRICH_APPID_INVALID：指定应用不在源库中')
        parent = {'run_id': audit['run_id'], 'producer': deepcopy(audit.get('producer')),
                  'generated_at': audit.get('generated_at')}
        # Keep collection timestamps and evidence: this command does not refresh ownership.
        audit.pop('publication', None)
        audit.pop('previous_run', None)
        audit.pop('original_collection', None)
        audit.pop('previous_collection', None)
        audit.update(new_run_metadata())
        audit['operation'] = 'metadata_enrichment'
        audit['parent_run'] = parent
        check_previous(output, rows, audit)
        if audit['status'] == 'suspicious_change':
            raise RuntimeError('SUSPICIOUS_REMOVAL：目标现有成员与源库差异过大，请使用新的输出路径')
        previous_output = prepare_derived_rules(source, output, audit)
        overrides = None
        if descriptions_only or audit.get('description_policy'):
            overrides = _frozen_rules(rows, payloads, audit, descriptions_only=descriptions_only)
        previous = audit.get('metadata') or {}
        scope = 'all_games' if descriptions_only else 'all_apps'
        metadata = {'enabled': True, 'scope': 'selected_apps' if appids else scope,
                    'descriptions_only': descriptions_only,
                    'description_evidence': deepcopy(previous.get('description_evidence', {})),
                    'description_failures': dict(previous.get('description_failures', {})),
                    'requested': len(selected), 'apps': {}, 'started_at': utc_now(),
                    'workers': workers, 'coverage_before': coverage(rows),
                    'effective_fields': inherit_field_evidence(rows, audit.get('metadata'))}
        _retain_description_history(previous_output, metadata, rows)
        # Workers read a snapshot while the main thread records fresh observations.
        prior_failures = metadata['description_failures'].copy()
        started = time.monotonic()
        audit['metadata'] = metadata
        snapshot_path = library_path.parent / 'client.snapshot.json'
        if snapshot_path.exists():
            snapshot_path = resolve_artifact(source, 'client.snapshot.json')
            snapshot = json.loads(snapshot_path.read_text(encoding='utf-8'))
            snapshot.update(run_id=audit['run_id'], producer=audit['producer'])
            audit['snapshot'] = snapshot
        for row in rows:
            row['run_id'] = audit['run_id']

        cancel = threading.Event()

        def fetch(row):
            stats, observation = {}, {}
            options = {}
            if descriptions_only:
                options.update(require_descriptions=True,
                               failed_at=prior_failures.get(str(row['appid'])))
            details = cached_store_details(row['appid'], cache_dir or CACHE_DIR,
                                           refresh, stats, cancel_event=cancel, observation=observation, **options)
            return details, stats, observation
        selected_rows = [row for row in rows if row['appid'] in selected]
        pool = ThreadPoolExecutor(max_workers=workers)
        try:
            results = pool.map(fetch, selected_rows)
            for completed, (row, (details, stats, observation)) in enumerate(zip(selected_rows, results), 1):
                apply_observation(row, details, stats, observation, metadata, descriptions_only=descriptions_only)
                if completed % 25 == 0 or completed == len(selected):
                    print(f'补全商店元数据：{completed}/{len(selected)}', flush=True)
        finally:
            cancel.set()
            pool.shutdown(wait=True, cancel_futures=True)
        metadata['finished_at'] = utc_now()
        metadata['elapsed_seconds'] = round(time.monotonic() - started, 3)
        metadata['coverage_after'] = coverage(rows)
        metadata['state'] = 'complete' if metadata.get('success', 0) == len(selected) else 'partial'
        if descriptions_only and audit.get('description_policy'):
            # Backfill may supply new evidence, never change the saved classifications.
            from steam_library_toolkit.classification.pipeline import classify_run
            for key, current_record in metadata['description_evidence'].items():
                # A cache hit of the exact same observation is not a new basis for
                # classification. Its read time and transport remain in apps.
                old = previous.get('description_evidence', {}).get(key)
                if (old and current_record.get('source') == 'store_cache'
                        and {**current_record, 'source': old.get('source'), 'read_at': old.get('read_at')} == old):
                    metadata['description_evidence'][key] = old
            current = classify_run(select_for_classification(rows), overrides, audit)
            for block, name in zip(current, ('classified.json', 'steam_library_classified.json')):
                if block != [{**item, 'run_id': audit['run_id']} for item in payloads[name]]:
                    raise ValueError('ENRICH_REBUILD_REQUIRED')
        # Request success and field coverage are independent; prior evidence may be retained.
        result = publish_run(output, rows, audit, overrides=overrides)
        return result, metadata


def main(argv=None):
    import argparse
    parser = argparse.ArgumentParser(description='补全已核验 Steam 库的商店元数据，不重新认证或采集成员')
    parser.add_argument('--input', required=True, type=Path)
    parser.add_argument('-o', '--output', required=True, type=Path)
    parser.add_argument('--appid', action='append', type=int, default=[], help='仅补全指定应用；可重复')
    parser.add_argument('--cache-dir', type=Path)
    parser.add_argument('--refresh-metadata', action='store_true')
    parser.add_argument('--descriptions-only', action='store_true',
                        help='仅为游戏补齐开发者描述依据，沿用源分类和其他元数据')
    parser.add_argument('--workers', type=int, choices=range(1, 5), default=2,
                        help='补全并发数（1–4，默认 2）；所有线程共享商店请求间隔')
    args = parser.parse_args(argv)
    try:
        (output, pointer, warnings), metadata = enrich(args.input, args.output, cache_dir=args.cache_dir,
                                                       refresh=args.refresh_metadata, appids=args.appid,
                                                       workers=args.workers, descriptions_only=args.descriptions_only)
    except KeyboardInterrupt:
        print('已取消补全；请以 current.json 指向的完整运行为准')
        return 130
    except BrowserRulesConflict as error:
        print(f'补全失败：{error}')
        return 1
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as error:
        # Arbitrary paths, response bodies and instance values must not leak from errors.
        code = str(error).split('：', 1)[0]
        if code == 'ENRICH_REBUILD_REQUIRED':
            print('描述补全失败：源分类与当前程序或目标校正不一致，请先 reclassify 重建或改用新输出路径。')
            return 1
        allowed = {'ENRICH_OUTPUT_CONFLICT', 'ENRICH_SOURCE_INVALID', 'ENRICH_APPID_INVALID', 'ENRICH_WORKERS_INVALID',
                   'GENERATION_MISMATCH', 'GENERATION_INVALID', 'SCHEMA_INVALID',
                   'SUSPICIOUS_REMOVAL', 'ACCOUNT_MISMATCH', 'OUTPUT_BUSY'}
        code = code if code in allowed else 'ENRICH_FAILED'
        print(f'补全失败：{code}；请检查源运行、应用编号和独立输出路径')
        return 1
    print(f"补全状态：{metadata['state']}；成功：{metadata.get('success', 0)}/{metadata['requested']}")
    fields = metadata['coverage_after']
    if args.descriptions_only:
        records = metadata['description_evidence']
        present = sum(1 for key in metadata['apps'] if not records.get(key, {}).get('historical')
                      and any(f['state'] == 'present' for f in records.get(key, {}).get('fields', {}).values()))
        print(f"选中游戏有可用描述：{present}/{metadata['requested']}。使用 review --descriptions 离线预览。")
    print(f"总库字段覆盖：类型标签 {fields['genres']['nonempty']}；"
          f"开发商 {fields['developers']['nonempty']}；发行商 {fields['publishers']['nonempty']}；"
          f"多人支持未知 {fields['is_multiplayer']['unknown']}；"
          f"手柄支持未知 {fields['is_controller']['unknown']}（请求成功不代表字段齐全）")
    print(f'输出：{output}\n运行指针：{pointer}')
    for warning in warnings:
        print(warning)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
