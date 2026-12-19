"""Offline experiment. Cost-sensitive decisions and set predictions, never automatic edits."""
import hashlib
import math
import re
import unicodedata
from functools import lru_cache

if __package__:
    from . import benchmark_multi as previous
else:
    import benchmark_multi as previous


multi = previous.multi
CLASSES = multi.CLASSES
LOSS = 3
WRONG = 0.25
EDIT = 0.05
REVIEW = 0.20
_ROLE = {
    'identity': r'(?:take (?:on )?the role of|play as|step into the shoes of|assume the role of)\b',
    'outcome': (r'(?:choices?|decisions?|actions?|dialogue options?)\b.{0,36}\b'
                r'(?:shape|affect|influence|alter|determine|change|impact|unlock)s?\b.{0,42}\b'
                r'(?:story|plot|quests?|relationships?|endings?|narrative|destin(?:y|ies)|fate|outcomes?)s?\b'),
    'alternative': (r'(?:(?:talk|negotiate|persuade|bribe|diplomacy|dialogue|peacefully|stealth)\b'
                    r'.{0,50}\b(?:or|instead of|rather than)\b.{0,28}\b'
                    r'(?:(?:fight|kill|shoot|attack)(?:ing)?|violence|force|combat)'
                    r'|(?:fight|shoot|combat|attack|violence|force)\b.{0,48}\bor\b.{0,27}\b'
                    r'(?:talk|negotiate|persuade|bribe|diplomacy|dialogue|peacefully))\b'),
    'peaceful': (r'(?:complete|finish|resolve|solve|beat)\b.{0,44}\bwithout (?:ever )?'
                 r'(?:fighting|killing|violence|combat|firing a shot)\b'),
}
_OTHER_ACTOR = re.compile(r'\b(?:npcs?|enemies|the enemy|other players?|opponents?)'
                          r"(?:['’]s|['’])? (?:can |will )?(?:choices?|decisions?|actions?|"
                          r'negotiates?|talks?|fights?|persuades?|shoots?|attacks?|chooses?|decides?)\b')
_PATTERNS = {k: re.compile(r'\b' + v) for k, v in _ROLE.items()}


def other_actor(clause):
    return bool(multi.rpg_guard._OTHER.search(clause) or _OTHER_ACTOR.search(clause))


def role_cues(body):
    """English text only. Identity or isolated dialogue never proves an RPG."""
    if not isinstance(body, dict) or body.keys() - {'short_description', 'about_the_game'}:
        raise ValueError('Expected only store descriptions')
    found = set()
    for _, part in multi.model.text.fragments(**body):
        for clause in re.split(r'[.!?;\n]|,\s+(?=(?:you|your|the player)\b)|\b(?:but|however|whereas)\b',
                               unicodedata.normalize('NFKC', part).lower()):
            clause = ' '.join(clause.split())
            if other_actor(clause):
                continue
            for key, pattern in _PATTERNS.items():
                scope = clause
                if key == 'alternative':
                    scope = scope.replace('instead of', '')
                if key == 'peaceful':
                    scope = scope.replace('without ', '')
                if pattern.search(clause) and not multi.rpg_guard._CONTEXT.search(scope):
                    found.add(key)
    return [k for k in _ROLE if k in found]


def probabilities(scores, beta):
    if set(scores) != set(CLASSES) or not all(math.isfinite(v) for v in scores.values()):
        raise ValueError('Expected eight finite scores')
    if not math.isfinite(beta) or beta <= 0:
        raise ValueError('Invalid inverse temperature')
    top = max(scores.values())
    masses = {k: math.exp((scores[k] - top) * beta) for k in CLASSES}
    total = math.fsum(masses.values())
    return {k: v / total for k, v in masses.items()}


def fit_beta(records):
    """Minimize multiclass log loss by bisection on its derivative in inverse temperature."""
    if not records or any(y not in CLASSES for _, y in records):
        raise ValueError('Missing development readings')
    low, high = 0.05, 20.0
    for _ in range(50):
        beta = (low + high) / 2
        slope = math.fsum(math.fsum(p * (scores[k] - scores[y])
                                    for k, p in probabilities(scores, beta).items())
                          for scores, y in records)
        if slope > 0:
            high = beta
        else:
            low = beta
    return round((low + high) / 2, 10)


def cross_scores(data):
    order = sorted(data, key=lambda i: hashlib.sha256(f'id2-37-fold:{i}'.encode()).digest())
    scores = {}
    for fold in range(5):
        weights = multi.fit([data[i] for j, i in enumerate(order) if j % 5 != fold])
        for i in order[fold::5]:
            item, y = data[i]
            scores[i] = multi.scores(item, weights), y
    return scores


def quantile(values):
    """90% split conformal order statistic with conservative ties and small-sample fallback."""
    if any(not 0 <= v <= 1 for v in values):
        raise ValueError('Invalid nonconformity')
    n = len(values)
    order = (9 * (n + 1) + 9) // 10
    return dict(n=n, order=order, q=sorted(values)[order - 1] if order <= n else 1.0)


def prediction_set(probs, q):
    return [k for k in sorted(CLASSES, key=probs.get, reverse=True) if 1 - probs[k] <= q]


@lru_cache(maxsize=1)
def fit():
    data, seen = previous.development()
    trained, _ = previous.fit()
    panel = previous.predict()
    readings = previous.assess(panel)
    models = {}
    for mode in previous.MODES:
        beta = fit_beta(list(cross_scores(data[mode]).values()))
        values = []
        for i, row in panel.items():
            a, b = readings[i]
            result = row['results'][mode]
            if not row['related'] and result['eligible'] and a == b and a != '?':
                values.append(1 - probabilities(result['scores'], beta)[a])
        models[mode] = dict(ranker=trained[mode], beta=beta, calibration=quantile(values))
    return models, seen | set(panel)


def utility(p_new, p_current, loss=LOSS):
    return p_new - loss * p_current - WRONG * (1 - p_new - p_current) - EDIT


def decide(item, cues, model):
    if not isinstance(cues, list) or cues != [k for k in _ROLE if k in cues]:
        raise ValueError('Unknown or repeated role evidence')
    result = multi.choose(item, model['ranker'])
    current = result['current']
    labels = result['labels']
    winner = labels['expanded']
    probs = probabilities(result['scores'], model['beta'])
    plausible = prediction_set(probs, model['calibration']['q'])
    active = result['eligible']
    for loss in (1, 3, 5):
        labels[f'cost{loss}'] = (winner if winner != current and
                                 utility(probs[winner], probs[current], loss) > 0 else current)
    if item['ranks']:
        for name, order in item['ranks'].items():
            labels[name] = order[0] if active else current
    labels.update(screened=current, semantic=current, singleton=current)
    if not active or result['gap'] == 0 or winner == current:
        reason = result['reason']
    elif labels['cost3'] == current:
        reason = 'expected_cost'
    elif current == 'R' and (item['auto'] or item['route'] or item['conflict']):
        reason = 'competing_evidence'
    elif winner == 'R' and not item['route']:
        reason = 'unverified_rpg'
    elif winner == result['third'] and winner not in item['direct']:
        reason = 'indirect_third'
    else:
        labels['screened'] = winner
        if current == 'R' and set(cues) - {'identity'}:
            reason = 'role_choices'
        else:
            labels['semantic'] = winner
            if plausible == [winner]:
                labels['singleton'] = winner
                reason = 'single_supported'
            else:
                reason = 'uncertain_set'
    # Surface contested third winners even when a screen rejects the edit.
    third = active and winner == result['third']
    review = active and (third or result['gap'] == 0 or any(v != current for v in labels.values()))
    return dict(result, reason=reason, cues=cues, probabilities=probs, plausible=plausible,
                third_winner=third, review=review, third_ties=previous.third_ties(result),
                utility=utility(probs[winner], probs[current]) if winner != current else None)


def inspect_local(entry):
    item = multi.inspect_local(entry, previous.prior.fit()[0], previous.guard.model.fit_cutoffs())
    cues = role_cues({k: entry[k] for k in ('short_description', 'about_the_game') if k in entry})
    mode = 'combined' if item['ranks'] else 'profile'
    model = fit()[0][mode]
    return dict(mode=mode, sources=item, beta=model['beta'], calibration=model['calibration'],
                **decide(item, cues, model))
