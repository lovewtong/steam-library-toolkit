"""Replay versioned description hits from a verified generation, with no cache or HTTP."""
from collections import Counter

from steam_library_toolkit.classification.descriptions import MAX_HITS_PER_FIELD, RULE_VERSION, decide, extract_hits
from steam_library_toolkit.classification.overrides import MAIN_TO_PRIMARY
from steam_library_toolkit.sources.descriptions import LANGUAGE, LIMITS, matched


def _valid_fields_and_hits(fields, hits):
    if not isinstance(fields, dict) or set(fields) != LIMITS.keys():
        return False
    for field in fields.values():
        if not isinstance(field, dict) or field.get('state') not in ('present', 'empty', 'missing', 'invalid'):
            return False
        if field['state'] == 'present':
            if set(field) != {'state', 'truncated'} or type(field['truncated']) is not bool:
                return False
        elif set(field) != {'state'}:
            return False
    if not isinstance(hits, list) or len(hits) > len(LIMITS) * MAX_HITS_PER_FIELD:
        return False
    seen = set()
    for hit in hits:
        if not isinstance(hit, dict):
            return False
        key, term = hit.get('field'), hit.get('term')
        if (not isinstance(key, str) or key not in fields or fields[key]['state'] != 'present'
                or not isinstance(term, str) or len(term) > 64
                or hit not in extract_hits(**{key: term})):
            return False
        pair = key, hit['category']
        if pair in seen:
            return False
        seen.add(pair)
    return True


def record_issue(appid, record, *, allow_previous=False):
    """Use the same evidence checks for offline previews and repeated enrichment."""
    if record is None:
        return 'unavailable'
    if (not isinstance(record, dict) or not matched(appid, record)
            or record.get('requested_language') != LANGUAGE or type(record.get('historical')) is not bool):
        return 'invalid'
    if (record.get('rule_version') != RULE_VERSION
            and not (allow_previous and record.get('rule_version') == 'description-v1')):
        return 'version_mismatch'
    if set(record) != {'source', 'requested_appid', 'returned_appid', 'identity_state',
                       'fetched_at', 'read_at', 'requested_language', 'rule_version',
                       'historical', 'fields', 'hits'}:
        return 'invalid'
    if not _valid_fields_and_hits(record.get('fields'), record.get('hits')):
        return 'invalid'
    return None


def preview(item, record, scope, *, tags=()):
    unavailable = {'decision': 'unavailable', 'candidate': None, 'confidence': 'none', 'hits': []}
    issue = record_issue(item['appid'], record)
    if issue:
        return {**unavailable, 'decision': issue}
    fields, hits = record.get('fields'), record.get('hits')
    evidence = {k: record[k] for k in ('source', 'requested_language', 'fetched_at', 'read_at',
                                      'identity_state', 'rule_version', 'fields')}
    evidence['reference'] = f"https://store.steampowered.com/app/{item['appid']}/"
    if record['historical']:
        return {**unavailable, **evidence, 'decision': 'historical'}
    selected = ('short_description',) if scope == 'short' else tuple(LIMITS)
    if not any(fields[k]['state'] == 'present' for k in selected):
        return {**unavailable, **evidence}
    reviewed = ('main_category' in (item['applied_override'] or {})
                or item['table']['primary_evidence'].get('state') == 'reviewed'
                or item['picker']['evidence']['fields'].get('primary', {}).get('state') == 'reviewed')
    result = decide(item['table']['main_category'], [h for h in hits if h['field'] in selected],
                    reviewed=reviewed, name=item['name'], genres=item['genres'], tags=tags)
    if result['candidate']:
        result['picker_primary'] = MAIN_TO_PRIMARY[result['candidate']]
    return {**result, **evidence}


def attach_previews(report, metadata, scope, *, tables):
    if scope not in ('short', 'full'):
        raise ValueError('REVIEW_DESCRIPTION_SCOPE_INVALID')
    records = metadata.get('description_evidence', {}) if isinstance(metadata, dict) else {}
    if not isinstance(records, dict):
        raise ValueError('REVIEW_DESCRIPTION_INVALID')
    counts = Counter()
    levels = Counter()
    for item in report['items']:
        tags = tables[item['appid']].get('tags', [])
        result = preview(item, records.get(str(item['appid'])), scope, tags=tags)
        item['description_preview'] = result
        counts[result['decision']] += 1
        if result['candidate']:
            levels[result['confidence']] += 1
    report['description_preview'] = {
        'rule_version': RULE_VERSION, 'scope': scope, 'decisions': dict(counts),
        'advisory_only': True, 'suggestion_confidence': dict(levels),
    }
