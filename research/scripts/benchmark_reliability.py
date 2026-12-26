"""Replay ID2-3.14 over public games. Ranking and counterfactuals never read assessments."""
import argparse
from collections import Counter
import hashlib
import json

if __package__:
    from . import benchmark_confidence as old, metadata_reliability as model, paired_reliability
else:
    import benchmark_confidence as old
    import metadata_reliability as model
    import paired_reliability


BASE = old.BASE
CODES = model.cal.CLASSES
KEYS = ('retain', 'selective', 'confident', 'supported', *model.DESIGNS, 'counter')
BUDGETS = (5, 10, 20, 30, 50)
MASKS = ('none', 'genre', 'both', 'no_tags')
DIGESTS = {
    'sampling': '3f6e67b546b50d4081b99bf00f0bc06dfc8a3010d20ae39d6fe63d27dd55058d',
    'holdout': '0bf6b18886d4ef7fdc2a45f785b0806c2df45a04aecbd3831bb2428a143ddb7f',
    'assessment': 'a0ef1330946c109f134c2e78fd53a9831e2842349c959a6a30463439cb887862',
}


def _read(part):
    path = model.PARAMS.with_name(f'classification-reliability-{part}.json')
    body = path.read_bytes().replace(b'\r\n', b'\n')
    if hashlib.sha256(body).hexdigest() != DIGESTS[part]:
        raise ValueError('Unexpected reliability experiment data')
    obj = json.loads(body)
    if part == 'assessment' and obj.get('source') != DIGESTS['holdout']:
        raise ValueError('Assessment belongs to another panel')
    return obj['rows']


def sampling(rows):
    counts = {k: Counter() for k in old.GROUPS}
    seen = old.prior.history() | {r[0] for r in old.prior._read('sampling') + old._read('sampling')}
    paired = set()
    for i, group, date, source, status in _read('sampling'):
        if (type(i) is not int or i <= 0 or i in seen or group not in counts
                or not isinstance(source, str) or source.partition('-')[0] != group):
            raise ValueError('Invalid or reused game')
        seen.add(i)
        if status in ('included', 'related'):
            row = rows.get(i)
            if (not row or group != row['group'] or int(date[:4]) != row['year']
                    or row['related'] != (status == 'related')):
                raise ValueError('Invalid paired record')
            paired.add(i)
        elif not status.startswith(('zh_', 'en_')):
            raise ValueError('Unknown exclusion')
        counts[group]['sampled'] += 1
        counts[group][status] += 1
    if paired != rows.keys():
        raise ValueError('Unaccounted pair')
    return counts


def mask_sources(genres, tags, mask):
    model.observe(genres, tags)
    if mask not in MASKS:
        raise ValueError('Unknown intervention')
    if mask in ('genre', 'both'):
        genres = [g for g in genres if model.GENRES.get(g.strip().casefold()) != 'R']
    return genres, [] if mask == 'no_tags' else tags


def predict(mask='none'):
    entries, rows = [], {}
    for i, group, year, genres, tags, known, related, evidence, signs in _read('holdout'):
        if (type(i) is not int or i in rows or type(related) is not bool or type(known) is not bool
                or type(year) is not int or not 1990 <= year <= 2024):
            raise ValueError('Invalid public game')
        genres, tags = mask_sources(genres, tags, mask)
        rows[i] = dict(group=group, year=year, related=related, evidence=evidence, signs=signs,
                       genres=genres, tags=tags)
        entries.append((i, genres, known))
    sampling(rows)
    current, locked = BASE.priority_table.baseline(rows, entries, BASE.REVIEW.CATEGORIES)
    params = model.parameters()
    for i, r in rows.items():
        r['result'] = model.decide(current[i], i in locked, r['evidence'], r['signs'], r['genres'],
                                   r['tags'], params, hide_role_tags=mask == 'both')
        if mask == 'both':
            r['tags'] = [t for t in r['tags'] if t not in model.ROLE_TAGS]
        BASE.checked(r)
    return rows


def assess(rows):
    result = {}
    for i, marks in _read('assessment'):
        if (type(i) is not int or i in result or not isinstance(marks, str) or len(marks) != 4
                or any(c not in (*CODES, '?') for c in marks[:2]) or any(c not in 'YN?' for c in marks[2:])):
            raise ValueError('Invalid assessment')
        result[i] = marks
    if rows.keys() != result.keys():
        raise ValueError('Mismatched assessment')
    return result


def queue(rows, view='errors', budget=30, source='adaptive'):
    """Prioritize possible table errors or overlooked RPGs. Keep unresolved cases in the budget."""
    if (view not in ('errors', 'role', 'role_loss', 'changes') or source not in ('joint', 'adaptive')
            or type(budget) is not int or budget <= 0):
        raise ValueError('Invalid queue request')
    output = []
    for i, row in rows.items():
        r = BASE.checked(row)
        if row['related'] or not r['eligible']:
            continue
        current = r['current']
        choices = r['labels']
        if ((view == 'role' and current == 'R') or (view == 'role_loss' and current != 'R')
                or (view == 'changes' and choices['adaptive'] == choices['confident'])):
            continue
        p = r['forecasts'][source]
        score = p['R'] if view == 'role' else 1 - p[current]
        choice, reason = model.gate(p, current, True)
        conflict = model.counterevidence(current, choice, r['direct'])
        output.append(dict(appid=i, source=source, score=score, current=current, candidate=model.previous._winner(p),
                           before=choices['confident'], after=choices['adaptive'], reason=reason,
                           conflict=conflict, observation=r['observation'], direct=r['direct'],
                           probabilities=p, suggestion=None))
    return sorted(output, key=lambda x: (-x['score'], x['appid']))[:budget]


def explain(rows, appid):
    if __package__:
        from . import reliability_inference as local
    else:
        import reliability_inference as local

    row = rows[appid]
    r = BASE.checked(row)
    x = model.views(row['evidence'], r['current'])
    info = local.explain('adaptive', r['current'], x, r['observation'], model.parameters(), r['eligible'])
    return dict(info, appid=appid, related=row['related'], protected=r['protected'],
                confident=r['labels']['confident'], conflict=r['conflict'], direct=r['direct'])


def review_yield(rows, refs, view):
    result = {}
    for key in ('joint', 'adaptive'):
        order = queue(rows, view, max(BUDGETS), key)
        result[key] = {}
        for n in BUDGETS:
            subset = order[:n]
            positives = unknown = 0
            for item in subset:
                y = refs[item['appid']]
                if y == '?':
                    unknown += 1
                elif (y == 'R' if view == 'role' else y != item['current']):
                    positives += 1
            result[key][str(n)] = dict(reviewed=len(subset), found=positives, unresolved=unknown)
    return result


def measure(batch, refs, *, full=False):
    if batch.keys() != refs.keys() or any(y not in (*CODES, '?') for y in refs.values()):
        raise ValueError('Mismatched references')
    known = {i: y for i, y in refs.items() if y != '?'}
    policies = {}
    for key in KEYS:
        stats = BASE.compare(batch, refs, key)
        stats['utility'] = stats['gains'] - model.previous.COST * stats['losses']
        if full:
            labels = {i: r['labels'][key] for i, r in batch.items()}
            stats['switches'] = old.change_risk(batch, refs, labels)
        policies[key] = stats if full else stats['hits']
    report = dict(n=len(refs), known=len(known), policies=policies)
    if full:
        report['calibration'] = {}
        for key in ('joint', *model.DESIGNS):
            pairs = [(batch[i]['forecasts'][key], y) for i, y in known.items()]
            report['calibration'][key] = old.metrics.calibration(pairs)
    return report


def source_audit(batch, refs):
    """How well did p(current) anticipate the correctness of the original class?"""
    result = {}
    for i, r in batch.items():
        if not r['eligible'] or refs[i] == '?':
            continue
        c = r['current']
        obs = r['observation']
        w = obs['weights']
        alignment = ('silent' if not w else 'opposed' if c not in w else
                     'mixed' if len(w) > 1 else 'aligned')
        for group in ('all', 'specific' if c in obs['specific'] else 'broad_or_missing', alignment):
            entry = result.setdefault(group, dict(n=0, correct=0, joint=0, adaptive=0))
            entry['n'] += 1
            entry['correct'] += int(c == refs[i])
            for key in ('joint', 'adaptive'):
                entry[key] += (r['forecasts'][key][c] - (c == refs[i])) ** 2
    for entry in result.values():
        for key in ('joint', 'adaptive'):
            entry[key] /= entry['n']
    return result


def report():
    rows = predict()
    marks = assess(rows)
    batch = {i: BASE.checked(row) for i, row in rows.items() if not row['related']}
    refs = {i: BASE.consensus(marks[i][:2]) for i in batch}

    def subset(ids):
        return measure({i: batch[i] for i in ids}, {i: refs[i] for i in ids})

    groups = {g: subset([i for i in batch if rows[i]['group'] == g]) for g in old.GROUPS}
    groups['targeted'] = subset([i for i in batch if rows[i]['group'] != 'general'])
    readers = {key: measure(batch, {i: marks[i][j] for i in batch}) for j, key in enumerate(('en', 'zh'))}
    paired = {}
    for key in ('confident', 'refit'):
        pairs = [(i, rows[i]['group'], r['current'], r['labels'][key], r['labels']['adaptive'], refs[i])
                 for i, r in batch.items() if r['eligible'] and refs[i] != '?']
        paired[key] = paired_reliability.stratified(pairs)
    masks = {}
    for mask in MASKS[1:]:
        stress = predict(mask)
        selected = {i: stress[i]['result'] for i, r in batch.items() if mask == 'no_tags'
                    or (r['eligible'] and r['current'] == 'R' and stress[i]['result']['eligible']
                        and stress[i]['result']['current'] != 'R')}
        masks[mask] = measure(selected, {i: refs[i] for i in selected}, full=True)
    ranking = {v: review_yield(rows, refs, v) for v in ('errors', 'role', 'role_loss')}
    return dict(sampling=sampling(rows), main=measure(batch, refs, full=True), groups=groups,
                readers=readers, paired=paired, sources=source_audit(batch, refs), stress=masks,
                ranking=ranking, locked=sum(not r['eligible'] for r in batch.values()))


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    cmd = p.add_mutually_exclusive_group()
    cmd.add_argument('--summary', action='store_true', help='Show hits, gains and damage (default)')
    cmd.add_argument('--explain', type=int, metavar='APPID')
    cmd.add_argument('--json', action='store_true', help='Include metrics and paired intervals')
    cmd.add_argument('--review', choices=('errors', 'role', 'role_loss', 'changes'))
    p.add_argument('--budget', type=int)
    args = p.parse_args(argv)
    if args.budget is not None and (not args.review or args.budget <= 0):
        p.error('--budget needs --review and a positive integer')
    if args.explain is not None:
        rows = predict()
        if args.explain not in rows:
            p.error('Not in this paired panel')
        data = explain(rows, args.explain)
    elif args.review:
        data = queue(predict(), args.review, args.budget or 30)
    else:
        data = report()
        if not args.json:
            panel = data['main']
            print(f"Independent panel: {panel['known']} agreements / {panel['n']} games")
            for k, stats in panel['policies'].items():
                print(f"{k:12} {stats['hits']:3} hits, +{stats['gains']} -{stats['losses']}, "
                      f"utility {stats['utility']}")
            return
    print(json.dumps(data, indent=2))


if __name__ == '__main__':
    main()
