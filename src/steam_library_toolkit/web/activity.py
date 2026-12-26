"""Read-only picker projection of the selected generation and its local collection history."""
import json

from steam_library_toolkit.sources.changes import evidence_notes
from steam_library_toolkit.sources.observation import utc_timestamp
from steam_library_toolkit.storage.changes import (
    Incomparable, compare_observations, pinned_pair, verified_observation,
)
from steam_library_toolkit.storage.collection import BROWSER, _local_origin
from steam_library_toolkit.storage.failures import SOURCES, latest_failure
from steam_library_toolkit.storage.recovery import recovery_hint
from steam_library_toolkit.storage.runs import local_pointer

_OPERATIONS = ('collection', *BROWSER, 'metadata_enrichment', 'classification_rebuild')
_INVALID = (OSError, ValueError, RuntimeError, KeyError, TypeError, AttributeError, OverflowError)


def _source_states(audit):
    states = {}
    for name in SOURCES:
        source = audit.get('sources', {}).get(name)
        if not isinstance(source, dict):
            continue
        state = source.get('state')
        if state not in ('complete', 'partial', 'unavailable', 'invalid', 'account_mismatch'):
            state = 'unknown'
        count = source.get('count')
        states[name] = {'state': state, 'count': count if state in ('complete', 'partial')
                        and type(count) is int and 0 <= count <= 0xffffffff else None}
    return states


def _comparison(selected):
    first, last = pinned_pair(selected)
    report = compare_observations(first, last)
    # Missing apps have no current game card. Use only the title from the verified
    # same-account history, never a free-form audit message or an arbitrary path.
    names = {row['appid']: row.get('name') for rows in (first.rows, last.rows) for row in rows}
    for change in report['changes']:
        title = names.get(change['appid'])
        change['name'] = title[:300] if isinstance(title, str) else ''
    return {'state': 'complete', 'previous_at': report['previous']['collected_at'],
            'counts': report['counts'], 'changes': report['changes'],
            'evidence_notes': list(evidence_notes(report))}


def library_activity(source, directory, data, pointer):
    """History can be unavailable without making a valid current game list unusable."""
    audit = data['steam_library.audit.json']
    operation = audit.get('operation')
    result = {'operation': operation if operation in _OPERATIONS else 'unknown',
              'saved_at': utc_timestamp(json.loads(pointer).get('committed_at')), 'collected_at': None,
              'sources': _source_states(audit),
              'app_count': len(data['steam_library.json']), 'failure': None}
    current, _ = local_pointer(source)
    output = current.with_name(current.name.removesuffix('.current.json') + '.json')
    try:
        selected = verified_observation(source, directory, data)
        origin = _local_origin(directory, audit)
        if not origin:
            raise Incomparable('original_unavailable')
        result['collected_at'] = utc_timestamp(audit['collection_baseline']['generated_at'])
        try:
            result['failure'] = latest_failure(output, audit, origin)
            if result['failure']:
                result['failure_hint'] = recovery_hint(result['failure'])
        except _INVALID:
            # Local diagnostics are optional and never confer membership.
            pass
        result['comparison'] = _comparison(selected)
    except _INVALID as exc:
        reason = str(exc) if isinstance(exc, Incomparable) else 'history_unverified'
        result['comparison'] = {'state': 'unavailable', 'reason': reason, 'counts': None, 'changes': []}
    if audit.get('collection_baseline') and local_pointer(source)[0].read_bytes() != pointer:
        raise ValueError('GENERATION_MISMATCH')
    return result
