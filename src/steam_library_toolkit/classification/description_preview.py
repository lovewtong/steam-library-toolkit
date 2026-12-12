"""Replay versioned description hits from a verified generation, with no cache or HTTP."""
from collections import Counter

from steam_library_toolkit.classification.descriptions import (
    MAX_HITS_PER_FIELD, RULE_VERSION, broad_only, decide, extract_hits, perspective, is_mechanic, is_weak,
)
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
            and not (allow_previous and record.get('rule_version') in ('description-v1', 'description-v2'))):
        return 'version_mismatch'
    if set(record) != {'source', 'requested_appid', 'returned_appid', 'identity_state',
                       'fetched_at', 'read_at', 'requested_language', 'rule_version',
                       'historical', 'fields', 'hits'}:
        return 'invalid'
    if not _valid_fields_and_hits(record.get('fields'), record.get('hits')):
        return 'invalid'
    return None


def observation(metadata, appid):
    """Treat a later failed refresh consistently across inference, review and display."""
    if not isinstance(metadata, dict):
        return None
    records, failures = metadata.get('description_evidence', {}), metadata.get('description_failures', {})
    if not isinstance(records, dict) or not isinstance(failures, dict):
        raise ValueError('REVIEW_DESCRIPTION_INVALID')
    key = str(appid)
    record = records.get(key)
    if key in failures and isinstance(record, dict):
        fetched, failed = record.get('fetched_at'), failures[key]
        if (type(fetched) not in (int, float) or type(failed) not in (int, float)
                or not 0 < failed < fetched):
            return {**record, 'historical': True}
    return record


def available(appid, record):
    return (not record_issue(appid, record) and not record['historical']
            and any(field['state'] == 'present' for field in record['fields'].values()))


def _preview(item, record, scope, *, tags=()):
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


_REASONS = {
    'invalid': '描述与应用身份或保存的证据不一致，暂不使用。',
    'version_mismatch': '描述规则版本不同。请先用 enrich --descriptions-only 另存新库。',
    'historical': '最近一次更新失败，旧描述只留作历史记录。',
    'unavailable': '没有可用的商店描述。',
    'no_signal': '未找到明确的玩法词或操作组合，保持原类。',
    'reviewed': '已有主类校正，描述不会覆盖它。',
    'conflict': '描述同时指向多个主类，需要核对游戏的主要玩法。',
    'guarded': '缺少足够的简介或类型旁证，不建议改类。',
    'unchanged': '描述与当前表格主类一致，仍可人工复核。',
}


def preview(item, record, scope, *, tags=()):
    result = _preview(item, record, scope, tags=tags)
    hits = result['hits']
    decision = result['decision']
    if decision != 'suggest':
        reason = _REASONS[decision]
    elif any(is_mechanic(h['term']) for h in hits):
        reason = '同一句描述出现一组相关操作，仅作为玩法线索，请核对是否属于核心玩法。'
    elif broad_only(hits) or any(is_weak(h['term']) for h in hits):
        reason = '描述含有歧义的简称或宽泛词语，请结合上下文核对。'
    elif result['candidate'] == '射击' and item['table']['main_category'] != '动作/冒险':
        reason = '动作类型只能支持射击玩法，无法确定它比当前主类更重要。'
    elif result['confidence'] == 'high':
        reason = '简介和长说明都明确指向同一主类，且有类型或标题旁证。'
    elif result['confidence'] == 'low':
        reason = '只有长说明提到该类型，其他字段提供了旁证。'
    else:
        reason = '简介中有明确的类型词，仍需核实是否代表主要玩法。'
    return {**result, 'reason': reason, 'perspective': perspective(hits)}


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
        result = preview(item, observation(metadata, item['appid']), scope, tags=tags)
        item['description_preview'] = result
        counts[result['decision']] += 1
        if result['candidate']:
            levels[result['confidence']] += 1
    report['description_preview'] = {
        'rule_version': RULE_VERSION, 'scope': scope, 'decisions': dict(counts),
        'advisory_only': True, 'suggestion_confidence': dict(levels),
    }
