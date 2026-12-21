"""Separate real missing labels from synthetic removal. All rankings are read-only."""
import argparse
from collections import Counter
import hashlib
import json
from random import Random

if __package__:
    from . import benchmark_source_role as previous, role_recovery as model
else:
    import benchmark_source_role as previous
    import role_recovery as model


DIGESTS = {'sampling': '45130956dc773a6214f57a016f7a76d68f4c96e5dcd6090ba022d9e71a3235a8', 'holdout': 'c4a1ece74e3bf4eee0099ad79093cd5be45fbd23728b152513ef99877098b4b5', 'assessment': 'c8dc4db969555300290c6f504e2dca60c3bbe22875689084283ea8cf2a068503'}
GROUPS = {'tag': 56, 'compound': 48, 'mechanics': 52, 'general': 28, 'stress': 36}
metrics = previous.metrics
base = previous.prior.BASE


def _read(name):
    path = model.PARAMS.with_name(f'classification-recovery-{name}.json')
    body = path.read_bytes().replace(b'\r\n', b'\n')
    if hashlib.sha256(body).hexdigest() != DIGESTS[name]:
        raise ValueError('Unexpected recovery observations')
    raw = json.loads(body)
    if name == 'assessment' and raw.get('source') != DIGESTS['holdout']:
        raise ValueError('Recovery answers belong to another panel')
    return raw['rows']


def sampling(rows):
    sources = previous.prior, previous.previous, previous
    seen = previous.prior.history.all_ids() | {v[0] for src in sources for v in src._read('sampling')}
    counts = {k: Counter() for k in GROUPS}
    paired = set()
    for i, group, date, source, status in _read('sampling'):
        if (type(i) is not int or i <= 0 or i in seen or group not in GROUPS
                or source != group + '-snapshot'):
            raise ValueError('Reused or invalid sample')
        seen.add(i)
        if status in ('included', 'related'):
            if i not in rows or (group, int(date[:4]), status == 'related') != (
                    rows[i]['group'], rows[i]['year'], rows[i]['related']):
                raise ValueError('Unaligned sample')
            paired.add(i)
        elif not status.startswith(('en_', 'zh_')):
            raise ValueError('Missing exclusion reason')
        counts[group][status] += 1
    if paired != rows.keys() or any(sum(v.values()) != GROUPS[k] for k, v in counts.items()):
        raise ValueError('Incomplete sample')
    return counts


def replay(panel):
    params, older = model.parameters(), model.previous.parameters()
    rows, entries = {}, []
    for i, group, year, related, known, item in panel:
        if (type(i) is not int or i <= 0 or i in rows or group not in GROUPS or type(year) is not int
                or not 1990 <= year <= 2024 or type(related) is not bool or type(known) is not bool):
            raise ValueError('Invalid recovery panel')
        record = model.unpack(item)
        entries.append((i, item[2], known))
        rows[i] = dict(group=group, year=year, related=related, record=record,
                       **model.predict(record, params, older))
    current, locked = base.priority_table.baseline(rows, entries, base.REVIEW.CATEGORIES)
    for i, r in rows.items():
        if r['record'][2][:2] != (current[i], i in locked):
            raise ValueError('Original classification or protection changed')
    return rows


def predict():
    rows = replay(_read('holdout'))
    sampling(rows)
    return rows


def assess(rows):
    marks = {}
    for i, y in _read('assessment'):
        if type(i) is not int or i in marks:
            raise ValueError('Repeated or invalid game')
        metrics.targets(y)
        marks[i] = y
    if marks.keys() != rows.keys():
        raise ValueError('Incomplete recovery ratings')
    return marks


def eligible(row):
    v = row['views']['natural']
    return not row['related'] and v['eligible'] and v['current'] != 'R'


def tier(v, task):
    """Separate sensitivity to augmentation from agreement. Neither authorizes writes."""
    if task not in model.TASKS:
        raise ValueError('Invalid task')
    flags = tuple(v['scores'][m][task] >= .5 for m in ('observed', 'paired'))
    return {(True, True): 'both', (True, False): 'observed_only',
            (False, True): 'paired_only', (False, False): 'neither'}[flags]


def review_tiers(rows, marks):
    counts = {}
    for task in model.TASKS:
        groups = {k: dict(positive=0, negative=0, unknown=0)
                  for k in ('both', 'observed_only', 'paired_only', 'neither')}
        for i, r in rows.items():
            if eligible(r):
                value = metrics.targets(marks[i])[task]
                bucket = tier(r['views']['natural'], task)
                groups[bucket][{0: 'negative', 1: 'positive', None: 'unknown'}[value]] += 1
        counts[task] = groups
    return counts


def queue(rows, task='any_role', method='paired', budget=20):
    """Never select from an artificial view. Unknown judgments also consume a slot."""
    if task not in model.TASKS or method not in model.METHODS or type(budget) is not int or budget <= 0:
        raise ValueError('Invalid review request')
    ranked = []
    for i, r in rows.items():
        if eligible(r):
            v = r['views']['natural']
            ranked.append(dict(appid=i, current=v['current'], mechanics=r['mechanics'],
                               score=v['scores'][method][task], tier=tier(v, task), suggestion=None))
    return sorted(ranked, key=lambda x: (-x['score'], x['appid']))[:budget]


def paired_ap(rows, marks, draws=5000):
    """Paired resampling by original draw stratum. Repeated scores remain ties."""
    if type(draws) is not int or draws < 1:
        raise ValueError('Expected positive resampling count')
    groups = {g: [] for g in GROUPS}
    for i in sorted(rows):
        r = rows[i]
        y = metrics.targets(marks[i])['any_role']
        if eligible(r) and y is not None:
            s = r['views']['natural']['scores']
            groups[r['group']].append((s['paired']['any_role'], s['observed']['any_role'], y))

    def delta(batch):
        pos = sum(v[2] for v in batch)
        if not pos:
            return None
        a, b = [metrics._average_precision([(v[j], v[2]) for v in batch], pos) for j in (0, 1)]
        return a - b

    pools = [v for v in groups.values() if v]
    actual = delta([v for g in pools for v in g])
    diffs = []
    rng = Random(318)
    if actual is not None:
        for _ in range(draws):
            d = delta([v for g in pools for v in rng.choices(g, k=len(g))])
            if d is not None:
                diffs.append(d)
    return dict(delta=actual, ci95=previous.prior.paired_reliability._ci95(diffs) if diffs else None,
                draws=draws, valid=len(diffs), seed=318, counts={g: len(v) for g, v in groups.items()})


def measure(rows, marks, scenario='natural'):
    """Keep the same games when comparing interventions. No automatic reclassification."""
    answers = {i: metrics.targets(marks[i]) for i in rows}
    out = {}
    for task in model.TASKS:
        out[task] = {}
        for method in model.METHODS:
            scores = {i: v['views'][scenario]['scores'][method][task] for i, v in rows.items()}
            ids = sorted(rows, key=lambda i: (-scores[i], i))
            pairs = [(scores[i], answers[i][task]) for i in ids]
            top = [y for p, y in pairs[:20]]
            out[task][method] = dict(metrics.binary(pairs), reviewed=len(top), hits=top.count(1),
                                     unresolved=top.count(None),
                                     flagged_unknown=sum(p >= .5 and y is None for p, y in pairs))
    return out


def report():
    rows = predict()
    marks = assess(rows)
    active = {i: r for i, r in rows.items() if eligible(r)}
    unsupported = {i: r for i, r in active.items() if not any(r['views']['natural']['support'])}
    originals = {i: r for i, r in rows.items() if not r['related'] and r['views']['natural']['eligible']
                 and r['views']['natural']['current'] == 'R'}
    stress = {i: r for i, r in originals.items() if r['views']['hidden']['eligible']
              and r['views']['hidden']['current'] != 'R'}
    groups = {g: measure({i: r for i, r in active.items() if r['group'] == g}, marks) for g in GROUPS}
    conflicts = sum(any(a == 'R' and b == 'N' for a, b in zip(y[:2], y[2:])) for y in marks.values())
    return dict(sampling=sampling(rows), paired=paired_ap(active, marks), n=len(active), conflicts=conflicts,
                related=sum(v['related'] for v in rows.values()), original_rpg=len(originals),
                locked=len(rows) - sum(r['related'] for r in rows.values()) - len(active) - len(originals),
                natural=measure(active, marks), tiers=review_tiers(active, marks), groups=groups,
                no_support=measure(unsupported, marks),
                stress={s: measure(stress, marks, s) for s in model.SCENARIOS})


def main():
    p = argparse.ArgumentParser(description=__doc__)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument('--summary', action='store_true')
    mode.add_argument('--json', action='store_true')
    mode.add_argument('--review', choices=model.TASKS)
    mode.add_argument('--explain', type=int)
    p.add_argument('--budget', type=int)
    p.add_argument('--method', choices=model.METHODS)
    a = p.parse_args()
    if (a.budget is not None and (not a.review or a.budget < 1)) or (a.method and not a.review):
        p.error('Use a positive --budget and a --method only with --review')
    if a.review:
        data = queue(predict(), a.review, a.method or 'paired', a.budget or 20)
    elif a.explain is not None:
        r = predict().get(a.explain)
        if r is None:
            p.error('Unknown game')
        params = model.parameters()
        terms = {k: model.contributions(r['record'], params, 'natural', k) for k in model.TASKS}
        data = dict(eligible=eligible(r), views=r['views'], mechanics=r['mechanics'],
                    natural_paired_logits=terms, suggestion=None)
    else:
        data = report()
        if not a.json:
            print('Natural non-RPGs:', data['n'], 'paired minus observed AP:', data['paired'])
            for k, methods in data['natural'].items():
                for name, v in methods.items():
                    print(k, name, 'AP', v['average_precision'], 'Brier', v['brier'],
                          'top hits/unknown', v['hits'], v['unresolved'])
            return
    print(json.dumps(data, indent=2, allow_nan=False))


if __name__ == '__main__':
    main()
