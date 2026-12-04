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
from steam_library_toolkit.sources.reconcile import utc_now
from steam_library_toolkit.sources.metadata import apply_observation, coverage, inherit_field_evidence


def enrich(source, output, *, cache_dir=None, refresh=False, appids=(), workers=2):
    if type(workers) is not int or not 1 <= workers <= 4:
        raise ValueError('ENRICH_WORKERS_INVALID：并发数必须在 1 到 4 之间')
    source, output = library_target(source), library_target(output)
    if source == output:
        raise ValueError('ENRICH_OUTPUT_CONFLICT：补全结果必须使用独立输出路径')
    from steam_library_toolkit.storage.output_paths import validate_publication_paths
    validate_publication_paths(output, sources=[source], error_code='ENRICH_OUTPUT_CONFLICT')
    with collection_lock(output, extra_paths=(source,)):
        if not manifest_path(source).exists():
            raise ValueError('ENRICH_SOURCE_INVALID：需要带 current.json 指针的已核验运行')
        directory, payloads = read_generation(source)
        library_path = directory / 'steam_library.json'
        rows = payloads['steam_library.json']
        audit = payloads['steam_library.audit.json']
        from steam_library_toolkit.sources.membership import trusted_current_membership
        if (not trusted_current_membership(audit) or audit['status'] == 'suspicious_change'
                or any(r.get('run_id') != audit['run_id'] for r in rows)):
            raise ValueError('ENRICH_SOURCE_INVALID：需要可信客户端成员运行')
        selected = set(appids) if appids else {r['appid'] for r in rows}
        if not selected <= {r['appid'] for r in rows}:
            raise ValueError('ENRICH_APPID_INVALID：指定应用不在源库中')
        parent = {'run_id': audit['run_id'], 'producer': deepcopy(audit.get('producer')),
                  'generated_at': audit.get('generated_at')}
        # Keep collection timestamps and evidence: this command does not refresh ownership.
        audit.pop('publication', None)
        audit.pop('previous_run', None)
        audit.update(new_run_metadata())
        audit['operation'] = 'metadata_enrichment'
        audit['parent_run'] = parent
        check_previous(output, rows, audit)
        if audit['status'] == 'suspicious_change':
            raise RuntimeError('SUSPICIOUS_REMOVAL：目标现有成员与源库差异过大，请使用新的输出路径')
        prepare_derived_rules(source, output, audit)
        metadata = {'enabled': True, 'scope': 'selected_apps' if appids else 'all_apps',
                    'requested': len(selected), 'apps': {}, 'started_at': utc_now(),
                    'workers': workers, 'coverage_before': coverage(rows),
                    'effective_fields': inherit_field_evidence(rows, audit.get('metadata'))}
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
            details = cached_store_details(row['appid'], cache_dir or CACHE_DIR,
                                           refresh, stats, cancel_event=cancel, observation=observation)
            return details, stats, observation
        selected_rows = [row for row in rows if row['appid'] in selected]
        pool = ThreadPoolExecutor(max_workers=workers)
        try:
            results = pool.map(fetch, selected_rows)
            for completed, (row, (details, stats, observation)) in enumerate(zip(selected_rows, results), 1):
                apply_observation(row, details, stats, observation, metadata)
                if completed % 25 == 0 or completed == len(selected):
                    print(f'补全商店元数据：{completed}/{len(selected)}', flush=True)
        finally:
            cancel.set()
            pool.shutdown(wait=True, cancel_futures=True)
        metadata['finished_at'] = utc_now()
        metadata['elapsed_seconds'] = round(time.monotonic() - started, 3)
        metadata['coverage_after'] = coverage(rows)
        metadata['state'] = 'complete' if metadata.get('success', 0) == len(selected) else 'partial'
        # Request success and field coverage are independent; prior evidence may be retained.
        result = publish_run(output, rows, audit)
        return result, metadata


def main(argv=None):
    import argparse
    parser = argparse.ArgumentParser(description='补全已核验 Steam 库的商店元数据，不重新认证或采集成员')
    parser.add_argument('--input', required=True, type=Path)
    parser.add_argument('-o', '--output', required=True, type=Path)
    parser.add_argument('--appid', action='append', type=int, default=[], help='仅补全指定应用；可重复')
    parser.add_argument('--cache-dir', type=Path)
    parser.add_argument('--refresh-metadata', action='store_true')
    parser.add_argument('--workers', type=int, choices=range(1, 5), default=2,
                        help='补全并发数（1–4，默认 2）；所有线程共享商店请求间隔')
    args = parser.parse_args(argv)
    try:
        (output, pointer, warnings), metadata = enrich(args.input, args.output, cache_dir=args.cache_dir,
                                                       refresh=args.refresh_metadata, appids=args.appid,
                                                       workers=args.workers)
    except KeyboardInterrupt:
        print('已取消补全；请以 current.json 指向的完整运行为准')
        return 130
    except BrowserRulesConflict as error:
        print(f'补全失败：{error}')
        return 1
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as error:
        # Arbitrary paths, response bodies and instance values must not leak from errors.
        code = str(error).split('：', 1)[0]
        allowed = {'ENRICH_OUTPUT_CONFLICT', 'ENRICH_SOURCE_INVALID', 'ENRICH_APPID_INVALID', 'ENRICH_WORKERS_INVALID',
                   'GENERATION_MISMATCH', 'GENERATION_INVALID', 'SCHEMA_INVALID',
                   'SUSPICIOUS_REMOVAL', 'ACCOUNT_MISMATCH', 'OUTPUT_BUSY'}
        code = code if code in allowed else 'ENRICH_FAILED'
        print(f'补全失败：{code}；请检查源运行、应用编号和独立输出路径')
        return 1
    print(f"补全状态：{metadata['state']}；成功：{metadata.get('success', 0)}/{metadata['requested']}")
    fields = metadata['coverage_after']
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
