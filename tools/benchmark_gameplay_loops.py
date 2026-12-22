"""Rebuild the historical models and replay both bilingual panels offline."""
import argparse
from collections import Counter
import hashlib
import json

if __package__:
    from . import benchmark_character_choices as history, benchmark_role_priority as priority
    from . import benchmark_role_recovery as recovery, benchmark_source_role as source
    from . import fit_gameplay_loops as train, gameplay_loops as model, loop_metrics
else:
    import benchmark_character_choices as history
    import benchmark_role_priority as priority
    import benchmark_role_recovery as recovery
    import benchmark_source_role as source
    import fit_gameplay_loops as train
    import gameplay_loops as model
    import loop_metrics


PINS = {
    'sampling': '6827c50af82c4cfd2cd786ea0f1e5c7db80d78a5015f6723531ac0038d2b54e0',
    'development': 'a5f24cd143bc70ec25ca087da66ba517345299ef93fb96367d3133306b47c325',
    'inputs': '13f4fd1222348a3118e07aeb8fbfa4076b23111c699a1f50066d1aeec300c6e9',
    'ratings': '679ca22c7cd38ea72521506416171fc3ec32ff19e20864b9fb3558a2168fe721',
}
CONFIRM = {
    'sampling': '92a81d170aa6537bdc5ca885baa61236b050e8d3ffa7dca7ff048a3b4235ae60',
    'inputs': '5149affd04127728d84a57a586919e87eeddd125d2db51d469dc16b987efdc9c',
    'ratings': 'a3fc81d2e41fc9657e313ffa93519f12575a29f5585d132ac1655f09088567d7',
}
SIZES = {'mixed': 32, 'declared': 32, 'adjacent': 32, 'growth': 16, 'quiet': 8}
REPEAT = {'mixed': 48, 'declared': 40, 'adjacent': 20, 'growth': 8, 'quiet': 4}


def _read(key, confirm=False):
    if key == 'model':
        return model.parameters()
    pins = CONFIRM if confirm else PINS
    stem = 'confirm-' if confirm else ''
    data = model.PARAMS.with_name(f'classification-loops322-{stem}{key}.json').read_bytes()
    if hashlib.sha256(data.replace(b'\r\n', b'\n')).hexdigest() != pins[key]:
        raise ValueError('Unexpected loop fixture')
    obj = json.loads(data)
    if key == 'ratings' and obj.get('source') != pins['inputs']:
        raise ValueError('Ratings belong to another panel')
    return obj['rows']


def sampling(confirm):
    previous = history.previous.previous.prior
    sources = (previous.previous.prior, previous.previous.previous, previous.previous, previous,
               priority, history.previous, history)
    seen = previous.previous.prior.history.all_ids() | {r[0] for s in sources for r in s._read('sampling')}
    seen.update(i for i, _, _ in history._read('sampling', True))
    if confirm:
        seen.update(i for i, _, _ in _read('sampling'))
    sizes = REPEAT if confirm else SIZES
    counts = {k: Counter() for k in sizes}
    selected = set()
    for i, group, state in _read('sampling', confirm):
        if type(i) is not int or i < 1 or i in seen or group not in sizes:
            raise ValueError('Invalid or repeated game')
        seen.add(i)
        if state == 'included':
            selected.add(i)
        elif state != 'related' and not state.startswith(('en_', 'zh_')):
            raise ValueError('Invalid exclusion')
        counts[group][state] += 1
    if any(sum(counts[k].values()) != n for k, n in sizes.items()):
        raise ValueError('Missing games')
    return counts, selected


def _features(flags):
    if not isinstance(flags, list) or flags != [k for k in model.FEATURES if k in flags]:
        raise ValueError('Non-canonical feature list')
    return flags


def training():
    """Join the previously published readings by ID, before loading new outcomes."""
    by_id = {}
    for dataset in source, recovery, priority:
        rows = dataset.predict()
        marks = dataset.assess(rows)
        for i, row in rows.items():
            if not row['related']:
                if i in by_id:
                    raise ValueError('Overlapping historical games')
                by_id[i] = marks[i]
    examples = []
    for i, en, zh in _read('development'):
        if type(i) is not int or i not in by_id:
            raise ValueError('Unknown historical text')
        mark = by_id.pop(i)
        for j, flags in enumerate((en, zh)):
            label = train.target(mark, j)
            if label:
                examples.append((_features(flags), label))
    if by_id:
        raise ValueError('Missing training rows')
    return examples


def predict(params, confirm):
    counts, expected = sampling(confirm)
    predictions, scope = {}, {}
    for i, en, zh in _read('inputs', confirm):
        if type(i) is not int or i not in expected:
            raise ValueError('Unknown or repeated feature row')
        expected.remove(i)
        predictions[i] = {}
        if confirm:
            scope[i] = {}
        for lang, row in zip(model.LANGS, (en, zh)):
            flags, frame = row if confirm else (row, None)
            labels = model.evaluate(_features(flags), params)['labels']
            predictions[i][lang] = labels
            if confirm:
                if type(frame) is not bool:
                    raise ValueError('Missing sentence evidence')
                scope[i][lang] = model.declaration_scope.scoped(labels['declaration'], frame)
    if expected:
        raise ValueError('Incomplete panel')
    return counts, predictions, scope


def _assess(confirm):
    votes = {}
    for i, en, zh in _read('ratings', confirm):
        if type(i) is not int or i in votes:
            raise ValueError('Invalid rating row')
        votes[i] = dict(en=en, zh=zh)
    return votes


def report(params, confirm=False, draws=5000):
    counts, predictions, scope = predict(params, confirm)
    votes = _assess(confirm)
    result = loop_metrics.report(predictions, votes, draws)
    result['sampling'] = counts
    result['agreement'] = loop_metrics.agreement(predictions, votes)
    result['unresolved_range'] = loop_metrics.sensitivity(predictions, votes)
    if confirm:
        # Reuse the same paired sampling, with only the candidate column replaced.
        revised = {i: {l: dict(x, loops=scope[i][l]) for l, x in r.items()}
                   for i, r in predictions.items()}
        comparison = loop_metrics.report(revised, votes, draws)
        result['scope'] = {
            **{k: comparison[k]['methods']['loops'] for k in ('pooled', 'en', 'zh')},
            'vs_declaration': comparison['bootstrap']['vs_declaration'],
            'primary_passed': comparison['primary_passed'],
            'agreement': loop_metrics.agreement(revised, votes)['loops'],
            'unresolved_range': loop_metrics.sensitivity(revised, votes),
        }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--refit', action='store_true', help='Verify weights rebuilt from earlier readings')
    args = parser.parse_args()
    params = _read('model')
    if args.refit and train.fit(training()) != params:
        parser.error('Refit did not reproduce the frozen parameters')
    print(json.dumps(dict(first=report(params), confirmation=report(params, True)),
                     indent=2, allow_nan=False))


if __name__ == '__main__':
    main()
