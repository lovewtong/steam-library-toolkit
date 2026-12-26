"""Evaluate eight-class forecasts on rows with known primary labels."""
from bisect import bisect_right
from math import fsum, isclose, isfinite, log, sqrt
from statistics import NormalDist


LABELS = tuple('ASRTPMND')
THRESHOLDS = (0.0, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 0.95, 1.0)
NLL_FLOOR = 1e-15
_EDGES = tuple(i / 10 for i in range(1, 10))
_Z = NormalDist().inv_cdf(0.975)


def wilson(errors, n):
    """Two-sided 95% Wilson score interval for an error proportion, or None."""
    if type(errors) is not int or type(n) is not int or not 0 <= errors <= n:
        raise ValueError('Expected integer counts with 0 <= errors <= n')
    if not n:
        return None
    rate = errors / n
    adjustment = _Z ** 2 / n
    center = rate + adjustment / 2
    half = _Z * sqrt((rate * (1 - rate) + adjustment / 4) / n)
    return [
        (center - half) / (1 + adjustment) if errors else 0.0,
        (center + half) / (1 + adjustment) if errors < n else 1.0,
    ]


def _validated(row):
    if not isinstance(row, (tuple, list)) or len(row) != 2:
        raise ValueError('Expected a (probabilities, truth) pair')
    probabilities, truth = row
    if truth not in LABELS:
        raise ValueError('Unknown primary label')
    if not isinstance(probabilities, dict) or probabilities.keys() != set(LABELS):
        raise ValueError('Expected exactly eight primary probabilities')
    if any(type(p) not in (float, int) or not 0 <= p <= 1 or not isfinite(p)
           for p in probabilities.values()):
        raise ValueError('Probabilities must be finite numbers in [0, 1]')
    if not isclose(fsum(probabilities.values()), 1.0, rel_tol=0, abs_tol=1e-9):
        raise ValueError('Probabilities must sum to one')
    return probabilities, truth


def calibration(rows):
    """Score (probabilities, truth) pairs. All undefined means/rates are None.

    Brier sums squared errors over classes before averaging over rows. Only
    natural-log loss floors the true-class probability at 1e-15. Top-label
    ties follow LABELS order. ECE bins are left-closed, with 1 in the last
    bin. Selective risk counts errors among rows at or above each threshold.
    """
    if not isinstance(rows, (list, tuple)):
        raise ValueError('Expected a sequence of forecast pairs')
    n = len(rows)
    brier, nll = [], []
    confidences = [[] for _ in range(10)]
    correct = [0] * 10
    curve = [dict(threshold=t, accepted=0, hits=0) for t in THRESHOLDS]
    for row in rows:
        probabilities, truth = _validated(row)
        brier.append(fsum((p - (label == truth)) ** 2 for label, p in probabilities.items()))
        nll.append(-log(max(probabilities[truth], NLL_FLOOR)))
        prediction = max(LABELS, key=probabilities.get)
        confidence = probabilities[prediction]
        hit = prediction == truth
        index = bisect_right(_EDGES, confidence)
        confidences[index].append(confidence)
        correct[index] += hit
        for point in curve:
            if confidence < point['threshold']:
                break
            point['accepted'] += 1
            point['hits'] += hit

    bins, gaps = [], []
    for values, hits in zip(confidences, correct):
        count = len(values)
        total = fsum(values)
        bins.append(dict(n=count, confidence=total / count if count else None,
                         accuracy=hits / count if count else None))
        # Weight the absolute gap by bin size before dividing by cohort size.
        gaps.append(abs(total - hits))
    for point in curve:
        accepted = point['accepted']
        point['coverage'] = accepted / n if n else None
        point['risk'] = (accepted - point['hits']) / accepted if accepted else None
    return {
        'n': n, 'hits': sum(correct),
        'brier': fsum(brier) / n if n else None,
        'nll': fsum(nll) / n if n else None,
        'ece': fsum(gaps) / n if n else None,
        'bins': bins, 'risk_curve': curve,
    }
