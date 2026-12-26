"""Consensus targets and binary scores for RPG roles."""
from itertools import groupby
from math import fsum, log
from operator import itemgetter
from re import fullmatch


def targets(marks):
    """Two primary labels followed by two independent RPG presence votes."""
    if not isinstance(marks, str) or not fullmatch(r'[ASRTPMND?]{2}[YN?]{2}', marks):
        raise ValueError('Expected two primary labels and two RPG presence votes')
    a, b = marks[:2]
    main = int(a == 'R') if a == b and a != '?' else None
    any_role = {'YY': 1, 'NN': 0}.get(marks[2:])
    secondary = any_role if main == 0 else (0 if main == 1 else None)
    return dict(main=main, secondary=secondary, any_role=any_role)


def _average_precision(known, positives):
    """Advance recall once per distinct probability, including all ties."""
    if not positives:
        return None
    hits = seen = 0
    contributions = []
    for _, group in groupby(sorted(known, reverse=True), key=itemgetter(0)):
        previous = hits
        for _, truth in group:
            seen += 1
            hits += truth
        contributions.append((hits - previous) * hits / seen)
    return fsum(contributions) / positives


def binary(pairs):
    """Skip unknown truths. Only natural-log loss floors probabilities at 1e-15."""
    if not isinstance(pairs, (list, tuple)):
        raise ValueError('Expected a sequence of forecast pairs')
    known = []
    for pair in pairs:
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            raise ValueError('Expected a (probability, truth) pair')
        p, truth = pair
        if type(p) not in (int, float) or not 0 <= p <= 1:
            raise ValueError('Probability must be a finite number in [0, 1]')
        if truth is None:
            continue
        if type(truth) is not int or truth not in (0, 1):
            raise ValueError('Expected truth 0, 1 or None')
        known.append((p, truth))

    n = len(known)
    positives = sum(y for _, y in known)
    tp = sum(y for p, y in known if p >= .5)
    fp = sum(1 - y for p, y in known if p >= .5)
    return {
        'n': n, 'unknown': len(pairs) - n, 'positives': positives,
        'brier': fsum((p - y) ** 2 for p, y in known) / n if n else None,
        'nll': fsum(-log(max(p if y else 1 - p, 1e-15)) for p, y in known) / n if n else None,
        'average_precision': _average_precision(known, positives),
        'tp': tp, 'fp': fp, 'fn': positives - tp, 'tn': n - positives - fp,
        'precision': tp / (tp + fp) if tp + fp else None,
        'recall': tp / positives if positives else None,
    }
