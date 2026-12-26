"""Replay offline candidate coverage and model disagreements. No model runtime required."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

if __package__:
    from . import benchmark_candidates as prior, review_consensus as review, review_sample as sample
else:
    import benchmark_candidates as prior
    import review_consensus as review
    import review_sample as sample


def inspect(row, ranks=None):
    """Compute both experiments independently so adding a label cannot change the ranking trial."""
    baseline = prior.model.explain(row)
    if baseline['state'] != 'available':
        return baseline
    expanded = review.expand(baseline, row['evidence'], row['genres'])
    result = {'baseline': baseline, 'expanded': expanded}
    if ranks is not None:
        result['comparison'] = review.compare(baseline, ranks)
    return result


def measure(records, refs, control):
    if records.keys() != refs.keys():
        raise ValueError('Missing or extra reference')
    if any(x is not None and x not in review.CATEGORIES.values() for x in refs.values()):
        raise ValueError('Invalid review category')
    known = {i: label for i, label in refs.items() if label is not None}
    lists = {}
    for i, record in records.items():
        old, new = record['baseline'], record['expanded']
        original = old['visible']
        extra = control[old['pair']]
        matched = original + [extra] if len(new['visible']) > len(original) else original
        if len(matched) != len(set(matched)) or len(matched) != len(new['visible']):
            raise ValueError('Expected a distinct category per added slot')
        lists[i] = {'original': original, 'expanded': new['visible'], 'matched': matched}

    coverage = {}
    for key in ('original', 'expanded', 'matched'):
        coverage[key] = {
            'included': sum(y in lists[i][key] for i, y in known.items()),
            'slots': sum(len(lists[i][key]) for i in known),
            'slots_all': sum(len(row[key]) for row in lists.values()),
        }

    trials = {i: r['comparison']['trials'] for i, r in records.items()}
    results = {}
    for key in next(iter(trials.values()), {}):
        counts = Counter(matched=0, rpg=0, gained=0, lost=0, changed_both_wrong=0)
        for i, label in known.items():
            before = trials[i]['prior']
            after = trials[i][key]
            counts['matched'] += after == label
            counts['rpg'] += after == label == 'RPG'
            counts['gained'] += before != label == after
            counts['lost'] += before == label != after
            counts['changed_both_wrong'] += before != after and label not in (before, after)
        results[key] = {
            **counts, 'changes': sum(t[key] != t['prior'] for t in trials.values()),
            'changes_unscored': sum(t[key] != t['prior'] for i, t in trials.items() if i not in known),
        }
    return {
        'available': len(records), 'scored': len(known), 'rpg': list(known.values()).count('RPG'),
        'coverage': coverage, 'trials': results,
        'reasons': dict(Counter(r['comparison']['reason'] for r in records.values())),
    }


def benchmark(appid=None, *, trial=sample.TRIALS[0]):
    history = prior.development()
    rows, digest, _ = prior.probe()
    old = [r for group in history.values() for r in group]
    new, feature_hash, related = sample.probe()
    all_rows = old + rows + new
    codes = sample.rankings(all_rows, trial)
    if appid is not None:
        for row in all_rows:
            if row['appid'] == appid:
                return inspect(row, codes[appid])
        raise ValueError('AppID outside the review sample')

    def evaluate(batch):
        return {r['appid']: inspect(r, codes[r['appid']]) for r in batch}

    development, probe = evaluate(old), evaluate(rows)
    refs = {i: label for batch in prior._prior_references().values() for i, label in batch.items()}
    control = prior.frequent({i: v['baseline'] for i, v in development.items()}, refs)
    ratings, _ = prior.previous.activity_sample.single_review(rows, digest, path=prior.REVIEW)
    fresh = evaluate(new)
    assessed, _ = prior.previous.activity_sample.single_review(new, feature_hash, path=sample.REVIEW)
    labels = {i: label for i, (label, _) in assessed.items()}

    def subset(ids):
        return measure({i: fresh[i] for i in ids}, {i: labels[i] for i in ids}, control)

    return {
        'trial': trial, 'control': control, 'development': measure(development, refs, control),
        'previous': measure(probe, {i: label for i, (label, _) in ratings.items()}, control),
        'probe': measure(fresh, labels, control), 'separate': subset(fresh.keys() - related),
        'groups': {k: subset([r['appid'] for r in new if r['group'] == k]) for k in prior.PAIRS},
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    view = parser.add_mutually_exclusive_group()
    view.add_argument('--input', type=Path, help='Local evidence only, no predictions or identity fields')
    view.add_argument('--explain', type=int, metavar='APPID', help='Inspect one frozen example without ratings')
    parser.add_argument('--trial', choices=sample.TRIALS, help='Frozen training and text setup')
    args = parser.parse_args(argv)
    if args.input is not None and args.trial:
        parser.error('No frozen model rankings for new store records')
    try:
        if args.input is None:
            result = benchmark(args.explain, trial=args.trial or sample.TRIALS[0])
        else:
            entry, _ = prior.sample._read(args.input)
            result = inspect(prior.model.store_features(entry))
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
