"""Replay missing-source training and separate primary and secondary RPG evidence."""
import argparse
from collections import Counter
import hashlib
import json

if __package__:
    from . import fit_role_model as training, paired_reliability, role_metrics
else:
    import fit_role_model as training
    import paired_reliability
    import role_metrics


model = training.model
history = training.role_history
prior = history.previous
BASE = prior.BASE
GROUPS = ('general', 'mention', 'loop', 'role')
VIEWS = ('baseline', 'main', 'secondary', 'any_role', 'removal', 'uncertain')
BUDGETS = (5, 10, 20, 30)
DIGESTS = {
    'sampling': 'a9761a36de867941b526e5f4d27ba3e02b855a48dca0693784c01b4879209bc8',
    'holdout': '5d78dbe52c360bac641ba1f03b974242ccffbf6545a8af2fbb1af9d09ef73bb0',
    'assessment': '683f09fc2176acdfdcaf807e75d644db32c83b0cb262ad4810c890911ff8375e',
}


def _read(part):
    path = model.PARAMS.with_name(f'classification-role-{part}.json')
    body = path.read_bytes().replace(b'\r\n', b'\n')
    if hashlib.sha256(body).hexdigest() != DIGESTS[part]:
        raise ValueError('Unexpected role study file')
    data = json.loads(body)
    if part == 'assessment' and data.get('source') != DIGESTS['holdout']:
        raise ValueError('Ratings belong to another panel')
    return data['rows']


def sampling(rows):
    seen = history.all_ids()
    counts = {g: Counter() for g in GROUPS}
    paired = set()
    for i, group, date, source, status in _read('sampling'):
        if (type(i) is not int or i <= 0 or i in seen or group not in GROUPS
                or source != group + '-snapshot'):
            raise ValueError('Reused or invalid game')
        seen.add(i)
        if status in ('included', 'related'):
            r = rows.get(i)
            if (not r or (group, int(date[:4]), status == 'related')
                    != (r['group'], r['year'], r['related'])):
                raise ValueError('Misaligned paired game')
            paired.add(i)
        elif not status.startswith(('en_', 'zh_')):
            raise ValueError('Unexplained exclusion')
        counts[group]['sampled'] += 1
        counts[group][status] += 1
    if paired != rows.keys():
        raise ValueError('Unaccounted pair')
    return counts


def unpack(features):
    scores, signs = features
    evidence = {'en': {}, 'zh': {}}
    for (lang, name), values in zip(model.cal.VIEW_KEYS, scores, strict=True):
        evidence[lang][name] = dict(scores=values)
    model.channels(signs)
    return evidence, signs


def replay(panel, params, scenario='natural'):
    if scenario not in model.SCENARIOS:
        raise ValueError('Invalid masking scenario')
    rows, entries = {}, []
    for i, group, year, genres, tags, known, related, plain, masked in panel:
        if (type(i) is not int or i <= 0 or i in rows or type(related) is not bool or type(known) is not bool
                or type(year) is not int or not 1990 <= year <= 2024):
            raise ValueError('Invalid holdout')
        model.base.observe(genres, tags)
        original = genres
        if scenario in ('genre', 'both', 'lexical'):
            genres = training.masked_genres(genres)
        if scenario == 'no_tags':
            tags = []
        evidence, signs = unpack(masked if scenario == 'lexical' and masked is not None else plain)
        if scenario == 'lexical' and any({'explicit', 'hybrid'}.intersection(v) for v in signs.values()):
            raise ValueError('Role name leaked into stripped evidence')
        rows[i] = dict(group=group, year=year, related=related, genres=genres, tags=tags,
                       evidence=evidence, signs=signs, edited=masked is not None)
        entries.append((i, original if known else genres, known))
    current, locked = BASE.priority_table.baseline(rows, entries, BASE.REVIEW.CATEGORIES)
    hide = scenario in ('both', 'lexical')
    for i, r in rows.items():
        r['result'] = model.decide(current[i], i in locked, r['evidence'], r['signs'],
                                   r['genres'], r['tags'], params, hide_role_tags=hide)
        visible = [(rank, t) for rank, t in enumerate(r['tags'], 1)
                   if not hide or t not in model.base.ROLE_TAGS]
        r['tag_ranks'] = [rank for rank, _ in visible]
        r['tags'] = [t for _, t in visible]
        BASE.checked(r)
    return rows


def predict(scenario='natural'):
    rows = replay(_read('holdout'), model.parameters(), scenario)
    sampling(rows)
    return rows


def assess(rows):
    answers = {}
    for i, marks in _read('assessment'):
        if type(i) is not int or i in answers:
            raise ValueError('Invalid or repeated rating')
        role_metrics.targets(marks)
        answers[i] = marks
    if answers.keys() != rows.keys():
        raise ValueError('Rating mismatch')
    return answers


def queue(rows, view='main', budget=20):
    """Rank on model outputs only. No marks, source stratum or names."""
    if type(budget) is not int or budget <= 0 or view not in VIEWS:
        raise ValueError('Invalid review request')
    out = []
    for i, row in rows.items():
        r = BASE.checked(row)
        if row['related'] or not r['eligible']:
            continue
        current = r['current']
        if view != 'uncertain' and (current == 'R') != (view == 'removal'):
            continue
        p = r['role']
        if view == 'baseline':
            score = r['forecasts']['adaptive']['R']
        elif view == 'uncertain':
            score = 1 - max(p[k] for k in ('main', 'secondary', 'absent'))
        elif view == 'removal':
            score = 1 - p['main']
        else:
            score = p[view]
        out.append(dict(appid=i, score=score, role=p, cues=r['cues'], current=current,
                        simulation=r['labels']['robust'], guarded=r['labels']['guarded'],
                        suggestion=None))
    return sorted(out, key=lambda v: (-v['score'], v['appid']))[:budget]


def yields(rows, marks):
    output = {}
    for view in VIEWS:
        ranked = queue(rows, view, max(BUDGETS))
        output[view] = {}
        for n in BUDGETS:
            refs = [role_metrics.targets(marks[r['appid']]) for r in ranked[:n]]
            counts = dict(reviewed=len(refs))
            for k in ('main', 'secondary', 'any_role'):
                counts[k] = sum(r[k] == 1 for r in refs)
                counts[k + '_unknown'] = sum(r[k] is None for r in refs)
            counts['non_role_primary'] = sum(r['main'] == 0 for r in refs)
            output[view][str(n)] = counts
    return output


def measure(rows, marks):
    batch = {i: BASE.checked(r) for i, r in rows.items() if not r['related']}
    refs = {i: BASE.consensus(marks[i][:2]) for i in batch}
    targets = {i: role_metrics.targets(marks[i]) for i in batch}
    stats = {}
    for k in model.POLICIES:
        s = BASE.compare(batch, refs, k)
        s['utility'] = s['gains'] - 2 * s['losses']
        stats[k] = s
    dist = {key: prior.old.metrics.calibration([(r['forecasts'][key], refs[i])
                                               for i, r in batch.items() if refs[i] != '?'])
            for key in model.HEADS}
    roles = {k: role_metrics.binary([(r['role'][k], targets[i][k]) for i, r in batch.items()])
             for k in ('main', 'secondary', 'any_role')}
    roles['conditional'] = role_metrics.binary([(r['conditional'], training.conditional_label(marks[i]))
                                                for i, r in batch.items() if refs[i] not in ('R', '?')])
    roles['baseline_any'] = role_metrics.binary([(r['forecasts']['adaptive']['R'], targets[i]['any_role'])
                                                 for i, r in batch.items()])
    return dict(n=len(batch), known=sum(y != '?' for y in refs.values()), policies=stats, roles=roles,
                calibration={k: {f: v[f] for f in ('brier', 'nll', 'ece')} for k, v in dist.items()})


def report():
    rows = predict()
    marks = assess(rows)
    main = measure(rows, marks)
    groups = {k: measure({i: r for i, r in rows.items() if r['group'] == k}, marks) for k in GROUPS}
    cases = {}
    for scenario in model.SCENARIOS[1:]:
        altered = predict(scenario)
        selected = {i: r for i, r in altered.items() if scenario == 'no_tags' or (
            rows[i]['result']['eligible'] and rows[i]['result']['current'] == 'R'
            and r['result']['eligible'] and r['result']['current'] != 'R')}
        cases[scenario] = measure(selected, marks)
    pairs = []
    for i, row in rows.items():
        r = BASE.checked(row)
        y = BASE.consensus(marks[i][:2])
        if not row['related'] and r['eligible'] and y != '?':
            pairs.append((i, row['group'], r['current'], r['labels']['adaptive'], r['labels']['robust'], y))
    return dict(main=main, sampling=sampling(rows), groups=groups, ranking=yields(rows, marks),
                original_role=sum(not r['related'] and r['result']['eligible'] and r['result']['current'] == 'R'
                                  for r in rows.values()),
                inconsistent=sum(not r['related'] and ('R', 'N') in zip(marks[i][:2], marks[i][2:])
                                 for i, r in rows.items()),
                stress=cases, paired=paired_reliability.stratified(pairs, seed=315),
                edited=sum(r['edited'] and not r['related'] for r in rows.values()),
                locked=sum(not r['related'] and not r['result']['eligible'] for r in rows.values()))


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    command = p.add_mutually_exclusive_group()
    command.add_argument('--summary', action='store_true')
    command.add_argument('--json', action='store_true')
    command.add_argument('--review', choices=VIEWS)
    command.add_argument('--explain', type=int, metavar='APPID')
    p.add_argument('--budget', type=int)
    args = p.parse_args(argv)
    if args.budget is not None and (not args.review or args.budget <= 0):
        p.error('--budget requires --review and a positive count')
    if args.review:
        data = queue(predict(), args.review, args.budget or 20)
    elif args.explain is not None:
        rows = predict()
        if args.explain not in rows:
            p.error('Unknown game')
        r = rows[args.explain]
        data = dict(r['result'], related=r['related'], by_language=r['signs'])
    else:
        data = report()
        if not args.json:
            panel = data['main']
            print(f"Primary agreements: {panel['known']} / {panel['n']}")
            for k, v in panel['policies'].items():
                misses = v['reverse']
                print(f"{k:12} {v['hits']} hits, +{v['gains']} -{v['losses']}, "
                      f"RPG recovered {misses['tp']} of {misses['tp'] + misses['fn']}, "
                      f"false additions {misses['fp']}")
            print("Secondary RPG:", panel['roles']['secondary'])
            return
    print(json.dumps(data, allow_nan=False, indent=2))


if __name__ == '__main__':
    main()
