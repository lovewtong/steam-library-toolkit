"""Refit masked-text heads on the seven prior panels only."""
import hashlib
import json

if __package__:
    from . import benchmark_role_evidence as prior, core_gameplay as core
else:
    import benchmark_role_evidence as prior
    import core_gameplay as core


HISTORY = 'd93f0da82e9356798244a2d9b445474a3cdb630df01d2882310b37ecf4f7cded'


def folds():
    groups = [{i: r['marks'] for i, r in panel.items()} for panel in prior.history.historical()]
    last = prior.predict()
    answers = prior.assess(last)
    groups.append({i: answers[i] for i, r in last.items() if not r['related']})
    if len(set().union(*groups)) != sum(map(len, groups)):
        raise ValueError('Repeated historical game')
    return groups


def history():
    path = core.PARAMS.with_name('classification-core-history.json')
    raw = path.read_bytes().replace(b'\r\n', b'\n')
    if hashlib.sha256(raw).hexdigest() != HISTORY:
        raise ValueError('Unexpected training observations')
    examples = {}
    for i, features in json.loads(raw)['rows']:
        if type(i) is not int or i <= 0 or i in examples:
            raise ValueError('Invalid historical ID')
        examples[i] = core.unpack(features)[2]
    groups = folds()
    if set(examples) != set().union(*groups):
        raise ValueError('Training labels not aligned')
    return examples, groups


def fit(examples, groups):
    labels = {}
    for group in groups:
        if labels.keys() & group.keys():
            raise ValueError('Overlapping training folds')
        labels.update(group)
    results = {}
    for key in (*core.METHODS, 'conditional'):
        data = []
        for i, marks in labels.items():
            if key == 'conditional':
                x = examples[i]['actions']
                y = prior.training.conditional_label(marks)
            else:
                x = examples[i][key]
                y = prior.role_metrics.targets(marks)['main']
            if y is not None:
                data.append((x, y))
        results[key] = prior.training.fit_binary(data)
        results[key + '_n'] = len(data)
        results[key + '_positives'] = sum(y for _, y in data)
    return results


def cross_validate(examples, groups):
    """One prediction per held-out game, including abstentions in unknown counts."""
    pooled = {k: [] for k in core.METHODS}
    for j, fold in enumerate(groups):
        weights = fit(examples, groups[:j] + groups[j+1:])
        for i, marks in fold.items():
            for key in pooled:
                p = core.role_model.side_probability(examples[i][key], weights[key])
                pooled[key].append((p, prior.role_metrics.targets(marks)['main']))
    return {k: prior.role_metrics.binary(v) for k, v in pooled.items()}


if __name__ == '__main__':
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cross-validate', action='store_true')
    run = cross_validate if parser.parse_args().cross_validate else fit
    print(json.dumps(run(*history()), allow_nan=False, indent=2))
