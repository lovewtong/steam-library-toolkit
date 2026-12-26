"""Immutable generations with a single atomic commit pointer; flat files are compatibility exports."""
from __future__ import annotations

import hashlib
import csv
import json
import os
from pathlib import Path
import subprocess
import uuid
import platform
import re

from steam_library_toolkit.sources.reconcile import AccountMismatchError, atomic_json, select_for_classification, utc_now
from steam_library_toolkit.sources.membership import trusted_current_membership
from steam_library_toolkit.storage.failures import save_failed_run  # existing public import


def new_run_metadata():
    from steam_library_toolkit.paths import SOURCE_ROOT
    from steam_library_toolkit.build_identity import producer_package_info
    started = utc_now()
    root = SOURCE_ROOT
    from steam_library_toolkit.diagnostics import environment_report
    try:
        if root is None or not (root / ".git").exists():
            raise OSError("No checkout Git metadata")
        command = ["git", "-c", f"safe.directory={root.as_posix()}"]
        commit_result = subprocess.run(command + ["rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, timeout=5)
        status_result = subprocess.run(command + ["status", "--porcelain"], cwd=root, capture_output=True, text=True, timeout=5)
        commit = commit_result.stdout.strip() if commit_result.returncode == 0 else None
        dirty = bool(status_result.stdout) if status_result.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        commit, dirty = None, None
    return {"run_id": uuid.uuid4().hex, "started_at": started,
            "producer": {"git_commit": commit, "dirty": dirty, **producer_package_info()},
            "environment": environment_report()}


def manifest_path(output):
    return Path(output).with_suffix(".current.json")


def _generation_directory(pointer, data):
    if (not isinstance(data, dict) or data.get("schema_version") != 1 or data.get("status") != "complete"
            or not isinstance(data.get("path"), str) or not isinstance(data.get("run_id"), str)
            or not isinstance(data.get("files"), dict) or not data["files"]):
        raise ValueError("GENERATION_INVALID：运行指针无效")
    directory = (pointer.parent / data["path"]).resolve()
    if not directory.is_relative_to(pointer.parent.resolve()):
        raise ValueError("GENERATION_INVALID：运行目录越界")
    if directory.name != data.get("run_id"):
        raise ValueError("GENERATION_INVALID：目录与运行编号不一致")
    return directory


def _verified_bytes(directory, name, expected):
    if not isinstance(name, str) or not name or Path(name).name != name:
        raise ValueError("GENERATION_INVALID：运行产物名称无效")
    file = (directory / name).resolve()
    if file.parent != directory:
        raise ValueError("GENERATION_INVALID：运行产物越界")
    raw = file.read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError("GENERATION_INVALID：运行产物校验失败")
    return raw


def resolve_artifact(output, artifact="steam_library.json"):
    output = Path(output)
    pointer = output if output.name.endswith(".current.json") else manifest_path(output)
    if not pointer.exists():
        return output
    data = json.loads(pointer.read_text(encoding="utf-8"))
    directory = _generation_directory(pointer, data)
    if artifact not in data["files"]:
        raise ValueError("GENERATION_INVALID：产物缺失或校验失败")
    for name, expected in data["files"].items():
        if name != artifact:
            _verified_bytes(directory, name, expected)
    _verified_bytes(directory, artifact, data["files"][artifact])
    return directory / artifact


def local_pointer(source):
    """Keep a picker and its editor bound to the configured library, including on reload."""
    source = Path(source)
    pointer = source if source.name.endswith('.current.json') else manifest_path(source)
    root = pointer.parent / ('.' + pointer.name.removesuffix('.current.json') + '.runs')
    if any(path.is_symlink() or path.is_junction() for path in (source, pointer, root)):
        raise ValueError('GENERATION_INVALID：库路径包含链接')
    return pointer, root


def read_generation(output, *artifacts, optional=(), expected_pointer=None, require_local=False):
    """Read one generation, including optional artifacts only when bound by its manifest."""
    directory, payloads, _ = read_snapshot(output, *artifacts, optional=optional, expected_pointer=expected_pointer,
                                           require_local=require_local)
    return directory, payloads


def read_snapshot(output, *artifacts, optional=(), expected_pointer=None, require_local=False):
    """Also return the checked pointer for callers reading associated history."""
    output = Path(output)
    pointer = output if output.name.endswith('.current.json') else manifest_path(output)
    if require_local:
        pointer, root = local_pointer(output)
    before = pointer.read_bytes()
    if expected_pointer is not None and before != expected_pointer:
        raise ValueError('GENERATION_MISMATCH：当前运行发生变化，请重试')
    manifest = json.loads(before)
    directory = _generation_directory(pointer, manifest)
    if require_local:
        expected = root.parent.resolve() / root.name / manifest['run_id']
        if (directory != expected or expected.is_symlink() or expected.is_junction()
                or Path(manifest['path']) != Path(root.name) / manifest['run_id']):
            raise ValueError('GENERATION_MISMATCH：当前运行不属于所选库')
    payloads = {}
    present = (name for name in optional if name in manifest['files'])
    requested = dict.fromkeys(('steam_library.json', 'steam_library.audit.json', *artifacts, *present))
    if not requested.keys() <= manifest['files'].keys():
        raise ValueError('GENERATION_INVALID：读取产物未绑定到运行清单')
    # Verify the entire generation, including files we won't parse. Decode
    # the very bytes we hashed, never a second read of a verified path.
    for name, expected in manifest['files'].items():
        if name not in requested:
            _verified_bytes(directory, name, expected)
    for name in requested:
        raw = _verified_bytes(directory, name, manifest['files'][name])
        if name == 'classification_overrides.json':
            from steam_library_toolkit.classification.overrides import unique_object
            payloads[name] = json.loads(raw, object_pairs_hook=unique_object)
        else:
            payloads[name] = json.loads(raw)
    rows, audit = payloads['steam_library.json'], payloads['steam_library.audit.json']
    from steam_library_toolkit.storage.schema import validate_artifacts
    validate_artifacts(rows, audit)
    if (audit['run_id'] != manifest['run_id'] or directory.name != manifest['run_id']
            or any(row['run_id'] != audit['run_id'] for row in rows)):
        raise ValueError('GENERATION_MISMATCH：库、审计和指针不属于同一运行')
    if audit['steam_id'] != manifest.get('steam_id'):
        raise ValueError('ACCOUNT_MISMATCH：运行指针与审计账号不同')
    if audit['status'] != manifest.get('library_status'):
        raise ValueError('GENERATION_MISMATCH：运行状态不一致')
    if pointer.read_bytes() != before:
        raise ValueError('GENERATION_MISMATCH：读取期间当前运行发生变化，请重试')
    return directory, payloads, before


def load_library(output):
    output = Path(output)
    pointer = output if output.name.endswith('.current.json') else manifest_path(output)
    if pointer.exists():
        return read_generation(output)[1]['steam_library.json']
    path = resolve_artifact(output)
    rows = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(rows, list):
        raise ValueError("LIBRARY_INVALID：游戏库必须为数组")
    if any(not isinstance(r, dict) or type(r.get("appid")) is not int or not 0 < r["appid"] <= 0xffffffff for r in rows):
        raise ValueError("LIBRARY_INVALID：游戏库包含无效记录")
    runs = {r.get("run_id") for r in rows if isinstance(r, dict) and r.get("run_id")}
    if len(runs) > 1:
        raise ValueError("GENERATION_MISMATCH：条目来自不同运行")
    if path != Path(output):
        audit = json.loads((path.parent / "steam_library.audit.json").read_text(encoding="utf-8"))
        if runs and runs != {audit.get("run_id")}:
            raise ValueError("GENERATION_MISMATCH：库与审计版本不同")
    return rows


def check_previous(output, rows, audit, max_removal_ratio=.20, *, observed=None):
    """A threshold is a guardrail, not proof that any particular removal is wrong."""
    output = Path(output)
    if not output.exists() and not manifest_path(output).exists():
        return
    if observed is not None:
        # Collection has already checked the entire generation under the output lock.
        old_audit = observed.audit
    else:
        previous_path = resolve_artifact(output)
        previous_audit = previous_path.with_name("steam_library.audit.json") if previous_path != output else output.with_suffix(".audit.json")
        if not previous_audit.exists():
            audit["warnings"].append("旧库缺少账号审计，无法作为缩减检查基线")
            return
        old_audit = json.loads(previous_audit.read_text(encoding="utf-8"))
        if not isinstance(old_audit, dict) or not isinstance(old_audit.get('sources', {}), dict):
            raise ValueError('GENERATION_INVALID：旧库审计格式无效')
    if old_audit.get("steam_id") != audit.get("steam_id"):
        raise AccountMismatchError("ACCOUNT_MISMATCH：现有输出属于其他账号，请使用独立输出路径")
    if old_audit.get('membership') == 'accessible_snapshot' and audit.get('membership') == 'client_snapshot':
        raise ValueError('MEMBERSHIP_SCOPE_CHANGED：家庭库不能被客户端限定结果覆盖，请使用独立输出路径')
    if not trusted_current_membership(old_audit) or not trusted_current_membership(audit):
        return
    previous = observed.appids if observed is not None else {r["appid"] for r in load_library(output)}
    current = {r["appid"] for r in rows}
    removed = sorted(previous - current)
    audit["previous_run"] = {"run_id": old_audit.get("run_id"), "previous_count": len(previous),
                             "current_count": len(current), "added": sorted(current - previous), "removed": removed,
                             "removal_ratio": len(removed) / len(previous) if previous else 0,
                             "max_unexplained_removal_ratio": max_removal_ratio,
                             "removal_evidence": 'absence_in_repeated_client_and_family_snapshot'
                             if audit.get('membership') == 'accessible_snapshot' else "absence_in_repeated_rpc_snapshot"}
    if old_audit['membership'] != audit['membership']:
        # A broader family query is not evidence that the extra games are new.
        # Keep the numerical guard below even when the scopes cannot be compared.
        audit['previous_run'].update(comparable=False, reason='scope_changed', added=None, removed=None,
                                     removal_ratio=None, removal_evidence=None)
    if previous and len(removed) / len(previous) > max_removal_ratio:
        audit["status"] = "suspicious_change"
        audit["warnings"].append("SUSPICIOUS_REMOVAL：库成员缩减超过保护阈值；未切换当前运行")


def _check_candidate_target(output, audit):
    """An automatic fallback may only refresh an existing candidate for the same account."""
    from steam_library_toolkit.sources.auth import valid_steam_id64
    if manifest_path(output).exists():
        _, previous = read_generation(output)
        old = previous['steam_library.audit.json']
        if old['steam_id'] != audit['steam_id']:
            raise AccountMismatchError('ACCOUNT_MISMATCH：候选输出属于其他账号')
        if valid_steam_id64(old['steam_id']) and old['membership'] == 'candidate_union':
            return
    elif not output.exists() and not output.with_suffix('.audit.json').exists():
        return
    raise ValueError('CANDIDATE_TARGET_CONFLICT：候选路径已有正式库或未核验文件，请使用独立输出路径')


def publish_run(output, rows, audit, *, audit_export=None, snapshot_export=None, allow_candidates=False, overrides=None, attempt=None):
    """Write and validate all files first. current.json is the sole authoritative commit point."""
    from steam_library_toolkit.classification.tables import write_csv, write_md_table
    from steam_library_toolkit.classification.pipeline import classify_run
    output = Path(output)
    candidate = not trusted_current_membership(audit)
    if attempt:
        attempt.publication_target = ('requested_candidates' if allow_candidates else 'candidates') if candidate else 'current'
    if candidate and not allow_candidates:
        output = output.with_suffix(".candidates.json")
    from steam_library_toolkit.storage.output_paths import validate_publication_paths
    validate_publication_paths(output, audit_export=audit_export if not candidate else None,
                               snapshot_export=snapshot_export)
    if candidate and not allow_candidates:
        _check_candidate_target(output, audit)
    run_id = audit["run_id"]
    if (not isinstance(run_id, str) or re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}', run_id) is None
            or run_id.endswith('.')):
        raise ValueError('GENERATION_INVALID：运行编号必须是安全的单个目录名')
    directory = output.parent / ("." + output.stem + ".runs") / run_id
    if not directory.resolve().is_relative_to(output.parent.resolve()):
        raise ValueError('GENERATION_INVALID：运行目录越界')
    snapshot = audit.pop("snapshot", None)
    from steam_library_toolkit.storage.schema import validate_artifacts
    validate_artifacts(rows, audit, snapshot)
    if snapshot and (snapshot.get("run_id") != run_id or snapshot.get("steam_id") != audit["steam_id"]):
        raise AccountMismatchError("GENERATION_MISMATCH：快照账号或运行编号不同")
    audit["publication"] = {"kind": "candidates" if candidate else "current_library", "generation": run_id}
    if any(r.get("run_id") != run_id for r in rows):
        raise ValueError("GENERATION_MISMATCH：条目运行编号不一致")
    from steam_library_toolkit.classification.overrides import load_overrides, scoped_rules, validated_rules
    overrides = (load_overrides() if overrides is None else
                 validated_rules({"schema_version": 1, "apps": overrides}))
    # Derivations have already merged their source and target rules under lock.
    # A new collection carries forward the previous rules and their merge base.
    if not candidate:
        scoped = audit.get('browser_rules')
        if scoped is None and manifest_path(output).is_file():
            _, current = read_generation(output)
            previous = current['steam_library.audit.json']
            if previous['steam_id'] == audit['steam_id'] and trusted_current_membership(previous):
                scoped = previous.get('browser_rules')
                audit['browser_rules_lineage'] = previous.get('browser_rules_lineage', previous['run_id'])
                if 'browser_rules_base' in previous:
                    audit['browser_rules_base'] = previous['browser_rules_base']
        if 'browser_rules_lineage' not in audit:
            # A first browser edit on a pre-lineage run continues that run's stream.
            lineage = (audit['parent_run']['run_id']
                       if audit.get('operation') in ('browser_classification_edit', 'browser_classification_undo')
                       else run_id)
            audit['browser_rules_lineage'] = lineage
        if scoped is not None:
            apps = scoped_rules(scoped, audit['steam_id'])
            overrides.update(apps)
            audit['browser_rules'] = {'steam_id': audit['steam_id'], 'apps': apps}
    selected = select_for_classification(rows)
    applied = {str(g['appid']): overrides[str(g['appid'])] for g in selected if str(g['appid']) in overrides}
    audit['classification'] = {'override_count': len(applied), 'rules_artifact': 'classification_overrides.json'}
    table, five = classify_run(selected, overrides, audit)
    if audit.get('description_policy'):
        from steam_library_toolkit.classification.description_preview import available, observation
        audit['classification']['description_unavailable'] = sum(
            not available(r['appid'], observation(audit.get('metadata'), r['appid'])) for r in selected)
        audit['classification']['description_inferred'] = sum(
            t['classification_evidence']['source'] == 'description_rules' for t in table)
    expected = {g["appid"] for g in selected}
    if {g["appid"] for g in table} != expected or {int(g["appid"]) for g in five} != expected:
        raise RuntimeError("CLASSIFICATION_INVARIANT_FAILED")
    directory.mkdir(parents=True, exist_ok=False)
    atomic_json(directory / "steam_library.json", rows)
    atomic_json(directory / "steam_library.audit.json", audit)
    atomic_json(directory / "steam_library_classified.json", five)
    atomic_json(directory / "classified.json", table)
    atomic_json(directory / "classification_overrides.json", {'schema_version': 1, 'apps': applied})
    atomic_json(directory / "summary.json", {"run_id": run_id, "producer": audit["producer"], **audit["summary"]})
    absent = set(audit.get("difference", {}).get('accessible_not_api', audit.get("difference", {}).get("client_not_api", [])))
    comparison = audit.get('web_api_comparison', {'state': 'complete' if
        audit.get('sources', {}).get('web_api', {}).get('state') == 'complete'
        and trusted_current_membership(audit) else 'unavailable'})
    comparable = comparison['state'] == 'complete'
    atomic_json(directory / "missing_from_web_api.json", {"run_id": run_id, 'comparison': comparison, "apps": [
        {"appid": r["appid"], "name": r["name"], "app_type": r["app_type"],
         "present_in_client": r.get('membership', {}).get('source') == 'client_library',
         'present_in_family': bool(r.get('family_evidence', {}).get('verified')),
         'present_in_library': True, "present_in_web_api": False if comparable else None,
         "license_evidence": r.get("license_evidence", {}),
         "classification": {"cause": "web_api_absent" if comparable else 'comparison_unavailable', "cause_confirmed": False}}
        for r in rows if (r["appid"] in absent if comparable else trusted_current_membership(audit))]})
    atomic_json(directory / "playtime_probe.json", {"run_id": run_id, **audit.get("overview_probe", {})})
    if snapshot:
        atomic_json(directory / "client.snapshot.json", snapshot)
    write_csv(table, directory / "classified.csv")
    write_md_table(table, directory / "classified.md", run_id=run_id)
    with (directory / "classified.csv").open(encoding="utf-8-sig", newline="") as stream:
        written = list(csv.DictReader(stream))
    if ({int(r["appid"]) for r in written} != expected or len(written) != len(expected)
            or any(r["run_id"] != run_id for r in written)):
        raise RuntimeError("CLASSIFICATION_INVARIANT_FAILED：生成的 CSV 不匹配")
    files = {}
    for file in directory.iterdir():
        if file.is_file():
            with file.open("r+b") as stream:
                files[file.name] = hashlib.sha256(stream.read()).hexdigest()
                os.fsync(stream.fileno())
    manifest = {"schema_version": 1, "run_id": run_id, "producer": audit["producer"], "committed_at": utc_now(),
                "steam_id": audit["steam_id"], "status": "complete", "library_status": audit["status"],
                "path": directory.relative_to(output.parent).as_posix(), "files": files}
    # Every artifact is durable before publishing the pointer. Failure here leaves the old pointer intact.
    if attempt:
        attempt.check_pointer()
        attempt.publishing = output
    atomic_json(manifest_path(output), manifest)
    if attempt:
        attempt.published = True
    warnings = []
    # Legacy exports are conveniences. Readers in this project use the verified generation.
    exports = [(output, rows), (audit_export if audit_export and not candidate else output.with_suffix(".audit.json"), audit)]
    if snapshot_export and snapshot:
        exports.append((snapshot_export, snapshot))
    for path, data in exports:
        try:
            atomic_json(path, data)
        except OSError:
            warnings.append("COMPAT_EXPORT_FAILED：兼容副本写入失败，完整结果已保存在运行目录")
    return output, manifest_path(output), warnings
