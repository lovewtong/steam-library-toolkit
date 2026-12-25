"""Post-hoc sensitivity study. Never select a model from the 3.17 evaluation labels."""
import json

if __package__:
    from . import benchmark_source_role as study, fit_source_role as fit
else:
    import benchmark_source_role as study
    import fit_source_role as fit


# Store genre, tag strength, explicit mention, hybrid mention. A single constant
# replaces all masked prose features for the last control.
VARIANTS = {'text': (), 'genre': (0,), 'tag': (1,), 'mentions': (2, 3), 'catalog': (0, 1),
            'all': (0, 1, 2, 3), 'support_only': (0, 1, 2, 3)}


def features(text, extra, variant):
    body = (1,) if variant == 'support_only' else text
    return body, tuple(extra[j] for j in VARIANTS[variant])


def refit(rows):
    """Rebuild both factors for each design. No new assessments or original classes are features."""
    history, folds = fit.history()
    if history.keys() & rows.keys():
        raise ValueError('An evaluation game was used to train')
    inputs = {i: (study.model.core.unpack(r['features'])[2]['actions'],
                  study.model.support(r['genres'], r['tags'], r['signs'])) for i, r in rows.items()}
    scores = {}
    for name in VARIANTS:
        examples = {i: features(*v, name) for i, v in history.items()}
        params = fit.fit_heads(examples, folds, ('rich_any', 'rich_fraction'))
        scores[name] = {}
        for i, pair in inputs.items():
            text, extra = features(*pair, name)
            scores[name][i] = (study.model.score(text + extra, params['rich_any'])
                               * study.model.score(text + extra, params['rich_fraction']))
    return scores


def measure(scores, ids, labels):
    ordered = sorted(ids, key=lambda i: (-scores[i], i))
    top = [labels[i] for i in ordered[:20]]
    return dict(study.metrics.binary([(scores[i], labels[i]) for i in ordered]),
                flagged_unknown=sum(labels[i] is None and scores[i] >= .5 for i in ordered),
                reviewed=len(top), hits=top.count(1), unresolved=top.count(None))


def report():
    panel = study.predict()
    rows = {i: r for i, r in panel.items() if study.eligible(r)}
    scores = refit(rows)
    for variant, baseline in (('text', 'reverse'), ('all', 'supported')):
        if any(scores[variant][i] != r['estimates']['secondary'][baseline] for i, r in rows.items()):
            raise ValueError('Endpoint failed to reproduce the frozen study')
    scores['forward'] = {i: r['estimates']['secondary']['forward'] for i, r in rows.items()}
    scores['direct'] = {i: r['estimates']['secondary']['direct'] for i, r in rows.items()}
    groups = {'all': list(rows), 'original_rpg': [], 'original_other': [], 'no_support': []}
    for i, r in rows.items():
        groups['original_rpg' if r['result']['current'] == 'R' else 'original_other'].append(i)
        if not any(r['estimates']['support'].values()):
            groups['no_support'].append(i)
    labels = {i: study.metrics.targets(y)['secondary'] for i, y in study.assess(panel).items()}
    return {k: {name: measure(v, ids, labels) for name, v in scores.items()} for k, ids in groups.items()}


if __name__ == '__main__':
    print(json.dumps(report(), indent=2, allow_nan=False))
