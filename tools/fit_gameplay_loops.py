"""Rebuild the two fixed RPG probes from earlier assessments and binary flags."""
from collections import Counter

if __package__:
    from . import gameplay_loops as model
else:
    import gameplay_loops as model


def target(mark, j):
    main, presence = mark[j], mark[j + 2]
    if '?' in (main, presence):
        return None
    if main == 'R' and presence == 'N':
        raise ValueError('Inconsistent RPG assessment')
    if presence == 'N':
        return 'N'
    return 'C' if main == 'R' else 'S'


def _fit(training, keys):
    # Aggregate identical vectors, preserving the counts of all three labels.
    keys = ('bias', *keys)
    data = Counter((tuple(j for j, k in enumerate(keys) if not j or k in flags),
                    model.CLASSES.index(label)) for flags, label in training)
    w = [[0.] * 3 for _ in keys]
    for step in range(400):
        gradient = [[-v if j else 0. for v in row] for j, row in enumerate(w)]
        for (active, y), n in data.items():
            p = model.probabilities([sum(w[j][i] for j in active) for i in range(3)])
            residuals = [(int(i == y) - v) * n for i, v in enumerate(p)]
            for j in active:
                for i, v in enumerate(residuals):
                    gradient[j][i] += v
        for j, row in enumerate(w):
            for i in range(3):
                row[i] += .8 * gradient[j][i] / len(training)
    return {k: [round(v, 8) for v in row] for k, row in zip(keys, w)}


def fit(training):
    return dict(mechanics=_fit(training, model.BASE), loops=_fit(training, model.FEATURES))
