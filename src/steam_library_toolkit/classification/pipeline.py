"""One decision path for publication, frozen-input checks and the browser editor."""
from steam_library_toolkit.classification.description_preview import available, observation
from steam_library_toolkit.classification.descriptions import RULE_VERSION, decide, is_mechanic, is_weak, perspective
from steam_library_toolkit.classification.overrides import MAIN_TO_PRIMARY
from steam_library_toolkit.classification.rules import GENRE_RULES
from steam_library_toolkit.sources.descriptions import matched


def _infer(row, tab, record, genres):
    """Only current, explicit, corroborated store evidence can replace a genre guess."""
    aid = row['appid']
    if (not available(aid, record)
            or not isinstance(genres, dict) or genres.get('state') != 'present' or not matched(aid, genres)):
        return None
    # Truncation can conceal contradictory evidence. Title and tags alone cannot
    # promote a prediction, and two weak observations do not become a strong one.
    if any(f.get('truncated') for f in record['fields'].values()):
        return None
    hits = record['hits']
    if (len(hits) != 2 or len({h['field'] for h in hits}) != 2
            or any(is_weak(h['term']) or is_mechanic(h['term']) for h in hits)):
        return None
    result = decide(tab['main_category'], hits, genres=row.get('genres'), name=row.get('name'), tags=tab['tags'])
    if (result['decision'] != 'suggest' or result['confidence'] != 'high'
            or not {'genre', 'action_genre'}.intersection(result['support'])):
        return None
    label = result['candidate']
    aliases = {g.casefold() for category, names in GENRE_RULES if category == label for g in names}
    if 'action_genre' in result['support']:
        aliases.update(('action', '动作'))
    matched_genres = sorted(aliases.intersection(g.strip().casefold() for g in row['genres']))
    reason = f"简介和长说明都指向{label}，已核对的商店类型提供旁证。原主类为{tab['main_category']}，仍可人工校正。"
    proof = {'source': 'description_rules', 'state': 'inferred', 'rule_version': RULE_VERSION,
             'previous_category': tab['main_category'], 'hits': hits, 'support': result['support'],
             'matched_genres': matched_genres,
             'perspective': perspective(hits), 'confidence': result['confidence'], 'reason': reason,
             'reference': f'https://store.steampowered.com/app/{aid}/',
             'description_source': record['source'], 'fetched_at': record['fetched_at'],
             'genre_source': genres['source'], 'genre_fetched_at': genres['fetched_at']}
    return label, proof


def classify_run(selected, rules, audit):
    """Compute both outputs together. The inference policy belongs to this run only."""
    from steam_library_toolkit.classification.tables import classify_library
    from steam_library_toolkit.classification.five import classify_one, reset_details, slogan_fallback
    from steam_library_toolkit.sources.metadata import inherit_field_evidence
    from steam_library_toolkit.sources.membership import trusted_current_membership, verified_membership_row

    table = classify_library(selected, rules)
    policy = audit.get('description_policy')
    # Respect already frozen file corrections. Browser confirmations in an
    # inference run use the same table-level reset as the original inference.
    edits = audit.get('browser_rules', {}).get('apps', {}) if policy else {}
    five = [{**classify_one(row, rules, compare_table_category=str(row['appid']) in edits),
             'run_id': row['run_id']} for row in selected]
    if policy is None:
        return table, five
    if (policy != RULE_VERSION or not trusted_current_membership(audit)
            or audit.get('status') not in ('ok', 'degraded')
            or any(not verified_membership_row(row, audit) for row in selected)):
        raise ValueError('DESCRIPTION_POLICY_INVALID')
    meta = audit.get('metadata') or {}
    effective = inherit_field_evidence(selected, meta)
    for row, tab, game in zip(selected, table, five, strict=True):
        key = str(row['appid'])
        if ('main_category' in rules.get(key, {})
                or game['classification_evidence']['fields']['primary']['source'] == 'known_name'):
            continue
        result = _infer(row, tab, observation(meta, row['appid']), effective.get(key, {}).get('genres'))
        if not result:
            continue
        label, proof = result
        tab['main_category'] = label
        tab['classification_evidence'].update(source='description_rules', state='inferred')
        tab['classification_evidence'].pop('matched_genres', None)
        tab['classification_evidence']['fields']['main_category'] = proof
        game['classification_evidence']['source'] = 'description_rules'
        fields = game['classification_evidence']['fields']
        fields['primary'] = proof
        # Strategy and simulation share a picker label. Even then an old
        # subcategory or slogan need not describe the new table category.
        primary = MAIN_TO_PRIMARY[label]
        analysis = game['analysis']
        reset_details(analysis, fields)
        analysis.update(primary=primary, slogan=slogan_fallback(game['name'], primary))
        fields['slogan'] = {'source': 'template', 'state': 'generated'}
    return table, five
