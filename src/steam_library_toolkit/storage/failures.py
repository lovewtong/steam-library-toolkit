"""Local collection failures. No free-form messages, identities or account fingerprints."""
import json
from pathlib import Path
import re

from steam_library_toolkit.sources.reconcile import atomic_json, utc_now
from steam_library_toolkit.sources.observation import utc_timestamp
from steam_library_toolkit.storage.collection import RUN_ID, SCOPES, STAGES, _current, _pointer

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
""".split())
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
    sources = audit.get('sources', {})
    for name in SOURCES:
        source = sources.get(name) if isinstance(sources, dict) else None
        if not isinstance(source, dict):
            continue
        state, count = source.get('state'), source.get('count')
        failed['sources'][name] = {
            'state': state if state in ('complete', 'partial', 'unavailable', 'invalid', 'account_mismatch') else 'unavailable',
            'count': count if type(count) is int and 0 <= count <= 0xffffffff else 0,
            'error_code': _code(source.get('error_code'))}
    path = _path(Path(output), metadata['run_id'])
    path.parent.mkdir(parents=True, exist_ok=False)
    atomic_json(path, failed)
    return path


def diagnose(output, attempt_id):
    """Compare one explicit local report to a checked current. Never select by modification time."""
    report = json.loads(_path(output, attempt_id).read_bytes())
    if not isinstance(report, dict) or report.get('run_id') != attempt_id or report.get('status') != 'failed':
        raise ValueError('Invalid collection diagnostic')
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
    elif audit['membership'] == scope:
        # An intervening browser edit changes the run, not the underlying observation.
        if start not in (active, audit['run_id']):
            directory = output.parent / ('.' + output.stem + '.runs') / start
            path = directory / 'steam_library.audit.json'
            try:
                if directory.is_symlink() or directory.is_junction() or path.is_symlink():
                    return result
                previous = json.loads(path.read_bytes())
            except (ValueError, OSError):
                return result
            if (not isinstance(previous, dict) or previous.get('run_id') != start
                    or previous.get('steam_id') != audit['steam_id']
                    or previous.get('collection_baseline') != audit['collection_baseline']):
                return result
        comparison.update(association='matched', relation='same_baseline', baseline_run_id=origin,
                          run_changed=start != audit['run_id'],
                          collected_at=utc_timestamp(audit['collection_baseline']['generated_at']), membership=scope)
    try:
        return comparison if _pointer(output) == pointer else result
    except OSError:
        return result
