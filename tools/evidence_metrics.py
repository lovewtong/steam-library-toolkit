"""Evaluate one directed, typed edge per snippet. No reference merging across languages."""
from collections import Counter
from random import Random

METHODS = ('trace', 'lexicon', 'patterns')


def overlap(left, right):
    return left[0] < right[1] and right[0] < left[1]


def validate(edge, size, rating=False):
    if not isinstance(edge, list) or not edge:
        raise ValueError('Missing edge')
    if edge == ['N'] or (rating and edge == ['?']):
        return
    if len(edge) != 3 or edge[0] not in ('G', 'R'):
        raise ValueError('Invalid edge type')
    for span in edge[1:]:
        if (not isinstance(span, list) or len(span) != 2 or any(type(i) is not int for i in span)
                or not 0 <= span[0] < span[1] <= size):
            raise ValueError('Invalid half-open interval')
    if overlap(edge[1], edge[2]):
        raise ValueError('Source and target intersect')


def agrees(a, b):
    return a[0] == b[0] and all(overlap(x, y) for x, y in zip(a[1:], b[1:], strict=True))


def assess(row, ratings, methods=METHODS):
    if not isinstance(ratings, list) or len(ratings) != 2:
        raise ValueError('Expected two blind readings')
    for r in ratings:
        validate(r, row['size'], rating=True)
    a, b = ratings
    resolved = a[0] != '?' and agrees(a, b)
    hits = {}
    for m in methods:
        edge = row[m]
        validate(edge, row['size'])
        hits[m] = resolved and agrees(edge, a) and agrees(edge, b)
    return dict(row, truth=a[0] if resolved else None, hits=hits)


def _ratio(a, b):
    return a / b if b else None


def summarize(rows, methods=METHODS):
    known = [r for r in rows if r['truth']]
    counts = Counter(r['truth'] for r in known)
    support = counts['G'] + counts['R']
    output = {}
    for m in methods:
        detected = [r for r in known if r[m][0] != 'N']
        tp = sum(r['hits'][m] for r in detected)
        fp = sum(r['truth'] == 'N' for r in detected)
        mismatch = len(detected) - tp - fp
        output[m] = dict(predicted=len(detected), hits=tp, false_on_negative=fp,
                          wrong_edge=mismatch, missed=support-tp, precision=_ratio(tp, len(detected)),
                          recall=_ratio(tp, support), f1=_ratio(2*tp, support + len(detected)),
                          unverified=sum(not r['truth'] and r[m][0] != 'N' for r in rows),
                          by_type={k: sum(r['truth'] == k and r['hits'][m] for r in detected) for k in 'GR'})
    return dict(total=len(rows), unresolved=len(rows)-len(known), counts=dict(counts), positives=support,
                methods=output)


def paired(rows, method, draws=5000, baseline='trace'):
    if type(draws) is not int or draws < 1:
        raise ValueError('Invalid draws')
    games = {}
    for row in rows:
        if not row['truth']:
            continue
        vector = games.setdefault(row['id'], [0, 0, 0, 0])
        for j, m in enumerate((baseline, method)):
            predicted = row[m][0] != 'N'
            vector[2*j] += 2 * int(predicted and row['hits'][m])
            vector[2*j+1] += int(predicted) + int(row['truth'] != 'N')

    def delta(sample):
        a, b, c, d = map(sum, zip(*sample))
        return (c/d if d else 0.) - (a/b if b else 0.)

    stats = dict(seed=324, games=len(games), draws=draws, delta=None, ci95=None)
    if any(r['truth'] in ('G', 'R') for r in rows):
        pop = [games[i] for i in sorted(games)]
        rng = Random(324)
        dist = sorted(delta(rng.choices(pop, k=len(pop))) for _ in range(draws))
        stats.update(delta=delta(pop), ci95=[dist[(draws-1)//40], dist[(39*draws-1)//40]])
    return stats


def report(rows, contrasts, draws=5000):
    overall = summarize(rows)
    languages = {l: summarize([r for r in rows if r['lang'] == l]) for l in ('en', 'zh')}
    families = {g: summarize([r for r in rows if r['group'] == g]) for g in sorted({r['group'] for r in rows})}
    positive_games = len({r['id'] for r in rows if r['truth'] in ('G', 'R')})
    gates, results = {}, {}
    for m, benchmark in [('lexicon', 'contrast'), ('patterns', 'replica')]:
        synth = contrasts[benchmark][m]
        stats = paired(rows, m, draws)
        results[m] = stats
        gates[m] = dict(support=overall['positives'] >= 24 and positive_games >= 18 and
                        min(overall['counts'].get(k, 0) for k in 'GR') >= 6,
                        precision=(overall['methods'][m]['precision'] or 0.) >= .8,
                        languages=all(x['methods'][m]['predicted'] >= 5 and
                                      x['methods'][m]['precision'] >= .7 for x in languages.values()),
                        lower_bound=bool(stats['ci95'] and stats['ci95'][0] > 0),
                        contrast=synth['complete'] >= .8 * synth['total'] and synth['negative_hits'] <= 2)
    return dict(overall=overall, languages=languages, families=families, positive_games=positive_games,
                contrasts=contrasts, paired=results, gates=gates, production_enabled=False)
