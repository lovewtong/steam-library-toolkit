"""Local, path-scoped collection attempts. No account identity or request content."""
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from itertools import islice
import os
from pathlib import Path
import sys
import time

from steam_library_toolkit.paths import library_target
from steam_library_toolkit.sources.observation import utc_timestamp
from steam_library_toolkit.sources.reconcile import AccountMismatchError, atomic_json, utc_now
from steam_library_toolkit.storage.collection import RUN_ID, SCOPES, STAGES
from steam_library_toolkit.storage.failures import SOURCES, TARGETS, _code, _read_file

MAX_FILES = 4096
MAX_BYTES = 4096
OUTCOMES = ('ok', 'degraded', 'candidate', 'failed', 'cancelled', 'busy', 'unfinished')
_SOURCE_STATES = ('complete', 'partial', 'unavailable', 'invalid', 'account_mismatch')
_INVALID = (OSError, ValueError, TypeError, KeyError, OverflowError, RecursionError)
_FIELDS = {'version', 'run_id', 'scope', 'started_at', 'finished_at', 'duration_ms', 'outcome',
           'stage', 'target', 'error_code', 'sources', 'post_publish_issue'}


def directory(output):
    return output.parent.resolve() / ('.' + output.stem + '.attempts')


def _linked(path):
    return path.is_symlink() or path.is_junction()


def _valid(item, key):
    if (not isinstance(item, dict) or item.keys() != _FIELDS
            or type(item['version']) is not int or item['version'] != 1
            or item['run_id'] != key or not RUN_ID.fullmatch(key)
            or item['scope'] not in (*SCOPES, None)
            or item['target'] not in TARGETS or item['stage'] not in STAGES
            or type(item['post_publish_issue']) is not bool
            or not isinstance(item['sources'], dict)
            or any(k not in SOURCES or v not in _SOURCE_STATES for k, v in item['sources'].items())):
        return False
    start, end = item['started_at'], item['finished_at']
    status, code, elapsed = item['outcome'], item['error_code'], item['duration_ms']
    if not start or utc_timestamp(start) != start or status not in OUTCOMES:
        return False
    if status == 'unfinished':
        return (end is None and elapsed is None and code is None and item['stage'] == 'lock'
                and item['target'] == 'not_reached' and not item['sources'] and not item['post_publish_issue'])
    if (not end or utc_timestamp(end) != end or end < start
            or type(elapsed) is not int or not 0 <= elapsed <= 2**53 - 1):
        return False
    if status in ('ok', 'degraded', 'candidate'):
        target, sources = item['target'], item['sources']
        if code is not None or item['stage'] != 'publish' or not sources:
            return False
        if status == 'candidate':
            return target in ('candidates', 'requested_candidates') and any(
                sources.get(name) == 'complete' for name in ('web_api', 'license_file', 'licenses'))
        return (target == 'current' and item['scope'] in SCOPES and sources.get('client_library') == 'complete'
                and ('family_library' in sources) == (item['scope'] == 'accessible_snapshot')
                and sources.get('family_library', 'complete') == 'complete'
                and (status == 'ok') == all(v == 'complete' for v in sources.values()))
    if item['post_publish_issue'] or not _code(code):
        return False
    if code == 'COLLECTION_INTERRUPTED':
        return status == 'cancelled'
    if code == 'OUTPUT_BUSY':
        return (status == 'busy' and item['stage'] == 'lock'
                and item['target'] == 'not_reached' and not item['sources'])
    return status == 'failed'


def _save(output, record, previous=None):
    """Isolate advisory log problems from the publication transaction."""
    try:
        key = record['run_id']
        root = directory(output)
        if not _valid(record, key) or _linked(root):
            raise ValueError
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        path = root / (key + '.json')
        if _linked(path) or (path.exists() if previous is None else _read_file(path, MAX_BYTES) != previous):
            raise ValueError
        atomic_json(path, record)
        return True
    except _INVALID:
        print('采集尝试记录未能完整保存，统计可能不全。请以运行指针和失败诊断为准。', file=sys.stderr)
        return False


def _complete(attempt, report, error):
    if attempt.published:
        if attempt.publication_target != 'current':
            return 'candidate', None
        return ('ok' if report.get('status') == 'ok' else 'degraded'), None
    if isinstance(error, KeyboardInterrupt):
        return 'cancelled', 'COLLECTION_INTERRUPTED'
    if isinstance(error, AccountMismatchError):
        return 'failed', 'ACCOUNT_MISMATCH'
    # Never copy exception text, file paths or URLs into history.
    code = _code(str(error).replace('：', ':').partition(':')[0]) if isinstance(error, (ValueError, RuntimeError)) else None
    if code == 'OUTPUT_BUSY' and attempt.stage == 'lock':
        return 'busy', code
    return 'failed', code or 'COLLECTION_FAILED'


@contextmanager
def record_attempt(attempt, report):
    """Start before locking. Finalize after monitor checks any interrupted pointer swap."""
    started = time.monotonic()
    first = {'version': 1, 'run_id': attempt.metadata['run_id'], 'scope': attempt.scope,
             'started_at': attempt.metadata.get('started_at') or utc_now(), 'stage': 'lock',
             'finished_at': None, 'duration_ms': None, 'outcome': 'unfinished', 'target': 'not_reached',
             'error_code': None, 'sources': {}, 'post_publish_issue': False}
    saved = _save(attempt.output, first)
    error = None
    try:
        yield
    except BaseException as exc:
        error = exc
        raise
    finally:
        if saved:
            outcome, code = _complete(attempt, report, error)
            sources = {name: value['state'] for name, value in report.get('sources', {}).items()
                       if name in SOURCES and isinstance(value, dict) and value.get('state') in _SOURCE_STATES}
            _save(attempt.output, dict(first, finished_at=utc_now(), stage=attempt.stage, outcome=outcome,
                  duration_ms=round((time.monotonic() - started) * 1000), error_code=code,
                  target=attempt.publication_target, sources=sources,
                  post_publish_issue=attempt.published and (error is not None or attempt.export_warning)), previous=first)


def _window(days, limit):
    if type(days) is not int or not 1 <= days <= 365 or type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError('Use --days 1–365 and --limit 1–100')
    now = datetime.now(timezone.utc)
    earliest = (now - timedelta(days=days)).isoformat()
    return dict(scope='output_path', days=days, since=earliest, as_of=now.isoformat(),
                counts=None, errors=None, by_scope=None, invalid=None, samples=[])


def attempts(path, *, days=30, limit=10):
    """Count by start time across this output path, never infer an account from a failed login."""
    result = _window(days, limit)
    path = Path(path)
    try:
        root = directory(library_target(path))
        if _linked(path) or _linked(root):
            return dict(result, state='unavailable')
        with os.scandir(root) as entries:
            keys = [entry.name for entry in islice(entries, MAX_FILES + 1)]
    except FileNotFoundError:
        return dict(result, state='missing')
    except (OSError, RuntimeError):
        return dict(result, state='unavailable')
    if len(keys) > MAX_FILES:
        return dict(result, state='limit_exceeded')
    rows, invalid = [], 0
    for name in keys:
        try:
            key = name.removesuffix('.json')
            if not RUN_ID.fullmatch(key) or name != key + '.json' or _linked(root / name):
                raise ValueError
            row = _read_file(root / name, MAX_BYTES)
            if not _valid(row, key) or (row['finished_at'] or row['started_at']) > result['as_of']:
                raise ValueError
            rows.append(row)
        except _INVALID:
            invalid += 1
    return _summarize(result, rows, limit, invalid)


def _summarize(result, records, limit, invalid=0):
    rows = [r for r in records if r['started_at'] >= result['since']]
    rows.sort(key=lambda r: (r['started_at'], r['run_id']), reverse=True)
    counts = {k: 0 for k in OUTCOMES}
    errors = Counter()
    groups = {}
    for r in rows:
        status = r['outcome']
        counts[status] += 1
        if r['error_code']:
            errors[r['error_code']] += 1
        scope = r['scope'] or 'candidate_sources'
        group = groups.setdefault(scope, dict(eligible=0, current=0, current_rate=None))
        if r['scope'] and status not in ('cancelled', 'busy', 'unfinished'):
            group['eligible'] += 1
            group['current'] += int(status in ('ok', 'degraded'))
    if not invalid and not counts['unfinished']:
        for group in groups.values():
            if group['eligible']:
                group['current_rate'] = group['current'] / group['eligible']
    return dict(result, state='partial' if invalid else 'scanned', invalid=invalid,
                counts=counts, errors=dict(errors), by_scope=groups, samples=rows[:limit])
