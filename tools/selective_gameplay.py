"""Experimental selective replay. No assessment, identity, sample stratum or write path."""
if __package__:
    from . import activity_signals, gameplay_calibration as cal, play_review, play_semantics
else:
    import activity_signals
    import gameplay_calibration as cal
    import play_review
    import play_semantics


MINIMUM = 0.60
COST = 2
RATIOS = (1, 2, 4, 8)
POLICIES = ('retain', 'vote', 'selective', 'pooled', 'joint', 'confident', 'supported', 'singleton')


def signals(texts):
    if set(texts) != {'en', 'zh'}:
        raise ValueError('Paired descriptions required')
    return {lang: activity_signals.extract(texts[lang], lang) for lang in ('en', 'zh')}


def _checked(signs):
    if not isinstance(signs, dict) or signs.keys() != {'en', 'zh'}:
        raise ValueError('Missing language')
    codes = set()
    for items in signs.values():
        if (not isinstance(items, list) or any(c not in activity_signals.ACTIVITY_CODES for c in items)
                or items != sorted(set(items))):
            raise ValueError('Invalid activity evidence')
        codes.update(items)
    return codes


def _support(candidate, result, codes, cues):
    current = result['current']
    votes = result['votes'].get(candidate, 0)
    views = [(lang, name) for lang, name in cal.VIEW_KEYS if result['choices'][lang][name] == candidate]
    diverse = len({lang for lang, _ in views}) == len({name for _, name in views}) == 2
    actions = set(result['actions'])
    explicit = set()
    if codes & {'sport_play', 'race_goal'}:
        explicit.add('D')
    if 'operate' in codes:
        explicit.add('M')
    if 'role_play' in codes or {'build', 'quest_choice'} <= cues:
        explicit.add('R')
    if 'tactics' in codes:
        explicit.add('T')
    conflicts = []
    if candidate == 'D':
        if 'M' in explicit or 'M' in actions:
            conflicts.append('operating_or_managing')
        if current == 'M' and 'D' not in explicit | actions:
            conflicts.append('no_competition')
    if candidate == 'M' and 'D' in explicit:
        conflicts.append('competitive_goal')
    if candidate == 'R':
        if 'R' not in explicit:
            conflicts.append('growth_alone' if 'growth_only' in codes else 'no_role_loop')
        if 'T' in explicit and current == 'T':
            conflicts.append('unit_command')
    if current == 'R' and candidate != 'R' and 'R' in explicit:
        conflicts.append('role_loop_present')
    if votes < 2 or not diverse:
        conflicts.append('insufficient_views')
    elif votes == 2 and (candidate not in explicit | actions or current in explicit | actions):
        conflicts.append('unsupported_split')
    return dict(votes=votes, both_languages_and_encoders=diverse,
                direct=sorted(explicit), conflicts=conflicts)


def _gate(candidate, result, probs, support, ratio):
    """A switch gains one if correct and costs ratio if it displaces the true class."""
    original = result['current']
    if not result['eligible']:
        return 'protected_or_unknown'
    if not candidate:
        return 'tie'
    if candidate == original:
        return 'table_supported' if probs[candidate] >= MINIMUM else 'uncertain_table'
    if probs[candidate] < MINIMUM:
        return 'low_confidence'
    if probs[candidate] <= ratio * probs[original]:
        return 'insufficient_advantage'
    if support['conflicts']:
        return 'evidence_conflict'
    return 'accepted'


def _winner(p):
    best = max(p.values())
    return next(c for c in p if p[c] == best) if list(p.values()).count(best) == 1 else None


def decide(current, protected, evidence, signs, params):
    """Separate the forecast, the prediction set and the simulated action."""
    codes = _checked(signs)
    result = play_review.decide(current, protected, evidence)
    views = [evidence[lang][model]['scores'] for lang, model in cal.VIEW_KEYS]
    cues = {cue for lang in evidence for cue in evidence[lang]['cues']}
    x = cal.features(views, current)
    forecasts = {k: cal.probabilities(x, coef) for k, coef in
                 (('raw', (1, 0, 0)), ('temperature', params['temperature']), ('joint', params['joint']))}
    probs = forecasts['joint']
    candidate = _winner(probs)
    region = cal.prediction_set(probs, params['cutoff'])
    support = _support(candidate, result, codes, cues)
    reasons = {str(k): _gate(candidate, result, probs, support, k) for k in RATIOS}
    reason = reasons[str(COST)]
    approved = reason == 'accepted'
    active = result['eligible']
    raw = _winner(forecasts['raw'])
    labels = result['labels']
    labels['pooled'] = raw if active and raw else current
    labels['joint'] = candidate if active and candidate else current
    labels['confident'] = candidate if approved or reason == 'evidence_conflict' else current
    labels['supported'] = candidate if approved else current
    labels['singleton'] = candidate if approved and region == [candidate] else current
    action = ('locked' if not active else 'simulate' if approved else
              'keep' if reason == 'table_supported' else 'abstain')
    result.update(forecasts=forecasts, candidate=candidate, region=region, support=support,
                  signals=signs, reason=reason, action=action, reasons_by_cost=reasons)
    return result


def review_flags(result):
    if not result['eligible']:
        return []
    flags = []
    if result['action'] == 'abstain':
        flags.append('abstain')
    if result['labels']['supported'] != result['labels']['selective']:
        flags.append('change')
    if result['candidate'] != result['current'] and result['support']['conflicts']:
        flags.append('evidence')
    if result['current'] == 'R' and any(result['labels'][k] != 'R' for k in ('selective', 'supported')):
        flags.append('role_loss')
    if result['current'] != 'R' and ('R' in result['region'] or result['votes'].get('R', 0) >= 2
                                    or result['candidate'] == 'R' or result['labels']['selective'] == 'R'
                                    or 'R' in result['support']['direct']):
        flags.append('role')
    return flags


def evaluate(texts, models):
    previous = play_semantics.evaluate(texts, models)
    return {i: (previous[i], signals(row)) for i, row in texts.items()}
