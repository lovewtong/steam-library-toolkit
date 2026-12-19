"""Compare selective classifiers on a new public panel, without changing library data."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
import sys

if __package__:
    from . import cost_risk as risk, narrative_review as narrative
else:
    import cost_risk as risk
    import narrative_review as narrative


previous = risk.previous
MODES = previous.MODES
DIGESTS = {
    'narrative': '3250e66a38ec8069fb284a9849e4f2fceb912a79feb99f141008c1baca6c87d1',
    'choices': 'b5f178d03ba15ed92e5b5fd51f185196044bc21311aace29051e1abb79a398fb',
    'holdout': '5a1cd73f4056576e9f99abf0ff221390be15a6844580e03d09509f9194c18f5b',
    'assessment': '626e33f27faabaf40fc4f0865bb1738ca6ad0afdc0cc09d3df953f10b20ad676',
}


def _read(name):
    path = previous.prior.previous.BASE.PROBE.with_name(f'classification-risk-{name}.json')
    data, digest = previous.prior.previous.BASE.sample._read(path)
    source = {'assessment': 'holdout', 'choices': 'narrative'}.get(name)
    if digest != DIGESTS[name] or (source and data.get('source') != DIGESTS[source]):
        raise ValueError('Unexpected risk fixture')
    return data['rows']


def predict():
    models, seen = risk.fit()
    entries = _read('holdout')
    rows = previous.guard._new([e[:9] for e in entries], seen, previous.prior.fit()[0])
    cutoffs = previous.guard.model.fit_cutoffs()
    out = {}
    for i, _, _, _, ranks, _, genres, _, _, controls, extra, cues in entries:
        row = rows[i]
        row['control'] = controls
        row['results'] = previous.guard._decisions(row['trial'], row['cues'], row['current'],
                                                   controls, cutoffs, row['protected'])
        items = {m: risk.multi.prepare(row, genres, ranks, extra, m) for m in MODES}
        out[i] = dict(related=row['related'], year=row['year'], anchor=row['anchor'], items=items,
                      results={m: risk.decide(items[m], cues, models[m]) for m in MODES})
    return out


def checked_result(row, mode):
    item, r = row['items'][mode], row['results'][mode]
    active = not item['protected'] and item['current'] in item['pair']
    changed = any(y != item['current'] for y in r['labels'].values())
    if (r['eligible'] != active or r['current'] != item['current'] or r['suggestion'] is not None
            or not active and (changed or r['review'])):
        raise ValueError('Unexpected change or review of a protected or out-of-scope entry')
    return r


def review(rows, mode):
    queue = []
    for i, row in rows.items():
        r = checked_result(row, mode)
        if row['related'] or not r['review']:
            continue
        queue.append(dict(appid=i, **{k: r[k] for k in (
            'current', 'labels', 'plausible', 'third_winner', 'reason', 'utility', 'cues', 'suggestion')}))
    return sorted(queue, key=lambda r: (not r['third_winner'], r['utility'] is None,
                                        -(r['utility'] or 0), previous.prior.tie(r['appid'])))


def assess(rows):
    refs = previous.guard.aligned(rows, _read('assessment'))
    if any(not isinstance(v, str) or len(v) != 4 or any(y not in (*risk.CLASSES, '?') for y in v[:2])
           or any(y not in 'YN?' for y in v[2:]) for v in refs.values()):
        raise ValueError('Expected two class and two choice readings')
    return refs


def metrics(group, labels, key):
    gained = lost = wrong = uncertain = lost_rpg = third_gains = matched = missed = 0
    for i, r in group.items():
        old, new, y = r['current'], r['labels'][key], labels[i]
        if y == '?':
            uncertain += old != new
            continue
        matched += new == y
        missed += old != y and new != y
        if new == old:
            continue
        if new == y:
            gained += 1
            third_gains += new == r['third']
        elif old == y:
            lost += 1
            lost_rpg += y == 'R'
        else:
            wrong += 1
    changes = gained + lost + wrong
    net = gained - risk.LOSS * lost - risk.WRONG * wrong - risk.EDIT * changes
    return dict(matched=matched, gained=gained, third_gains=third_gains, lost=lost, lost_rpg=lost_rpg,
                missed=missed, wrong_to_wrong=wrong, changed_unknown=uncertain, changes=changes + uncertain,
                net=round(net, 4), worst=round(net - (risk.LOSS + risk.EDIT) * uncertain, 4),
                best=round(net + (1 - risk.EDIT) * uncertain, 4))


def calibration(group, labels, beta):
    batch = [(r, labels[i]) for i, r in group.items() if r['eligible'] and labels[i] != '?']
    if not batch:
        return dict(n=0)
    size = len(batch)
    sets = [(r['plausible'], y) for r, y in batch]
    result = dict(n=size, covered=sum(y in s for s, y in sets),
                  mean_size=round(sum(len(s) for s, _ in sets) / size, 4),
                  empty=sum(not s for s, _ in sets), singles=sum(len(s) == 1 for s, _ in sets),
                  single_errors=sum(len(s) == 1 and y not in s for s, y in sets))
    for key, scale in [('raw', 1), ('scaled', beta)]:
        probs = [(risk.probabilities(r['scores'], scale), y) for r, y in batch]
        result[key] = dict(
            log_loss=round(-math.fsum(math.log(max(p[y], 1e-300)) for p, y in probs) / size, 6),
            brier=round(math.fsum((v - int(k == y))**2 for p, y in probs for k, v in p.items()) / size, 6))
    return result


def agency_counts(entries):
    counts = Counter()
    for cues, y in entries:
        signal = bool(set(cues) - {'identity'})
        counts['unresolved' if y == '?' else ('tp' if signal else 'fn') if y == 'Y'
               else 'fp' if signal else 'tn'] += 1
        counts['identity'] += 'identity' in cues
        counts['detected'] += signal
    return dict(counts)


def consensus(a, b):
    return a if a == b else '?'


def measure(rows, labels, mode):
    if (mode not in MODES or labels.keys() != rows.keys()
            or any(v not in (*risk.CLASSES, '?') for v in labels.values())
            or any(r['related'] for r in rows.values())):
        raise ValueError('Expected aligned, unrelated readings')
    group = {i: checked_result(row, mode) for i, row in rows.items()}
    queue = review(rows, mode)
    return dict(n=len(group), eligible=sum(r['eligible'] for r in group.values()),
                known=sum(labels[i] != '?' for i in group), reviews=len(queue),
                review_cost=round(len(queue) * risk.REVIEW, 3),
                third_reviews=sum(e['third_winner'] for e in queue),
                reasons=dict(Counter(r['reason'] for r in group.values())),
                calibration=calibration(group, labels, risk.fit()[0][mode]['beta']),
                policies={key: metrics(group, labels, key)
                          for key in next(iter(group.values()))['labels']} if group else {})


def report():
    rows = predict()
    refs = assess(rows)
    valid = {i: r for i, r in rows.items() if not r['related']}
    same = {i: consensus(*refs[i][:2]) for i in valid}
    groups = {'all': valid}
    for partner in ('A', 'S'):
        groups[partner] = {i: r for i, r in valid.items() if r['items']['profile']['pair'][0] == partner}
    for name, recent in [('since_2025', True), ('before_2025', False)]:
        groups[name] = {i: r for i, r in valid.items() if (r['year'] >= 2025) == recent}
    panels = {name: {m: measure(batch, {i: same[i] for i in batch}, m) for m in MODES} for name, batch in groups.items()}
    readers = {name: {m: measure(valid, {i: v[j] for i, v in refs.items() if i in valid}, m) for m in MODES}
               for j, name in enumerate('xy')}
    agency = agency_counts((r['results']['profile']['cues'], consensus(*refs[i][2:])) for i, r in valid.items())
    return dict(available=len(rows), related=len(rows) - len(valid), training=risk.fit()[0],
                agreement=dict(Counter('uncertain' if '?' in refs[i][:2] else
                                       'agree' if same[i] != '?' else 'disagree' for i in valid)),
                agency=agency, panels=panels, readers=readers)


def _history(panel, signals, mode):
    """Reuse old scores, omitting the target's own reading from its set threshold."""
    refs = previous.assess(panel)
    model = risk.fit()[0][mode]
    values = {}
    for i, row in panel.items():
        r = row['results'][mode]
        y = consensus(*refs[i])
        if not row['related'] and r['eligible'] and y != '?':
            values[i] = 1 - risk.probabilities(r['scores'], model['beta'])[y]
    queue = []
    for i, row in panel.items():
        if row['related']:
            continue
        other = risk.quantile([v for j, v in values.items() if j != i])
        cues, extra = signals[i]
        r = risk.decide(row['items'][mode], cues, dict(model, calibration=other))
        if r['third_winner'] or narrative.hold(r, extra):
            queue.append(dict(appid=i, third=r['third_winner'], previous=r['current'],
                              expanded=r['labels']['expanded'], singleton=r['labels']['singleton'],
                              extra=extra, defer=narrative.hold(r, extra), readings=refs[i], suggestion=None))
    return queue


def narrative_report():
    """Post-hoc diagnostic. No change to the precommitted experiment or the original predictions."""
    history, new = previous.predict(), predict()
    panels = {'history': history, 'new': new}
    seen = risk.fit()[1] | set(new)
    signals = {k: {} for k in (*panels, 'narrative')}
    related = set()
    used = set()
    for i, group, linked, cues, extra in _read('narrative'):
        if (group not in signals or type(i) is not int or i <= 0 or i in used or type(linked) is not bool
                or (group == 'narrative' and i in seen)):
            raise ValueError('Unexpected narrative panel entry')
        narrative.validate(cues, extra)
        used.add(i)
        signals[group][i] = (cues, extra)
        if linked:
            related.add(i)
    for key, rows in panels.items():
        if (list(rows) != list(signals[key]) or any(r['related'] != (i in related) for i, r in rows.items())
                or (key == 'new' and any(signals[key][i][0] != r['results']['profile']['cues']
                                         for i, r in rows.items()))):
            raise ValueError('Inconsistent narrative replay')
    challenge = signals['narrative']
    marks = previous.guard.aligned(challenge, _read('choices'))
    if any(not isinstance(x, str) or len(x) != 2 or set(x) - set('YN?') for x in marks.values()):
        raise ValueError('Invalid choice readings')
    refs = assess(new)
    out = {}
    for key, labels in [('new', {i: consensus(*v[2:]) for i, v in refs.items()}),
                        ('narrative', {i: consensus(*v) for i, v in marks.items()})]:
        batch = [(c, e, labels[i]) for i, (c, e) in signals[key].items() if i not in related]
        out[key] = dict(n=len(batch), excluded=len(labels) - len(batch),
                        frozen=agency_counts((c, y) for c, _, y in batch),
                        extended=agency_counts((c + e, y) for c, e, y in batch))
    out['additional_deferrals'] = {
        mode: [i for i, r in new.items() if not r['related']
               and narrative.hold(r['results'][mode], signals['new'][i][1])] for mode in MODES}
    out['retrospective'] = _history(history, signals['history'], 'combined')
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--review', choices=MODES, help='Read-only queue, third winners first')
    group.add_argument('--narrative', action='store_true', help='Separate indirect language diagnostic')
    group.add_argument('--explain', type=int, metavar='APPID', help='Inspect a public prediction')
    group.add_argument('--input', type=Path, help='Inspect an anonymous local example')
    group.add_argument('--summary', action='store_true', help='Show overall indicators')
    args = parser.parse_args(argv)
    try:
        if args.input:
            data, _ = previous.prior.previous.BASE.sample._read(args.input)
            result = risk.inspect_local(data)
            extra = narrative.prompts({k: data[k] for k in ('short_description', 'about_the_game') if k in data})
            result['exploratory'] = dict(prompts=extra, defer=narrative.hold(result, extra))
        elif args.narrative:
            result = narrative_report()
        elif args.review:
            result = review(predict(), args.review)
        elif args.explain is not None:
            result = predict().get(args.explain)
            if result is None:
                raise ValueError('Unknown holdout AppID')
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
