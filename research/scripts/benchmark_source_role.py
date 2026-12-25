"""Replay two secondary-role decompositions and matched metadata interventions."""
import argparse
from collections import Counter
import hashlib
import json
from random import Random
from statistics import mean

if __package__:
    from . import benchmark_core_gameplay as previous, source_ablation, source_role as model
else:
    import benchmark_core_gameplay as previous
    import source_ablation
    import source_role as model


prior = previous.prior
DIGESTS = {'sampling': '2d954f474157563ef5564e5b34543c9ee66e3e8f5d8420e7115f0daf6b4ed7db', 'holdout': '383d0271ca33ea2687da3fec9fea4b74aba5cd55406718c68205899443f2264e', 'assessment': 'b6a4fec1b4480af6054ff5d4318f8e542c91bbfd9019ca938558a2af1c12866c'}
GROUPS = {'general': 72, 'control': 36, 'loop': 40, 'role': 32}
RANKS = model.METHODS
metrics = prior.role_metrics


def _read(name):
    path = model.PARAMS.with_name(f'classification-source-role-{name}.json')
    raw = path.read_bytes().replace(b'\r\n', b'\n')
    if hashlib.sha256(raw).hexdigest() != DIGESTS[name]:
        raise ValueError('Unexpected source study file')
    data = json.loads(raw)
    if name == 'assessment' and data.get('source') != DIGESTS['holdout']:
        raise ValueError('Incorrect assessment panel')
    return data['rows']


def sampling(rows):
    used = prior.history.all_ids() | {r[0] for panel in (prior, previous) for r in panel._read('sampling')}
    counts = {g: Counter() for g in GROUPS}
    paired = set()
    for i, group, date, source, status in _read('sampling'):
        if (type(i) is not int or i <= 0 or i in used or group not in GROUPS
                or source != group + '-snapshot'):
            raise ValueError('Invalid or previously seen game')
        used.add(i)
        if status in ('included', 'related'):
            if i not in rows or (group, int(date[:4]), status == 'related') != (
                    rows[i]['group'], rows[i]['year'], rows[i]['related']):
                raise ValueError('Misaligned source sample')
            paired.add(i)
        elif not status.startswith(('en_', 'zh_')):
            raise ValueError('Unexplained exclusion')
        counts[group][status] += 1
    if paired != rows.keys() or any(sum(c.values()) != GROUPS[g] for g, c in counts.items()):
        raise ValueError('Incomplete source panel')
    return counts


def replay(panel):
    weights, old = model.parameters(), prior.model.parameters()
    rows = previous.replay(panel)
    for raw in panel:
        row = rows[raw[0]]
        row['features'] = raw[-1]
        row['estimates'] = model.predict(raw[-1], row['genres'], row['tags'], row['signs'], weights)
        row['ablation'] = source_ablation.explain(row, old)
    return rows


def predict():
    rows = replay(_read('holdout'))
    sampling(rows)
    return rows


def assess(rows):
    labels = {}
    for i, marks in _read('assessment'):
        if type(i) is not int or i in labels:
            raise ValueError('Repeated or invalid game ID')
        metrics.targets(marks)
        labels[i] = marks
    if labels.keys() != rows.keys():
        raise ValueError('Missing source assessment')
    return labels


def eligible(row):
    return not row['related'] and row['result']['eligible']


def queue(rows, key, budget):
    """All eligible games, including original RPGs. Unresolved labels still use a slot."""
    if key not in RANKS or type(budget) is not int or budget <= 0:
        raise ValueError('Expected a valid ranking and a positive budget')
    out = [dict(appid=i, score=r['estimates']['secondary'][key], current=r['result']['current'],
                support=r['estimates']['support'], suggestion=None)
           for i, r in rows.items() if eligible(r)]
    return sorted(out, key=lambda r: (-r['score'], r['appid']))[:budget]


def paired_ap(rows, marks, draws=5000, seed=317):
    """Resample whole games within each stratum, using the same IDs for both scores."""
    if type(draws) is not int or draws < 1:
        raise ValueError('Expected positive draws')
    groups = {g: [] for g in GROUPS}
    for i in sorted(rows):
        r = rows[i]
        y = metrics.targets(marks[i])['secondary']
        if eligible(r) and y is not None:
            s = r['estimates']['secondary']
            groups[r['group']].append((s['forward'], s['reverse'], y))
    pools = [v for v in groups.values() if v]

    def delta(batch):
        positives = sum(t[2] for t in batch)
        if not positives:
            return None
        a, b = [metrics._average_precision([(t[j], t[2]) for t in batch], positives) for j in (0, 1)]
        return b - a

    observed = delta([t for pool in pools for t in pool])
    rng = Random(seed)
    diffs = []
    if observed is not None:
        for _ in range(draws):
            diff = delta([t for pool in pools for t in rng.choices(pool, k=len(pool))])
            if diff is not None:
                diffs.append(diff)
    return dict(delta=observed, groups={k: len(v) for k, v in groups.items()},
                draws=draws, valid=len(diffs), seed=seed,
                ci95=prior.paired_reliability._ci95(diffs) if diffs else None)


def diagnose(rows, marks):
    """Hide RPG metadata. Use identical masked text across all eight source patterns."""
    subset = {i: r for i, r in rows.items() if eligible(r) and r['result']['current'] == 'R'
              and r['lexical']['eligible'] and r['lexical']['current'] != 'R'}
    labels = {i: prior.BASE.consensus(marks[i][:2]) for i in subset}
    known = {i: y for i, y in labels.items() if y != '?'}
    positive = [i for i, y in known.items() if y == 'R']
    counts = {}
    for section, keys in (('winner', source_ablation.PATTERNS), ('gate', ('1', '2', '4'))):
        for key in keys:
            guesses = {i: r['ablation'][section][key] for i, r in subset.items()}
            changes = [i for i in known if guesses[i] != subset[i]['lexical']['current']]
            counts[key] = dict(tp=sum(guesses[i] == 'R' for i in positive),
                               fp=sum(guesses[i] == 'R' and y != 'R' for i, y in known.items()),
                               hits=sum(guesses[i] == y for i, y in known.items()),
                               corrections=sum(guesses[i] == known[i] for i in changes),
                               losses=sum(subset[i]['lexical']['current'] == known[i] for i in changes),
                               unknown_changes=sum(y == '?' and guesses[i] != subset[i]['lexical']['current']
                                                   for i, y in labels.items()))
    effects = {k: mean(subset[i]['ablation']['contributions'][k] for i in positive)
               if positive else None for k in source_ablation.SOURCES}
    return dict(n=len(subset), known=len(known), positives=len(positive),
                decisions=counts, mean_effect_positive=effects)


def measure(rows, marks):
    return {k: metrics.binary([(r['estimates']['secondary'][k], metrics.targets(marks[i])['secondary'])
                               for i, r in rows.items() if eligible(r)]) for k in RANKS}


def report():
    rows = predict()
    marks = assess(rows)
    active = {i: r for i, r in rows.items() if eligible(r)}
    ranking = {}
    for key in RANKS:
        top = queue(active, key, 20)
        values = [metrics.targets(marks[r['appid']])['secondary'] for r in top]
        ranking[key] = dict(reviewed=len(top), hits=values.count(1), unknown=values.count(None))
    groups = {k: measure({i: r for i, r in active.items() if r['group'] == k}, marks) for k in GROUPS}
    natural = prior.measure(active, marks)
    return dict(sampling=sampling(rows), n=len(active), related=sum(r['related'] for r in rows.values()),
                locked=sum(not r['related'] and not eligible(r) for r in rows.values()),
                scores=measure(active, marks), paired=paired_ap(active, marks), ranking=ranking, groups=groups,
                natural=natural, ablation=diagnose(active, marks))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument('--summary', action='store_true')
    mode.add_argument('--json', action='store_true')
    mode.add_argument('--review', choices=RANKS)
    mode.add_argument('--explain', type=int)
    p.add_argument('--budget', type=int)
    args = p.parse_args()
    if args.budget is not None and (not args.review or args.budget <= 0):
        p.error('Set a positive budget with --review')
    if args.review:
        data = queue(predict(), args.review, args.budget or 20)
    elif args.explain is not None:
        r = predict().get(args.explain)
        if r is None:
            p.error('Unknown game')
        data = dict(eligible=eligible(r), scores=r['estimates'], ablation=r['ablation'], suggestion=None)
    else:
        data = report()
        if not args.json:
            print('Secondary RPG ranking, reverse minus forward:', data['paired'])
            for k, v in data['scores'].items():
                print(k, 'AP', v['average_precision'], 'Brier', v['brier'], 'top 20', data['ranking'][k])
            return
    print(json.dumps(data, allow_nan=False, indent=2))


if __name__ == '__main__':
    main()
