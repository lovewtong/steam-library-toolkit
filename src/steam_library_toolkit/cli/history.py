"""Inspect library changes, quality, stability and failed attempts, list runs, back up, restore or prune."""
import argparse
from contextlib import ExitStack, suppress
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile

from steam_library_toolkit.paths import library_target
from steam_library_toolkit.storage.lock import collection_lock
from steam_library_toolkit.storage.output_paths import in_run_folder
from steam_library_toolkit.storage.quality import DEFAULT_LIMIT, MAX_LIMIT, PUBLISHED_FILES, quality
from steam_library_toolkit.storage.runs import manifest_path, read_generation


def linked(path):
    return path.is_symlink() or path.is_junction()


def input_target(value):
    path = Path(value)
    if linked(path):
        raise ValueError('Use the original library or pointer, not a link')
    target = library_target(path)
    pointer = manifest_path(target)
    if linked(target) or linked(pointer) or not pointer.is_file():
        raise ValueError('A current pointer without links is required')
    return target


def checked_manifest(source):
    pointer = manifest_path(source)
    raw = pointer.read_bytes()
    data = json.loads(raw)
    run = data['run_id']
    if (not isinstance(run, str) or run.endswith('.')
            or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}', run)):
        raise ValueError('Invalid run ID')
    parent = source.parent / ('.' + source.stem + '.runs')
    directory = parent / run
    if (linked(pointer) or linked(parent) or linked(directory)
            or data['path'] != directory.relative_to(source.parent).as_posix()):
        raise ValueError('Unexpected generation path')
    verify_files(directory, data['files'])
    names = ['classified.json', 'steam_library_classified.json']
    if 'client.snapshot.json' in data['files']:
        names.append('client.snapshot.json')
    _, payloads = read_generation(source, *names)
    if 'client.snapshot.json' in payloads:
        snapshot = payloads['client.snapshot.json']
        from steam_library_toolkit.storage.schema import validate_artifacts
        if not isinstance(snapshot, dict) or snapshot.get('steam_id') != data['steam_id'] or snapshot.get('run_id') != run:
            raise ValueError('Snapshot belongs to another account or run')
        validate_artifacts(payloads['steam_library.json'], payloads['steam_library.audit.json'], snapshot)
    if pointer.read_bytes() != raw:
        raise ValueError('Current pointer changed during verification')
    return directory, raw, data


def verify_files(directory, files):
    if not isinstance(files, dict) or not files or not directory.is_dir() or linked(directory):
        raise ValueError('Invalid generation')
    if set(files) - PUBLISHED_FILES:
        raise ValueError('Unexpected file in generation manifest')
    entries = list(directory.iterdir())
    if {p.name for p in entries} != set(files):
        raise ValueError('File list differs from manifest')
    for path in entries:
        if linked(path) or not path.is_file():
            raise ValueError('Unexpected entry in generation')
        with path.open('rb') as stream:
            if hashlib.file_digest(stream, 'sha256').hexdigest() != files[path.name]:
                raise ValueError('Generation checksum mismatch')


def copy_run(source, destination):
    # A backup has the normal library layout; restore uses the same checked copy.
    source = input_target(source)
    destination = Path(destination).resolve()
    if in_run_folder(destination):
        raise ValueError('Use a destination outside the run directories')
    with collection_lock(source):
        directory, raw, data = checked_manifest(source)
        with ExitStack() as rollback:
            def mkdir(path):
                path.mkdir()
                rollback.callback(remove_empty, path)

            def copy_file(src, dest):
                with src.open('rb') as reader, dest.open('xb') as writer:
                    rollback.callback(dest.unlink, missing_ok=True)
                    shutil.copyfileobj(reader, writer)

            mkdir(destination)
            new_dir = destination / data['path']
            mkdir(new_dir.parent)
            mkdir(new_dir)
            for name in data['files']:
                copy_file(directory / name, new_dir / name)
            verify_files(new_dir, data['files'])
            output = destination / source.name
            copy_file(new_dir / 'steam_library.json', output)
            copy_file(new_dir / 'steam_library.audit.json', output.with_suffix('.audit.json'))
            with tempfile.NamedTemporaryFile(dir=destination, delete=False) as temp:
                pending = Path(temp.name)
                rollback.callback(pending.unlink, missing_ok=True)
                temp.write(raw)
            pointer = manifest_path(output)
            publish_new_pointer(pending, pointer)
            rollback.pop_all()
            with suppress(OSError):
                pending.unlink(missing_ok=True)
            return pointer


def publish_new_pointer(pending, pointer):
    # Windows rename is exclusive. POSIX rename would replace an existing
    # file, so use the same no-overwrite hard link as the review exporter.
    if os.name == 'nt':
        pending.rename(pointer)
    else:
        os.link(pending, pointer)


def remove_empty(path):
    with suppress(OSError):
        path.rmdir()


def references(value, run):
    if isinstance(value, dict):
        return value.get('run_id') == run or any(references(v, run) for v in value.values())
    if isinstance(value, list):
        return any(references(v, run) for v in value)
    return False


def prune(source, backup, apply=False):
    source, backup = input_target(source), input_target(backup)
    if source == backup:
        raise ValueError('Use an independent backup')
    with collection_lock(source, extra_paths=(backup,)):
        active, _, current = checked_manifest(source)
        saved, _, manifest = checked_manifest(backup)
        run = manifest['run_id']
        target = active.parent / run
        if (run == current['run_id'] or manifest['steam_id'] != current['steam_id']
                or saved.is_relative_to(active.parent) or backup.is_relative_to(active.parent)):
            raise ValueError('Cannot prune current, foreign-account or non-independent backup')
        verify_files(target, manifest['files'])
        if any((target / name).samefile(saved / name) for name in manifest['files']):
            raise ValueError('Backup shares file identities with the run')
        for other in active.parent.iterdir():
            if other == target:
                continue
            if linked(other) or not other.is_dir():
                raise ValueError('Unexpected entry in run directory')
            for name in ('steam_library.audit.json', 'steam_library.json'):
                path = other / name
                if linked(path) or references(json.loads(path.read_bytes()), run):
                    raise ValueError('Another generation depends on this run or contains a link')
        if apply:
            # Atomically remove it from the history, then discard the verified files.
            # If interrupted, the independently validated backup remains restorable.
            retired = Path(tempfile.mkdtemp(prefix='.pruned-run-', dir=source.parent))
            moved = retired / run
            try:
                target.rename(moved)
                try:
                    verify_files(moved, manifest['files'])
                except BaseException:
                    moved.rename(target)
                    raise
                # Remove only files proven to be in the independent backup.
                # An unexpected addition remains in the retired directory.
                for name in manifest['files']:
                    (moved / name).unlink()
                moved.rmdir()
            finally:
                remove_empty(retired)
        return run


def changes_summary(report, appid=None):
    """Summarize the same checked result as the JSON command. No raw account or package data."""
    counts = report['counts']
    if counts is None:
        reason = report['reason']
        message = {
            'no_verified_previous': '没有已核验的前次采集，可用 --previous 指定原始备份',
            'same_collection': '两个运行来自同一次采集，仅比较保存的字段',
            'account_mismatch': '两个库的账号不同',
            'scope_changed': '两次采集范围不同，请选用同范围的库',
            'order_unverified': '无法确认先后顺序，请把较早的采集作为 --previous',
            'pointer_changed': '查询期间当前运行发生变化，请重试',
            'unverified_collection': '候选或旧库缺少可信采集基线',
            'original_unavailable': '无法在本库核验原始采集',
            'history_unverified': '历史文件缺失或校验失败，可用 --previous 指定原始备份',
        }.get(reason, '请检查运行指针和原始文件')
        yield f'无法比较成员。{message}（{reason}）。'
    else:
        yield f"已发布采集 {report['previous']['collected_at']} → {report['current']['collected_at']}"
        yield (f"应用 {counts['previous']} → {counts['current']}，新增 {counts['added']}，"
               f"本次缺席 {counts['absent']}，两次均在 {counts['retained']}。")
        yield (f"共享转本账号许可 {counts['shared_to_account']}，本账号许可转共享 {counts['account_to_shared']}。"
               f"证据不足 {counts['ownership_unknown']}，冲突 {counts['ownership_conflict']}，"
               f"渠道不可比 {counts['ownership_incomparable']}。")
        yield (f"成员来源变化 {counts['member_source_changed']}，许可证据渠道变化 {counts['license_sources_changed']}。"
               f"类型观测变化 {counts['app_type_changed']}，类型新获知 {counts['app_type_resolved']}，"
               f"类型不再可知 {counts['app_type_unavailable']}。")
        from steam_library_toolkit.sources.changes import evidence_notes
        yield from evidence_notes(report)
        yield '缺席只表示本次未出现在采集范围内。本账号许可也可能免费或限时。'
        if appid is not None:
            labels = {'account_license': '本账号许可', 'shared': '仅共享', 'unknown': '归属未确认'}
            events = report['changes']
            if not events:
                yield f'AppID {appid} 在两次采集中均未出现。'
            else:
                item = events[0]
                pair = ['未出现' if row is None else labels[row['ownership']]
                        for row in (item['before'], item['after'])]
                if 'ownership_incomparable' in item['events']:
                    yield f'AppID {appid} 前后缺少共同的许可证据渠道，无法判断许可变化。'
                else:
                    yield f"AppID {appid} 的观测值 {pair[0]} → {pair[1]}（{', '.join(item['events'])}）。"
    if 'saved_fields' in report:
        saved = report['saved_fields']
        yield (f"两次均在的应用中，元数据变化 {saved['metadata_changed']}，"
               f"分类结果变化 {saved['classification_changed']}，"
               f"分类覆盖变化 {saved['classification_coverage_changed']}。")


def quality_summary(report):
    """Describe the verified prefix, without treating failed attempts as observations."""
    if not report['samples']:
        yield '没有可核验的已发布采集。请检查当前指针与原始采集文件。'
        return
    scope = '客户端与家庭库' if report['membership'] == 'accessible_snapshot' else '仅客户端'
    yield f"仅统计最近 {report['sample_count']} 次已发布采集（{scope}，时间为 UTC），不含失败尝试。"
    labels = {'client_library': '客户端', 'family_library': '家庭库', 'licenses': '许可',
              'client_last_played_times': '游玩记录', 'web_api': 'Web API', 'license_file': '导入文件'}
    states = {'complete': '完整', 'partial': '部分', 'unavailable': '不可用', 'invalid': '无效',
              'account_mismatch': '账号不符'}
    for row in report['samples']:
        sources = '，'.join(label + states.get(row['sources'][key], '未知') for key, label in labels.items())
        yield f"{row['collected_at'][:19].replace('T', ' ')}  库内 {row['library_apps']} 个应用。{sources}。"
        pics = row['pics']
        wait = '未知' if pics['wait_ms'] is None else f"{pics['wait_ms'] / 1000:g} 秒"
        timeout = {'list': '，许可列表超时', 'cache': '，缓存超时'}.get(pics['timeout'], '')
        values = {key: '未知' if value is None else value for key, value in pics.items()}
        yield (f"  PICS 等待 {wait}{timeout}。许可应用数 {values['license_apps']}，缺 common {values['missing_appinfo']}。"
               f"库内有许可 {values['retained_apps']}，缺类型 {values['missing_types']}，已补 {values['resolved_types']}。")
    if report['state'] == 'truncated':
        yield '更早的记录无法核验，已截断。'
    elif report['reason'] == 'limit_reached':
        yield '已达到本次查询上限。'


def _app_minutes(item):
    state = item['state']
    if state == 'absent':
        return '本次库中没有该应用'
    if state == 'inconsistent':
        return '时长证据不一致'
    if state == 'unknown':
        return {'no_personal_record': '两个个人来源均无记录',
                'field_unreported': '有记录但缺少总时长',
                'incomplete_lookup': '个人来源未全部可用',
                'not_requested': '未查询个人来源'}.get(item.get('reason'), '总时长未知')
    if state == 'historical':
        return f"历史快照 {item['minutes']} 分钟"
    detail = '，'.join(f'{name} {value} 分钟' for name, value in item['values'].items())
    if item['conflict']:
        return f"来源冲突，采用 {item['source']}（{detail}）"
    return detail


def attempts_summary(report):
    """Path activity includes attempts that could not authenticate."""
    if 'archive' in report:
        yield f"备份共 {report['archive']['records']} 条，SHA-256 摘要一致。摘要不证明文件来源。"
    yield f"最近 {report['days']} 天此输出路径的采集记录，可能涉及不同账号。"
    if report['counts'] is None:
        yield {'missing': '还没有采集尝试记录。', 'unavailable': '尝试记录目录无法安全读取。',
               'limit_exceeded': '记录超过单次读取上限，无法可靠统计。'}[report['state']]
        return
    c = report['counts']
    yield (f"共 {sum(c.values())} 次，正常发布 {c['ok']}，降级发布 {c['degraded']}，仅候选 {c['candidate']}，"
           f"失败 {c['failed']}，取消 {c['cancelled']}，输出占用 {c['busy']}，未确认结束 {c['unfinished']}。")
    if report['invalid'] or c['unfinished']:
        yield f"无法核验的记录 {report['invalid']} 条。有异常或未确认结束的记录时不计算发布比例。"
    for scope, label in (('accessible_snapshot', '含家庭库'), ('client_snapshot', '仅客户端')):
        group = report['by_scope'].get(scope)
        if group and group['current_rate'] is not None:
            rate = group['current_rate']
            percent = '<0.1%' if 0 < rate < .001 else '>99.9%' if .999 < rate < 1 else f'{rate:.1%}'
            yield (f"{label}的已记录有效尝试中，正式库发布 {group['current']}/{group['eligible']}"
                   f"（{percent}，含降级，不含取消或输出占用）。")
    for row in report['samples']:
        code = '  ' + row['error_code'] if row['error_code'] else ''
        outcome = {'ok': '正常发布', 'degraded': '降级发布', 'candidate': '仅候选', 'failed': '失败',
                   'cancelled': '取消', 'busy': '输出占用', 'unfinished': '未确认结束'}[row['outcome']]
        note = '，发布后的操作异常' if row['post_publish_issue'] else ''
        yield f"{row['started_at'][:19].replace('T', ' ')} UTC  {outcome}{note}  {row['stage']}{code}"


def stability_summary(report):
    """Report observations and attributable failures without estimating an overall rate."""
    if not report['samples']:
        if report.get('reason') == 'clock_unverified':
            yield '采集时间晚于当前系统时钟，请先核对日期与时间。'
        else:
            yield '没有可核验的已发布采集。请检查当前指针与原始采集文件。'
        return
    published, diagnostics = report['published'], report['diagnostics']
    yield (f"共 {report['sample_count']} 次已发布采集，正常 {published['ok']} 次，降级 {published['degraded']} 次。"
           f"覆盖 {report['utc_dates']} 个 UTC 日期，首尾相隔 {report['span_days']} 天。")
    matched = diagnostics['matched']
    state = {'scanned': '已检查本地记录', 'partial': '仅部分记录可核验', 'missing': '未找到诊断目录',
             'unavailable': '诊断不可用', 'limit_exceeded': '诊断数量超过查询上限'}
    yield (f"可关联的失败次数为{'未知' if matched is None else matched}（{state[diagnostics['state']]}）。"
           '仅统计本地可核验记录，无法推算全部尝试的成功率。')
    for key, label in (('errors', '失败代码'), ('pics_errors', '许可错误明细'),
                       ('playtime_errors', '时长错误明细')):
        if diagnostics[key]:
            yield label + '  ' + '，'.join(f'{code} {n} 次' for code, n in sorted(diagnostics[key].items()))
    if report['latest_recovery_at']:
        yield f"最近一次匹配失败后的正常发布为 {report['latest_recovery_at']}。"
    last = report.get('last_known_playtime')
    if last:
        yield (f"所选应用本次时长未知。上次可核验的个人记录为 {last['minutes']} 分钟"
               f"（{last['source']}，{last['observed_at']}），未回填。")
    for row in report['samples']:
        times = row['playtime']
        wait = row['pics']['wait_ms']
        duration = '未知' if wait is None else f'{wait / 1000:g} 秒'
        failures = row['matched_failures_after']
        delta = row['unknown_delta']
        change = '' if delta is None else f'（较前次 {delta:+d}）'
        yield (f"{row['collected_at'][:19].replace('T', ' ')}  {'正常' if row['status'] == 'ok' else '降级'}，"
               f"PICS 等待 {duration}，本次之后匹配失败 {'未知' if failures is None else failures}。"
               f"总时长已知 {times['known_zero'] + times['known_nonzero']}，未知 {times['unknown']}{change}，"
               f"历史 {times['historical']}，证据不一致 {times['inconsistent']}，来源冲突 {times['conflicts']}。")
        diff = row['playtime_changes']
        if diff:
            yield (f"  与前次相比，已知转未知 {diff['known_to_unknown']}，未知转已知 {diff['unknown_to_known']}，"
                   f"分钟数下降 {diff['decreased']}，不可比 {diff['not_comparable']}。"
                   f"新增 {diff['newly_observed']}，本次未见 {diff['not_observed_now']}（此前时长已知 {diff['known_now_absent']}）。")
        if row.get('alerts'):
            labels = {'playtime_lost': '有时长变为未知', 'minutes_decreased': '有时长减少',
                      'members_not_observed': '有应用本次未见', 'source_coverage_changed': '来源覆盖变化'}
            yield '  请核对  ' + '，'.join(labels[reason] for reason in row['alerts'])
        if 'app_playtime' in row:
            yield '  所选应用  ' + _app_minutes(row['app_playtime'])
    if report['state'] == 'truncated':
        yield '更早的记录无法核验，已截断。'
    elif report['reason'] == 'limit_reached':
        yield '已达到本次查询上限。'


def diagnosis_summary(report):
    """Describe one selected attempt without attributing an old failure to the current library."""
    from steam_library_toolkit.storage.recovery import recovery_hint

    relation = report['relation']
    if report.get('evidence') == 'invalid':
        return '所选诊断的来源或时间无法核验，不能用于判断当前库的状态。'
    if relation == 'same_baseline':
        link = '这次失败与当前库关联，两者使用同一采集基线。'
        if report.get('run_changed'):
            link += '本地校正或撤回改变了运行编号。'
    elif relation == 'different_baseline':
        link = '这次失败对应另一次采集，不能用来判断当前库的状态。'
    else:
        link = {
            'unauthenticated': '这次采集未确认账号身份，无法关联到当前库。',
            'account_conflict': '这次采集的账号信息冲突，无法关联到当前库。',
            'scope_changed': '这次采集的范围不同，无法关联到当前库。',
            'pointer_changed': '采集期间运行发生变化，无法关联到当前库。',
        }.get(report['association'], '无法确认这次失败与当前库的关系。')
    stage = {
        'lock': '获取锁', 'baseline': '核验原采集', 'sources': '读取来源', 'family': '读取家庭库',
        'membership': '核对清单', 'metadata': '补全元数据', 'comparison': '比较清单',
        'history': '核验历史', 'publish': '保存结果',
    }.get(report['stage'], '未知')
    detail = f"所选记录的失败阶段为{stage}（{report['error_code']}）。"
    if relation == 'different_baseline':
        return '\n'.join((link, detail))
    return '\n'.join((link, detail, recovery_hint(report)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest='action', required=True)
    for name in ('list', 'backup', 'restore', 'prune', 'diagnose', 'changes', 'quality', 'stability', 'attempts',
                 'archive-attempts', 'verify-attempts', 'restore-attempts'):
        creates_copy = name in ('archive-attempts', 'restore-attempts')
        action = actions.add_parser(name, allow_abbrev=not creates_copy)
        archive_input = name in ('verify-attempts', 'restore-attempts')
        action.add_argument('--input', required=True, type=Path,
                            help='Attempt archive' if archive_input else 'Library or current pointer')
        if name in ('backup', 'restore', 'restore-attempts'):
            action.add_argument('--to', required=True, type=Path, help='New directory under an existing parent')
        if name == 'archive-attempts':
            action.add_argument('--to', required=True, type=Path, help='New JSON Lines archive file')
        if creates_copy:
            action.add_argument('--apply', action='store_true', help='Create a new copy (default: preview)')
        if name in ('attempts', 'verify-attempts'):
            action.add_argument('--days', type=int, default=30, help='Look back 1–365 days by start time (default 30)')
            action.add_argument('--limit', type=int, default=10, help='Show 1–100 recent attempts (default 10)')
        if name in ('changes', 'diagnose', 'quality', 'stability', 'attempts', 'verify-attempts'):
            action.add_argument('--summary', action='store_true', help='Show a short Chinese summary instead of JSON')
        if name in ('quality', 'stability'):
            action.add_argument('--limit', type=int, default=DEFAULT_LIMIT, metavar='N',
                                help=f'Recent published collections only (1–{MAX_LIMIT}, default {DEFAULT_LIMIT})')
        if name == 'changes':
            action.add_argument('--previous', type=Path, help='Earlier verified library or backup (default: pinned prior collection)')
        if name in ('changes', 'stability'):
            action.add_argument('--appid', help='Show one AppID. Counts still cover the entire library.')
        if name == 'diagnose':
            action.add_argument('--attempt', required=True, help='Run ID from the failed-runs directory')
        if name == 'prune':
            action.add_argument('--backup', required=True, type=Path, help='Independent backup current pointer')
            action.add_argument('--apply', action='store_true', help='Remove the eligible backed-up run (default: preview)')
    args = parser.parse_args()
    try:
        if args.action in ('changes', 'stability'):
            value = args.appid
            if value is not None and not (value.isascii() and value.isdigit() and len(value) <= 10
                                          and 0 < int(value) <= 0xffffffff):
                parser.error('--appid must be an integer from 1 to 4294967295')
            appid = int(value) if value else None
        if args.action in ('archive-attempts', 'restore-attempts'):
            from steam_library_toolkit.storage.attempt_archive import archive_attempts, restore_attempts
            action = archive_attempts if args.action == 'archive-attempts' else restore_attempts
            print(json.dumps(action(args.input, args.to, apply=args.apply), indent=2))
        elif args.action in ('attempts', 'verify-attempts'):
            from steam_library_toolkit.storage.attempt_archive import verify_attempts
            from steam_library_toolkit.storage.attempts import attempts
            query = attempts if args.action == 'attempts' else verify_attempts
            report = query(args.input, days=args.days, limit=args.limit)
            print('\n'.join(attempts_summary(report)) if args.summary else json.dumps(report, indent=2))
        elif args.action == 'stability':
            from steam_library_toolkit.storage.stability import stability
            report = stability(args.input, limit=args.limit, appid=appid)
            print('\n'.join(stability_summary(report)) if args.summary else json.dumps(report, indent=2))
        elif args.action == 'quality':
            report = quality(args.input, limit=args.limit)
            print('\n'.join(quality_summary(report)) if args.summary else json.dumps(report, indent=2))
        elif args.action == 'changes':
            from steam_library_toolkit.storage.changes import changes
            report = changes(args.input, previous=args.previous, appid=appid)
            if args.summary:
                print('\n'.join(changes_summary(report, appid)))
            else:
                print(json.dumps(report, ensure_ascii=False, indent=2))
        elif args.action == 'diagnose':
            from steam_library_toolkit.storage.failures import diagnose
            # Optimistic pointer verification in diagnose keeps even a mistyped path read-only.
            if linked(args.input):
                raise ValueError('Use the original library or pointer')
            report = diagnose(library_target(args.input), args.attempt)
            print(diagnosis_summary(report) if args.summary else json.dumps(report, ensure_ascii=False))
        elif args.action == 'list':
            source = input_target(args.input)
            with collection_lock(source):
                current, _, _ = checked_manifest(source)
                for path in sorted(current.parent.iterdir()):
                    if path.is_dir() and not linked(path):
                        print(path.name, 'current (verified)' if path == current else 'historical (directory only)')
        elif args.action == 'prune':
            run = prune(args.input, args.backup, args.apply)
            print('Removed' if args.apply else 'Would remove', run)
        else:
            print(copy_run(args.input, args.to))
    except (ValueError, OSError, RuntimeError, TypeError, KeyError) as error:
        if args.action == 'diagnose' and args.summary:
            parser.exit(1, '无法读取这次失败诊断。请核对库路径、尝试编号和诊断文件。\n')
        parser.exit(1, f'History operation failed: {error}\n')
