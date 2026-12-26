"""Check primary tag decisions and secondary review hints separately on frozen public records."""
import argparse
from collections import Counter
import json
import sys

if __package__:
    from . import benchmark_puzzle as prior, overlap_sample as sample, tag_overlap as model
else:
    import benchmark_puzzle as prior
    import overlap_sample as sample
    import tag_overlap as model


POLICIES = (*prior.POLICIES, 'collapsed', 'cautious')
PRIMARY = 'cautious'
LOCALES = sample.FIXTURE.with_name('classification-overlap-locales.json')


def explain(row):
    if row['state'] != 'available':
        return {'appid': row['appid'], 'state': row['state']}
    decision = model.decide(row['genres'], row['tags'], row['hits'], row['roles'], row['evidence'], row['puzzle'])
    return {'appid': row['appid'], **decision, **{k: row[k] for k in ('puzzle', 'evidence', 'roles', 'hits')}}


def _scores(predictions, truth):
    results = {}
    for key in POLICIES:
        labels = {i: d['choices'][key] for i, d in predictions.items()}
        scores = {'correct': sum(labels[i] == v for i, v in truth.items())}
        for base in ('full', 'objective', 'combined'):
            old = {i: d['choices'][base] for i, d in predictions.items()}
            delta = prior.core._paired(truth, old, labels)
            delta['unscored'] = delta['assigned'] - delta['changed']
            scores['vs_' + base] = delta
        results[key] = scores
    return results


def evaluate(rows, *, ratings=None, summary=False):
    if len({q['appid'] for q in rows}) != len(rows):
        raise ValueError('Duplicate overlap example')
    predictions = {q['appid']: explain(q) for q in rows if q['state'] == 'available'}
    truth, second = {}, {}
    low = 0
    for q in rows:
        i = q['appid']
        if i not in predictions:
            continue
        if None in q['labels']:
            low += 1
        elif ref := prior.core.calibration._reference(q):
            truth[i] = ref
            a, b = q['secondary']
            if a and a == b:
                second[i] = a
    if ratings is not None:
        # A shared set is necessary even for changes that miss both references.
        zh = {i: a for i, (a, b) in ratings.items() if i in truth and a and a == b}
        en = {i: truth[i] for i in zh}
        common = {i: predictions[i] for i in zh}
        return {'with_chinese': len(predictions.keys() & ratings.keys()), 'paired': len(zh),
                'different_references': sorted(i for i in zh if en[i] != zh[i]),
                'en': _scores(common, en), 'zh': _scores(common, zh)}
    suggestions = {i: d['secondary'] for i, d in predictions.items() if d['secondary']}
    scored = suggestions.keys() & second.keys()
    aligned = {i for i in scored if suggestions[i] == second[i]}
    pair_hits = sum(predictions[i]['choices'][PRIMARY] == truth[i] for i in aligned)
    reversed_pairs = sum(suggestions[i] == truth[i] and predictions[i]['choices'][PRIMARY] == second[i]
                         for i in scored)
    policies = _scores(predictions, truth)
    for key, policy in policies.items():
        misses = {i for i, ref in truth.items() if predictions[i]['choices'][key] != ref}
        reviewed = misses & second.keys()
        policy['primary_misses'] = {
            'total': len(misses), 'with_secondary': len(reviewed),
            'matched_secondary': sum(predictions[i]['choices'][key] == second[i] for i in reviewed)}
    result = {
        'selected': len(rows), 'available': len(predictions), 'low': low,
        'disagree': len(predictions) - low - len(truth), 'scored': len(truth),
        'reasons': dict(Counter(d['reason'] for d in predictions.values())),
        'policies': policies,
        'secondary': {'references': len(second), 'suggestions': len(suggestions),
                      'primary_scored': len(suggestions.keys() & truth.keys()),
                      'scored': len(scored), 'unscored': len(suggestions) - len(scored),
                      'matches': len(aligned), 'both_correct': pair_hits, 'reversed_pairs': reversed_pairs,
                      'actually_primary': sum(v == truth.get(i) for i, v in suggestions.items())},
    }
    if not summary:
        result['examples'] = [
            {'appid': i, 'choices': d['choices'], 'reason': d['reason'], 'secondary': d['secondary'],
             'secondary_reason': d['secondary_reason'], 'reference': truth.get(i),
             'reference_secondary': second.get(i)} for i, d in predictions.items()
            if d['secondary'] or len(set(d['choices'].values())) > 1]
    return result


def benchmark(*, appid=None, locales=False, summary=False):
    rows, meta = sample.read()
    groups = {name: [r for r in rows if r['group'] == name] for name in sample.STRATA}
    if locales:
        ids = {q['appid'] for q in rows if q.get('evidence', {}).get('zh_fields')}
        ratings, digest = prior.sample.previous.compare_action_locales.read_ratings(LOCALES, meta['fixture_sha256'], ids)
        return {**meta, 'ratings_sha256': digest,
                'groups': {name: evaluate(g, ratings=ratings) for name, g in groups.items()}}
    dev = {'p389': prior.development()[0], 'p3810': prior.sample.read()[0]}
    if appid is not None:
        for row in rows + dev['p389'] + dev['p3810']:
            if row['appid'] == appid:
                return explain(row)
        raise ValueError('AppID outside the frozen sample')
    return {**meta, 'primary': PRIMARY,
            'development': {name: evaluate(g, summary=summary) for name, g in dev.items()},
            'groups': {name: evaluate(g, summary=summary) for name, g in groups.items()}}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    view = parser.add_mutually_exclusive_group()
    view.add_argument('--explain', dest='appid', type=int, metavar='APPID', help='Show families without reference labels')
    view.add_argument('--locales', action='store_true', help='Compare primary decisions on paired reference languages')
    view.add_argument('--summary', action='store_true', help='Omit example lists')
    try:
        result = benchmark(**vars(parser.parse_args(argv)))
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
