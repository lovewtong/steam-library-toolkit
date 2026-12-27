"""Explain personal total minutes independently of membership and ownership."""
from collections import Counter

from steam_library_toolkit.sources.observation import utc_timestamp
from steam_library_toolkit.sources.reconcile import PLAYTIME_SOURCES

PERSONAL = ('web_api', 'client_last_played_times')
STATES = ('known_zero', 'known_nonzero', 'historical', 'unknown', 'inconsistent')
_TOTAL = 'playtime_forever'


def _minutes(value):
    return type(value) is int and 0 <= value <= 0xffffffff


def _same(actual, expected):
    """JSON booleans and numbers compare equal in Python. They are distinct here."""
    if isinstance(expected, dict):
        return (isinstance(actual, dict) and actual.keys() == expected.keys()
                and all(_same(actual[k], v) for k, v in expected.items()))
    return type(actual) is type(expected) and actual == expected


def _consistent(row):
    """Validate evidence copies and source selection, including older saved rows."""
    proof = row['playtime_evidence'][_TOTAL]
    facts = proof['evidence']
    if not isinstance(facts, dict) or facts.keys() - set(PLAYTIME_SOURCES):
        return False
    live = set()
    for source, fact in facts.items():
        if (not isinstance(fact, dict) or not _minutes(fact.get('value'))
                or fact.get('historical') is not (source == 'license_file')
                or not utc_timestamp(fact.get('observed_at'))
                or source not in row['sources'] or row['evidence'][source]['present'] is not True):
            return False
        if source != 'license_file':
            live.add(fact['value'])
    source = next((key for key in PLAYTIME_SOURCES if key in facts), None)
    chosen = facts.get(source, {})
    minutes = chosen.get('value')
    state = ('unknown' if source is None else 'historical' if source == 'license_file'
             else 'known_zero' if minutes == 0 else 'known_nonzero')
    if (proof.get('state') != state or proof.get('source') != source
            or proof.get('observed_at') != chosen.get('observed_at')
            or proof.get('conflict') is not (len(live) > 1)
            or row.get('provenance', {}).get(_TOTAL) != source):
        return False
    play = row.get('playtime', proof)
    # Current writers emit explicit nulls for unknown minutes and their origin.
    # Only older rows may omit these copies.
    if 'playtime_quality' in row and (
            not {'playtime', 'playtime_minutes', 'playtime_available'} <= row.keys()
            or not {'source', 'observed_at'} <= proof.keys()
            or not isinstance(play, dict) or not {'source', 'observed_at', 'minutes'} <= play.keys()):
        return False
    if (not isinstance(play, dict) or play.get('state') != state
            or play.get('source') != source or play.get('conflict') is not proof['conflict']
            or not _same(play.get('evidence'), facts) or play.get('observed_at') != proof.get('observed_at')
            or row.get('playtime_available', minutes is not None) is not (minutes is not None)):
        return False
    values = (proof['value'], play['value'], play.get('minutes', minutes), row.get('playtime_minutes', minutes))
    return all(type(value) is type(minutes) and value == minutes for value in values)


def checked_state(row):
    try:
        if _consistent(row):
            return row['playtime_evidence'][_TOTAL]['state']
    except (KeyError, TypeError, AttributeError):
        pass
    return 'inconsistent'


def summarize_playtime(rows, *, index=None):
    """Count each unique member once. Conflicts are a subset of live observations."""
    counts = dict.fromkeys((*STATES, 'conflicts'), 0)
    for row in rows:
        state = checked_state(row)
        counts[state] += 1
        conflict = state != 'inconsistent' and row['playtime_evidence'][_TOTAL]['conflict']
        if conflict:
            counts['conflicts'] += 1
        if index is not None:
            # Keep only comparable live numbers and explicit unavailability markers.
            value = row['playtime_evidence'][_TOTAL]['value'] if state.startswith('known_') else state
            index[row['appid']] = 'conflict' if conflict else value
    return counts


def _observation(index, appid, source):
    if source not in index:
        return 'not_requested'
    records = index[source]
    if records is None:
        return 'unavailable'
    if appid not in records:
        return 'no_record'
    row = records[appid]
    # The protobuf bridge maps omitted optional integers to null.
    if _TOTAL not in row or (source == 'client_last_played_times' and row[_TOTAL] is None):
        return 'missing_field'
    if row[_TOTAL] is None:
        return 'null_field'
    return 'positive' if row[_TOTAL] else 'zero'


def _reason(proof, observations):
    if proof['conflict']:
        return 'conflict'
    if proof['state'] == 'historical':
        return 'historical_only'
    if proof['state'] != 'unknown':
        return 'reported'
    seen = set(observations.values())
    if seen == {'not_requested'}:
        return 'not_requested'
    if seen & {'unavailable', 'not_requested'}:
        return 'incomplete_lookup'
    if seen & {'missing_field', 'null_field'}:
        return 'field_unreported'
    return 'no_personal_record'


def describe_playtime(rows, results):
    """Save a closed vocabulary, never free text or a guessed zero."""
    index = {s.source: ({r['appid']: r for r in s.records} if s.status == 'ok' and s.state == 'complete' else None)
             for s in results if s.source in PERSONAL}
    for row in rows:
        observations = {source: _observation(index, row['appid'], source) for source in PERSONAL}
        proof = row['playtime_evidence'][_TOTAL]
        reason = _reason(proof, observations)
        row['playtime_quality'] = {'reason': reason, 'sources': observations}
    return _summary(rows)


def _summary(rows):
    counters = {source: Counter() for source in PERSONAL}
    reasons, ownership, types = Counter(), Counter(), Counter()
    for row in rows:
        quality = row['playtime_quality']
        for key, state in quality['sources'].items():
            counters[key][state] += 1
        if row['playtime_evidence'][_TOTAL]['state'] == 'unknown':
            reasons[quality['reason']] += 1
            ownership[row['ownership']] += 1
            types[row['app_type']] += 1
    return {**summarize_playtime(rows), 'unknown_reasons': dict(reasons),
            'unknown_by_ownership': dict(ownership), 'unknown_by_type': dict(types),
            'sources': {key: dict(values) for key, values in counters.items()}}


def playtime_detail(row):
    """Only disclose a selected application's checked totals and fixed diagnostic codes."""
    state = checked_state(row)
    if state == 'inconsistent':
        return {'state': state, 'minutes': None}
    proof = row['playtime_evidence'][_TOTAL]
    result = {'state': state, 'minutes': proof['value'], 'source': proof.get('source'),
              'conflict': proof['conflict'], 'observed_at': utc_timestamp(proof.get('observed_at')),
              'values': {s: f['value'] for s, f in proof['evidence'].items()}}
    saved = row.get('playtime_quality')
    details = saved.get('sources') if isinstance(saved, dict) else None
    if isinstance(details, dict) and details.keys() == set(PERSONAL) and all(
            state in ('no_record', 'missing_field', 'null_field', 'unavailable', 'not_requested', 'zero', 'positive')
            for state in details.values()):
        result['reason'] = _reason(proof, details)
        result['sources'] = details
    return result


def validate_playtime(rows, audit):
    """A new collection must agree with its selected observations and its source summaries."""
    invalid = ValueError('SCHEMA_INVALID：个人时长来源、观测值与汇总不一致')
    quality = audit.get('source_quality')
    if not isinstance(quality, dict) or 'playtime' not in quality:
        # Earlier writers emitted neither side. Never downgrade a partial new run.
        if any('playtime_quality' in row for row in rows):
            raise invalid
        return
    sources = audit.get('sources')
    if not isinstance(sources, dict) or not isinstance(audit.get('summary'), dict):
        raise invalid
    for key in PERSONAL:
        if key not in sources:
            continue
        source = sources[key]
        if not isinstance(source, dict) or source.get('state') not in ('complete', 'partial', 'unavailable', 'invalid'):
            raise invalid
        complete = source.get('state') == 'complete'
        if (source.get('status') != ('ok' if complete else 'failed')
                or not utc_timestamp(source.get('fetched_at'))
                or type(source.get('count')) is not int or not 0 <= source['count'] <= 0xffffffff
                or (complete and source.get('error_code') is not None)
                or (not complete and source['count'] != 0)):
            raise invalid
        if key == 'client_last_played_times' and audit.get('client_playtime_status') != source['status']:
            raise invalid
    retained = Counter()
    for row in rows:
        names, evidence = row.get('sources'), row.get('evidence')
        if (not isinstance(names, list) or not all(isinstance(k, str) for k in names)
                or len(names) != len(set(names)) or not isinstance(evidence, dict)
                or not isinstance(row.get('provenance'), dict)
                or not isinstance(row.get('ownership'), str) or not isinstance(row.get('app_type'), str)):
            raise invalid
        detail = playtime_detail(row)
        if ('sources' not in detail or detail['reason'] != row['playtime_quality'].get('reason')
                or detail['values'].keys() - {*PERSONAL, 'license_file'}):
            raise invalid
        for key, observed in detail['sources'].items():
            source = sources.get(key)
            present = key in names
            if source and source['state'] == 'complete':
                proof = evidence.get(key)
                if not isinstance(proof, dict) or proof.get('present') is not present:
                    raise invalid
                retained[key] += present
                if retained[key] > source['count']:
                    raise invalid
            elif present or key in evidence:
                raise invalid
            if key in detail['values']:
                fact = row['playtime_evidence'][_TOTAL]['evidence'][key]
                if not source or fact['observed_at'] != source['fetched_at']:
                    raise invalid
            if source is None:
                valid = ('not_requested',)
            elif source.get('status') != 'ok' or source.get('state') != 'complete':
                valid = ('unavailable',)
            elif not present:
                valid = ('no_record',)
            elif key not in detail['values']:
                valid = ('missing_field',) if key == 'client_last_played_times' else ('missing_field', 'null_field')
            else:
                valid = ('positive',) if detail['values'][key] else ('zero',)
            if observed not in valid or ((key in detail['values']) != (observed in ('positive', 'zero'))):
                raise invalid
    counts = _summary(rows)
    values = {'playtime_known': counts['known_zero'] + counts['known_nonzero'],
              'unknown_playtime_apps': counts['unknown'], 'playtime_historical': counts['historical']}
    if (not _same(quality['playtime'], counts)
            or any(not _same(audit['summary'].get(k), v) for k, v in values.items())):
        raise invalid
