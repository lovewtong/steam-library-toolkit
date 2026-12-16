"""Compare role-aware conflicts and player-task extraction on fixed Steam RPG samples."""
import argparse
from collections import Counter
import json
import sys

if __package__:
    from . import activity_sample, benchmark_activity, player_decisions as model, player_sample as sample
else:
    import activity_sample
    import benchmark_activity
    import player_decisions as model
    import player_sample as sample


POLICIES = ('previous', 'uniform', 'player')
FEATURES = (*benchmark_activity.FEATURES, 'player')


def explain(row):
    if row['state'] != 'available':
        return {'appid': row['appid'], 'state': row['state']}
    return {'appid': row['appid'], **model.decide(**{k: row[k] for k in FEATURES})}


def _score(predictions, baseline, truth, second):
    labels = {i: d['primary'] for i, d in predictions.items()}
    previous = {i: d['primary'] for i, d in baseline.items()}
    delta = activity_sample.core._paired(truth, previous, labels)
    delta['unscored'] = delta['assigned'] - delta['changed']
    suggested = {i for i, d in predictions.items() if d['suggestion']}
    supported_before = {i for i, d in baseline.items() if d['suggestion']}
    scored = suggested & truth.keys()
    hints = {i for i, d in predictions.items() if d['hint']}
    return {
        'correct': sum(labels[i] == ref for i, ref in truth.items()),
        'matched_secondary': sum(labels[i] == ref for i, ref in second.items()),
        'vs_previous': delta, 'reasons': dict(Counter(d['reason'] for d in predictions.values())),
        'suggested': len(suggested), 'suggested_scored': len(scored),
        'suggested_correct': sum(labels[i] == truth[i] for i in scored),
        'newly_supported': len(suggested - supported_before),
        'withdrawn': len(supported_before - suggested), 'review': len(labels) - len(suggested),
        'hints': len(hints), 'hints_scored': len(hints & truth.keys()),
        'hints_correct': sum(predictions[i]['hint'] == truth[i] for i in hints & truth.keys()),
        'secondary': benchmark_activity._secondary(predictions, labels, 'secondary', truth, second),
    }


def _mismatch(d, ref):
    """Account for each scored miss once, after prediction. No claim of causality."""
    p = d['player']
    if ref is None or p['primary'] == ref:
        return None
    if ref not in (model.RPG, model.prior.PAIRS[d['pair']]):
        return 'reference_outside_pair'
    if p['suggestion']:
        return 'incorrect_suggestion'
    if p['reason'] != 'insufficient_activity':
        return p['reason']
    if p['hint'] == ref:
        return 'hint_matches_reference'
    if any(item['role'] == 'encounter' for item in d['signals']):
        return 'encounter_without_support'
    return 'insufficient_activity'


def evaluate(rows, *, ratings=None, summary=False):
    if len({r['appid'] for r in rows}) != len(rows):
        raise ValueError('Duplicate player task example')
    available = [r for r in rows if r['state'] == 'available']
    guesses = {r['appid']: explain(r) for r in available}
    if ratings is not None and set(ratings) != guesses.keys():
        raise ValueError('Unexpected player task review coverage')
    refs = ratings if ratings is not None else {r['appid']: benchmark_activity._agreed(r) for r in available}
    truth = {i: label for i, (label, _) in refs.items() if label}
    second = {i: label for i, (_, label) in refs.items() if label}
    predictions = {k: {i: d[k] for i, d in guesses.items()} for k in POLICIES}
    policies = {k: _score(values, predictions['previous'], truth, second) for k, values in predictions.items()}
    mismatches = {i: _mismatch(d, truth.get(i)) for i, d in guesses.items()}
    result = {
        'reference': 'single_exploratory' if ratings is not None else 'two_agree',
        'selected': len(rows), 'available': len(available), 'states': dict(Counter(r['state'] for r in rows)),
        'scored': len(truth), 'secondary_scored': len(second),
        'reference_outside_pair': sum(label not in (model.RPG, model.prior.PAIRS[guesses[i]['pair']])
                                      for i, label in truth.items()),
        'mismatches': dict(Counter(reason for reason in mismatches.values() if reason)),
        'previous_tasks': sum(bool(d['previous']['evidence']['player_tasks']) for d in guesses.values()),
        'tasks': sum(bool(d['player']['evidence']['tasks']) for d in guesses.values()),
        'signals': {role: sum(any(h['role'] == role for h in d['signals']) for d in guesses.values())
                    for role in ('task', 'encounter', 'build', 'growth', 'frame', 'support')},
        'policies': policies,
    }
    if not summary:
        result['examples'] = [{
            'appid': i, 'reference': truth.get(i), 'reference_secondary': second.get(i),
            'previous_route': d['previous_route'], 'mismatch': mismatches[i],
            **{p: {key: value for key, value in d[p].items() if key != 'evidence'} for p in POLICIES},
        } for i, d in guesses.items()]
    return result


def grouped(rows, ratings, summary):
    groups = {k: [] for k in model.prior.PAIRS}
    for row in rows:
        group = model.prior.pair(row['tags']) if row['state'] == 'available' else row['group']
        groups[group].append(row)
    result = {}
    for name, group in groups.items():
        subset = None if ratings is None else {r['appid']: ratings[r['appid']] for r in group
                                               if r['state'] == 'available'}
        result[name] = evaluate(group, ratings=subset, summary=summary)
    return result


def benchmark(*, appid=None, review=False, summary=False):
    history, history_hash = sample.development()
    rows, digest, audit = sample.probe()
    all_rows = [r for cohort in (*history.values(), rows) for r in cohort]
    if len({r['appid'] for r in all_rows}) != len(all_rows):
        raise ValueError('Overlapping player task samples')
    if appid is not None:
        for row in all_rows:
            if row['appid'] == appid:
                return explain(row)
        raise ValueError('AppID outside the player task sample')
    if review:
        result = []
        for row in rows:
            if row['state'] != 'available':
                continue
            d = explain(row)
            p = d['player']
            if p['suggestion'] is None:
                result.append(dict(appid=row['appid'], pair=d['pair'], reason=p['reason'],
                                   current=p['primary'], hint=p['hint']))
        return result

    ratings, review_hash = activity_sample.single_review(rows, digest, path=sample.REVIEW)
    # Earlier single reviews cover their entire original samples. Validate
    # them before selecting the two relevant pairs, never duplicating a vote.
    old_rows, old_hash = activity_sample.probe()
    older, older_hash = activity_sample.single_review(old_rows, old_hash)
    pairs, pairs_hash, _ = sample.prior.probe()
    previous, previous_hash = activity_sample.single_review(pairs, pairs_hash, path=sample.prior.REVIEW)
    singles = {'p3812': older, 'p3813': previous}
    return {
        'probe_sha256': digest, 'review_sha256': review_hash, 'history_sha256': history_hash,
        'previous_review_sha256': previous_hash, 'activity_review_sha256': older_hash,
        'draw': audit, 'probe': grouped(rows, ratings, summary),
        'development': {name: grouped(group, singles.get(name), summary) for name, group in history.items()},
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    view = parser.add_mutually_exclusive_group()
    view.add_argument('--summary', action='store_true', help='Omit per-game examples')
    view.add_argument('--review', action='store_true', help='List unresolved new games without review labels')
    view.add_argument('--explain', type=int, dest='appid', metavar='APPID', help='Show evidence without labels')
    try:
        result = benchmark(**vars(parser.parse_args(argv)))
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
