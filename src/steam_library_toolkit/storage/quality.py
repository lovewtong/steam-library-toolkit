"""Bounded source observations from published collections, never an attempt success rate."""
from collections import Counter
from datetime import datetime
import json
import stat

from steam_library_toolkit.classification.overrides import unique_object
from steam_library_toolkit.sources.client_diagnostics import client_timing
from steam_library_toolkit.sources.observation import utc_timestamp
from steam_library_toolkit.storage.changes import Incomparable, verified_observation
from steam_library_toolkit.storage.collection import BROWSER, OBSERVATION_FILES, RUN_ID
from steam_library_toolkit.storage.runs import local_pointer, read_snapshot

DEFAULT_LIMIT, MAX_LIMIT = 5, 20
MAX_BYTES = 256 * 1024 * 1024
PUBLISHED_FILES = frozenset({
    'steam_library.json', 'steam_library.audit.json', 'classified.json', 'classified.csv',
    'classified.md', 'steam_library_classified.json', 'classification_overrides.json', 'summary.json',
    'missing_from_web_api.json', 'playtime_probe.json', 'client.snapshot.json',
})
SOURCES = ('client_library', 'family_library', 'licenses', 'client_last_played_times', 'web_api', 'license_file')
INVALID = (OSError, ValueError, RuntimeError, AttributeError, KeyError, TypeError, OverflowError)


def _size(path):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise Incomparable('invalid_file')
    return info.st_size


def _pointer(pointer):
    if _size(pointer) > 64 * 1024:
        raise Incomparable('pointer_too_large')
    return pointer.read_bytes()


def _reserve(root, reference, remaining, *, manifest=False):
    """Preflight only named files. The shared readers verify their bytes and schema."""
    run, files = reference.get('run_id'), reference.get('files')
    # Historical readers always open the four observation files. Do not
    # charge a smaller subset to the budget, even for a malformed reference.
    if (not isinstance(run, str) or not RUN_ID.fullmatch(run) or not isinstance(files, dict)
            or (manifest and not {'steam_library.json', 'steam_library.audit.json'} <= files.keys() <= PUBLISHED_FILES)
            or (not manifest and files.keys() != set(OBSERVATION_FILES))):
        raise Incomparable('invalid_reference')
    directory = root / run
    if directory.is_symlink() or directory.is_junction():
        raise Incomparable('linked_history')
    remaining -= sum(_size(directory / name) for name in files)
    if remaining < 0:
        raise Incomparable('byte_limit')
    return remaining


def _state(source):
    state = source.get('state')
    if state == 'complete' and source.get('status') == 'ok' and source.get('error_code') is None:
        return state
    return state if state in ('partial', 'unavailable', 'invalid', 'account_mismatch') else 'unknown'


def _count(data, key, maximum):
    value = data.get(key) if isinstance(data, dict) else None
    if maximum is not None and type(value) is int and 0 <= value <= maximum:
        return value
    return None


def _license_overlap(rows):
    """An aggregate alone cannot attest which applications carried licenses."""
    count = 0
    for row in rows:
        sources, evidence = row.get('sources'), row.get('evidence')
        if not isinstance(sources, list) or not isinstance(evidence, dict):
            return None
        proof = evidence.get('licenses')
        present = 'licenses' in sources
        if not isinstance(proof, dict) or proof.get('present') is not present:
            return None
        count += int(present)
    return count


def _sample(observation):
    audit = observation.audit
    sources = audit['sources']
    states = {name: _state(sources.get(name, {})) for name in SOURCES}
    licenses = sources.get('licenses', {})
    apps = len(observation.rows)
    total = _count(licenses, 'count', 0xffffffff) if states['licenses'] == 'complete' else None
    fields = audit.get('source_quality')
    details = fields.get('pics') if isinstance(fields, dict) else None
    if isinstance(details, dict) and (details.get('state', 'complete') != 'complete'
                                      or ('license_apps' in details and _count(details, 'license_apps', total) != total)):
        details = None
    retained = _count(details, 'retained_apps', min(total, apps) if total is not None else None)
    if retained is not None and retained != _license_overlap(observation.rows):
        retained = None
    timing = client_timing(audit)
    timeout = None
    if states['licenses'] in ('partial', 'unavailable'):
        if licenses.get('error_code') == 'PICS_LIST_TIMEOUT':
            timeout = 'list'
        elif licenses.get('error_code') == 'PICS_CACHE_TIMEOUT':
            timeout = 'cache'
    pics = {'wait_ms': timing.get('pics_ms'), 'idle_cutoff_ms': timing.get('pics_idle_cutoff_ms'),
            'timeout': timeout, 'license_apps': total, 'retained_apps': retained,
            'missing_appinfo': _count(licenses.get('completeness'), 'missing_appinfo', total)}
    for field in ('names', 'types'):
        missing = _count(details, 'missing_' + field, retained)
        pics['missing_' + field] = missing
        pics['resolved_' + field] = _count(details, 'resolved_' + field, missing)
    return {'collected_at': utc_timestamp(audit['generated_at']), 'library_apps': apps,
            'sources': states, 'pics': pics}


def _report(state, reason, samples=(), membership=None):
    counts = {key: dict(Counter(s['sources'][key] for s in samples)) for key in SOURCES} if samples else {}
    return {'scope': 'published_collections_only', 'state': state, 'reason': reason, 'membership': membership,
            'sample_count': len(samples), 'sources': counts, 'samples': list(samples)}


def _walk(path, pointer, root, before, limit, visitor):
    manifest = json.loads(before, object_pairs_hook=unique_object)
    if manifest['path'] != f"{root.name}/{manifest['run_id']}":
        raise Incomparable('generation_mismatch')
    remaining = _reserve(root, manifest, MAX_BYTES, manifest=True)
    directory, data, _ = read_snapshot(pointer, expected_pointer=before, require_local=True)
    current = verified_observation(path, directory, data)
    del data
    reference = manifest
    if current.audit.get('operation') in BROWSER and current.audit.get('original_collection'):
        reference = current.audit['original_collection']
        remaining = _reserve(root, reference, remaining)
    current = current.original()
    membership = current.audit['membership']
    samples = []
    while True:
        samples.append(_sample(current))
        if visitor is not None:
            visitor.observe(current, reference, samples[-1])
        reference = current.audit.get('previous_collection')
        if not reference or len(samples) >= limit:
            reason = 'limit_reached' if reference else 'no_verified_previous'
            return _report('available', reason, samples, membership)
        try:
            remaining = _reserve(root, reference, remaining)
            previous = current.referenced(reference)
            if previous.audit['membership'] != membership:
                raise Incomparable('scope_changed')
            older = datetime.fromisoformat(utc_timestamp(previous.audit['generated_at']))
            if older >= datetime.fromisoformat(samples[-1]['collected_at']):
                raise Incomparable('order_unverified')
            current = previous
        except Incomparable as error:
            return _report('truncated', str(error), samples, membership)
        except INVALID:
            return _report('truncated', 'history_unverified', samples, membership)


def _inspect(path, limit, visitor=None):
    """Stream verified observations and check the pointer after all sidecar reads."""
    if type(limit) is not int or not 1 <= limit <= MAX_LIMIT:
        raise ValueError(f'--limit must be an integer from 1 to {MAX_LIMIT}')
    try:
        pointer, root = local_pointer(path)
        before = _pointer(pointer)
        result = _walk(path, pointer, root, before, limit, visitor)
        if visitor is not None:
            visitor.finish(path, result)
        if _pointer(pointer) != before:
            return _report('unavailable', 'pointer_changed')
        return result
    except Incomparable as error:
        return _report('unavailable', str(error))
    except INVALID:
        return _report('unavailable', 'generation_invalid')


def quality(path, *, limit=DEFAULT_LIMIT):
    """Return the newest verified prefix. A moving pointer invalidates the entire result."""
    return _inspect(path, limit)
