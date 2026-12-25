"""Read-only contrasts for inspecting RPG alternatives. No rating or identity inputs."""
if __package__:
    from . import action_evidence
else:
    import action_evidence


CATEGORIES = dict(zip('ASRTPMND', (
    '动作/冒险', '射击', 'RPG', '策略', '休闲/益智', '模拟经营', '独立/其他', '体育/竞速',
), strict=True))


def expand(previous, signals, genres):
    """Append style cues and Adventure, preserving the entire original ordering."""
    action_evidence.validate(signals)
    evidence = {label: list(items) for label, items in previous['evidence'].items()}
    for lang in ('en', 'zh'):
        for item in signals[lang]:
            if item['cue'] in ('action_style', 'shooter_style'):
                evidence.setdefault(item['category'], []).append({
                    'source': 'style', 'language': lang, 'field': item['field'], 'cue': item['cue'],
                })
    if 'Adventure' in genres:
        evidence.setdefault(CATEGORIES['A'], []).append({'source': 'genre_hint', 'value': 'Adventure'})
    ordered = list(evidence)
    return {**previous, 'evidence': evidence, 'visible': ordered[:3], 'remaining': ordered[3:]}


def decode(code):
    """A missing model or a tied ranking is encoded as null. Never break a tie by order."""
    if code is None:
        return []
    if not isinstance(code, str) or len(code) != len(CATEGORIES) or set(code) != set(CATEGORIES):
        raise ValueError('Expected a complete permutation of ASRTPMND or null')
    return [CATEGORIES[c] for c in code]


def compare(previous, ranks, *, protected=False):
    """Show counterfactuals on unchanged candidates. Only 'suggestion' is a review hint."""
    if not isinstance(ranks, dict) or set(ranks) != {'lex', 'fp', 'q8'} or type(protected) is not bool:
        raise ValueError('Expected three model rankings and an explicit boolean protection flag')
    orders = {k: decode(code) for k, code in ranks.items()}
    retained = previous['retained']
    visible = previous['visible']
    restricted = {k: next((v for v in order if v in visible), None) for k, order in orders.items()}
    # Quantized MiniLM is a diagnostic, never a third vote.
    same = restricted['lex'] if restricted['lex'] == restricted['fp'] else None
    agreed = same if same and orders['lex'][0] == orders['fp'][0] == same else None

    def explicit(label):
        return [s for s in previous['evidence'].get(label, ()) if s['source'] in ('description', 'genre')]

    support, competing = explicit(agreed), explicit(retained)
    if protected:
        reason = 'protected'
    elif not orders['lex'] or not orders['fp']:
        reason = 'missing_or_tied'
    elif not same:
        reason = 'disagree'
    elif same == retained:
        reason = 'unchanged'
    elif not agreed:
        reason = 'restricted_only'
    elif previous['reason'] != 'insufficient_activity' or retained not in visible:
        reason = 'preserve_rule'
    elif not support:
        reason = 'no_support'
    elif competing:
        reason = 'explicit_conflict'
    else:
        reason = 'review'
    suggestion = agreed if reason == 'review' else None
    return {
        'retained': retained, 'reason': reason, 'suggestion': suggestion,
        'support': support if reason in ('review', 'explicit_conflict') else [],
        'competing': competing if reason == 'explicit_conflict' else [],
        'trials': {
            'prior': retained, **{k: label or retained for k, label in restricted.items()},
            'both_visible': same or retained, 'both_global': agreed or retained,
            'guarded': agreed if reason in ('review', 'explicit_conflict') else retained,
            'conflict_free': suggestion or retained,
        },
    }
