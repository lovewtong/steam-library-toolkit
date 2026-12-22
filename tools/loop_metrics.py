"""Paired C/S/N evaluation of bilingual loop predictions against two votes."""
from random import Random
from re import fullmatch


LABELS = ('C', 'S', 'N')
LANGUAGES = ('en', 'zh')
METHODS = ('declaration', 'mechanics', 'loops')
SEED = 322


def _channels(predictions, votes):
    for table in (predictions, votes):
        if not isinstance(table, dict) or not table or any(
                type(i) is not int or i <= 0 for i in table):
            raise ValueError('Expected a nonempty mapping of positive integer appids')
    if predictions.keys() != votes.keys():
        raise ValueError('Predictions and vote pairs must cover identical games')
    for appid in sorted(predictions):
        for game in (predictions[appid], votes[appid]):
            if not isinstance(game, dict) or game.keys() != set(LANGUAGES):
                raise ValueError(f'Expected both en and zh for {appid}')
        for lang in LANGUAGES:
            labels = predictions[appid][lang]
            marks = votes[appid][lang]
            if (not isinstance(labels, dict) or labels.keys() != set(METHODS)
                    or any(v not in LABELS for v in labels.values())):
                raise ValueError(f'Expected C/S/N predictions for all methods for {appid} {lang}')
            if not isinstance(marks, str) or not fullmatch(r'[CSN?]{2}', marks):
                raise ValueError(f'Expected two C/S/N/? votes for {appid} {lang}')
            truth = marks[0] if marks[0] == marks[1] != '?' else None
            yield appid, lang, truth, labels


def _rate(a, b):
    return a / b if b else None


def _scores(matrix):
    """Rows are truth. Keep all prediction columns, even for the C/S subset."""
    scores = []
    n = correct = 0
    for label, row in matrix.items():
        tp = row[label]
        actual = sum(row.values())
        predicted = sum(r[label] for r in matrix.values())
        f1 = _rate(2 * tp, actual + predicted)
        if actual:
            scores.append(f1)
        if label == 'C':
            core = dict(tp=tp, fp=predicted - tp, fn=actual - tp,
                        precision=_rate(tp, predicted), recall=_rate(tp, actual), f1=f1)
        n += actual
        correct += tp
    return dict(n=n, correct=correct, accuracy=_rate(correct, n),
                macro_f1=_rate(sum(scores), len(scores)), core=core)


def _summary(rows):
    known = [(i, truth, labels) for i, _, truth, labels in rows if truth]
    methods = {}
    for method in METHODS:
        matrix = {label: dict.fromkeys(LABELS, 0) for label in LABELS}
        for _, truth, labels in known:
            matrix[truth][labels[method]] += 1
        methods[method] = dict(_scores(matrix), confusion=matrix,
                               c_vs_s=_scores({k: matrix[k] for k in ('C', 'S')}))
    return dict(total=len(rows), scored=len(known), unresolved=len(rows) - len(known),
                counts={k: sum(t == k for _, t, _ in known) for k in LABELS},
                core_games=len({i for i, t, _ in known if t == 'C'}), methods=methods)


def _bootstrap(rows, pooled, draws):
    # Each game contributes (2 TP, actual + predicted) per method, summed
    # across its resolved channels. Sample the same games for all methods.
    games = {}
    for appid, _, truth, labels in rows:
        if truth is None:
            continue
        counts = games.setdefault(appid, [0] * (2 * len(METHODS)))
        for j, method in enumerate(METHODS):
            counts[2 * j] += 2 * (truth == labels[method] == 'C')
            counts[2 * j + 1] += (truth == 'C') + (labels[method] == 'C')

    population = list(games.values())
    result = dict(draws=draws, seed=SEED, games=len(population))
    rng = Random(SEED)
    deltas = {m: [] for m in METHODS[:-1]}
    if pooled['counts']['C']:
        for _ in range(draws):
            sample = rng.choices(population, k=len(population))
            totals = iter(map(sum, zip(*sample)))
            # A replicate without any true or predicted C earns zero F1.
            declaration, mechanics, loops = (a / b if b else 0 for a, b in zip(totals, totals))
            deltas['declaration'].append(loops - declaration)
            deltas['mechanics'].append(loops - mechanics)

    methods = pooled['methods']
    for method, points in deltas.items():
        delta = ci95 = None
        if points:
            points.sort()
            ci95 = [points[(draws - 1) // 40], points[(39 * draws - 1) // 40]]
            delta = methods['loops']['core']['f1'] - methods[method]['core']['f1']
        result['vs_' + method] = dict(delta=delta, ci95=ci95)
    return result


def report(predictions, votes, draws=5000):
    """Score matching decisive vote pairs only. Missing channels are errors.

    Macro F1 averages truth-supported classes. Undefined rates are None.
    Pooled paired intervals use nearest-rank percentiles over scored games.
    No C reference means no comparison. Passing requires both precisions.
    """
    if type(draws) is not int or draws <= 0:
        raise ValueError('draws must be a positive integer')
    rows = list(_channels(predictions, votes))
    pooled = _summary(rows)
    result = {lang: _summary([r for r in rows if r[1] == lang]) for lang in LANGUAGES}
    bootstrap = _bootstrap(rows, pooled, draws)
    ci = bootstrap['vs_declaration']['ci95']
    old = pooled['methods']['declaration']['core']['precision']
    new = pooled['methods']['loops']['core']['precision']
    passed = (pooled['counts']['C'] >= 10 and pooled['core_games'] >= 5
              and ci is not None and ci[0] > 0
              and old is not None and new is not None and new >= old)
    return dict(result, pooled=pooled, bootstrap=bootstrap, primary_passed=passed)



def agreement(predictions, votes):
    """Separate agreement between channels from correctness in both."""
    rows = list(_channels(predictions, votes))
    pairs = {}
    for i, lang, truth, labels in rows:
        pairs.setdefault(i, {})[lang] = (truth, labels)
    known = [r for r in pairs.values() if all(t for t, _ in r.values())]
    result = dict(both_resolved=len(known),
                  reference_differs=sum(r['en'][0] != r['zh'][0] for r in known))
    for method in METHODS:
        result[method] = dict(
            differs=sum(r['en'][1][method] != r['zh'][1][method] for r in pairs.values()),
            both_correct=sum(all(x[method] == t for t, x in r.values()) for r in known))
    return result


def sensitivity(predictions, votes):
    """Range of pooled core F1 differences over all binary completions of unresolved votes."""
    positive = baseline = candidate = true_old = true_new = 0
    pending = []
    for _, _, truth, labels in _channels(predictions, votes):
        old, new = labels['declaration'] == 'C', labels['loops'] == 'C'
        baseline += old
        candidate += new
        if truth == 'C':
            positive += 1
            true_old += old
            true_new += new
        elif truth is None:
            pending.append((old, new))
    if not positive:
        return None
    # Collapse completions that have identical sufficient statistics.
    counts = {(positive, true_old, true_new)}
    for old, new in pending:
        counts |= {(n + 1, a + old, b + new) for n, a, b in counts}
    deltas = [2*b/(n + candidate) - 2*a/(n + baseline) for n, a, b in counts]
    return [min(deltas), max(deltas)]
