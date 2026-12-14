"""Trace early classification decisions and compare supported gameplay activities offline."""
import argparse
from collections import Counter
import json
import sys

if __package__:
    from . import activity_sample as sample, core_activity as model
else:
    import activity_sample as sample
    import core_activity as model


POLICIES = ('cautious', 'combined', 'reopened', 'activity')
FEATURES = ('genres', 'tags', 'hits', 'roles', 'evidence', 'puzzle', 'activity')


def explain(row):
    if row['state'] != 'available':
        return {'appid': row['appid'], 'state': row['state']}
    decision = model.decide(**{key: row[key] for key in FEATURES})
    tagged = {m['category'] for m in decision['matches']}
    if decision['prior_reason'] != 'keep_prior':
        scope = 'protected_objective' if decision['prior_reason'] == 'keep_objective' else 'tag_fallback'
    else:
        scope = 'supported_pair' if tagged in model.PAIRS else 'other_pair'
    return {'appid': row['appid'], 'scope': scope, 'tagged': sorted(tagged), **decision}


def _agreed(row):
    primary = sample.core.calibration._reference(row)
    a, b = row['secondary']
    return primary, a if primary and a == b else None


def early_decisions(rows):
    """Report every prior decision, including correct ones. Do not select cases by rating."""
    result = []
    for row in rows:
        decision = explain(row)
        if decision.get('prior_reason') == 'keep_prior':
            result.append({k: decision[k] for k in (
                'appid', 'route', 'scope', 'tagged', 'reason', 'choices', 'secondary')})
    return result


def _secondary(predictions, primary, secondary, truth, second):
    suggestions = {i: d[secondary] for i, d in predictions.items() if d[secondary]}
    scored = suggestions.keys() & second.keys()
    matches = {i for i in scored if suggestions[i] == second[i]}
    return {
        'suggestions': len(suggestions), 'scored': len(scored),
        'unscored': len(suggestions) - len(scored), 'matches': len(matches),
        'both_correct': sum(primary[i] == truth[i] for i in matches),
        'reversed_pairs': sum(primary[i] == second[i] and suggestions[i] == truth[i] for i in scored),
        'primary_scored': len(suggestions.keys() & truth.keys()),
        'actually_primary': sum(s == truth.get(i) for i, s in suggestions.items()),
    }


def evaluate(rows, *, ratings=None, summary=False):
    if len({r['appid'] for r in rows}) != len(rows):
        raise ValueError('Duplicate activity example')
    available = [r for r in rows if r['state'] == 'available']
    predictions = {r['appid']: explain(r) for r in available}
    if ratings is not None and set(ratings) != predictions.keys():
        raise ValueError('Incomplete or unexpected probe ratings')
    pairs = ratings if ratings is not None else {r['appid']: _agreed(r) for r in available}
    truth = {i: v for i, (v, _) in pairs.items() if v}
    second = {i: v for i, (_, v) in pairs.items() if v}
    labels = {key: {i: d['choices'][key] for i, d in predictions.items()} for key in POLICIES}
    scores = {}
    for key, proposed in labels.items():
        delta = sample.core._paired(truth, labels['cautious'], proposed)
        delta['unscored'] = delta['assigned'] - delta['changed']
        scores[key] = {
            'correct': sum(proposed[i] == v for i, v in truth.items()),
            'matched_secondary': sum(proposed[i] == v for i, v in second.items()),
            'vs_cautious': delta,
        }
    early = {i for i, d in predictions.items() if d['prior_reason'] == 'keep_prior'}
    swapped = {i for i in second if labels['cautious'][i] == second[i]}
    targets = sorted(early & swapped)
    result = {
        'reference': 'single_exploratory' if ratings is not None else 'two_agree',
        'selected': len(rows), 'available': len(available), 'scored': len(truth), 'secondary_scored': len(second),
        'routes': dict(Counter(d['route'] for d in predictions.values())),
        'scope': dict(Counter(d['scope'] for d in predictions.values())),
        'reasons': dict(Counter(d['reason'] for d in predictions.values())),
        'early': {'available': len(early), 'scored': len(early & truth.keys()),
                  'matched_secondary': len(targets),
                  'corrected': sum(labels['activity'][i] == truth[i] for i in targets),
                  'still_secondary': sum(labels['activity'][i] == second[i] for i in targets)},
        'policies': scores,
        'secondary': {key: _secondary(predictions, labels[key], field, truth, second)
                      for key, field in [('cautious', 'prior_secondary'), ('activity', 'secondary')]},
    }
    if not summary:
        result['examples'] = [
            {'appid': i, 'route': d['route'], 'reason': d['reason'], 'choices': d['choices'],
             'early_secondary': i in targets, 'secondary': d['secondary'],
             'reference': truth.get(i), 'reference_secondary': second.get(i)}
            for i, d in predictions.items()
            if i in targets or d['secondary'] or len(set(d['choices'].values())) > 1
        ]
    return result


def benchmark(*, appid=None, summary=False, early=False):
    dev, history_hash = sample.development()
    fresh, source = sample.probe()
    ids = [r['appid'] for rows in (*dev.values(), fresh) for r in rows]
    if len(set(ids)) != len(ids):
        raise ValueError('Overlapping activity samples')
    if appid is not None:
        for rows in (*dev.values(), fresh):
            for row in rows:
                if row['appid'] == appid:
                    return explain(row)
        raise ValueError('AppID outside the activity study')
    if early:
        return {name: early_decisions(rows) for name, rows in {**dev, 'probe': fresh}.items()}
    ratings, digest = sample.single_review(fresh, source)
    groups = {}
    for name in sample.sample.STRATA:
        group = [r for r in fresh if r['group'] == name]
        subset = {r['appid']: ratings[r['appid']] for r in group if r['state'] == 'available'}
        groups[name] = evaluate(group, ratings=subset, summary=True)
    return {
        'history_sha256': history_hash, 'probe_sha256': source, 'ratings_sha256': digest,
        'development': {name: evaluate(rows, summary=summary) for name, rows in dev.items()},
        'probe': evaluate(fresh, ratings=ratings, summary=summary),
        'probe_groups': groups,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    view = parser.add_mutually_exclusive_group()
    view.add_argument('--explain', dest='appid', type=int, metavar='APPID', help='Trace a decision without ratings')
    view.add_argument('--early', action='store_true', help='List all early decisions without ratings')
    view.add_argument('--summary', action='store_true', help='Omit example lists')
    try:
        result = benchmark(**vars(parser.parse_args(argv)))
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
