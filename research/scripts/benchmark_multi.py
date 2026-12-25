"""Public RPG conflict benchmark. Fit on previous panels only. No Steam access or writes."""
import argparse
from collections import Counter
from functools import lru_cache
import json
from pathlib import Path
import sys

if __package__:
    from . import multi_model as multi
else:
    import multi_model as multi


guard, prior = multi.guard, multi.prior
MODES = guard.model.MODES
PANELS = ('reviews', 'names')
DIGESTS = {
    'development': '744177f3ac7be461ff6564ab05a4821d1fe12ba67dc2a0dd45a12e2c8c192135',
    'holdout': '765ffde9410fe5872872cdae5d3805c0e2ce32848be6bafccd91be9d95bc74f9',
    'assessment': 'ed80ed558b09e870ccaf138ae12cb2cdb54d93f9034db7dbbc3f60163cf5ccf0',
}


def _read(name):
    path = prior.previous.BASE.PROBE.with_name(f'classification-multi-{name}.json')
    data, digest = prior.previous.BASE.sample._read(path)
    if digest != DIGESTS[name] or name == 'assessment' and data.get('source') != DIGESTS['holdout']:
        raise ValueError('Unexpected multi-candidate fixture')
    return data['rows']


def development():
    history, first, second = guard.predict()
    old = prior.panels({i: row['trial'] for i, row in history.items()})
    valid = set(old['original']) | set(old['generic']) | set(old['strict'])
    refs = {i: code[0] for i, code in prior.ratings(history).items()}
    inputs = {i: [genres, ranks] for (_, i, _, _, _, ranks, *_), (j, genres, _) in
              zip(prior._read('probe'), prior._read('genres'), strict=True) if i == j}
    for name, panel, file in [('probe', first, 'ratings'), ('second', second, 'second-ratings')]:
        valid.update(i for i, row in panel.items() if not row['related'])
        refs.update({i: code[0] for i, code in guard.aligned(panel, guard._read(file)).items()})
        inputs.update({i: [genres, ranks] for i, _, _, _, ranks, _, genres, *_ in guard._read(name)})
    all_rows = history | first | second
    cutoffs = guard.model.fit_cutoffs()
    data = {m: {} for m in MODES}
    for (i, row), (key, control, extra) in zip(all_rows.items(), _read('development'), strict=True):
        if type(key) is not int or i != key or (i in history) != (control is not None):
            raise ValueError('Development mismatch')
        if i not in valid or refs[i] == '?':
            continue
        if i in history:
            results = guard._decisions(row['trial'], row['cues'], row['current'], control,
                                       cutoffs, row['protected'])
            row = dict(row, control=control, results=results)
        for m in MODES:
            item = multi.prepare(row, *inputs[i], extra, m)
            data[m][i] = (item, refs[i])
    return data, set(all_rows) | prior.fit()[1]


@lru_cache(maxsize=1)
def fit():
    data, seen = development()
    return {m: multi.train(data[m]) for m in MODES}, seen


def third_ties(result):
    """Return all alternatives tied at the third display position, not just the deterministic winner."""
    return [k for k, value in result['scores'].items()
            if k not in result['lists']['pair'] and value == result['scores'][result['third']]]


def explain(item, trained):
    result = multi.choose(item, trained)
    contributions = {c: multi.model.score(multi.features(item, c), trained['weights'])[1]
                     for c in result['lists']['expanded']}
    return dict(result, third_ties=third_ties(result), sources=item, contributions=contributions)


def inspect_local(entry):
    item = multi.inspect_local(entry, prior.fit()[0], guard.model.fit_cutoffs())
    mode = 'combined' if item['ranks'] else 'profile'
    return dict(mode=mode, **explain(item, fit()[0][mode]))


def predict():
    """Only development references can be read when ranking the holdout."""
    trained, seen = fit()
    models = prior.fit()[0]
    entries = _read('holdout')
    rows = guard._new([row[1:10] for row in entries], seen, models)
    cutoffs = guard.model.fit_cutoffs()
    out = {}
    for phase, i, _, _, _, ranks, _, genres, _, _, controls, extra in entries:
        if phase not in PANELS:
            raise ValueError('Unknown sampling window')
        row = rows[i]
        row['control'] = controls
        row['results'] = guard._decisions(row['trial'], row['cues'], row['current'],
                                          controls, cutoffs, row['protected'])
        items = {mode: multi.prepare(row, genres, ranks, extra, mode) for mode in MODES}
        out[i] = dict(phase=phase, related=row['related'], year=row['year'], anchor=row['anchor'],
                      items=items, results={m: multi.choose(items[m], trained[m]) for m in MODES})
    return out


def review(rows, mode):
    """Include disagreements that the safeguards defer, including ties with the current class."""
    entries = []
    for i, row in rows.items():
        result = row['results'][mode]
        if row['related'] or not result['eligible']:
            continue
        labels = result['labels']
        if result['reason'] != 'tie' and all(value == result['current'] for value in labels.values()):
            continue
        entries.append(dict(appid=i, phase=row['phase'], current=result['current'],
                            choices=result['lists']['expanded'], third_ties=third_ties(result),
                            labels=labels, gap=result['gap'],
                            reason=result['reason'], suggestion=None))
    return sorted(entries, key=lambda r: (r['reason'] != 'passes_screen', -r['gap'], prior.tie(r['appid'])))


def third_changes(rows, mode):
    """Surface changed winners even if their small margins put them last in the main queue."""
    return [entry for entry in review(rows, mode) if entry['labels']['pair'] != entry['labels']['expanded']]


def assess(rows):
    refs = guard.aligned(rows, _read('assessment'))
    if any(not isinstance(v, str) or len(v) != 2 or any(y not in (*multi.CLASSES, '?') for y in v)
           for v in refs.values()):
        raise ValueError('Invalid independent readings')
    return refs


def measure(rows, refs, mode):
    if not rows or refs.keys() != rows.keys() or mode not in MODES or any(
            y not in (*multi.CLASSES, '?') for y in refs.values()):
        raise ValueError('Expected aligned readings')
    results = {i: row['results'][mode] for i, row in rows.items()}
    known = {i for i, y in refs.items() if y != '?'}
    original = {i for i in known if results[i]['current'] == refs[i]}
    eligible = {i for i, v in results.items() if v['eligible']}
    rpg = {i for i in original if refs[i] == 'R'}
    first = next(iter(results.values()))
    lists, policies = {}, {}
    covered = {name: {i for i in known if refs[i] in results[i]['lists'][name]}
               for name in first['lists']}
    for name, hits in covered.items():
        lists[name] = dict(slots=sum(len(v['lists'][name]) for v in results.values()), hits=len(hits),
                           eligible_hits=len(hits & eligible),
                           recovered=len(hits - covered['pair']), displaced=len(covered['pair'] - hits))
    ties = {i: third_ties(result) for i, result in results.items() if len(third_ties(result)) > 1}
    could_hit = {i for i in known & ties.keys() if refs[i] in ties[i]}
    fixed = covered['expanded'] - could_hit
    tied = dict(rows=len(ties), known=len(known & ties.keys()), hits_min=len(fixed),
                hits_max=len(fixed | could_hit), expected=len(fixed) + sum(1 / len(ties[i]) for i in sorted(could_hit)))
    for method in first['labels']:
        changed = {i for i, v in results.items() if v['labels'][method] != v['current']}
        if not changed <= eligible:
            raise ValueError('Ineligible simulated change')
        right = {i for i in known if results[i]['labels'][method] == refs[i]}
        gained, lost = right - original, original - right
        wrong = (changed & known) - gained - lost
        evaluated = changed & known
        policies[method] = dict(
            changed=len(changed), changed_unknown=len(changed - known), matched=len(right),
            gained=len(gained), lost=len(lost), lost_rpg=len(lost & rpg), wrong_to_other_wrong=len(wrong),
            uncorrected=len(known - original - gained), gained_outside_pair=len(gained - covered['pair']),
            error_among_known_changes=(len(lost | wrong) / len(evaluated)) if evaluated else None,
            net={str(cost): len(gained) - cost * len(lost) for cost in (1, 3, 5)})
    # Post-hoc sensitivity only. Neither predictions nor the fitted cutoff use these results.
    sensitivity = []
    for scale in (0, .25, .5, .75, 1, 1.25, 1.5):
        cutoff = round(first['cutoff'] * scale, 10)
        active = {i for i, v in results.items()
                  if v['labels']['expanded'] != v['current'] and v['gap'] > cutoff}
        good = {i for i in active & known if results[i]['labels']['expanded'] == refs[i]}
        sensitivity.append(dict(scale=scale, cutoff=cutoff, changed=len(active), gained=len(good),
                                lost=len(active & original), lost_rpg=len(active & rpg),
                                changed_unknown=len(active - known),
                                wrong_to_other_wrong=len((active & known) - good - original)))
    # Compare a fixed scorer on two versus three choices, independent of the original table.
    pair, expanded = ({i for i in known if results[i]['labels'][m] == refs[i]}
                      for m in ('pair', 'expanded'))
    switched = {i for i, v in results.items() if v['labels']['pair'] != v['labels']['expanded']}
    deferred = {i for i, v in results.items() if v['labels']['expanded'] != v['labels']['guarded']}
    return dict(available=len(rows), scored=len(known), unknown=len(rows)-len(known), eligible=len(eligible),
                protected=sum(r['items'][mode]['protected'] for r in rows.values()),
                eligible_known=len(known & eligible), correct_rpg=len(rpg), lists=lists, third_ties=tied, policies=policies,
                rerank=dict(changed=len(switched), gained=len(expanded-pair), lost=len(pair-expanded),
                            unknown=len(switched-known), other_wrong=len((switched & known) - pair - expanded)),
                deferred=dict(total=len(deferred), prevented_losses=len(deferred & original),
                              missed_gains=len(deferred & expanded), unknown=len(deferred-known),
                              other_wrong=len((deferred & known) - original - expanded)),
                review=len(review(rows, mode)), sensitivity=sensitivity)


def report():
    rows = predict()
    refs = assess(rows)
    valid = {i: r for i, r in rows.items() if not r['related']}
    same = {i: refs[i][0] if refs[i][0] == refs[i][1] else '?' for i in valid}
    groups = {'all': valid}
    for phase in PANELS:
        groups[phase] = {i: r for i, r in valid.items() if r['phase'] == phase}
    for anchor in (122, 4231):
        for partner in 'AS':
            groups[f'{anchor}_{partner}'] = {
                i: r for i, r in valid.items() if r['anchor'] == anchor
                and r['items']['profile']['pair'][0] == partner}
    for recent, name in ((True, 'since_2025'), (False, 'before_2025')):
        groups[name] = {i: r for i, r in valid.items() if (r['year'] >= 2025) == recent}
    panels = {}
    for name, data in groups.items():
        panels[name] = {m: measure(data, {i: same[i] for i in data}, m) for m in MODES} if data else None
    individual = {key: {m: measure(valid, {i: refs[i][j] for i in valid}, m) for m in MODES}
                  for j, key in enumerate(('x', 'y'))}
    counts = Counter('uncertain' if '?' in refs[i] else 'agree' if same[i] != '?' else 'disagree'
                     for i in valid)
    return dict(training=fit()[0], available=len(rows), related=len(rows)-len(valid),
                agreement=dict(counts), panels=panels, individual=individual)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--review', choices=MODES, help='Show all eligible disagreements without readings')
    group.add_argument('--third', choices=MODES, help='Inspect only cases whose winner changes on expansion')
    group.add_argument('--explain', type=int, metavar='APPID', help='Inspect held-out scores without readings')
    group.add_argument('--input', type=Path, help='One anonymous, locally supplied example')
    group.add_argument('--summary', action='store_true', help='Overall counts for both variants')
    args = parser.parse_args(argv)
    try:
        if args.input:
            result = inspect_local(prior.previous.BASE.sample._read(args.input)[0])
        elif args.review:
            result = review(predict(), args.review)
        elif args.third:
            result = third_changes(predict(), args.third)
        elif args.explain is not None:
            row = predict().get(args.explain)
            if row is None:
                raise ValueError('Unknown holdout AppID')
            result = dict(phase=row['phase'], related=row['related'],
                          models={m: explain(row['items'][m], fit()[0][m]) for m in MODES})
        else:
            result = report()
            if args.summary:
                result = dict(agreement=result['agreement'], related=result['related'], **result['panels']['all'])
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
