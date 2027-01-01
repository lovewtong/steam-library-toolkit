"""Bounded, read-only picker views of collection history and path-scoped attempts."""
import json
import re
from urllib.parse import parse_qs, urlsplit

from steam_library_toolkit.classification.overrides import unique_object
from steam_library_toolkit.sources.observation import utc_timestamp
from steam_library_toolkit.sources.playtime_quality import PERSONAL, STATES
from steam_library_toolkit.storage.attempts import OUTCOMES, attempts
from steam_library_toolkit.storage.collection import RUN_ID, SCOPES
from steam_library_toolkit.storage.failures import _code
from steam_library_toolkit.storage.quality import INVALID, SOURCES, _pointer, quality
from steam_library_toolkit.storage.runs import local_pointer
from steam_library_toolkit.storage.stability import stability

_PICS = ('wait_ms', 'idle_cutoff_ms', 'timeout', 'license_apps', 'retained_apps', 'missing_appinfo',
         'missing_names', 'missing_types', 'resolved_names', 'resolved_types')
_CHANGES = ('newly_observed', 'not_observed_now', 'known_now_absent', 'known_to_unknown', 'unknown_to_known',
            'still_unknown', 'increased', 'decreased', 'unchanged', 'not_comparable')
_ALERTS = ('playtime_lost', 'minutes_decreased', 'members_not_observed', 'source_coverage_changed')
_ATTEMPT = ('started_at', 'outcome', 'stage', 'target', 'duration_ms', 'scope', 'post_publish_issue')
_INVALID = 400, {'error': 'INVALID_REQUEST'}
_STALE = 409, {'error': 'GENERATION_MISMATCH'}
_UNAVAILABLE = 503, {'error': 'HEALTH_UNAVAILABLE'}


def _request(path, libraries):
    url = urlsplit(path)
    fields = parse_qs(url.query, strict_parsing=True, keep_blank_values=True, max_num_fields=5, errors='strict')
    if url.fragment or any(len(values) != 1 for values in fields.values()):
        raise ValueError
    query = {name: values[0] for name, values in fields.items()}
    source = libraries[query.pop('library')].source
    run = query.pop('run_id')
    view = query.pop('view')
    if not RUN_ID.fullmatch(run):
        raise ValueError
    if view == 'history':
        size = query.pop('limit', '10')
        app = query.pop('appid', None)
        if query or size not in ('5', '10', '20') or (app is not None and (
                not re.fullmatch('[1-9][0-9]{0,9}', app) or int(app) > 0xffffffff)):
            raise ValueError
        return source, run, view, int(size), int(app) if app else None
    if view == 'attempts':
        days = query.pop('days', '7')
        if not query and days in ('7', '30'):
            return source, run, view, int(days), None
    raise ValueError


def _fields(value, keys):
    """Allow only named scalar fields produced by the validated storage readers."""
    if value is None:
        return None
    result = {k: value[k] for k in keys}
    if any(isinstance(v, (dict, list)) for v in result.values()):
        raise ValueError
    return result


def _personal(item):
    if not isinstance(item, dict) or item.get('source') not in PERSONAL:
        return None
    minutes, observed = item.get('minutes'), utc_timestamp(item.get('observed_at'))
    if not observed or type(minutes) is not int or not 0 <= minutes <= 0xffffffff:
        return None
    return dict(minutes=minutes, source=item['source'], observed_at=observed)


def _app_playtime(sample):
    """Do not label an old membership or license-file observation as a personal clock."""
    item = sample['app_playtime']
    state = item.get('state')
    if state in ('known_zero', 'known_nonzero'):
        clock = _personal(item)
        if (clock and sample['sources'][clock['source']] == 'complete'
                and clock['observed_at'] <= sample['collected_at']
                and (clock['minutes'] == 0) == (state == 'known_zero') and type(item.get('conflict')) is bool):
            return dict(clock, state=state, conflict=item['conflict'])
    if state not in ('absent', 'historical', 'unknown'):
        state = 'inconsistent'
    return dict(state=state, minutes=None, source=None, observed_at=None, conflict=None)


def _history(report, appid):
    diagnostics = _fields(report['diagnostics'], ('state', 'matched'))
    result = _fields(report, ('state', 'reason', 'membership', 'sample_count', 'span_days', 'utc_dates'))
    result.update(published=_fields(report['published'], ('ok', 'degraded')), diagnostics=diagnostics,
                  latest_recovery_at=report['latest_recovery_at'] if diagnostics['state'] == 'scanned' else None,
                  samples=[])
    if appid is not None:
        result['last_known_playtime'] = _personal(report['last_known_playtime'])
    for item in report['samples']:
        row = _fields(item, ('collected_at', 'library_apps', 'status', 'unknown_delta', 'matched_failures_after'))
        row.update(sources=_fields(item['sources'], SOURCES), pics=_fields(item['pics'], _PICS),
                   playtime=_fields(item['playtime'], (*STATES, 'conflicts')),
                   alerts=[v for v in item.get('alerts', ()) if v in _ALERTS],
                   playtime_changes=_fields(item['playtime_changes'], _CHANGES))
        if appid is not None:
            row['app_playtime'] = _app_playtime(item)
        result['samples'].append(row)
    return result


def _attempts(report):
    result = _fields(report, ('state', 'days', 'since', 'as_of', 'invalid'))
    errors, groups = report['errors'], report['by_scope']
    result.update(counts=_fields(report['counts'], OUTCOMES), samples=[],
                  errors=None if errors is None else {k: n for k, n in errors.items() if _code(k)},
                  by_scope=None if groups is None else {
                      k: _fields(group, ('eligible', 'current', 'current_rate'))
                      for k, group in groups.items() if k in (*SCOPES, 'candidate_sources')})
    for item in report['samples'][:12]:
        result['samples'].append(dict(_fields(item, _ATTEMPT), error_code=_code(item['error_code'])))
    return result


def _read(source, view, size, appid):
    # Both readers verify the selected collection, its membership evidence and
    # any edit's pinned original. Never trust a flat file or candidate switch.
    report = (stability(source, limit=size, appid=appid) if view == 'history'
              else quality(source, limit=1))
    if report['reason'] == 'pointer_changed':
        return _STALE
    if report['membership'] not in SCOPES or not report['samples']:
        return _UNAVAILABLE
    if view == 'attempts':
        return 200, _attempts(attempts(source, days=size, limit=12))
    if appid is not None and report['samples'][0]['app_playtime']['state'] == 'absent':
        return _INVALID
    return 200, _history(report, appid)


def health_response(path, libraries):
    """Bind the entire operation, including the optional log scan, to the displayed run."""
    try:
        source, run, view, size, appid = _request(path, libraries)
    except (ValueError, KeyError):
        return _INVALID
    try:
        pointer, _ = local_pointer(source)
        before = _pointer(pointer)
        if json.loads(before, object_pairs_hook=unique_object)['run_id'] != run:
            return _STALE
    except INVALID:
        return _UNAVAILABLE
    try:
        result = _read(source, view, size, appid)
    except INVALID:
        result = _UNAVAILABLE
    try:
        current, _ = local_pointer(source)
        return result if _pointer(current) == before else _STALE
    except INVALID:
        return _STALE
