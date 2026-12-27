"""Local collection failures. No free-form messages, identities or account fingerprints."""
import json
from pathlib import Path
import re
import stat

from steam_library_toolkit.classification.overrides import unique_object
from steam_library_toolkit.sources.client_diagnostics import PICS_ERRORS, PLAYTIME_ERRORS, client_timing
from steam_library_toolkit.sources.reconcile import atomic_json, utc_now
from steam_library_toolkit.sources.observation import utc_timestamp
from steam_library_toolkit.storage.collection import BROWSER, RUN_ID, SCOPES, STAGES, _current, _pointer

CODES = frozenset("""
ACCOUNT_MISMATCH AUTH_REQUIRED BROWSER_RULES_CONFLICT CANDIDATE_TARGET_CONFLICT CLASSIFICATION_INVARIANT_FAILED
CLIENT_AUTH_UNAVAILABLE CLIENT_LIST_CHANGED CLIENT_LIST_UNCONFIRMED CLIENT_RESPONSE_UNCONFIRMED
CLIENT_SESSION_AMBIGUOUS CLIENT_SESSION_CHANGED CLIENT_TIMEOUT CM_CONNECT_TIMEOUT CM_UNAVAILABLE
COLLECTION_FAILED COLLECTION_INTERRUPTED FAMILY_LIST_CHANGED FAMILY_LIST_TRUNCATED FAMILY_LIST_UNCONFIRMED
FAMILY_RESPONSE_INVALID FAMILY_SOURCE_FAILED FAMILY_SOURCE_UNCONFIRMED GENERATION_INVALID GENERATION_MISMATCH
HELPER_EXIT_FAILED HELPER_EXIT_TIMEOUT HELPER_PROTOCOL_INVALID HELPER_RESPONSE_INVALID HELPER_START_FAILED
HTTP_CANCELLED HTTP_DEADLINE_EXCEEDED HTTP_RESPONSE_TOO_LARGE HTTP_TIMEOUT HTTP_TRANSPORT_FAILED
HTTP_WORKER_INVALID KEYRING_SAVE_FAILED KEYRING_UNAVAILABLE LIBRARY_INVALID LOCAL_CREDENTIAL_UNAVAILABLE
LOCAL_SESSION_UNAVAILABLE LOCAL_SESSION_UNSUPPORTED MEMBERSHIP_INVARIANT_FAILED MEMBERSHIP_SCOPE_CHANGED
NETWORK_UNAVAILABLE NODE_NOT_FOUND NO_MEMBERSHIP_SOURCE NO_USABLE_SOURCE OBSERVATION_HISTORY_INVALID
OUTPUT_BUSY OUTPUT_CONFLICT PICS_UNAVAILABLE PROXY_CONFIGURATION_INVALID PYTHON_DEPENDENCY_MISSING
REQUIRED_SOURCE_FAILED RESPONSE_INVALID SCHEMA_INVALID SNAPSHOT_INVALID SNAPSHOT_SOURCE_UNAVAILABLE
SOURCE_DEADLINE_EXCEEDED STEAM_CLIENT_NOT_RUNNING STEAM_REQUEST_FAILED STRICT_MEMBERSHIP_FAILED
STRICT_SOURCE_FAILED SUSPICIOUS_REMOVAL WEB_API_COUNT_MISMATCH WEB_API_FAILED WEB_API_PRIVATE WEB_SESSION_TIMEOUT
""".split()) | frozenset(PICS_ERRORS)
TARGETS = ('current', 'candidates', 'requested_candidates', 'not_reached')
SOURCES = ('client_library', 'family_library', 'licenses', 'web_api', 'license_file', 'client_last_played_times')
ASSOCIATIONS = ('matched', 'unauthenticated', 'account_conflict', 'scope_changed', 'pointer_changed',
                'no_current', 'no_baseline', 'inherited', 'unverified')


def _code(value):
    if isinstance(value, str) and (value in CODES or re.fullmatch(r'HTTP_[1-5][0-9]{2}', value)):
        return value
    return None


def _path(output, attempt_id):
    if not isinstance(attempt_id, str) or not RUN_ID.fullmatch(attempt_id):
        raise ValueError('Invalid collection attempt ID')
    root = output.parent / ('.' + output.stem + '.failed-runs')
    path = root / attempt_id / 'diagnostic.json'
    if any(p.is_symlink() or p.is_junction() for p in (root, path.parent, path)):
        raise ValueError('Linked diagnostic paths are not supported')
    return path


def _plausible_match(report, start, origin):
    return (report.get('requested_membership') in SCOPES
            and report.get('stage') in STAGES and report['stage'] not in ('lock', 'baseline', 'sources')
            and _code(report.get('error_code')) not in (None, 'OUTPUT_BUSY', 'ACCOUNT_MISMATCH', 'MEMBERSHIP_SCOPE_CHANGED')
            and all(isinstance(v, str) and RUN_ID.fullmatch(v) and v != report['run_id'] for v in (start, origin)))


def _pics_failure(report, failure=None):
    code = report.get('required_pics_error')
    sources = report.get('sources')
    licenses = sources.get('licenses') if isinstance(sources, dict) else None
    if (isinstance(code, str) and code in PICS_ERRORS
            and isinstance(licenses, dict) and licenses.get('error_code') == code
            and licenses.get('state') in ('partial', 'unavailable', 'invalid')
            and (failure or report.get('error_code')) in ('STRICT_SOURCE_FAILED', 'REQUIRED_SOURCE_FAILED')):
        return {'required_pics_error': code}
    return {}


def _playtime_error(source):
    """Only a failed personal RPC may report one of these source-specific codes."""
    if not isinstance(source, dict) or type(source.get('count')) is not int or source['count'] != 0:
        return None
    code = source.get('error_code')
    if not isinstance(code, str) or code not in PLAYTIME_ERRORS:
        return None
    expected = 'invalid' if code == 'PLAYTIME_RESPONSE_INVALID' else 'unavailable'
    return code if source.get('state') == expected else None


def _valid_sources(failure):
    """Check the closed source projection written by save_failed_run for a matched attempt."""
    sources = failure.get('sources')
    if not isinstance(sources, dict) or 'client_library' not in sources:
        return False
    if ('family_library' in sources) != (failure.get('requested_membership') == 'accessible_snapshot'):
        return False
    for name, item in sources.items():
        if (name not in SOURCES or not isinstance(item, dict)
                or item.keys() != {'state', 'count', 'error_code'}):
            return False
        state, count, code = item['state'], item['count'], item['error_code']
        if (code == 'ACCOUNT_MISMATCH' or state not in ('complete', 'partial', 'unavailable', 'invalid')
                or type(count) is not int or not 0 <= count <= 0xffffffff
                or (name == 'client_last_played_times' and state != 'complete' and count != 0)
                or (code is not None and state == 'complete')):
            return False
        if code is not None and not (_playtime_error(item) if name == 'client_last_played_times' else _code(code)):
            return False
    return 'required_pics_error' not in failure or bool(_pics_failure(failure))


def _failure_details(report):
    details = _pics_failure(report)
    sources = report.get('sources')
    if report.get('error_code') == 'STRICT_SOURCE_FAILED' and isinstance(sources, dict):
        clock = _playtime_error(sources.get('client_last_played_times'))
        if clock:
            details['required_playtime_error'] = clock
    return details


def save_failed_run(output, audit, code, *, attempt=None):
    from steam_library_toolkit.storage.runs import new_run_metadata
    metadata = attempt.metadata if attempt else new_run_metadata()
    failed = {'schema_version': 2, **metadata, 'status': 'failed', 'error_code': _code(code) or 'COLLECTION_FAILED',
              'finished_at': utc_now(), 'sources': {}, 'stage': attempt.stage if attempt else 'unknown',
              'publication_target': attempt.publication_target if attempt else 'not_reached',
              'requested_membership': attempt.scope if attempt else None,
              'association': 'unverified'}
    if attempt:
        reason = attempt.link.get('association')
        start, origin = attempt.link.get('start_run_id'), attempt.link.get('baseline_run_id')
        if reason == 'matched' and _plausible_match(failed, start, origin):
            failed.update(association='matched', start_run_id=start, baseline_run_id=origin)
        elif reason in ASSOCIATIONS and reason != 'matched':
            failed['association'] = reason
    if timing := client_timing(audit):
        failed['client_timing'] = timing
    sources = audit.get('sources', {})
    for name in SOURCES:
        source = sources.get(name) if isinstance(sources, dict) else None
        if not isinstance(source, dict):
            continue
        state, count = source.get('state'), source.get('count')
        failed['sources'][name] = {
            'state': state if state in ('complete', 'partial', 'unavailable', 'invalid', 'account_mismatch') else 'unavailable',
            'count': count if type(count) is int and 0 <= count <= 0xffffffff else 0,
            'error_code': (_playtime_error(source) if name == 'client_last_played_times'
                           else _code(source.get('error_code')))}
    failed.update(_pics_failure(audit, code))
    path = _path(Path(output), metadata['run_id'])
    path.parent.mkdir(parents=True, exist_ok=False)
    atomic_json(path, failed)
    return path


def _read_file(path, limit):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > limit:
        raise ValueError('Invalid diagnostic input')
    with path.open('rb') as stream:
        raw = stream.read(info.st_size + 1)
    if len(raw) != info.st_size:
        raise ValueError('Diagnostic input changed')
    return json.loads(raw, object_pairs_hook=unique_object)


def _record(output, attempt_id):
    report = _read_file(_path(output, attempt_id), 64 * 1024)
    if not isinstance(report, dict) or report.get('run_id') != attempt_id or report.get('status') != 'failed':
        raise ValueError('Invalid collection diagnostic')
    return report


def _edit_started(edit, start, account, baseline, reference):
    """Bind a local edit to its original collection before comparing the attempt time."""
    expected = dict(baseline)
    if reference is not None:
        expected['origin_audit_sha256'] = reference['files']['steam_library.audit.json']
    if (not isinstance(edit, dict) or edit.get('operation') not in BROWSER or edit.get('run_id') != start
            or edit.get('publication') != {'kind': 'current_library', 'generation': start}
            or edit.get('membership') != baseline['membership'] or edit.get('steam_id') != account
            or edit.get('collection_baseline') != expected
            or (reference is not None and edit.get('original_collection') != reference)):
        return None
    return utc_timestamp(edit.get('started_at'))


def _same_baseline(output, report, audit, active, *, reference=None, checked=None):
    """Compare a plausible match to an already checked collection or its browser edits."""
    if report['baseline_run_id'] != active or report['requested_membership'] != audit['membership']:
        return False
    start = report['start_run_id']
    if start == active:
        return True
    # Cache the edit timestamp, not the result of comparing a specific attempt with it.
    if checked is not None and start in checked:
        edited = checked[start]
    else:
        root = output.parent / ('.' + output.stem + '.runs')
        directory = root / start
        if any(p.is_symlink() or p.is_junction() for p in (root, directory)):
            return False
        previous = _read_file(directory / 'steam_library.audit.json', 64 * 1024 * 1024)
        edited = _edit_started(previous, start, audit['steam_id'], audit['collection_baseline'], reference)
        if checked is not None:
            checked[start] = edited
    collected = utc_timestamp(audit['collection_baseline']['generated_at'])
    return bool(edited and collected <= edited <= utc_timestamp(report['started_at']))


def diagnose(output, attempt_id):
    """Compare one explicit local report to a checked current. Never select by modification time."""
    report = _record(output, attempt_id)
    result = {'association': 'unverified', 'relation': 'unknown',
              'error_code': _code(report.get('error_code')) or 'COLLECTION_FAILED', 'stage': 'unknown'}
    if report.get('schema_version') != 2 or report.get('stage') not in STAGES:
        return result
    result['stage'] = report['stage']
    if report.get('publication_target') in TARGETS:
        result['publication_target'] = report['publication_target']
    association = report.get('association')
    if association != 'matched':
        if association in ASSOCIATIONS:
            result['association'] = association
            result.update(_failure_details(report))
        return result
    start, origin = report.get('start_run_id'), report.get('baseline_run_id')
    scope = report.get('requested_membership')
    if not _plausible_match(report, start, origin):
        return result
    try:
        pointer = _pointer(output)
        current = _current(output, pointer)
    except (ValueError, OSError, RuntimeError, KeyError, TypeError):
        return result
    if current is None or not current.origin:
        return result
    audit, active = current.audit, current.origin
    comparison = result.copy()
    if active != origin:
        comparison['relation'] = 'different_baseline'
    else:
        collected = utc_timestamp(audit['collection_baseline']['generated_at'])
        try:
            if (not _failure_time(report, collected, utc_timestamp(utc_now()))
                    or not _same_baseline(output, report, audit, active, reference=current.reference)):
                return dict(result, evidence='invalid')
        except (OSError, ValueError, RecursionError):
            return dict(result, evidence='invalid')
        comparison.update(_failure_details(report))
        comparison.update(association='matched', relation='same_baseline', baseline_run_id=origin,
                          run_changed=start != audit['run_id'],
                          collected_at=collected, membership=scope)
    try:
        return comparison if _pointer(output) == pointer else result
    except OSError:
        return result


def _failure_time(report, collected, now):
    if (report.get('schema_version') != 2 or report.get('association') != 'matched' or 'steam_id' in report
            or report.get('publication_target') not in ('current', 'not_reached')
            or (report.get('stage') == 'family' and report.get('requested_membership') != 'accessible_snapshot')
            or not _plausible_match(report, report.get('start_run_id'), report.get('baseline_run_id'))):
        return None
    if not _valid_sources(report):
        return None
    # Compare canonical UTC ISO strings, including explicit offsets normalized to UTC.
    started = utc_timestamp(report.get('started_at'))
    finished = utc_timestamp(report.get('finished_at'))
    if started and finished and collected <= started <= finished <= now and finished > collected:
        return finished
    return None


def latest_failure(output, audit, origin):
    """Return only the latest attributable failure for a checked local collection.

    The caller checks the current pointer around this read. No inference from
    directory order, mtime or a diagnostic without a verified association.
    """
    if not origin or origin != audit.get('collection_baseline', {}).get('run_id'):
        return None
    collected = utc_timestamp(audit['collection_baseline'].get('generated_at'))
    if not collected:
        return None
    root = output.parent / ('.' + output.stem + '.failed-runs')
    now = utc_timestamp(utc_now())
    latest = None
    ambiguous = False
    checked = {}
    try:
        if root.is_symlink() or root.is_junction():
            return None
        for folder in root.iterdir():
            try:
                if folder.name == audit['run_id'] or not RUN_ID.fullmatch(folder.name):
                    continue
                report = _record(output, folder.name)
                finished = _failure_time(report, collected, now)
                if not finished or (latest and latest['finished_at'] > finished):
                    continue
                if not _same_baseline(output, report, audit, origin,
                                      reference=audit.get('original_collection'), checked=checked):
                    continue
                item = {'finished_at': finished, 'stage': report['stage'], 'error_code': report['error_code']}
                item.update(_failure_details(report))
                if latest and latest['finished_at'] == finished:
                    ambiguous |= latest != item
                else:
                    latest, ambiguous = item, False
            except (OSError, ValueError, RecursionError):
                continue
    except OSError:
        return None
    return None if ambiguous else latest
