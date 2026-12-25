"""ID2-3.32 exact typed span pairs and first picks. No extractor or source data required."""
from collections import Counter
from random import Random


KINDS = ('S', 'A', 'D', 'R', 'P', 'T')


def _span(span, size):
    return (type(span) is list and len(span) == 2 and all(type(i) is int for i in span)
            and 0 <= span[0] < span[1] <= size)


def _unknown(value):
    return type(value) is list and len(value) == 1 and type(value[0]) is str and value[0] == '?'


def validate_vote(vote, size, *, prediction=False):
    """Return a canonical JSON copy. Only A is symmetric. Offsets are half-open."""
    if (type(size) is not int or not 1 <= size <= 360 or type(prediction) is not bool
            or type(vote) is not dict or vote.keys() != {'pick', 'edges'}):
        raise ValueError('Expected a vote with pick and edges and a valid sentence size')
    pick, edges = vote['pick'], vote['edges']
    if pick is None or _unknown(pick):
        if prediction:
            raise ValueError('Unresolved pick prediction')
    elif not (_span(pick, size) or type(pick) is list and len(pick) == 1
              and type(pick[0]) is str and pick[0] == 'N'):
        raise ValueError('Invalid pick')
    pick = None if pick is None else pick.copy()
    if edges is None or _unknown(edges):
        if prediction:
            raise ValueError('Unresolved edge prediction')
        return dict(pick=pick, edges=None if edges is None else ['?'])
    if type(edges) is not list:
        raise ValueError('Expected an edge list')
    seen, clean = set(), []
    for edge in edges:
        if type(edge) is not list or len(edge) != 5:
            raise ValueError('Invalid edge record')
        left, kind, right = edge[:2], edge[2], edge[3:]
        if (type(kind) is not str or kind not in KINDS or not _span(left, size)
                or not _span(right, size) or left[0] < right[1] and right[0] < left[1]):
            raise ValueError('Invalid relation type or overlapping / invalid endpoints')
        pair = tuple(sorted((tuple(left), tuple(right))))
        if pair in seen:
            raise ValueError('Duplicate endpoint pair')
        seen.add(pair)
        if kind == 'A':
            left, right = pair
        clean.append([*left, kind, *right])
    return dict(pick=pick, edges=sorted(clean))


def _validate(row, methods):
    if (type(row) is not dict or not {'game', 'size', 'votes', 'predictions'} <= row.keys()
            or type(row['game']) is not int or row['game'] <= 0
            or type(row['votes']) is not list or len(row['votes']) != 2
            or type(row['predictions']) is not dict or row['predictions'].keys() != set(methods)):
        raise ValueError('Expected a game, size, two readings and predictions for all methods')
    a, b = (validate_vote(v, row['size']) for v in row['votes'])
    predictions = {m: validate_vote(row['predictions'][m], row['size'], prediction=True) for m in methods}
    return row['game'], a, b, predictions


def _status(a, b):
    if a is None or b is None:
        return 'missing' if a is b else 'single'
    if _unknown(a) or _unknown(b):
        return 'unknown'
    return 'known' if a == b else 'disagreement'


def _rate(n, d):
    return n / d if d else None


def _scores(tp, support, predicted):
    return dict(support=support, predicted=predicted, tp=tp, fp=predicted-tp, fn=support-tp,
                precision=_rate(tp, predicted), recall=_rate(tp, support), f1=_rate(2*tp, support+predicted))


def _diagnose(missed, predicted, counts):
    """Partition false negatives. A different label takes priority over direction."""
    pairs = {frozenset((e[:2], e[3:])): e[2] for e in predicted}
    endpoints = {span for pair in pairs for span in pair}
    for edge in missed:
        pair = frozenset((edge[:2], edge[3:]))
        if pair in pairs:
            counts['reversed' if pairs[pair] == edge[2] else 'wrong_type'] += 1
        else:
            counts['missing_link' if pair <= endpoints else 'missing_endpoint'] += 1


def _items(axis, value):
    if axis == 'edges':
        return set(map(tuple, value))
    return set() if value == ['N'] else {tuple(value)}


def _bootstrap(games, methods, scores, draws, seed):
    # A game is one vector of sums over all its resolved sentences. The first
    # column is reference support, followed by (2 TP, predicted) per method.
    population = [games[i] for i in sorted(games)]
    positives = sum(v[0] > 0 for v in population)
    baseline = methods[0]
    result = dict(seed=seed, draws=draws, games=len(games), positive_games=positives,
                  baseline=baseline, methods={})
    deltas = {m: [] for m in methods[1:]}
    if positives and deltas:
        rng = Random(seed)
        for _ in range(draws):
            sums = map(sum, zip(*rng.choices(population, k=len(population))))
            support = next(sums)
            if not support:
                continue
            f1 = [hits2 / (support + predicted) for hits2, predicted in zip(sums, sums, strict=True)]
            for m, value in zip(methods[1:], f1[1:], strict=True):
                deltas[m].append(value - f1[0])
    for m, values in deltas.items():
        n = len(values)
        values.sort()
        ci = [values[(n-1)//40], values[(39*n-1)//40]] if n else None
        delta = scores[m]['f1'] - scores[baseline]['f1'] if positives else None
        result['methods'][m] = dict(delta=delta, ci95=ci, valid_draws=n)
    return result


def _panel(rows, methods, axis, draws, seed):
    edges = axis == 'edges'
    games, statuses = {}, Counter()
    totals = {m: Counter() for m in methods}
    positives = support = shared_support = 0
    reference_types = Counter()
    for game, first, second, predictions in rows:
        a, b = first[axis], second[axis]
        status = _status(a, b)
        statuses[status] += 1
        truth = _items(axis, a) if status == 'known' else None
        if edges and status in ('known', 'disagreement'):
            shared = truth if truth is not None else _items(axis, a) & _items(axis, b)
            shared_support += len(shared)
        else:
            shared = set()
        if truth is not None:
            positives += bool(truth)
            support += len(truth)
            if edges:
                reference_types.update(e[2] for e in truth)
            vector = games.setdefault(game, [0] * (1 + 2*len(methods)))
            vector[0] += len(truth)
        for j, m in enumerate(methods):
            c = totals[m]
            guess = predictions[m][axis]
            predicted = _items(axis, guess)
            c['shared_hits'] += len(shared & predicted)
            if truth is None:
                c['unverified'] += len(predicted)
                continue
            hits = truth & predicted
            vector[1+2*j] += 2 * len(hits)
            vector[2+2*j] += len(predicted)
            c['predicted'] += len(predicted)
            c['hits'] += len(hits)
            if not truth and predicted:
                c['false_on_negative'] += 1
                c['false_edges_on_negative'] += len(predicted)
            if edges:
                _diagnose(truth - hits, predicted, c)
                c.update(('predicted', e[2]) for e in predicted)
                c.update(('hits', e[2]) for e in hits)
            elif truth and predicted and not hits:
                overlap = guess[0] < a[1] and a[0] < guess[1]
                c['boundary_errors' if overlap else 'different'] += 1

    scores = {}
    for m, c in totals.items():
        row = _scores(c['hits'], support, c['predicted'])
        row.update(false_on_negative=c['false_on_negative'], unverified=c['unverified'])
        if edges:
            row.update({k: c[k] for k in ('wrong_type', 'reversed', 'missing_endpoint', 'missing_link',
                                          'false_edges_on_negative', 'shared_hits')})
            row['shared_recall'] = _rate(c['shared_hits'], shared_support)
            row['by_type'] = {k: _scores(c['hits', k], reference_types[k], c['predicted', k]) for k in KINDS}
        else:
            row.update(hits=c['hits'], boundary_errors=c['boundary_errors'], different=c['different'])
        scores[m] = row
    known = statuses['known']
    result = dict(total=len(rows), known=known, positives=positives, negatives=known-positives,
                  unresolved=len(rows)-known, disagreement=statuses['disagreement'], unknown=statuses['unknown'],
                  single=statuses['single'], missing=statuses['missing'], methods=scores,
                  paired=_bootstrap(games, methods, scores, draws, seed))
    if edges:
        result['shared_support'] = shared_support
    return result


def summarize(rows, methods, draws=5000, seed=332):
    """Score edges and picks independently. Only two identical decisive readings count.

    Missing both readings, single reading, explicit uncertainty and disagreement
    partition unresolved sentences in that order. Shared-edge recall also includes
    exact intersections of two decisive but disagreeing readings. false_on_negative
    counts affected sentences, false_edges_on_negative counts their extra edges.
    Unverified counts predicted items on unresolved sentences. Undefined rates
    are None. Paired nearest-rank percentile intervals condition on positive
    reference support for all methods together. Without a positive reference
    there is no delta or interval.
    """
    if (type(rows) is not list or type(methods) not in (list, tuple) or not methods
            or any(type(m) is not str or not m.strip() for m in methods) or len(set(methods)) != len(methods)
            or type(draws) is not int or draws < 1 or type(seed) is not int):
        raise ValueError('Expected rows, ordered distinct method names, positive draws and an integer seed')
    checked = [_validate(row, methods) for row in rows]
    return {axis: _panel(checked, methods, axis, draws, seed) for axis in ('edges', 'pick')}
