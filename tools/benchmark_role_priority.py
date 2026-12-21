"""Offline RPG review queue. Report natural omissions separately from known RPGs."""
import argparse
from collections import Counter
import hashlib
import json
from math import fsum
from random import Random

if __package__:
    from . import benchmark_role_recovery as prior, fit_role_recovery as train, role_priority as model
else:
    import benchmark_role_recovery as prior
    import fit_role_recovery as train
    import role_priority as model


DIGESTS = {
    'sampling': '559128efc5e684994fdd17335a4cddb9730273dcfd28f8821394bb8c28b066c8',
    'holdout': '4755dc799ed64eb7c4c6b7989541abcc3a08471fe7a7952f894b316ee0b52f4b',
    'development': 'b7f1369b69e9595ed0135811b9e7705e096e7e1d0677c35b94bd0555d962ac82',
    'assessment': '337950ccaf80cc32248da79594a7f9a5a9684fa73aa92f71f86d1cec6f4e1dbe',
}
GROUPS = {'both': 17, 'ambiguous': 35, 'mention': 10, 'tag': 44, 'actions': 24, 'existing': 30}
metrics = prior.metrics


def _read(name):
    path = model.recovery.PARAMS.with_name(f'classification-priority319-{name}.json')
    data = path.read_bytes().replace(b'\r\n', b'\n')
    if hashlib.sha256(data).hexdigest() != DIGESTS[name]:
        raise ValueError('Unexpected RPG priority fixture')
    obj = json.loads(data)
    if name == 'assessment' and obj.get('source') != DIGESTS['holdout']:
        raise ValueError('Incorrect assessment source')
    return obj['rows']


def sampling(rows):
    sources = prior.previous.prior, prior.previous.previous, prior.previous, prior
    seen = prior.previous.prior.history.all_ids() | {r[0] for src in sources for r in src._read('sampling')}
    paired = set()
    counts = {k: Counter() for k in GROUPS}
    for i, group, status in _read('sampling'):
        if type(i) is not int or i <= 0 or i in seen or group not in GROUPS:
            raise ValueError('Duplicate, reused or invalid game')
        seen.add(i)
        if status in ('included', 'related'):
            if i not in rows or rows[i]['group'] != group or rows[i]['related'] != (status == 'related'):
                raise ValueError('Sampling groups do not match')
            paired.add(i)
        elif not status.startswith(('en_', 'zh_')):
            raise ValueError('Missing exclusion reason')
        counts[group][status] += 1
    if paired != rows.keys() or any(sum(counts[g].values()) != n for g, n in GROUPS.items()):
        raise ValueError('Incomplete sample')
    return counts


def predict():
    params = model.recovery.parameters()
    rows, entries = {}, []
    for i, group, related, known, item, ctx in _read('holdout'):
        if type(i) is not int or i in rows or type(known) is not bool:
            raise ValueError('Malformed panel')
        entries.append((i, item[2], known))
        record = model.recovery.unpack(item)
        rows[i] = dict(group=group, related=related, protected=item[1],
                       **model.evaluate(record, ctx, params, related=related))
    current, locks = prior.base.priority_table.baseline(rows, entries, prior.base.REVIEW.CATEGORIES)
    if any(r['current'] != current[i] or r['protected'] != (i in locks) for i, r in rows.items()):
        raise ValueError('Original classification or protection changed')
    sampling(rows)
    return rows


def assess(rows):
    marks = {}
    for i, value in _read('assessment'):
        if type(i) is not int or i in marks:
            raise ValueError('Repeated assessment')
        metrics.targets(value)
        marks[i] = value
    if marks.keys() != rows.keys():
        raise ValueError('Unaligned assessments')
    return marks


def eligible(row):
    # Recheck exclusions in case a caller added a protection after scoring.
    return (row['eligible'] is True and not row.get('protected') and not row.get('related')
            and row.get('current') in model.recovery.core.cal.CLASSES and row['current'] != 'R')


def queue(rows, budget=20, *, include_deferred=False):
    if type(budget) is not int or budget < 1 or type(include_deferred) is not bool:
        raise ValueError('Invalid budget')
    selected = [dict(appid=i, score=r['scores']['projected']['any_role'], support=r['support'],
                     current=r['current'], status=r['status'], suggestion=None)
                for i, r in rows.items() if eligible(r) and (include_deferred or r['status'] == 'priority')]
    return sorted(selected, key=lambda v: (v['status'] != 'priority', -v['score'], v['appid']))[:budget]


def _flag(r, method):
    if method == 'priority':
        return r['status'] == 'priority'
    return r['scores'][method]['any_role'] >= .5


def _loss(selected, truth, cost):
    return cost * int(selected and truth == 0) + int(not selected and truth == 1)


def compare_cost(rows, truths, cost=3, draws=5000):
    """Paired cost difference per known game. Also bound the total over all possible unknown labels."""
    if type(draws) is not int or draws < 1 or type(cost) is not int or cost < 1:
        raise ValueError('Expected positive draw count and cost')
    groups = {}
    lower = upper = 0
    for i in sorted(rows):
        r = rows[i]
        if not eligible(r):
            continue
        new, old = _flag(r, 'priority'), _flag(r, 'paired')
        y = truths[i]['any_role']
        losses = [_loss(new, v, cost) - _loss(old, v, cost) for v in (0, 1)]
        if y is None:
            lower += min(losses)
            upper += max(losses)
        else:
            groups.setdefault(r['group'], []).append(losses[y])
    n = sum(map(len, groups.values()))
    total = sum(map(sum, groups.values()))
    rng = Random(319)
    diffs = [sum(sum(rng.choices(g, k=len(g))) for g in groups.values()) / n
             for _ in range(draws)] if n else []
    return dict(n=n, delta=total / n if n else None, total_delta=total if n else None,
                ci95=prior.previous.prior.paired_reliability._ci95(diffs) if diffs else None,
                draws=len(diffs), seed=319, all_bounds=[total + lower, total + upper])


def by_task(rows, truths):
    results = {}
    for task in model.TASKS:
        methods = {}
        for method in model.METHODS:
            scores = {i: r['scores'][method][task] for i, r in rows.items()}
            pairs = [(scores[i], truths[i][task]) for i in sorted(rows, key=lambda i: (-scores[i], i))]
            top = [v for _, v in pairs[:20]]
            methods[method] = dict(metrics.binary(pairs), top_hits=top.count(1), top_unknown=top.count(None),
                                   flagged_unknown=sum(p >= .5 and v is None for p, v in pairs))
        results[task] = methods
    return results


def joint(rows, truths):
    """Only complete and logically possible observations have a joint Brier score."""
    complete = [i for i in rows if None not in truths[i].values()]
    use = [i for i in complete if truths[i]['any_role'] == truths[i]['main'] + truths[i]['secondary']]
    out = {}
    for method in model.METHODS:
        scores = {i: r['scores'][method] for i, r in rows.items()}
        gap = [abs(v['any_role'] - v['main'] - v['secondary']) for v in scores.values()]
        err = [fsum((scores[i][k] - truths[i][k])**2 for k in model.TASKS) / 3 for i in use]
        out[method] = dict(brier=fsum(err) / len(err) if err else None,
                           incoherent=sum(g > 1e-12 for g in gap),
                           mean_gap=fsum(gap) / len(gap) if gap else None)
    return dict(n=len(use), incomplete=len(rows) - len(complete), conflict=len(complete) - len(use),
                scores=out)


def measure(rows, marks, draws=5000):
    active = {i: r for i, r in rows.items() if eligible(r)}
    truths = {i: metrics.targets(marks[i]) for i in active}
    decisions = {}
    for method in (*model.METHODS, 'priority'):
        pairs = [(_flag(r, method), truths[i]['any_role']) for i, r in active.items()]
        flagged = [y for f, y in pairs if f]
        missed = sum(not f and y == 1 for f, y in pairs)
        decisions[method] = dict(selected=len(flagged), tp=flagged.count(1), fp=flagged.count(0),
                                 unresolved=flagged.count(None), missed=missed,
                                 costs={str(c): c * flagged.count(0) + missed for c in (1, 3, 5)})
    change = compare_cost(active, truths, draws=draws)
    new = decisions['priority']
    passes = bool(change['ci95'] and change['ci95'][1] < 0 and new['tp'] >= decisions['paired']['tp']
                  and new['fp'] <= decisions['observed']['fp'])
    return dict(n=len(active), changed=sum(r['changed'] for r in active.values()),
                reasons=Counter(r['status'] for r in active.values()), decisions=decisions,
                delta=change, criteria_met=passes, tasks=by_task(active, truths), joint=joint(active, truths))


def development():
    """Refit nine historical folds, then measure the separate prior 3.18 holdout."""
    records, folds = train.history()
    old = prior.predict()
    items = _read('development')
    ctx = dict(items)
    if (len(ctx) != len(items) or set(records) & set(old) or set(ctx) != set(records) | set(old)):
        raise ValueError('Misaligned development games')
    rows, marks = {}, {}
    for j, panel in enumerate(folds):
        weights = train.fit(records, folds[:j] + folds[j+1:])
        for i in panel:
            rows[i] = dict(group=j, **model.evaluate(records[i], ctx[i], weights))
        marks.update(panel)
    params = model.recovery.parameters()
    panel = {i: dict(group=r['group'], **model.evaluate(r['record'], ctx[i], params, related=r['related']))
             for i, r in old.items()}
    return dict(historical=measure(rows, marks), previous=measure(panel, prior.assess(old)))


def report():
    rows = predict()
    marks = assess(rows)
    originals = {i: r for i, r in rows.items() if r['current'] == 'R' and not r['related'] and not r['protected']}
    return dict(sampling=sampling(rows), paired=len(rows), related=sum(r['related'] for r in rows.values()),
                natural=measure(rows, marks), original_rpg=len(originals),
                control=by_task(originals, {i: metrics.targets(marks[i]) for i in originals}),
                groups={g: sum(r['group'] == g and eligible(r) for r in rows.values()) for g in GROUPS})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--development', action='store_true')
    mode.add_argument('--review', type=int, metavar='BUDGET')
    mode.add_argument('--explain', type=int, metavar='APPID')
    parser.add_argument('--include-deferred', action='store_true',
                        help='After priority items, fill unused review slots by projected score')
    args = parser.parse_args()
    if args.include_deferred and args.review is None:
        parser.error('--include-deferred requires --review')
    if args.review is not None:
        if args.review < 1:
            parser.error('Budget must be positive')
        output = queue(predict(), args.review, include_deferred=args.include_deferred)
    elif args.explain is not None:
        output = predict().get(args.explain)
        if output is None:
            parser.error('Game not in the panel')
    else:
        output = development() if args.development else report()
    print(json.dumps(output, indent=2, allow_nan=False))


if __name__ == '__main__':
    main()
