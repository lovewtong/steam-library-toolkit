"""Replicate missing-source training and separate text ranking from switch decisions."""
import argparse
from collections import Counter
import hashlib
import json

if __package__:
    from . import benchmark_role_evidence as prior, core_gameplay as core
else:
    import benchmark_role_evidence as prior
    import core_gameplay as core


DIGESTS = {'sampling': '364d24932e60507733652fb2e8c45c4493e257748ce40285e5d83e3905bec69e', 'holdout': 'afa7f14a9a6b81bebb43795f1436abd8dbb0515225db93a9297d2aec833e5ffb', 'assessment': 'd0284712ffc6eaa0ee16d9e909da1508e450328cd078a2c2b7cefd37276ad453'}
GROUPS = {'general': 88, 'mention': 24, 'loop': 48, 'role': 48}
RANKS = ('baseline', 'semantic', 'actions', 'secondary', 'any_role')
metrics = prior.role_metrics


def _read(name):
    path = core.PARAMS.with_name(f'classification-core-{name}.json')
    raw = path.read_bytes().replace(b'\r\n', b'\n')
    if hashlib.sha256(raw).hexdigest() != DIGESTS[name]:
        raise ValueError('Unexpected core study file')
    data = json.loads(raw)
    if name == 'assessment' and data.get('source') != DIGESTS['holdout']:
        raise ValueError('Incorrect assessment panel')
    return data['rows']


def sampling(rows):
    used = prior.history.all_ids() | {t[0] for t in prior._read('sampling')}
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
                raise ValueError('Misaligned core sample')
            paired.add(i)
        elif not status.startswith(('en_', 'zh_')):
            raise ValueError('Unexplained exclusion')
        counts[group][status] += 1
    if paired != rows.keys() or any(sum(c.values()) != GROUPS[g] for g, c in counts.items()):
        raise ValueError('Incomplete core panel')
    return counts


def replay(panel):
    previous, params = prior.model.parameters(), core.parameters()
    raw = [r[:-1] for r in panel]
    rows = prior.replay(raw, previous)
    stripped = prior.replay(raw, previous, 'lexical')
    for r in panel:
        row = rows[r[0]]
        row['strict'] = core.predict(r[-1], params, previous)
        row['lexical'] = stripped[r[0]]['result']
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
        raise ValueError('Missing core assessment')
    return labels


def eligible(row):
    return not row['related'] and row['result']['eligible']


def queue(rows, key, budget):
    """Filter eligibility using the table. Rank by text alone, including unresolved titles."""
    if key not in RANKS or type(budget) is not int or budget <= 0:
        raise ValueError('Unknown review ranking or budget')
    out = []
    for i, row in rows.items():
        if eligible(row) and row['result']['current'] != 'R':
            s = row['strict']
            out.append(dict(appid=i, score=s['scores'][key], actions=s['actions'], suggestion=None))
    return sorted(out, key=lambda r: (-r['score'], r['appid']))[:budget]


def paired(rows, marks):
    pairs = []
    for i, row in rows.items():
        truth = prior.BASE.consensus(marks[i][:2])
        if eligible(row) and truth != '?':
            r = row['result']
            pairs.append((i, row['group'], r['current'], r['labels']['refit'], r['labels']['dropout'], truth))
    return prior.paired_reliability.stratified(pairs, seed=316)


def strict_metrics(rows, marks):
    stats = {}
    for k in RANKS:
        task = k if k in ('secondary', 'any_role') else 'main'
        stats[k] = metrics.binary([(r['strict']['scores'][k], metrics.targets(marks[i])[task])
                                   for i, r in rows.items()])
    return stats


def diagnose(rows, marks):
    """On one fixed subset, separate the winner from the gate. No forced decisions."""
    subset = {i: row for i, row in rows.items() if eligible(row) and row['result']['current'] == 'R'
              and row['lexical']['eligible'] and row['lexical']['current'] != 'R'}
    labels = {i: prior.BASE.consensus(marks[i][:2]) for i in subset}
    known = {i: y for i, y in labels.items() if y != '?'}

    def score(fn):
        guesses = {i: fn(subset[i]) for i in known}
        return dict(hits=sum(guesses[i] == y for i, y in known.items()),
                    tp=sum(guesses[i] == y == 'R' for i, y in known.items()),
                    fp=sum(guesses[i] == 'R' and y != 'R' for i, y in known.items()))

    return dict(n=len(subset), known=len(known), positives=sum(y == 'R' for y in known.values()),
                pure=score(lambda r: r['strict']['winner']),
                raw=score(lambda r: prior.model.base.previous._winner(r['lexical']['forecasts']['robust'])),
                gated=score(lambda r: r['lexical']['labels']['robust']),
                binary=strict_metrics(subset, marks))


def report():
    rows = predict()
    marks = assess(rows)
    active = {i: r for i, r in rows.items() if eligible(r)}
    groups = {}
    for g in GROUPS:
        sub = {i: r for i, r in active.items() if r['group'] == g}
        groups[g] = dict(n=len(sub), policies=prior.measure(sub, marks)['policies'])
    ranking = {}
    for key in RANKS:
        top = queue(rows, key, 20)
        answers = [metrics.targets(marks[x['appid']]) for x in top]
        ranking[key] = {task: dict(positive=sum(a[task] == 1 for a in answers),
                                    unknown=sum(a[task] is None for a in answers), budget=len(top))
                        for task in ('main', 'secondary', 'any_role')}
    general = {i: r for i, r in active.items() if r['group'] != 'mention'}
    return dict(sampling=sampling(rows), paired=paired(active, marks), without_mention=paired(general, marks),
                related=sum(r['related'] for r in rows.values()),
                locked=sum(not r['related'] and not eligible(r) for r in rows.values()),
                natural=prior.measure(active, marks), groups=groups, strict=strict_metrics(active, marks),
                diagnosis=diagnose(active, marks), ranking=ranking)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--summary', action='store_true')
    mode.add_argument('--json', action='store_true')
    mode.add_argument('--review', choices=RANKS)
    mode.add_argument('--explain', type=int)
    parser.add_argument('--budget', type=int)
    args = parser.parse_args()
    if args.budget is not None and (not args.review or args.budget <= 0):
        parser.error('Use a positive review budget with --review')
    if args.review:
        data = queue(predict(), args.review, args.budget or 20)
    elif args.explain is not None:
        rows = predict()
        if args.explain not in rows:
            parser.error('Unknown AppID')
        r = rows[args.explain]
        data = dict(eligible=eligible(r), natural=r['result']['labels'], strict=r['strict'],
                    lexical=r['lexical']['labels'], suggestion=None)
    else:
        data = report()
        if not args.json:
            d = data['natural']
            print('Primary agreements:', d['known'], '/', d['n'])
            for name, p in d['policies'].items():
                print(name, p['hits'], 'hits, net', p['utility'])
            print('Dropout minus refit:', data['paired'])
            print('Masked text:', data['strict']['actions'])
            print('Original RPG stress:', {k: v for k, v in data['diagnosis'].items() if k != 'binary'})
            return
    print(json.dumps(data, indent=2, allow_nan=False))


if __name__ == '__main__':
    main()
