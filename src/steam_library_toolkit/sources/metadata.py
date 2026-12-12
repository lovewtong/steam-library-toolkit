"""Presence-aware store fields and process-wide request pacing."""
from copy import deepcopy
import threading
import time
from steam_library_toolkit.sources.http import check_cancel, SourceCoolingDown, wait_delay
from steam_library_toolkit.sources.descriptions import record_descriptions

MANUFACTURER_FIELDS = ('developers', 'publishers')
LIST_FIELDS = ('genres', 'categories', *MANUFACTURER_FIELDS)
FIELDS = (*LIST_FIELDS, 'is_multiplayer', 'is_controller')


def manufacturer_names(value):
    """None means unavailable/invalid; [] is an explicit empty observation."""
    if not isinstance(value, list) or any(not isinstance(x, str) or not x.strip() for x in value):
        return None
    return list(dict.fromkeys(x.strip() for x in value))


class RequestGate:
    def __init__(self, interval=1.5):
        self.interval = interval
        self.lock = threading.Lock()
        self.next_start = 0
        self.cooldown_until = 0

    def defer(self, seconds):
        with self.lock:
            self.cooldown_until = max(self.cooldown_until, time.monotonic() + seconds)

    def wait(self, *, deadline=float('inf'), cancel_event=None):
        while True:
            check_cancel(cancel_event)
            with self.lock:
                now = time.monotonic()
                ready = max(self.next_start, self.cooldown_until)
                if ready >= deadline:
                    raise SourceCoolingDown('STORE_COOLDOWN')
                if now >= ready:
                    self.next_start = now + self.interval
                    return
            wait_delay(min(.05, ready - now), deadline, cancel_event)


STORE_GATE = RequestGate()


def parse_fields(data):
    details, states = {}, {}
    for key in MANUFACTURER_FIELDS:
        names = manufacturer_names(data.get(key))
        states[key] = ('present' if names else 'empty') if names is not None else 'missing' if key not in data else 'invalid'
        details[key] = names
    for key in ('genres', 'categories'):
        raw = data.get(key)
        valid = isinstance(raw, list) and all(isinstance(x, dict) and
                    isinstance(x.get('description'), str) and x['description'].strip() for x in raw)
        states[key] = ('present' if raw else 'empty') if valid else 'missing' if key not in data else 'invalid'
        details[key] = [x['description'].strip() for x in raw] if valid else []
    raw = data.get('categories')
    def has_id(entry):
        return isinstance(entry, dict) and type(entry.get('id')) is int and entry['id'] > 0

    valid_ids = isinstance(raw, list) and all(has_id(x) for x in raw)
    entries = raw if isinstance(raw, list) else []
    ids = {x['id'] for x in entries if has_id(x)}
    text = ' '.join(x['description'] for x in entries
                    if isinstance(x, dict) and isinstance(x.get('description'), str)).casefold()
    for key, positive, keywords in (
        ('is_multiplayer', {1, 9, 27, 36, 37, 38, 39, 47, 48, 49}, ('多人', '合作', 'multi-player', 'co-op', 'shared/split', 'lan')),
        ('is_controller', {18, 28}, ('手柄', '控制器', 'controller')),
    ):
        # Positive evidence survives malformed siblings; incomplete lists cannot prove absence.
        value = True if ids & positive or any(k in text for k in keywords) else False if valid_ids else None
        # The explicit controller field can establish support even without categories.
        if key == 'is_controller' and data.get('controller_support') in ('full', 'partial'):
            value = True
        details[key] = value
        states[key] = 'known' if value is not None else 'missing'
    details['field_states'] = states
    return details


def merge_fields(row, details):
    """A successful but incomplete response must not erase prior observations."""
    states = details.get('field_states', {})
    applied = []
    for key in FIELDS:
        if states.get(key) in ('missing', 'invalid') or details.get(key) is None:
            continue
        row[key] = deepcopy(details[key])
        applied.append(key)
    return applied


def coverage(rows):
    result = {}
    for key in FIELDS:
        if key in MANUFACTURER_FIELDS:
            values = [manufacturer_names(r.get(key)) for r in rows]
            result[key] = {'nonempty': sum(bool(v) for v in values),
                           'empty': sum(v == [] for v in values),
                           'unknown': sum(v is None for v in values)}
        elif key in ('genres', 'categories'):
            result[key] = {'nonempty': sum(bool(r.get(key)) for r in rows),
                           'empty_or_unknown': sum(not r.get(key) for r in rows)}
        else:
            result[key] = {state: sum(r.get(key) is value for r in rows)
                           for state, value in (('true', True), ('false', False), ('unknown', None))}
    return result


def _unknown_evidence():
    return {'state': 'unknown', 'source': 'unknown', 'fetched_at': None, 'read_at': None,
            'identity_state': 'unverified', 'reason': 'prior_observation_unavailable'}


def _field_evidence(state, observation):
    return {'state': state, 'source': observation.get('source', 'unknown'),
            'fetched_at': observation.get('fetched_at'), 'read_at': observation.get('read_at'),
            'requested_appid': observation.get('requested_appid'),
            'returned_appid': observation.get('returned_appid'),
            'identity_state': observation.get('identity_state', 'unverified')}


def _state_matches_value(state, value):
    return (state == 'known' and type(value) is bool
            or state == 'empty' and value == []
            or state == 'present' and isinstance(value, list) and bool(value))


def inherit_field_evidence(rows, previous_metadata):
    """Carry effective evidence, recovering explicit legacy updates without inventing dates."""
    previous_metadata = previous_metadata if isinstance(previous_metadata, dict) else {}
    effective = previous_metadata.get('effective_fields', {})
    attempts = previous_metadata.get('apps', {})
    result = {}
    for row in rows:
        appid = str(row['appid'])
        prior = effective.get(appid, {}) if isinstance(effective, dict) else {}
        attempt = attempts.get(appid, {}) if isinstance(attempts, dict) else {}
        attempt = attempt if isinstance(attempt, dict) else {}
        applied = attempt.get('applied_fields', [])
        applied = applied if isinstance(applied, list) else []
        states = attempt.get('fields', {})
        states = states if isinstance(states, dict) else {}
        manufacturers = row.get('manufacturer_evidence', {})
        manufacturers = manufacturers if isinstance(manufacturers, dict) else {}
        fields = {}
        for key in FIELDS:
            fields[key] = _unknown_evidence()
            candidate = prior.get(key) if isinstance(prior, dict) else None
            if isinstance(candidate, dict) and (_state_matches_value(candidate.get('state'), row.get(key))
                                               or candidate.get('state') == 'unknown'):
                fields[key] = deepcopy(candidate)
                continue
            # Older bundles recorded the latest attempt, not a cumulative field history.
            if key in applied:
                state = states.get(key)
                if _state_matches_value(state, row.get(key)):
                    fields[key] = _field_evidence(state, attempt)
                    continue
            # Manufacturer fields already carried their own durable row-level observations.
            manufacturer = manufacturers.get(key)
            if isinstance(manufacturer, dict) and _state_matches_value(manufacturer.get('state'), row.get(key)):
                fields[key] = _field_evidence(manufacturer['state'], manufacturer)
        result[appid] = fields
    return result


def apply_observation(row, details, stats, observation, metadata, *, descriptions_only=False):
    state = next((s for s in ('success', 'not_found', 'access_denied', 'rate_limited',
                              'parse_error', 'transient_error', 'deferred', 'identity_missing',
                              'identity_invalid', 'identity_mismatch') if stats.get(s)), 'unavailable')
    applied = merge_fields(row, details) if details is not None and not descriptions_only else []
    states = details.get('field_states', {}) if details is not None else {}
    source = observation.get('source', 'store_cache')
    entry = {'state': state, 'cache_hit': bool(stats.get('cache_hits')), **observation}
    if details is not None:
        entry.update(fields=states, applied_fields=applied)
    entry['field_actions'] = {key: {'action': 'updated' if key in applied else 'retained',
        'reason': 'descriptions_only' if descriptions_only else
                  'observed' if key in applied else states.get(key, state)} for key in FIELDS}
    record_descriptions(row['appid'], details, entry, metadata)
    metadata.setdefault('apps', {})[str(row['appid'])] = entry
    effective = metadata.setdefault('effective_fields', {}).setdefault(
        str(row['appid']), {key: _unknown_evidence() for key in FIELDS})
    for key in applied:
        effective[key] = _field_evidence(states.get(key, 'known' if type(row[key]) is bool
                                                   else 'present' if row[key] else 'empty'), observation)
    for key, value in stats.items():
        metadata[key] = metadata.get(key, 0) + value
    if applied:
        row.setdefault('provenance', {})['store_metadata'] = source
    for key in MANUFACTURER_FIELDS:
        if key in applied:
            row.setdefault('manufacturer_evidence', {})[key] = {
                'state': states.get(key, 'present' if row[key] else 'empty'),
                'source': source, 'fetched_at': observation.get('fetched_at'),
                'read_at': observation.get('read_at')}
