"""Compare action/RPG with shooter/RPG on preselected Steam tag pairs, offline."""
import argparse
from collections import Counter
import json
import sys

if __package__:
    from . import rpg_sample as sample
else:
    import rpg_sample as sample


model = sample.model
prior = model.baseline
POLICIES = ('cautious', 'activity', 'first', 'frame', 'selective')


def explain(row, *, as_frozen=False):
    if row['state'] != 'available':
        return {'appid': row['appid'], 'state': row['state']}
    return {'appid': row['appid'], **model.decide(**{k: row[k] for k in prior.FEATURES}, as_frozen=as_frozen)}


def _score(labels, before, truth, second):
    delta = sample.prior.core._paired(truth, before, labels)
    delta['unscored'] = delta['assigned'] - delta['changed']
    return {'correct': sum(labels[i] == ref for i, ref in truth.items()),
            'matched_secondary': sum(labels[i] == ref for i, ref in second.items()), 'vs_activity': delta}


def evaluate(rows, *, ratings=None, summary=False, as_frozen=False):
    if len({r['appid'] for r in rows}) != len(rows):
        raise ValueError('Duplicate pair example')
    available = [r for r in rows if r['state'] == 'available']
    guesses = {r['appid']: explain(r, as_frozen=as_frozen) for r in available}
    if ratings is not None and set(ratings) != guesses.keys():
        raise ValueError('Review does not match the selected games')
    refs = ratings if ratings is not None else {r['appid']: prior._agreed(r) for r in available}
    truth = {i: label for i, (label, _) in refs.items() if label}
    second = {i: label for i, (_, label) in refs.items() if label}
    labels = {key: {i: v['choices'][key] for i, v in guesses.items()} for key in POLICIES}
    policies = {k: _score(values, labels['activity'], truth, second) for k, values in labels.items()}
    suggested = {i for i, d in guesses.items() if d['suggestion']}
    hints = {i for i, d in guesses.items() if d['review_hint']}
    coverage = {key: sum(bool(d['supporting_evidence'][key]) for d in guesses.values())
                for key in ('frames', 'player_tasks', 'focus', 'build_decisions', 'leveling', 'candidates')}
    outside = sum(label not in (model.RPG, model.PAIRS[guesses[i]['pair']]) for i, label in truth.items())
    result = {
        'reference': 'single_exploratory' if ratings is not None else 'two_agree',
        'selected': len(rows), 'available': len(guesses), 'scored': len(truth),
        'states': dict(Counter(r['state'] for r in rows)),
        'evidence_coverage': coverage, 'reference_outside_pair': outside,
        'previous_eligible': sum(d['previous_eligible'] for d in guesses.values()),
        'previous_supported': sum(d['previous_reason'] in ('explicit_focus', 'task_and_frame')
                                  for d in guesses.values()),
        'previous_changes': policies['cautious']['vs_activity']['assigned'],
        'suggested': len(suggested), 'suggested_scored': len(suggested & truth.keys()),
        'suggested_correct': sum(guesses[i]['suggestion'] == truth[i] for i in suggested & truth.keys()),
        'review': len(guesses) - len(suggested), 'review_hints': len(hints),
        'hints_scored': len(hints & truth.keys()),
        'hints_correct': sum(guesses[i]['review_hint'] == truth[i] for i in hints & truth.keys()),
        'reasons': dict(Counter(d['reason'] for d in guesses.values())),
        'policies': policies, 'secondary_scored': len(second),
        'secondary': prior._secondary(guesses, labels['selective'], 'secondary', truth, second),
    }
    if not summary:
        result['examples'] = [
            {**{k: d[k] for k in ('appid', 'choices', 'reason', 'suggestion', 'secondary', 'review_hint')},
             'reference': truth.get(i), 'reference_secondary': second.get(i)}
            for i, d in guesses.items()]
    return result


def grouped(rows, ratings, summary, as_frozen):
    result = {}
    for name in model.PAIRS:
        group = [r for r in rows if (model.pair(r['tags']) if r['state'] == 'available' else r['group']) == name]
        subset = None if ratings is None else {r['appid']: ratings[r['appid']] for r in group
                                               if r['state'] == 'available'}
        result[name] = evaluate(group, ratings=subset, summary=summary, as_frozen=as_frozen)
    return result


def benchmark(*, appid=None, summary=False, review=False, as_frozen=False):
    dev, history_hash = sample.prior.development()
    previous, previous_hash = sample.prior.probe()
    history = {name: [r for r in rows if r['state'] == 'available' and model.pair(r['tags'])]
               for name, rows in {**dev, 'p3812': previous}.items()}
    rows, digest, audit = sample.probe()
    all_rows = [r for subset in (*history.values(), rows) for r in subset]
    if len({r['appid'] for r in all_rows}) != len(all_rows):
        raise ValueError('Overlapping pair cohorts')
    if appid is not None:
        for row in all_rows:
            if row['appid'] == appid:
                return explain(row, as_frozen=as_frozen)
        raise ValueError('AppID outside the RPG pair sample')
    if review:
        # Review queues and explanations must not depend on the availability
        # of any separate rating file, even when no games were reviewed.
        decisions = (explain(row, as_frozen=as_frozen) for row in rows)
        return [dict(appid=d['appid'], pair=d['pair'], current=d['choices']['activity'],
                     reason=d['reason'], hint=d['review_hint']) for d in decisions if d.get('needs_review')]
    ratings, review_hash = sample.prior.single_review(rows, digest, path=sample.REVIEW)
    older, older_hash = sample.prior.single_review(previous, previous_hash)
    return {
        'probe_sha256': digest, 'review_sha256': review_hash, 'history_sha256': history_hash,
        'previous_probe_sha256': previous_hash, 'previous_review_sha256': older_hash,
        'profile': 'as_frozen' if as_frozen else 'normalized_arpg',
        'draw': audit, 'probe': grouped(rows, ratings, summary, as_frozen),
        'development': {name: grouped(group, older if name == 'p3812' else None, summary, as_frozen)
                        for name, group in history.items()},
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--as-frozen', action='store_true', help='Replay the pre-review treatment of ARPG aliases')
    view = parser.add_mutually_exclusive_group()
    view.add_argument('--explain', dest='appid', type=int, metavar='APPID', help='Trace a decision without ratings')
    view.add_argument('--review', action='store_true', help='Show unresolved new games without ratings')
    view.add_argument('--summary', action='store_true', help='Omit per-game examples')
    try:
        result = benchmark(**vars(parser.parse_args(argv)))
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
