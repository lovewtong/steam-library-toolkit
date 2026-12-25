"""Paired diagnostics for mechanism evidence. Decisions and reference labels stay separate."""
from collections import Counter
from itertools import product
from math import fsum, sqrt
from random import Random

CLASSES = 'CSN'
LANGS = ('en', 'zh')
MODELS = {'en': ('mini', 'e5', 'nli'), 'zh': ('mini', 'e5')}
RULES = ('scope', 'surface', 'relation')
METHODS = (*RULES, 'mini', 'e5', 'nli', 'mini_adjusted', 'e5_adjusted', 'nli_adjusted')


def reference(pair):
    if not isinstance(pair, str) or len(pair) != 2 or any(v not in 'CSN?' for v in pair):
        raise ValueError('Two independent readings required')
    return pair[0] if pair[0] == pair[1] != '?' else None


def _differences(scores):
    return scores[0] - scores[1], scores[2] - scores[1]


def fit(examples):
    """Nearest centroid on two score contrasts. Estimate all scales on development only."""
    groups = {c: [] for c in CLASSES}
    for scores, truth in examples:
        if truth is not None:
            groups[truth].append(_differences(scores))
    if not all(groups.values()):
        raise ValueError('Missing calibration class')
    rows = [row for group in groups.values() for row in group]
    means = {k: [fsum(column)/len(values) for column in zip(*values)] for k, values in groups.items()}
    scales = []
    for column in zip(*rows):
        center = fsum(column)/len(column)
        scales.append(max(1e-8, sqrt(fsum((v-center)**2 for v in column)/len(column))))
    return dict(means=means, scales=scales)


def adjusted(scores, params):
    x = _differences(scores)
    return min(CLASSES, key=lambda c: sum(((x[j] - params['means'][c][j])/scale)**2
                                          for j, scale in enumerate(params['scales'])))


def _rate(n, d):
    return n / d if d else None


def _one(rows, method):
    table = {k: dict.fromkeys(CLASSES, 0) for k in CLASSES}
    for row in rows:
        table[row['truth']][row[method]] += 1
    scores = {}
    for c in CLASSES:
        tp = table[c][c]
        n = sum(table[c].values())
        predicted = sum(t[c] for t in table.values())
        scores[c] = dict(support=n, tp=tp, fp=predicted-tp, fn=n-tp, precision=_rate(tp, predicted),
                         recall=_rate(tp, n), f1=_rate(2*tp, n+predicted))
    present = [item['f1'] for item in scores.values() if item['support']]
    return dict(n=len(rows), classes=scores, table=table, macro=_rate(fsum(present), len(present)),
                correct=sum(s['tp'] for s in scores.values()))


def summary(rows, methods=RULES):
    """All methods in a comparison use the very same channels."""
    known = [r for r in rows if r['truth']]
    if any(m not in r or r[m] not in tuple(CLASSES) for r in rows for m in methods):
        raise ValueError('Incompatible methods or missing predictions')
    return dict(total=len(rows), unresolved=len(rows)-len(known),
                methods={m: _one(known, m) for m in methods})


def paired(rows, draws=5000):
    if type(draws) is not int or draws < 1:
        raise ValueError('Invalid draw count')
    games = {}
    positives = set()
    for row in rows:
        y = row['truth']
        if not y:
            continue
        vec = games.setdefault(row['id'], [0]*4)
        if y == 'S':
            positives.add(row['id'])
        for j, method in enumerate(('scope', 'relation')):
            vec[2*j] += 2*(row[method] == y == 'S')
            vec[2*j+1] += (row[method] == 'S') + (y == 'S')

    def delta(sample):
        tp0, n0, tp1, n1 = map(sum, zip(*sample))
        return (tp1/n1 if n1 else 0.) - (tp0/n0 if n0 else 0.)

    result = dict(seed=323, draws=draws, games=len(games), positive_games=len(positives),
                  delta=None, ci95=None)
    if positives:
        pop = [games[i] for i in sorted(games)]
        rng = Random(323)
        values = sorted(delta(rng.choices(pop, k=len(pop))) for _ in range(draws))
        result.update(delta=delta(pop), ci95=[values[(draws-1)//40], values[(39*draws-1)//40]],
                      zero_draws=values.count(0.))
    return result


def sensitivity(rows):
    """Post-hoc extremes, not confidence bounds. S F1 only needs S versus other."""
    counts = Counter()
    known = [0, 0, 0]
    predicted = [0, 0]
    for row in rows:
        a, b = (int(row[m] == 'S') for m in ('scope', 'relation'))
        predicted[0] += a
        predicted[1] += b
        if row['truth'] is None:
            counts[a, b] += 1
        elif row['truth'] == 'S':
            known[0] += 1
            known[1] += a
            known[2] += b
    # All assignments with the same number of positives per prediction pair
    # have identical effects. Only four patterns can occur.
    lo, hi = None, None
    for extra in product(*(range(n + 1) for n in counts.values())):
        support = known[0] + sum(extra)
        if not support:
            continue
        scores = [2 * (known[j+1] + sum(n * k[j] for k, n in zip(counts, extra))) /
                  (support + predicted[j]) for j in range(2)]
        delta = scores[1] - scores[0]
        lo = delta if lo is None else min(lo, delta)
        hi = delta if hi is None else max(hi, delta)
    return dict(unresolved=sum(counts.values()), min_delta=lo, max_delta=hi)


def _selective(rows):
    known = [r for r in rows if r['truth']]
    kept = [r for r in known if not r['review']]
    return dict(total=len(rows), review=sum(bool(r['review']) for r in rows), scored=len(known),
                kept=len(kept), coverage=_rate(len(kept), len(known)),
                errors=sum(r['relation'] != r['truth'] for r in kept),
                risk=_rate(sum(r['relation'] != r['truth'] for r in kept), len(kept)),
                by_truth={k: sum(r['truth'] == k for r in kept) for k in CLASSES})


def _agreement(rows):
    games = {}
    for r in rows:
        pair = games.setdefault(r['id'], {})
        if r['lang'] in pair:
            raise ValueError('Duplicate channel')
        pair[r['lang']] = r
    if any(pair.keys() != set(LANGS) for pair in games.values()):
        raise ValueError('Incomplete game')
    pairs = [(pair['en'], pair['zh']) for pair in games.values()]
    known = [(a, b) for a, b in pairs if a['truth'] and b['truth']]
    agree = [(a, b) for a, b in known if a['truth'] == b['truth']]
    return dict(total=len(pairs), both_scored=len(known), same_reference=len(agree),
                review_games=sum(bool(a['review'] or b['review']) for a, b in pairs),
                methods={m: dict(disagree=sum(a[m] != b[m] for a, b in pairs),
                                 avoidable=sum(a[m] != b[m] for a, b in agree),
                                 both_correct=sum(a[m] == a['truth'] and b[m] == b['truth'] for a, b in known))
                         for m in RULES})


def _gate(pooled, languages, paired_stats, agreement):
    a, b = [pooled['methods'][m] for m in ('scope', 'relation')]
    p, q = [r['classes']['C']['precision'] for r in (a, b)]

    def acceptable(panel, margin):
        old, new = [panel['methods'][m]['classes']['C']['f1'] for m in ('scope', 'relation')]
        return old is not None and new is not None and new + margin >= old

    counts = agreement['methods']
    return dict(support=b['classes']['S']['support'] >= 20 and paired_stats['positive_games'] >= 12,
                lower_bound=paired_stats['ci95'] is not None and paired_stats['ci95'][0] > 0,
                core_precision=p is not None and q is not None and q >= p,
                core_f1=acceptable(pooled, .01),
                macro=a['macro'] is not None and b['macro'] >= a['macro'],
                languages=all(acceptable(panel, .03) for panel in languages.values()),
                consistency=counts['relation']['avoidable'] <= counts['scope']['avoidable'])


def report(rows, draws=5000):
    pooled = summary(rows, [m for m in METHODS if not m.startswith('nli')])
    languages = {lang: summary([r for r in rows if r['lang'] == lang], METHODS if lang == 'en' else
                               [m for m in METHODS if not m.startswith('nli')]) for lang in LANGS}
    groups = {g: summary([r for r in rows if r['group'] == g]) for g in sorted({r['group'] for r in rows})}
    comparison = paired(rows, draws)
    agreement = _agreement(rows)
    gate = _gate(pooled, languages, comparison, agreement)
    selective = _selective(rows)
    movement = Counter((r['truth'] or '?') + r['scope'] + r['relation']
                       for r in rows if r['scope'] != r['relation'])
    return dict(pooled=pooled, languages=languages, groups=groups, paired=comparison, agreement=agreement,
                sensitivity=sensitivity(rows),
                changes=dict(sorted(movement.items())), selective=selective, statistical_gate=gate,
                passed=all(gate.values()), production_enabled=False)
