"""Offline paired evaluation of evidence weights and calibration on frozen Steam samples."""
import argparse
from collections import defaultdict
import hashlib
import json
from math import log
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

from steam_library_toolkit.classification import descriptions, tag_preview
from steam_library_toolkit.classification.overrides import unique_object

if __package__:
    from . import benchmark_fusion as fusion, evidence_weights as model
    from .classification_metrics import _policy, preview_prediction
    from .evaluate_description_preview import _changes
else:
    import benchmark_fusion as fusion
    import evidence_weights as model
    from classification_metrics import _policy, preview_prediction
    from evaluate_description_preview import _changes


FIXTURE = fusion.holdout.FIXTURES / 'classification-calibration.json'
WINDOWS = (400, 2000, 3400, 4900, 7200, 9700, 13600, 17400, 20800, 26900)
PRIMARY = 'calibrated70'
THRESHOLDS = {'weighted': 0., 'calibrated50': .5, PRIMARY: .7, 'calibrated90': .9}


def _read(path):
    data = path.read_bytes().replace(b'\r\n', b'\n')
    fixture = json.loads(data, object_pairs_hook=unique_object)
    if set(fixture) != {'windows', 'rows'}:
        raise ValueError('Unexpected fixture structure')
    return fixture, hashlib.sha256(data).hexdigest()


def _verify_draw(fixture, expected, *, allow_mismatch=False):
    rows = fixture['rows']
    if [(r['group'], r['window'], r['appid']) for r in rows] != expected:
        raise ValueError('Sample does not match the frozen draw')
    for row in rows:
        item = {k: v for k, v in row.items() if k != 'group'}
        if allow_mismatch and item['state'] == 'order_mismatch':
            if (set(item) != {'window', 'appid', 'state'} or type(item['window']) is not int
                    or not fusion.holdout._valid_id(item['appid'])):
                raise ValueError('Unexpected evidence for a page with conflicting tag order')
        else:
            fusion.holdout._verify_row(item)


def _reference(row):
    a, b = row['labels']
    return a if a == b else None


def _case(row):
    return model.extract(row['genres'], row['tags'], row['hits'])


def development():
    """Group by search window. All previously inspected samples are development data."""
    raw, first, handpicked = fusion.holdout.load_fixture()
    for row in first['rows']:
        fusion.holdout._verify_row(row)
    excluded = handpicked.union(*first['windows'].values())
    second, digest = _read(fusion.FIXTURE)
    _verify_draw(second, fusion.draw(second['windows'], excluded))
    excluded.update(aid for entries in second['windows'].values() for aid, _ in entries)
    groups = defaultdict(list)
    for row in first['rows'] + second['rows']:
        if row['state'] == 'available' and (truth := _reference(row)):
            groups[row['window']].append((_case(row), truth))
    return groups, excluded, [hashlib.sha256(raw).hexdigest(), digest]


def _reliability(pairs):
    """Brier and binary log loss for the same proposals. Keep empty bins explicit."""
    n = len(pairs)
    bins = []
    for lo, hi in ((0., .3), (.3, .5), (.5, .7), (.7, .9), (.9, 1.)):
        subset = [(p, y) for p, y in pairs if lo <= p < hi or p == hi == 1.]
        size = len(subset)
        bins.append({'lower': lo, 'upper': hi, 'count': size,
                     'mean_estimate': sum(p for p, _ in subset) / size if size else None,
                     'observed': sum(y for _, y in subset) / size if size else None})
    return {'scored': n, 'bins': bins,
            'brier': sum((p - y)**2 for p, y in pairs) / n if n else None,
            'log_loss': -sum(log(max(1e-15, p if y else 1 - p)) for p, y in pairs) / n if n else None}


def _decide(case, fitted):
    base = preview_prediction(case.table, case.v2)
    choices = {'table': case.table, 'description': preview_prediction(case.table, case.description),
               'v2': base, 'first_tag': case.first if case.eligible else base,
               'raw70': base, **dict.fromkeys(THRESHOLDS, base)}
    weights = tuple(fitted['weights'][k] for k in model.FEATURES)
    winner = model.propose(case, weights)
    probabilities = {}
    if winner:
        label, score = winner
        scale = fitted['sigmoid']
        probabilities = {'constant': fitted['constant'], 'raw': model.sigmoid(score),
                         'calibrated': model.sigmoid(scale['intercept'] + scale['slope'] * score)}
        if probabilities['raw'] >= .7:
            choices['raw70'] = label
        for key, minimum in THRESHOLDS.items():
            if probabilities['calibrated'] >= minimum:
                choices[key] = label
    return choices, probabilities


def _corroborated(case):
    """Post-hoc diagnostic only. Does the fitted classifier add anything at 0.50?"""
    target = case.description['candidate']
    if case.eligible and target and case.candidates[target][model.FEATURES.index('tag')]:
        return target
    return preview_prediction(case.table, case.v2)


def _thresholds(fitted):
    """Bound the score of any change before checking whether it wins against the table."""
    w = fitted['weights']
    # A challenger has mixed_tags=1 and table=0. It needs either description
    # support alone or a tag at one of the original five positions.
    extra = max(w['description'], w['tag'] + max(0., w['rank_strength']) + max(0., w['description']))
    ceiling = w['intercept'] + w['mixed_tags'] + extra
    scale = fitted['sigmoid']
    bound = model.sigmoid(scale['intercept'] + scale['slope'] * ceiling)
    return {'proposal_probability_upper_bound': bound,
            'unreachable': [key for key, minimum in THRESHOLDS.items() if minimum > bound]}


def evaluate(rows, fitted):
    table, truth = {}, {}
    policies = defaultdict(dict)
    forecasts = {key: [] for key in ('raw', 'calibrated', 'constant')}
    insufficient = disagree = eligible = differences = 0
    for row in rows:
        if row['state'] != 'available':
            continue
        aid = row['appid']
        if aid in table:
            raise ValueError('Duplicate held-out game')
        case = _case(row)
        eligible += case.eligible
        table[aid] = case.table
        choices, probabilities = _decide(case, fitted)
        differences += _corroborated(case) != choices['calibrated50']
        for key, label in choices.items():
            policies[key][aid] = label
        if None in row['labels']:
            insufficient += 1
        elif not (reference := _reference(row)):
            disagree += 1
        else:
            truth[aid] = reference
            for key, probability in probabilities.items():
                forecasts[key].append((probability, int(choices['weighted'] == reference)))
    if not table:
        raise ValueError('Empty evaluation cohort')
    results = {}
    for key, predictions in policies.items():
        metrics = _policy(truth, table, predictions)
        baseline = policies['v2']
        delta = _changes((baseline[i], predictions[i], label) for i, label in truth.items())
        delta['assigned'] = sum(predictions[i] != baseline[i] for i in table)
        delta['exact_p'] = fusion.holdout.exact_paired_p(delta['improved'], delta['regressed'])
        results[key] = dict(metrics, vs_v2=delta)
    return {'selected': len(rows), 'available': len(table), 'eligible': eligible, 'scored': len(truth),
            'insufficient': insufficient, 'disagree': disagree, 'policies': results,
            'post_hoc_corroboration_vs_calibrated50': {'compared': len(table), 'different': differences},
            'calibration': {key: _reliability(values) for key, values in forecasts.items()}}


def _explain(row, fitted):
    if row['state'] != 'available':
        return {'appid': row['appid'], 'state': row['state']}
    case = _case(row)
    choices, probabilities = _decide(case, fitted)
    contributions = {label: {key: value * fitted['weights'][key]
                             for key, value in zip(model.FEATURES, values, strict=True)}
                     for label, values in case.candidates.items()}
    return {'appid': row['appid'], 'eligible': case.eligible, 'v2_decision': case.v2['decision'],
            'description_decision': case.description['decision'], 'hits': row['hits'],
            'tags': tag_preview.match_tags(row['tags']), 'logit_contributions': contributions,
            'proposal_probabilities': probabilities, 'choices': choices}


def benchmark(*, explain=None):
    if (tag_preview.TOP != 5 or tag_preview.RULE_VERSION != 'tag-preview-v2'
            or descriptions.RULE_VERSION != 'description-v3'):
        raise ValueError('Revalidate the frozen policy before comparing another rule version')
    groups, excluded, training_hashes = development()
    fitted = model.fit(groups)
    fixture, digest = _read(FIXTURE)
    expected = fusion.draw(fixture['windows'], excluded, starts=WINDOWS, seed='slt-p3-8.5-v1:', limit=80)
    _verify_draw(fixture, expected, allow_mismatch=True)
    if explain is not None:
        for row in fixture['rows']:
            if row['appid'] == explain:
                return _explain(row, fitted)
        raise ValueError('AppID is outside the frozen evaluation sample')
    results = {name: evaluate([r for r in fixture['rows'] if r['group'] == name], fitted)
               for name in ('general', 'mixed')}
    return {'fixture_sha256': digest, 'development_sha256': training_hashes, 'primary': PRIMARY,
            'model': fitted, 'threshold_diagnostics': _thresholds(fitted), 'groups': results}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    view = parser.add_mutually_exclusive_group()
    view.add_argument('--summary', action='store_true', help='Omit confusion matrices and reliability bins')
    view.add_argument('--explain', type=int, metavar='APPID', help='Explain one frozen public example')
    args = parser.parse_args(argv)
    try:
        report = benchmark(explain=args.explain)
    except ValueError as error:
        parser.error(str(error))
    if args.summary:
        for group in report['groups'].values():
            for policy in group['policies'].values():
                for key in ('confusion', 'per_class', 'changes', 'assigned', 'scored'):
                    policy.pop(key)
            for forecast in group['calibration'].values():
                forecast.pop('bins')
    print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
