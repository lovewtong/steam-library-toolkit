"""Replay the RPG review experiment from frozen public features. No model or network required."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

if __package__:
    from . import benchmark_review as previous, gameplay_facets as facets
else:
    import benchmark_review as previous
    import gameplay_facets as facets


BASE = previous.prior
DIGESTS = {
    'probe': '745d2a0bac7a6fecf817ee827c56bce2877c91f7edef782b368165eda5f9edbd',
    'signals': 'e12e814b25a6592b99a6f983fca1e7b250e203dc3a516677b114da75e8c33bd9',
    'ratings': '1a0bc6483b5a4d33bbce4fa4bdf154625bd5ac38819ccd8d698659029cfddcbf',
}
FLAGS = ('cue', 'choice', 'nli', 'srl', 'split')
STRATA = ('unseen_window', 'search_only')


def _load(name):
    obj, digest = BASE.sample._read(BASE.PROBE.with_name(f'classification-facets-{name}.json'))
    if digest != DIGESTS[name]:
        raise ValueError(f'Unexpected {name} digest')
    return obj


def previous_windows():
    """IDs visible in the archived search lists, including games never assessed."""
    ids = set()
    for batch in previous.sample.BATCHES:
        path = BASE.PROBE.with_name(f'classification-{batch}.json')
        data, _ = BASE.sample._read(path)
        for rows in data.get('windows', {}).values():
            ids.update(x[0] if isinstance(x, list) else x for x in rows)
    return ids


def _records():
    old = [r for group in BASE.development().values() for r in group]
    batch, first_hash, _ = BASE.probe()
    last, second_hash, _ = previous.sample.probe()
    past = old + batch + last
    ranks = previous.sample.rankings(past, 'extended_short_first')
    windows = previous_windows()
    fresh = {}
    for item in _load('probe')['probe']:
        row = item['row']
        aid = row['appid']
        if (type(aid) is not int or aid in ranks or item['stratum'] not in STRATA
                or (aid in windows) != (item['stratum'] == 'search_only')
                or type(item['year']) is not int or type(item['related']) is not bool
                or previous.sample.rpg_pairs.pair(row['tags']) != row['group']):
            raise ValueError('Invalid sample metadata')
        BASE.sample.verify(row, (row['group'], row['window'], aid, row['tags']))
        fresh[aid] = item
        ranks[aid] = item['ranks']
    records = {}
    data = _load('signals')
    if data['columns'] != ['appid', *FLAGS]:
        raise ValueError('Unexpected signal columns')
    rows = past + [x['row'] for x in fresh.values()]
    for row, (aid, *values) in zip(rows, data['signals'], strict=True):
        if type(aid) is not int or aid != row['appid'] or any(type(v) is not bool for v in values):
            raise ValueError('Invalid or misaligned signals')
        trials = previous.inspect(row, ranks[aid])['comparison']['trials']
        records[aid] = compare(trials, dict(zip(FLAGS, values, strict=True)))
    return records, fresh, ((batch, first_hash, BASE.REVIEW), (last, second_hash, previous.sample.REVIEW))


def compare(trials, signals):
    """Counterfactuals only. One strategy per column, never votes or probabilities."""
    if set(signals) != set(FLAGS) or any(type(v) is not bool for v in signals.values()):
        raise ValueError('Expected five observed boolean signals')
    before, after = trials['prior'], trials['both_global']
    check = facets.assess(before, after, {k: signals[k] for k in FLAGS if k != 'split'})
    flags = {**signals, 'union': any(signals[k] for k in ('choice', 'nli', 'srl'))}
    eligible = check['reason'] != 'outside_scope'
    results = {k: trials[k] for k in ('prior', 'both_global', 'guarded', 'conflict_free')}
    for key, protect in {'freeze': True, **flags}.items():
        results[key] = before if eligible and protect else after
    return {'review': check, 'signals': flags, 'trials': results}


def _labels(fresh, prior_batches):
    refs = {i: label for part in BASE._prior_references().values() for i, label in part.items()}
    for batch, digest, path in prior_batches:
        labels, _ = BASE.previous.activity_sample.single_review(batch, digest, path=path)
        refs.update({i: label for i, (label, _) in labels.items()})
    data = _load('ratings')
    if data['probe_sha256'] != DIGESTS['probe']:
        raise ValueError('Ratings for a different sample')
    build = {}
    for aid, (i, label, choice) in zip(fresh, data['ratings'], strict=True):
        if (type(i) is not int or i != aid or i in refs or choice not in ('Y', 'N', '?')
                or label is not None and label not in previous.review.CATEGORIES.values()):
            raise ValueError('Invalid assessment')
        refs[i], build[i] = label, choice
    return refs, build


def measure(records, refs, build):
    if not records or records.keys() != refs.keys() or not build.keys() <= refs.keys():
        raise ValueError('Review keys must match records')
    if any(label is not None and label not in previous.review.CATEGORIES.values() for label in refs.values()):
        raise ValueError('Unknown primary category')
    if any(label not in ('Y', 'N', '?') for label in build.values()):
        raise ValueError('Unknown build state')
    known = {i: label for i, label in refs.items() if label is not None}
    trials, detection = {}, {}
    first = next(iter(records.values()))
    for key in first['trials']:
        counts = Counter(matched=0, gained=0, lost=0, rpg=0, changes_unscored=0)
        for i, record in records.items():
            before, after = record['trials']['prior'], record['trials'][key]
            if i not in known:
                counts['changes_unscored'] += before != after
                continue
            label = known[i]
            counts['matched'] += after == label
            counts['gained'] += before != label == after
            counts['lost'] += before == label != after
            counts['rpg'] += after == label == facets.RPG
        trials[key] = dict(counts)
    if build:
        for key in first['signals']:
            counts = Counter(tp=0, fp=0, fn=0, tn=0)
            for i, state in build.items():
                if state == '?':
                    continue
                yes = records[i]['signals'][key]
                if state == 'Y':
                    counts['tp' if yes else 'fn'] += 1
                else:
                    counts['fp' if yes else 'tn'] += 1
            detection[key] = dict(counts)
    return {
        'available': len(records), 'scored': len(known), 'rpg': list(known.values()).count(facets.RPG),
        'trials': trials, 'build_labels': dict(Counter(build.values())), 'detection': detection,
    }


def benchmark(appid=None):
    records, fresh, batches = _records()
    if appid is not None:
        if appid not in records:
            raise ValueError('AppID outside the frozen sample')
        return records[appid]
    refs, build = _labels(fresh, batches)
    if records.keys() != refs.keys():
        raise ValueError('Incomplete primary review')

    def subset(ids):
        return measure({i: records[i] for i in ids}, {i: refs[i] for i in ids},
                       {i: build[i] for i in ids if i in build})

    separate = {i: x for i, x in fresh.items() if not x['related']}
    return {
        'history': subset(records.keys() - fresh.keys() - {r['appid'] for b, _, _ in batches for r in b}),
        'prior227': subset(records.keys() - fresh.keys()), 'new40': subset(fresh),
        'unrelated': subset(separate),
        **{s: subset([i for i, x in separate.items() if x['stratum'] == s]) for s in STRATA},
        'older': subset([i for i, x in separate.items() if x['year'] < 2024]),
        'recent': subset([i for i, x in separate.items() if x['year'] >= 2024]),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--explain', type=int, metavar='APPID', help='Frozen signals without ratings')
    group.add_argument('--input', type=Path, help='Local English short_description and/or about_the_game')
    args = parser.parse_args(argv)
    try:
        if args.input is None:
            result = benchmark(args.explain)
        else:
            record, _ = BASE.sample._read(args.input)
            result = facets.inspect_store(record)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
