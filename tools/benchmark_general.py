"""Offline replay of eight-class rankings and reverse RPG reviews on public games."""
import argparse
from collections import Counter
from functools import lru_cache
import json
import sys

if __package__:
    from . import general_model as model, priority_table
else:
    import general_model as model
    import priority_table


CODES = model.CLASSES
REVIEW = model.risk.multi.model.review
GROUPS = ('general', 'role', 'tail')
DIGESTS = {
    'development': '3d3d3619e5aab0ef3936c0976888cc1df9e854f7b78600530e613b75ead2a225',
    'calibration': '0d0527330e14d2f4a0608ac14bb0b29d687cb160e843186810b1b47ace577a32',
    'holdout': 'aa221a1a78f3de697bc12df7b608d09f6b40350c5b54d4bb61dc5fc8f7e674ce',
    'assessment': '4a37277e4b98c1c326b00826eb5f26e2bd8ee674b936d66d40b1373f686025d4',
}


def _read(part):
    base = model.risk.previous.prior.previous.BASE
    path = base.PROBE.with_name(f'classification-general-{part}.json')
    obj, digest = base.sample._read(path)
    if digest != DIGESTS[part] or (part == 'assessment' and obj.get('source') != DIGESTS['holdout']):
        raise ValueError('Unexpected general benchmark data')
    return obj['rows']


@lru_cache(maxsize=1)
def fit():
    return model.fit(_read('development'), _read('calibration'))


def predict():
    """Never open current labels here, even when building the review queue."""
    trained, history = fit()
    rows, entries = {}, []
    for i, group, year, genres, known, related, evidence in _read('holdout'):
        if (type(i) is not int or i <= 0 or i in history or i in rows or type(related) is not bool
                or group not in GROUPS or type(year) is not int or not 1970 <= year <= 2026):
            raise ValueError('Repeated, previously seen or invalid public sample')
        rows[i] = dict(group=group, year=year, related=related, evidence=evidence)
        entries.append((i, genres, known))
    current, locked = priority_table.baseline(rows, entries, REVIEW.CATEGORIES)
    for i, row in rows.items():
        row['result'] = model.decide(current[i], i in locked, row['evidence'], trained)
    return rows


def checked(row):
    r = row['result']
    active = not r['protected'] and r['current'] in CODES
    if (r['eligible'] != active or r['suggestion'] is not None
            or (not active and any(y != r['current'] for y in r['labels'].values()))):
        raise ValueError('Ineligible simulated change')
    return r


def review(rows, reverse=False):
    queue = []
    for i, row in rows.items():
        r = checked(row)
        if row['related'] or not r['eligible']:
            continue
        old = r['current']
        votes = r['choices']
        if not any(v not in (old, '?') for v in votes.values()):
            continue
        if reverse and (old == 'R' or 'R' not in votes.values()):
            continue
        queue.append(dict(appid=i, group=row['group'], current=old, choices=votes, sets=r['sets'],
                          reason=r['reason'], rpg_weight=r['probabilities']['R'], suggestion=None))
    return sorted(queue, key=lambda q: (-q['rpg_weight'] if reverse else 0, q['appid']))


def assess(rows):
    refs = model.risk.previous.guard.aligned(rows, _read('assessment'))
    if any(not isinstance(v, str) or len(v) != 4 or any(c not in (*CODES, '?') for c in v[:2])
           or any(c not in 'YN?' for c in v[2:]) for v in refs.values()):
        raise ValueError('Expected two class and two secondary readings')
    return refs


def consensus(pair):
    return pair[0] if pair[0] == pair[1] else '?'


def accuracy(pairs):
    """Use the same supported classes for all policies, including those with zero predictions."""
    support = Counter(y for y, _ in pairs)
    predicted = Counter(z for _, z in pairs)
    hits = Counter(y for y, z in pairs if y == z)
    n = len(support)
    return dict(n=len(pairs), hits=sum(hits.values()), classes=n,
                macro_recall=round(sum(hits[k] / support[k] for k in support) / n, 5) if n else None,
                macro_f1=round(sum(2 * hits[k] / (support[k] + predicted[k]) for k in support) / n, 5)
                if n else None, by_class={k: dict(n=support[k], hits=hits[k], predicted=predicted[k])
                                         for k in CODES})


def compare(batch, refs, key):
    paired = []
    changes = Counter()
    reverse = Counter()
    for i, r in batch.items():
        old, new, y = r['current'], r['labels'][key], refs[i]
        if old != 'R' and r['eligible']:
            reverse['eligible'] += 1
            if y == '?':
                reverse['unresolved'] += 1
                reverse['changed_unresolved'] += new == 'R'
            else:
                reverse['known'] += 1
                if y == 'R':
                    reverse['tp' if new == 'R' else 'fn'] += 1
                else:
                    reverse['fp' if new == 'R' else 'tn'] += 1
        if y == '?':
            changes['unknown'] += new != old
            continue
        paired.append((y, new))
        if old == new:
            continue
        if new == y:
            changes['gains'] += 1
        elif old == y:
            changes['losses'] += 1
            changes['lost_rpg'] += old == 'R'
        else:
            changes['wrong_to_wrong'] += 1
    return dict(**accuracy(paired), **{k: changes[k] for k in (
        'gains', 'losses', 'lost_rpg', 'wrong_to_wrong', 'unknown')},
        reverse={k: reverse[k] for k in (
            'eligible', 'known', 'tp', 'fp', 'fn', 'tn', 'unresolved', 'changed_unresolved')})


def measure(rows, labels):
    if (rows.keys() != labels.keys() or any(y not in (*CODES, '?') for y in labels.values())
            or any(r['related'] for r in rows.values())):
        raise ValueError('Expected aligned, unrelated readings')
    batch = {i: checked(r) for i, r in rows.items()}
    known = [i for i, y in labels.items() if y != '?']
    eligible = [i for i in known if batch[i]['eligible']]
    choices = {}
    if batch:
        for k in next(iter(batch.values()))['labels']:
            choices[k] = compare(batch, labels, k)
    sets = {}
    for name in ('simple', 'cumulative'):
        members = [(batch[i]['sets'][name], labels[i]) for i in eligible]
        sets[name] = dict(n=len(eligible), covered=sum(y in s for s, y in members),
                          slots=sum(len(s) for s, _ in members), empty=sum(not s for s, _ in members),
                          single=sum(len(s) == 1 for s, _ in members),
                          single_errors=sum(len(s) == 1 and y not in s for s, y in members))
    return dict(rows=len(rows), known=len(known), locked=sum(r['protected'] for r in batch.values()),
                unclassified=sum(r['current'] == '-' for r in batch.values()),
                sets=sets, policies=choices)


def stress(rows, refs):
    """Exploratory only. Override the starting class uniformly, never the evidence or the reference."""
    result = {}
    for group in GROUPS:
        eligible = {i: r for i, r in rows.items() if r['group'] == group and not r['related']
                    and checked(r)['eligible'] and consensus(refs[i][:2]) != '?'}
        labels = {i: consensus(refs[i][:2]) for i in eligible}
        result[group] = {}
        for start in ('A', 'S'):
            forced = {i: model.decide(start, False, r['evidence'], fit()[0]) for i, r in eligible.items()}
            result[group][start] = {
                k: compare(forced, labels, k)['reverse']
                for k in ('weighted', 'cost', 'simple', 'cumulative', 'nli', 'nli_agreement')}
    return result


def report():
    rows = predict()
    marks = assess(rows)
    panels = {}
    for name in GROUPS:
        panel = {i: row for i, row in rows.items() if row['group'] == name and not row['related']}
        refs = {i: consensus(marks[i][:2]) for i in panel}
        panels[name] = dict(
            related=sum(r['related'] and r['group'] == name for r in rows.values()),
            agreement=dict(Counter('unknown' if '?' in marks[i][:2] else
                                   'agree' if y != '?' else 'disagree' for i, y in refs.items())),
            secondary_rpg=dict(Counter(consensus(marks[i][2:]) for i in panel)),
            consensus=measure(panel, refs),
            readers={k: measure(panel, {i: marks[i][j] for i in panel}) for j, k in enumerate('xy')})
    return dict(model=fit()[0], panels=panels)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--summary', action='store_true', help='Show main policy comparisons')
    group.add_argument('--stress', action='store_true', help='Simulate A/S starting labels on eligible games')
    group.add_argument('--review', choices=('reverse', 'all'), help='Show unlabeled disagreements')
    group.add_argument('--explain', type=int, metavar='APPID', help='Inspect public scores and sets')
    args = parser.parse_args(argv)
    try:
        if args.stress:
            rows = predict()
            result = stress(rows, assess(rows))
        elif args.review:
            result = review(predict(), args.review == 'reverse')
        elif args.explain is not None:
            result = predict().get(args.explain)
            if result is None:
                raise ValueError('Unknown holdout AppID')
        else:
            result = report()
            if args.summary:
                for p in result['panels'].values():
                    del p['readers']
                    options = p['consensus']['policies']
                    for key in list(options):
                        if key in model.SOURCES and key != 'nli':
                            del options[key]
                        else:
                            del options[key]['by_class']
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
