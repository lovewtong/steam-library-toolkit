"""Compare frozen primary gameplay rules on unseen public games. No network or library access."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

from steam_library_toolkit.classification import descriptions, tag_preview
from steam_library_toolkit.classification.overrides import MAIN_TO_PRIMARY

if __package__:
    from . import benchmark_calibration as calibration
    from .gameplay_signals import ACTIONS
else:
    import benchmark_calibration as calibration
    from gameplay_signals import ACTIONS


fusion = calibration.fusion
FIXTURE = fusion.holdout.FIXTURES / 'classification-core-gameplay.json'
WINDOWS = (200, 700, 1200, 1800, 2300, 3000, 3800, 5300, 6000, 7800, 9000, 10800, 12800, 14800, 19200, 24500)
PRIMARY = 'corroborated'
FIELDS = ('short_description', 'about_the_game')


def _check(condition):
    if not condition:
        raise ValueError('Invalid core gameplay sample')


def _verify_row(row):
    """Reject free text, unknown signals and any evidence on unavailable pages."""
    if row['state'] != 'available':
        _check(set(row) == {'appid', 'window', 'state', 'group'}
               and fusion.holdout._valid_id(row['appid']) and type(row['window']) is int
               and row['state'] in ('too_few_tags', 'order_mismatch', 'age_screen'))
        return
    fusion.holdout._verify_row({k: v for k, v in row.items() if k not in ('group', 'secondary', 'actions')})
    secondary = row['secondary']
    _check(isinstance(secondary, list) and len(secondary) == 2)
    for main, extra in zip(row['labels'], secondary):
        _check(extra is None or (main is not None and isinstance(extra, str)
                                  and extra in MAIN_TO_PRIMARY and extra not in (main, '其他')))
    seen = set()
    _check(isinstance(row['actions'], list))
    for signal in row['actions']:
        _check(isinstance(signal, dict) and set(signal) == {'field', 'category', 'action'})
        field, action = signal['field'], signal['action']
        _check(field in FIELDS and isinstance(action, str) and action in ACTIONS
               and ACTIONS[action] == signal['category'] and (field, action) not in seen)
        seen.add((field, action))


def _gate(case, actions, simple):
    """Describe what keeps the corroborated candidate from passing the stricter rule."""
    desc = case.description
    target = desc['candidate']
    if not case.eligible:
        return 'outside_scope'
    if simple == case.table:
        return 'no_corroboration'
    tag_index = calibration.model.FEATURES.index('tag')
    if sum(features[tag_index] for features in case.candidates.values()) != 2:
        return 'third_category'
    short = [h for h in desc['hits'] if h['field'] == 'short_description']
    if (not short or descriptions.broad_only(short) or descriptions.is_weak(short[0]['term'])
            or descriptions.is_mechanic(short[0]['term'])):
        return 'no_explicit_summary'
    loops = {s['category'] for s in actions}
    if loops - {target}:
        return 'competing_action'
    if target in loops:
        return 'matching_action'
    if any(h['field'] == 'about_the_game' for h in desc['hits']):
        return 'long_support'
    return 'no_second_signal'


def _predict(case, actions, fitted):
    choices, _ = calibration._decide(case, fitted)
    simple = calibration._corroborated(case)
    gate = _gate(case, actions, simple)
    result = {key: choices[key] for key in ('table', 'description', 'v2', 'weighted', 'calibrated50')}
    result[PRIMARY] = simple
    result['conservative'] = simple if gate in ('matching_action', 'long_support') else choices['v2']
    result['action_backed'] = simple if gate == 'matching_action' else choices['v2']
    return result, gate


def compare(genres, tags, hits, actions, fitted):
    """Identity, reference and secondary labels cannot be arguments to the decision."""
    return _predict(calibration.model.extract(genres, tags, hits), actions, fitted)[0]


def _paired(truth, before, after):
    delta = calibration._changes((before[i], after[i], truth[i]) for i in truth)
    delta['assigned'] = sum(before[i] != value for i, value in after.items())
    delta['exact_p'] = fusion.holdout.exact_paired_p(delta['improved'], delta['regressed'])
    return delta


def evaluate(rows, fitted):
    truth, secondary = {}, {}
    gates, policies = Counter(), defaultdict(dict)
    examples = []
    seen = set()
    low = disagree = eligible = 0
    action_stats = dict.fromkeys(('found', 'multiple_categories', 'single_scored', 'primary', 'secondary'), 0)
    for row in rows:
        _verify_row(row)
        aid = row['appid']
        _check(aid not in seen)
        seen.add(aid)
        if row['state'] != 'available':
            continue
        case = calibration._case(row)
        predictions, gate = _predict(case, row['actions'], fitted)
        gates[gate] += 1
        loops = {signal['category'] for signal in row['actions']}
        action_stats['found'] += bool(loops)
        action_stats['multiple_categories'] += len(loops) > 1
        eligible += case.eligible
        for key, prediction in predictions.items():
            policies[key][aid] = prediction
        if None in row['labels']:
            low += 1
        elif not (label := calibration._reference(row)):
            disagree += 1
        else:
            truth[aid] = label
            a, b = row['secondary']
            if a and a == b:
                secondary[aid] = a
            if len(loops) == 1:
                action_stats['single_scored'] += 1
                action_stats['primary'] += label in loops
                action_stats['secondary'] += secondary.get(aid) in loops
            mistakes = [k for k in ('weighted', PRIMARY, 'conservative', 'action_backed')
                        if predictions[k] not in (label, predictions['v2'])]
            if mistakes:
                examples.append({'appid': aid, 'reference': label,
                                 'policy_misses': {k: predictions[k] for k in mistakes},
                                 'v2_was_correct': predictions['v2'] == label, 'gate': gate})
    _check(policies)
    results = {}
    for name, values in policies.items():
        result = calibration._policy(truth, policies['table'], values)
        result['vs_v2'] = _paired(truth, policies['v2'], values)
        result['secondary_only'] = sum(values[i] == label for i, label in secondary.items())
        result['vs_v2']['new_secondary_misses'] = sum(values[i] == label != policies['v2'][i]
                                                      for i, label in secondary.items())
        results[name] = result
    return {'selected': len(rows), 'available': len(policies['v2']), 'insufficient': low,
            'disagree': disagree, 'scored': len(truth), 'agreed_secondary': len(secondary),
            'action_signals': action_stats, 'eligible': eligible, 'gates': dict(gates),
            'primary_vs_weighted': _paired(truth, policies['weighted'], policies[PRIMARY]),
            'calibrated50_differences': sum(policies[PRIMARY][i] != value
                                             for i, value in policies['calibrated50'].items()),
            'policies': results, 'counterexamples': examples}


def _prepare():
    _check(descriptions.RULE_VERSION == 'description-v3' and tag_preview.RULE_VERSION == 'tag-preview-v2'
           and tag_preview.TOP == 5)
    training, excluded, hashes = calibration.development()
    fitted = calibration.model.fit(training)
    # P3-8.5 was already inspected. Exclude its entire search frame, never add it to training.
    past, previous_digest = calibration._read(calibration.FIXTURE)
    calibration._verify_draw(past, fusion.draw(past['windows'], excluded, starts=calibration.WINDOWS,
                                               seed='slt-p3-8.5-v1:', limit=80), allow_mismatch=True)
    excluded.update(i for entries in past['windows'].values() for i, _ in entries)
    data, digest = calibration._read(FIXTURE)
    expected = fusion.draw(data['windows'], excluded, starts=WINDOWS, seed='slt-p3-8.6-v1:', limit=128,
                           per_window=3)
    _check([(r['group'], r['window'], r['appid']) for r in data['rows']] == expected)
    return data['rows'], fitted, {'fixture_sha256': digest, 'training_sha256': hashes,
                                  'excluded_frame_sha256': previous_digest, 'excluded_ids': len(excluded)}


def benchmark(*, explain=None):
    rows, fitted, provenance = _prepare()
    if explain is not None:
        for row in rows:
            _verify_row(row)
        for row in rows:
            if row['appid'] == explain:
                if row['state'] != 'available':
                    return {'appid': explain, 'state': row['state']}
                choices, gate = _predict(calibration._case(row), row['actions'], fitted)
                return {'appid': explain, 'choices': choices, 'gate': gate, 'actions': row['actions'],
                        'hits': row['hits'], 'tags': tag_preview.match_tags(row['tags'])}
        raise ValueError('AppID is outside the frozen public sample')
    groups = {name: evaluate([row for row in rows if row['group'] == name], fitted)
              for name in ('general', 'mixed')}
    return {**provenance, 'primary': PRIMARY, 'groups': groups}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    view = parser.add_mutually_exclusive_group()
    view.add_argument('--explain', type=int, metavar='APPID', help='Show decisions without reference labels')
    view.add_argument('--summary', action='store_true', help='Omit confusion matrices and individual cases')
    args = parser.parse_args(argv)
    try:
        result = benchmark(explain=args.explain)
    except ValueError as error:
        parser.error(str(error))
    if args.summary:
        for group in result['groups'].values():
            group.pop('counterexamples')
            for policy in group['policies'].values():
                for key in ('per_class', 'confusion', 'changes', 'assigned', 'scored'):
                    policy.pop(key)
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
