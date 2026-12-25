"""Offline experiment only. Estimate how often proposed primary labels match a reference."""
from dataclasses import dataclass
from math import exp, log, sumprod

from steam_library_toolkit.classification import tag_preview

if __package__:
    from . import benchmark_tag_holdout as holdout
else:
    import benchmark_tag_holdout as holdout


FEATURES = ('intercept', 'table', 'description', 'tag', 'rank_strength', 'mixed_tags')


@dataclass(frozen=True)
class Evidence:
    table: str
    description: dict
    v2: dict
    first: str | None
    candidates: dict[str, tuple]
    eligible: bool


def extract(genres, tags, hits):
    """One candidate per category, no AppID, label, title or class-specific coefficient."""
    table, previews = holdout._predictions(genres, tags, hits, version=tag_preview.RULE_VERSION)
    desc, v2 = previews['description'], previews['combined5']
    suggested = table if desc['decision'] == 'unchanged' else desc['candidate']
    ranks = {}
    for match in tag_preview.match_tags(tags):
        ranks.setdefault(match['category'], match['rank'])
    mixed = len(ranks) > 1
    candidates = {}
    for label in (table, suggested, *ranks):
        if label is not None:
            candidates[label] = (1., float(label == table), float(label == suggested), float(label in ranks),
                                 (5 - ranks.get(label, 5)) / 4, float(mixed))
    eligible = (mixed and v2['decision'] == 'conflict'
                and desc['decision'] in ('suggest', 'unchanged', 'no_signal'))
    return Evidence(table, desc, v2, next(iter(ranks), None), candidates, eligible)


def sigmoid(z):
    e = exp(-abs(z))
    return 1 / (1 + e) if z >= 0 else e / (1 + e)


def _logistic(rows):
    """Minimize weighted logistic loss + half the squared norm of the slopes."""
    x, _, importance = zip(*rows)
    columns = tuple(zip(*x, strict=True))
    # Upper bound on the Hessian norm, including the unit ridge penalty.
    step = 1 / (1 + sum(w * sumprod(v, v) for w, v in zip(importance, x)) / 4)
    beta = [0.] * len(columns)
    for _ in range(5000):
        residual = [w * (sigmoid(sumprod(beta, v)) - label) for v, label, w in rows]
        grad = [sumprod(col, residual) + (beta[j] if j else 0.) for j, col in enumerate(columns)]
        if max(map(abs, grad)) < 1e-7:
            return tuple(beta)
        beta = [coef - step * g for coef, g in zip(beta, grad)]
    raise ValueError('Evidence fit did not converge')


def fit_weights(games):
    """One unit of loss weight per game, including games whose candidates all miss."""
    samples = [(features, int(label == truth), 1 / len(case.candidates))
               for case, truth in games for label, features in case.candidates.items()]
    if len({row[1] for row in samples}) != 2:
        raise ValueError('Both matching and incorrect candidates are required')
    return _logistic(samples)


def propose(case, weights):
    """Return a unique challenger to the table on eligible conflicts, else abstain."""
    if not case.eligible:
        return None
    scores = sorted(((sumprod(weights, x), label) for label, x in case.candidates.items()), reverse=True)
    best, label = scores[0]
    if label == case.table or best - scores[1][0] <= 1e-9:
        return None
    return label, best


def calibrate(proposals):
    """Map the winning logit to the probability of matching the reference."""
    if not proposals:
        raise ValueError('No out-of-fold proposals')
    rate = (1 + sum(y for _, y in proposals)) / (2 + len(proposals))
    if len({y for _, y in proposals}) == 2:
        intercept, slope = _logistic([((1., score), y, 1.) for score, y in proposals])
        if slope > 0:
            return (intercept, slope), rate
    # A constant estimate is safer than reversing the ranking on sparse evidence.
    return (log(rate / (1 - rate)), 0.), rate


def fit(groups):
    """Every calibration prediction comes from a fit excluding its whole search window."""
    if len(groups) < 2:
        raise ValueError('Need at least two development windows')
    proposals = []
    for held in sorted(groups):
        train = [game for window, games in groups.items() if window != held for game in games]
        weights = fit_weights(train)
        for case, truth in groups[held]:
            choice = propose(case, weights)
            if choice:
                label, score = choice
                proposals.append((score, int(label == truth)))
    coefficients, rate = calibrate(proposals)
    games = [game for group in groups.values() for game in group]
    return {'weights': dict(zip(FEATURES, fit_weights(games), strict=True)),
            'sigmoid': {'intercept': coefficients[0], 'slope': coefficients[1]},
            'constant': rate, 'folds': len(groups), 'training_games': len(games),
            'out_of_fold_proposals': len(proposals), 'out_of_fold_matches': sum(y for _, y in proposals)}
