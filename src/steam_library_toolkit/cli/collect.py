"""
Steam 游戏库本地采集脚本
从 Steam API 获取：游戏名、appid、总时长、最近游玩时间；
可选从商店 API 获取：类型/标签、是否多人、是否手柄支持。
默认请求已游玩免费游戏/免费许可及未审核应用，但 Web API 不保证完整。
在线客户端清单与核验通过的家庭游戏决定本次成员，许可用于类型与差异核对。
扫码授权保存在系统凭据存储；--local-session 显式复用 Windows 本机登录态。
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from collections import Counter
import socket

from steam_library_toolkit.sources.reconcile import (AccountMismatchError, SourceResult, app_type,
                           read_snapshot, reconcile, update_difference_types, utc_now, validate_records)
from steam_library_toolkit.sources.auth import AuthError, collect_client, valid_steam_id64
from steam_library_toolkit.sources.client_diagnostics import (PICS_ERRORS, PLAYTIME_ERRORS, check_pics_timeout,
                                                               client_timing, license_payload, playtime_payload)
from steam_library_toolkit.sources.membership import trusted_current_membership, verified_family_source, family_evidence_valid
from steam_library_toolkit.sources.field_quality import collection_quality
from steam_library_toolkit.sources.http import get_response
from steam_library_toolkit.sources.metadata import apply_observation, coverage

try:
    import requests
except ImportError:
    print("请先安装: pip install requests")
    raise SystemExit(1)

# --- 路径与默认输出 ---
from steam_library_toolkit.paths import CONFIG_PATH, OUTPUT_FILE
from steam_library_toolkit.sources.store import (cached_store_details, get_store_details,
                                         get_store_result, valid_store_details)


def load_config():
    """API credentials are optional when a client session or snapshot is available."""
    if not CONFIG_PATH.exists():
        return {"api_key": "", "steam_id": "", "steam_path": ""}
    cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    if not isinstance(cfg, dict):
        raise ValueError("config_local.json 必须为对象")
    return {
        "api_key": str(cfg.get("steam_api_key") or "").strip(),
        "steam_id": str(cfg.get("steam_id") or "").strip(),
        "steam_path": str(cfg.get("steam_install_path") or "").strip(),
    }


def get_owned_games(api_key: str, steam_id: str, include_non_inventory: bool = True, *, access_token=None, stats=None):
    """获取游戏列表：appid、name、playtime_forever、rtime_last_played 等。"""
    from collections.abc import Mapping

    url = "https://api.steampowered.com/IPlayerService/GetOwnedGames/v1/"
    params = {
        "key": api_key,
        "steamid": steam_id,
        "include_appinfo": "true",
        "include_played_free_games": "true" if include_non_inventory else "false",
        "include_free_sub": "true" if include_non_inventory else "false",
        "skip_unvetted_apps": "false" if include_non_inventory else "true",
        "format": "json",
    }
    if access_token:
        params.pop("key")
        params["access_token"] = access_token
    elif not api_key:
        raise ValueError("未配置 API Key，且没有客户端访问令牌")
    resp = get_response(url, params=params, timeout=15, stats=stats)
    if resp.status_code != 200:
        raise RuntimeError(f"GetOwnedGames 请求失败: HTTP {resp.status_code}")
    headers = getattr(resp, "headers", None)
    if isinstance(headers, Mapping) and headers.get("x-eresult") not in (None, "1"):
        raise ValueError("GetOwnedGames 返回失败状态")
    data = resp.json()
    response = data.get("response") if isinstance(data, dict) else None
    if not isinstance(response, dict):
        raise ValueError("GetOwnedGames 返回格式无效：缺少 response 对象。")
    if "game_count" not in response and "games" not in response:
        raise ValueError("Steam 未提供游戏详情，可能是可见性限制；不能视为空库")
    raw = response.get("games", [])
    games = validate_records(raw)
    if len(games) != len(raw):
        raise ValueError("GetOwnedGames 返回重复 AppID")
    if "game_count" in response and (type(response["game_count"]) is not int or response["game_count"] != len(games)):
        raise ValueError("Steam 游戏计数与返回记录不一致")
    return games


def load_apps_file(path: Path) -> list[dict]:
    return read_snapshot(path).records


def merge_games(api_games: list[dict], licensed_apps: list[dict]) -> list[dict]:
    return reconcile([SourceResult("web_api", api_games), SourceResult("license_file", licensed_apps)])[0]


def collect(fetch_store=True, include_non_inventory=True, apps_file=None, use_api=True,
            *, use_client=False, login=False, local_session=False, account=None, machine=None,
            strict=False, audit=None, cache_dir=None, refresh_metadata=False, snapshot_output=None,
            strict_membership=False, require_sources=(), allow_candidate_membership=False, include_family=True,
            attempt=None, pics_timeout=None, appinfo=None):
    if fetch_store:
        from steam_library_toolkit.storage.output_paths import validate_cache_path
        validate_cache_path(cache_dir or OUTPUT_FILE.parent / ".steam_cache")
    # The wait policy and the publication check must see the same requirements.
    require_sources = tuple(require_sources)
    check_pics_timeout(pics_timeout)
    if appinfo is not None and not use_client:
        raise ValueError("--appinfo 仅适用于客户端采集")
    if pics_timeout is not None and not use_client:
        raise ValueError("--pics-timeout 仅适用于客户端采集")
    if use_client and pics_timeout is None and (strict or "licenses" in require_sources or allow_candidate_membership):
        pics_timeout = 110
    if not include_non_inventory and (apps_file or use_client):
        raise ValueError("--owned-only 只能用于 API 模式，不能同时导入或启用客户端")
    if not use_api and not use_client and apps_file is None:
        raise ValueError("至少启用一个数据源")
    config = load_config() if use_api or use_client else {"api_key": "", "steam_id": ""}
    configured = config.get("steam_id") or None
    if account and configured and account != configured:
        # --account is an explicit override, allowing multi-account operation.
        configured = account
    account = account or configured
    snapshot = read_snapshot(apps_file, account) if apps_file else None
    if snapshot and not account:
        account = snapshot.steam_id
    results = []
    native = None
    if use_client:
        try:
            native = collect_client(account, login=login, local_session=local_session,
                                    steam_path=config.get("steam_path"), machine=machine,
                                    use_api=use_api, expanded=include_non_inventory, use_family=include_family,
                                    pics_timeout=pics_timeout)
            identity = native.get("steam_id")
            if not valid_steam_id64(identity):
                raise AccountMismatchError("ACCOUNT_MISMATCH：helper 返回无效账号")
            if account and identity != account:
                raise AccountMismatchError("ACCOUNT_MISMATCH：认证账号与采集账号不一致")
            account = identity
            def native_source(name, payload, scope):
                if not isinstance(payload, dict):
                    payload = {"state": "invalid", "error_code": "HELPER_RESPONSE_INVALID"}
                state = payload.get("state", "invalid")
                if state == "account_mismatch" or payload.get("error_code") == "ACCOUNT_MISMATCH":
                    raise AccountMismatchError("ACCOUNT_MISMATCH：客户端返回账号不一致")
                code = payload.get("error_code")
                records = []
                if state == "complete":
                    raw = payload.get("records")
                    try:
                        records = validate_records(raw)
                        # The helper's entitlement and membership lists are not personal clocks.
                        if name in ("licenses", "client_library", "family_library"):
                            for record in records:
                                for key in ("playtime_forever", "playtime_2weeks", "rtime_last_played"):
                                    record.pop(key, None)
                        # Imported snapshots and package evidence allow deduplication.
                        # Live personal observations must not depend on row order.
                        if code is not None or (name != "licenses" and len(records) != len(raw)):
                            raise ValueError("客户端清单与来源状态不一致或含重复 AppID")
                    except ValueError:
                        code = ("PLAYTIME_RESPONSE_INVALID" if name == "client_last_played_times"
                                else "HELPER_RESPONSE_INVALID")
                        state, records = "invalid", []
                return SourceResult(name, records, status="ok" if state == "complete" else "failed",
                                    steam_id=account, scope=scope, state=state,
                                    error_code=code, completeness=payload.get("completeness", {}),
                                    attempts=payload.get("attempts") if type(payload.get("attempts")) is int else 0)
            results.append(native_source("licenses", license_payload(native), "account_and_shared_entitlements"))
            results.append(native_source("client_last_played_times", playtime_payload(native), "personal_playtime"))
            results.append(native_source("client_library", native.get("client"), "current_desktop"))
            if include_family:
                family = native_source('family_library', native.get('family'), 'eligible_family_games')
                if family.state == 'complete' and (not verified_family_source(family.audit())
                        or not all(family_evidence_valid(r) for r in family.records)):
                    family.status, family.state, family.error_code = 'failed', 'invalid', 'FAMILY_SOURCE_UNCONFIRMED'
                    family.records = []
                results.append(family)
            if use_api:
                results.append(native_source("web_api", native.get("api"), "api_visible"))
        except AccountMismatchError:
            raise
        except (OSError, ValueError, RuntimeError) as exc:
            # AuthError messages are authored by this project, never raw network exceptions.
            if isinstance(exc, AuthError):
                print(f"Steam 客户端来源失败：{exc}", flush=True)
            results.append(SourceResult("client_library", status="failed", error_code=getattr(exc, "code", "CLIENT_AUTH_UNAVAILABLE"),
                                        error=str(exc) if isinstance(exc, AuthError) else None, steam_id=account))
    if snapshot:
        if account and snapshot.steam_id and snapshot.steam_id != account:
            raise AccountMismatchError("快照账号与认证账号不一致")
        results.append(snapshot)
    if use_api and not any(r.source == "web_api" for r in results):
        api_stats = {}
        try:
            if not account:
                raise ValueError("未配置 Steam ID；请填写 config_local.json 或使用 --account / --login")
            records = get_owned_games(config.get("api_key", ""), account,
                                      include_non_inventory, stats=api_stats)
            results.append(SourceResult("web_api", records, steam_id=account, scope="api_visible", attempts=api_stats.get("attempts", 0)))
        except (requests.RequestException, ValueError, RuntimeError):
            # Exception URLs can contain credentials. Only fixed diagnostics reach disk/stdout.
            results.append(SourceResult("web_api", status="failed", error_code="WEB_API_FAILED", error="Web API 不可用或未提供游戏详情", steam_id=account, attempts=api_stats.get("attempts", 0)))
    timing = client_timing(native) if native else {}
    if audit is not None:
        if timing:
            audit["client_timing"] = timing
        audit["sources"] = {r.source: r.audit() for r in results}
    if attempt:
        # Only the completed, account-checked helper result can bind a failure.
        if native is not None:
            attempt.authenticated = account
        attempt.stage = 'family' if include_family and use_client else 'membership'
    if include_family and any(r.authoritative for r in results) and not any(
            r.source == 'family_library' and verified_family_source(r.audit()) for r in results):
        raise RuntimeError('FAMILY_SOURCE_FAILED：家庭来源未成功核验，保留原输出；仅采集客户端请显式使用 --no-family 和独立输出路径')
    if attempt:
        attempt.stage = 'membership'
    raw, report = reconcile(results, account, allow_candidate_membership=allow_candidate_membership)
    if timing:
        report["client_timing"] = timing
    report["account_binding"] = {"verified": native is not None, "reason": "authenticated_client" if native else "no_authenticated_client"}
    if audit is not None:
        audit.update(report)
    if strict_membership and not trusted_current_membership(report):
        raise RuntimeError("STRICT_MEMBERSHIP_FAILED：缺少可信实时客户端清单；未发布当前库")
    for required in require_sources:
        if not any(r.source == required and r.state == "complete" and (required != "client_library" or r.authoritative)
                   and (required != 'family_library' or verified_family_source(r.audit())) for r in results):
            detail = ""
            if required == "licenses":
                code = report["sources"].get("licenses", {}).get("error_code")
                if code in PICS_ERRORS:
                    detail = f" [{code}，{PICS_ERRORS[code]}]"
                    if audit is not None:
                        audit["required_pics_error"] = code
            raise RuntimeError(f"REQUIRED_SOURCE_FAILED：指定的必要来源未成功{detail}；未发布当前库")
    if strict and report["status"] != "ok":
        code = report["sources"].get("licenses", {}).get("error_code")
        if audit is not None and code in PICS_ERRORS:
            audit["required_pics_error"] = code
        codes = ", ".join(r.error_code or r.source + ":" + r.state for r in results if r.state != "complete")
        raise RuntimeError(f"STRICT_SOURCE_FAILED：严格模式要求实时客户端与所有启用来源成功 [{codes}]；本次未覆盖原输出")
    from steam_library_toolkit.storage.runs import new_run_metadata
    report.update(attempt.metadata if attempt else new_run_metadata())
    if attempt:
        attempt.stage = 'metadata'
    # License-only fallback remains explicitly separate from current membership.
    library = []
    report["metadata"] = {"enabled": fetch_store}
    for g in raw:
        if fetch_store and len(library) % 25 == 0:
            print(f"读取商店元数据：{len(library)}/{len(raw)}", flush=True)
        timestamp = g.get("rtime_last_played")
        row = {key: value for key, value in g.items() if key not in ("playtime_forever", "playtime_2weeks", "rtime_last_played")}
        row.update({"schema_version": 2, "run_id": report["run_id"],
                    "playtime": {**g["playtime_evidence"]["playtime_forever"], "minutes": g.get("playtime_forever")},
                    "playtime_minutes": g.get("playtime_forever"),
                    "playtime_2weeks_minutes": g.get("playtime_2weeks"),
                    "playtime_available": g.get("playtime_forever") is not None,
                    "last_played_at": timestamp,
                    "last_played_iso": datetime.fromtimestamp(timestamp, timezone.utc).isoformat().replace("+00:00", "Z") if timestamp else None,
                    "genres": [], "categories": [], "is_multiplayer": None, "is_controller": None})
        if fetch_store:
            stats, observation = {}, {}
            details = cached_store_details(g["appid"], cache_dir or OUTPUT_FILE.parent / ".steam_cache",
                                           refresh_metadata, stats, observation=observation)
            apply_observation(row, details, stats, observation, report['metadata'])
            if details:
                if row["provenance"].get("app_type") in (None, "license_file") and app_type(details.get("app_type")) != "unknown":
                    row["app_type"] = app_type(details["app_type"])
                    row["provenance"]["app_type"] = observation['source']
                    evidence = report['metadata']['apps'][str(g['appid'])]
                    evidence['fields']['app_type'] = 'known'
                    evidence['applied_fields'].append('app_type')
                    evidence['field_actions']['app_type'] = {
                        'action': 'updated', 'reason': 'observed', 'value': row['app_type']}
        library.append(row)
    report["source_quality"] = collection_quality(library, results, report, appinfo)
    if any(old["app_type"] != new["app_type"] for old, new in zip(raw, library, strict=True)):
        update_difference_types(report, library, results)
    report["metadata"]["coverage_after"] = coverage(library)
    report["summary"]["types"] = dict(Counter(r["app_type"] for r in library))
    report["summary"].update(
        current_client_apps=next((len(r.records) for r in results if r.authoritative), None),
        family_eligible_games=next((len(r.records) for r in results if r.source == 'family_library' and r.status == 'ok'), None),
        family_added_games=sum(r['membership']['source'] == 'family_library' for r in library),
        ownership=dict(Counter(r['ownership'] for r in library)),
        classifiable_games=sum(r["app_type"] == "game" for r in library),
        web_api_owned_apps=next((len(r.records) for r in results if r.source == "web_api" and r.state == "complete"), None),
        license_candidates=next((len(r.records) for r in results if r.source == "licenses" and r.state == "complete"), None),
        unknown_playtime_apps=sum(r["playtime"]["state"] == "unknown" for r in library),
        playtime_historical=sum(r["playtime"]["state"] == "historical" for r in library))
    if native:
        clock = report["sources"].get("client_last_played_times", {})
        report["client_playtime_status"] = "ok" if clock.get("state") == "complete" else "failed"
    client = next((r for r in results if r.authoritative), None)
    if snapshot_output and not client:
        raise RuntimeError("SNAPSHOT_SOURCE_UNAVAILABLE：只有经过核验的客户端清单才能导出快照")
    if client:
        apps = [{"appid": r["appid"], "name": r["name"], "app_type": r["app_type"],
                 'membership': r['membership'], 'ownership': r['ownership'],
                 **({'family_evidence': r['family_evidence']} if 'family_evidence' in r else {}),
                 **{k: r.get(k) for k in ("playtime_forever", "playtime_2weeks", "rtime_last_played")
                    if r["playtime_evidence"][k]["state"] != "historical"}} for r in raw]
        from steam_library_toolkit.sources.reconcile import records_hash
        report["snapshot"] = {"schema_version": 2, "run_id": report["run_id"], "producer": report["producer"],
                              "steam_id": account, "generated_at": report['generated_at'],
                              "source": 'accessible_library' if include_family else "client_library",
                              "membership_semantics": report['membership_semantics'], "complete": True,
                              "completeness": {'verified': True, 'semantic_completeness_proven': False,
                                               'sources': {r.source: r.completeness for r in results
                                                           if r.source in ('client_library', 'family_library')}}, "record_count": len(apps),
                              "apps_sha256": records_hash(apps), "apps": apps}
    report["overview_probe"] = {**(native.get("overview_probe", {}) if native else {"state": "unavailable"}),
                                "unresolved_appids": [r["appid"] for r in library if r["playtime"]["state"] == "unknown"]}
    if audit is not None:
        audit.update(report)
    return library


def main():
    import argparse
    parser = argparse.ArgumentParser(description="Steam 多来源采集，输出应用记录与来源审计")
    parser.add_argument("--no-store", action="store_true", help="跳过商店请求，保留未知元数据")
    parser.add_argument("--diagnose", action="store_true", help="仅输出环境与依赖诊断，不读取凭据、不联网")
    parser.add_argument("--owned-only", action="store_true", help="仅使用传统 API 过滤")
    parser.add_argument("--source", choices=("auto", "api", "client"), default="auto")
    parser.add_argument("--no-api", action="store_true")
    parser.add_argument("--no-client", action="store_true")
    parser.add_argument('--no-family', action='store_true', help='显式仅采集客户端成员；切换范围需独立输出路径')
    parser.add_argument("--apps-file", type=Path, help="带账号的 JSON v2 快照或旧 AppID 名称文本")
    auth = parser.add_mutually_exclusive_group()
    auth.add_argument("--login", action="store_true", help="扫码登录，授权保存在系统凭据存储")
    auth.add_argument("--local-session", action="store_true", help="显式复用 Windows Steam 当前账号凭据（不保存）")
    parser.add_argument("--account", help="SteamID64；显式覆盖配置账号")
    parser.add_argument("--machine", help="客户端机器名；默认当前电脑")
    parser.add_argument("--pics-timeout", type=int, metavar="SECONDS",
                        help="从客户端认证成功起等待 PICS 的上限（1–110 秒）。默认按进度等待，严格要求许可时默认 110 秒")
    parser.add_argument("--strict", action="store_true", help="来源降级时失败，保留原输出")
    parser.add_argument("--strict-membership", action="store_true", help="要求实时客户端及已启用家庭成员可信，允许辅助来源降级")
    parser.add_argument("--require-source", action="append", default=[], choices=("client_library", "web_api", "licenses", "family_library"), help="指定必须成功的来源，可重复")
    parser.add_argument("--allow-candidate-membership", action="store_true", help="显式允许将许可与其他来源并集作为实验性候选成员")
    parser.add_argument("--allow-candidates", action="store_true", help="允许将候选集合导出到指定路径；默认另存 .candidates.json")
    parser.add_argument("--max-unexplained-removal-ratio", type=float, default=.20,
                        help="与同账号上次实时结果比较，超过此缩减比例不发布；范围 0..1")
    parser.add_argument("--snapshot-out", type=Path, help="导出带账号、时间、类型的客户端快照")
    parser.add_argument("--history-from", type=Path, help="从同账号已核验运行继承首次观察历史")
    parser.add_argument("--refresh-metadata", action="store_true")
    parser.add_argument("--cache-dir", type=Path)
    parser.add_argument("--appinfo", type=Path, metavar="PATH",
                        help="只读本机 appinfo 目录或 appinfo.vdf，补充已核验成员缺少的名称与类型")
    parser.add_argument("-o", "--output", type=Path, default=OUTPUT_FILE)
    parser.add_argument("--audit", type=Path, help="默认 <output>.audit.json")
    args = parser.parse_args()
    if args.diagnose:
        from steam_library_toolkit.diagnostics import environment_report
        print(json.dumps(environment_report(), ensure_ascii=False, indent=2))
        return
    if not 0 <= args.max_unexplained_removal_ratio <= 1:
        parser.error("缩减比例必须在 0..1 之间")
    if args.account is not None and not valid_steam_id64(args.account):
        parser.error("--account 必须为 17 位 SteamID64（仅限数字 0-9）")
    use_api = args.source != "client" and not args.no_api
    use_client = args.source != "api" and not args.no_client and not args.owned_only
    # Explicit offline file mode never reads credentials or starts the helper.
    if args.no_api and args.apps_file and not (args.login or args.local_session or args.source == "client"):
        use_client = False
    if args.appinfo is not None and not use_client:
        parser.error("--appinfo 仅适用于客户端采集")
    if args.pics_timeout is not None and (not use_client or not 1 <= args.pics_timeout <= 110):
        parser.error("--pics-timeout 只适用于客户端采集，范围为 1 到 110 秒")
    if (args.login or args.local_session) and not use_client:
        parser.error("认证选项不能与禁用客户端的模式同时使用")
    if args.owned_only and (args.apps_file or not use_api):
        parser.error("--owned-only 只能用于 API 模式，且不能使用 --apps-file")
    if not use_api and not use_client and not args.apps_file:
        parser.error("至少启用一个数据源")
    report = {}
    audit_path = args.audit or args.output.with_suffix(".audit.json")
    paths = [args.output.resolve(), audit_path.resolve()]
    if args.snapshot_out:
        paths.append(args.snapshot_out.resolve())
    if len(set(paths)) != len(paths):
        parser.error("库、快照与审计输出路径必须不同")
    if any(path.name.endswith(".current.json") for path in paths):
        parser.error(".current.json 是运行指针保留路径，不能用作兼容输出")
    from steam_library_toolkit.storage.attempts import directory as attempts_directory, record_attempt
    from steam_library_toolkit.storage.output_paths import protect_input_file, validate_cache_path, validate_publication_paths
    from steam_library_toolkit.paths import library_target
    protected_inputs = [args.apps_file] if args.apps_file else []
    if args.appinfo is not None:
        locks = [p.with_suffix('.collect.lock') for p in paths]
        locks.append(paths[0].with_suffix('.candidates.collect.lock'))
        try:
            protect_input_file(args.appinfo, locks)
            if not args.no_store:
                protect_input_file(args.appinfo, [args.cache_dir or OUTPUT_FILE.parent / '.steam_cache'])
        except (OSError, ValueError):
            parser.error("--appinfo 不能与采集锁或商店缓存目录重合")
        protected_inputs.append(args.appinfo)
    if args.history_from and library_target(args.history_from) != library_target(args.output):
        protected_inputs.append(args.history_from)
    try:
        if not args.no_store:
            validate_cache_path(args.cache_dir or OUTPUT_FILE.parent / '.steam_cache')
        for source in protected_inputs:
            protect_input_file(source, [attempts_directory(args.output)])
        validate_publication_paths(args.output, audit_export=audit_path,
                                   snapshot_export=args.snapshot_out, sources=protected_inputs)
        if not args.allow_candidates:
            validate_publication_paths(args.output.with_suffix('.candidates.json'),
                                       snapshot_export=args.snapshot_out, sources=protected_inputs)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    from steam_library_toolkit.storage.collection import CollectionAttempt, baseline
    from steam_library_toolkit.storage.lock import collection_lock
    from steam_library_toolkit.storage.runs import check_previous, publish_run, save_failed_run
    scope = ('client_snapshot' if args.no_family else 'accessible_snapshot') if use_client else None
    started = time.monotonic()
    attempt = None
    try:
        attempt = CollectionAttempt(args.output, scope)
        with record_attempt(attempt, report), collection_lock(args.output, paths), attempt.monitor():
            library = collect(not args.no_store, not args.owned_only, args.apps_file, use_api,
                              use_client=use_client, login=args.login, local_session=args.local_session,
                              account=args.account, machine=args.machine, strict=args.strict, audit=report,
                              cache_dir=args.cache_dir, refresh_metadata=args.refresh_metadata, snapshot_output=args.snapshot_out,
                              strict_membership=args.strict_membership, require_sources=args.require_source,
                              allow_candidate_membership=args.allow_candidate_membership, include_family=not args.no_family,
                              attempt=attempt, pics_timeout=args.pics_timeout, appinfo=args.appinfo)
            if not library and not trusted_current_membership(report):
                raise RuntimeError("未确认空库，保留原输出")
            attempt.stage = 'comparison'
            attempt.check_pointer()
            check_previous(args.output, library, report, args.max_unexplained_removal_ratio,
                           observed=attempt.start)
            if report["status"] == "suspicious_change":
                raise RuntimeError("SUSPICIOUS_REMOVAL：库成员缩减超过阈值，保留当前运行；核实后可调整 --max-unexplained-removal-ratio")
            from steam_library_toolkit.sources.observation import attach_first_seen
            attempt.stage = 'history'
            attach_first_seen(args.output, library, report, history_from=args.history_from)
            if trusted_current_membership(report):
                report['operation'] = 'collection'
                report['collection_baseline'] = baseline(library, report, report['run_id'])
                if attempt.start and attempt.start.reference:
                    report['previous_collection'] = attempt.start.reference
            attempt.stage = 'publish'
            publishing = time.monotonic()
            published_output, pointer, export_warnings = publish_run(args.output, library, report, attempt=attempt,
                audit_export=audit_path, snapshot_export=args.snapshot_out, allow_candidates=args.allow_candidates)
            attempt.export_warning = bool(export_warnings)
    except (KeyboardInterrupt, OSError, ValueError, RuntimeError, requests.RequestException) as exc:
        interrupted = isinstance(exc, KeyboardInterrupt)
        if attempt is None:
            parser.exit(130 if interrupted else 1, "采集准备已中断。\n" if interrupted else "无法初始化采集。\n")
        if attempt.published:
            parser.exit(130 if interrupted else 1, "运行指针已发布，兼容导出可能未完成。请核验当前运行。\n")
        message = "Steam 网络请求失败" if isinstance(exc, requests.RequestException) else str(exc)
        code = message.replace("：", ":").partition(":")[0]
        if isinstance(exc, AccountMismatchError):
            code = 'ACCOUNT_MISMATCH'
        if interrupted:
            code = 'COLLECTION_INTERRUPTED'
        try:
            diagnostic = save_failed_run(args.output, report, code, attempt=attempt)
            print(f"失败诊断：{diagnostic}", flush=True)
        except (OSError, ValueError):
            print("失败诊断无法写入。请核验当前运行。", flush=True)
        if interrupted:
            parser.exit(130, "采集已由用户中断。\n")
        parser.exit(1, f"采集失败：{message}\n")
    finished = time.monotonic()
    print(f"采集记录：{len(library)}；状态：{report['status']}")
    if timing := client_timing(report):
        labels = (("cm_ms", "CM 连接"), ("web_session_ms", "网页授权"), ("web_sources_ms", "网页核验"),
                  ("playtime_ms", "游玩记录"), ("pics_ms", "PICS"), ("authenticated_ms", "认证后总计"))
        print("客户端计时（部分并行）：" + "，".join(f"{label} {timing[key] / 1000:.2f} 秒"
                                                 for key, label in labels if key in timing))
        if "pics_idle_cutoff_ms" in timing:
            print("提示：成员来源已核验，最近一次采样未见许可缓存进展，已提前结束辅助等待。")
        print(f"采集耗时：共 {finished - started:.2f} 秒，其中保存结果 {finished - publishing:.2f} 秒")
    summary = report["summary"]
    print(f"当前客户端应用数：{summary.get('current_client_apps')}；明确 game：{summary.get('classifiable_games')}")
    print(f"时长已知：{summary.get('playtime_known')}；历史时长：{summary.get('playtime_historical', 0)}；时长未知：{summary.get('unknown_playtime_apps')}；全集完整性：未证明")
    print("应用类型：" + "，".join(f"{kind}: {count}" for kind, count in report["summary"]["types"].items()))
    for name, result in report["sources"].items():
        print(f"  {name}: {result['state']} ({result['count']})" + (f" [{result['error_code']}]" if result.get('error_code') else ""))
    licenses = report["sources"].get("licenses", {})
    missing = licenses.get("completeness", {}).get("missing_appinfo")
    if missing:
        print(f"提示：{licenses['count']} 个许可应用中有 {missing} 个缺少 PICS 详情，可能包含库外应用。")
    quality = report.get("source_quality", {})
    times = quality.get("playtime")
    if times:
        print(f"总时长：明确零分钟 {times['known_zero']}，有游玩时长 {times['known_nonzero']}，"
              f"来源冲突 {times['conflicts']}。")
        reasons = times['unknown_reasons']
        labels = {'no_personal_record': '两个个人来源均无记录', 'field_unreported': '有记录但缺总时长',
                  'incomplete_lookup': '个人来源未全部可用', 'not_requested': '未查询个人来源'}
        if reasons:
            print('时长未知原因：' + '，'.join(f'{label} {reasons[k]}' for k, label in labels.items() if k in reasons))
    pics = quality.get("pics", {})
    if pics.get("state") == "complete":
        print(f"库内有许可的应用 {pics['retained_apps']} 个。PICS 缺名称 {pics['missing_names']} 个，"
              f"其他来源补足 {pics['resolved_names']} 个；缺类型 {pics['missing_types']} 个，"
              f"其他来源补足 {pics['resolved_types']} 个。")
    local = quality.get("local_appinfo", {})
    if "requested" in local:
        print(f"本地 appinfo：尝试 {local['requested']} 个，补足名称 {local['names']} 个、类型 {local['types']} 个。")
    if quality:
        print(f"全库仍缺名称 {quality['names'].get('unresolved', 0)} 个、类型 {quality['types'].get('unresolved', 0)} 个。")
    clock_error = report["sources"].get("client_last_played_times", {}).get("error_code")
    if clock_error in PLAYTIME_ERRORS:
        print(f"提示：{PLAYTIME_ERRORS[clock_error]}。其他来源未报告的时长会保留为未知。")
    pics_error = licenses.get("error_code")
    if pics_error in PICS_ERRORS:
        print(f"提示：{PICS_ERRORS[pics_error]}。如需完整许可，请用 --require-source licenses 重试。")
    for warning in report["warnings"]:
        print("提示：" + warning)
    for warning in export_warnings:
        print("提示：" + warning)
    print(f"输出：{published_output}\n运行指针：{pointer}")


if __name__ == "__main__":
    main()
