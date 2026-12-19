"""Eight-class, read-only research decisions. No dependency on a conflict pair."""
import math

if __package__:
    from . import cost_risk as risk
else:
    import cost_risk as risk


CLASSES = risk.CLASSES
HEADS = ('original', 'extended', 'weighted')
SOURCES = tuple(f'{head}_{kind}' for head in HEADS for kind in ('lex', 'fp')) + ('nli',)
HYPOTHESES = {
    'A': 'The main gameplay involves physical action, melee combat, platforming or adventure exploration.',
    'S': 'The player mainly aims and shoots weapons at targets or enemies.',
    'R': 'The core gameplay is role-playing through character builds, lasting party progression or quest choices.',
    'T': 'The central activity is tactical planning, commanding units or strategic decisions.',
    'P': 'The main activity is solving puzzles or playing casual logic and matching games.',
    'M': 'The player mainly manages resources, runs a business, builds a city or simulates a job.',
    'N': 'This is mainly a visual novel, interactive story or walking simulator.',
    'D': 'The core activity is competing in a sport or driving in races.',
}


def scores(values):
    if (not isinstance(values, list) or len(values) != len(CLASSES)
            or any(type(v) not in (float, int) or not -100 <= v <= 100 or not math.isfinite(v) for v in values)):
        raise ValueError('Expected eight finite scores in ASRTPMND order')
    return dict(zip(CLASSES, values, strict=True))


def first(order):
    top = max(order.values())
    winners = [k for k in CLASSES if order[k] == top]
    return winners[0] if len(winners) == 1 else '?'


def ahead(p, label):
    """Probability mass strictly ahead of the class, keeping the whole tied group."""
    return math.fsum(v for v in p.values() if v > p[label])


def fit(development, calibration):
    seen = set()

    def parse(rows):
        result = []
        for i, y, values in rows:
            if type(i) is not int or i < 1 or i in seen or y not in CLASSES:
                raise ValueError('Unexpected training identity or reading')
            result.append((scores(values), y))
            seen.add(i)
        return result

    train = parse(development)
    beta = risk.fit_beta(train)
    valid = [(risk.probabilities(s, beta), y) for s, y in parse(calibration)]
    if not valid:
        raise ValueError('Empty calibration panel')
    return dict(beta=beta, train=len(train),
                simple=risk.quantile([1 - p[y] for p, y in valid]),
                cumulative=risk.quantile([ahead(p, y) for p, y in valid])), seen


def decide(current, protected, vectors, model):
    """The table decides eligibility. A tie may never cause a simulated edit."""
    if type(protected) is not bool or current not in (*CLASSES, '-'):
        raise ValueError('Expected protection state and current class')
    if not isinstance(vectors, dict) or set(vectors) != set(SOURCES):
        raise ValueError('Expected original, extended, weighted and NLI evidence')
    evidence = {name: scores(vectors[name]) for name in SOURCES}
    for head in HEADS:
        # Each source is stored to seven decimal places. Its two-way mean needs
        # at most eight. Do not manufacture a winner by binary addition error.
        evidence[head] = {
            c: round((evidence[head + '_lex'][c] + evidence[head + '_fp'][c]) / 2, 8)
            for c in CLASSES
        }
    choices = {k: first(v) for k, v in evidence.items()}
    winner = choices['weighted']
    probs = risk.probabilities(evidence['weighted'], model['beta'])
    ranked = sorted(CLASSES, key=probs.get, reverse=True)
    sets = dict(simple=risk.prediction_set(probs, model['simple']['q']),
                cumulative=[c for c in ranked if ahead(probs, c) <= model['cumulative']['q']])
    eligible = not protected and current in CLASSES
    labels = {'retain': current}
    labels.update({k: v if eligible and v != '?' else current for k, v in choices.items()})
    labels.update(dict.fromkeys(('cost', 'simple', 'cumulative', 'nli_agreement'), current))
    change = eligible and winner not in ('?', current)
    net = risk.utility(probs[winner], probs[current]) if change else None
    if change and net > 0:
        labels['cost'] = winner
        for key, members in sets.items():
            if members == [winner]:
                labels[key] = winner
        if choices['nli'] == winner:
            labels['nli_agreement'] = winner
    if not eligible:
        reason = 'protected' if protected else 'unknown_current'
    elif winner == '?':
        reason = 'tied'
    elif not change:
        reason = 'same'
    elif net <= 0:
        reason = 'cost'
    elif len(sets['cumulative']) > 1:
        reason = 'multiple'
    else:
        reason = 'singleton'
    return dict(current=current, eligible=eligible, protected=protected, choices=choices, labels=labels,
                probabilities=probs, sets=sets, reason=reason, utility=net, suggestion=None)
