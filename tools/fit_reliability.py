"""Fit only on past, unrelated bilingual agreements. The new panel is never loaded here."""
import argparse
from collections import Counter
import hashlib
import json

if __package__:
    from . import benchmark_confidence as old, metadata_reliability as model
else:
    import benchmark_confidence as old
    import metadata_reliability as model


HISTORY = '6acf3ff62190bd24af593cd39e631acc2448cc81c840531c1e5153455c069acc'
SIZES = [96, 72, 34, 60, 142]


def historical():
    file = model.PARAMS.with_name('classification-reliability-history.json')
    body = file.read_bytes().replace(b'\r\n', b'\n')
    if hashlib.sha256(body).hexdigest() != HISTORY:
        raise ValueError('Historical tags changed')
    data = json.loads(body)['rows']
    tags = dict(data)
    if len(tags) != len(data):
        raise ValueError('Duplicate historical tags')
    first = old.prior.old.prior
    sources = ((first, (), ['holdout', 'targeted']), (old.prior.old, (False,), ['holdout']),
               (old.prior.old, (True,), ['validation-holdout']), (old.prior, (), ['holdout']),
               (old, (), ['holdout']))
    used = {i for part in ('development', 'calibration', 'holdout') for i, *_ in old.BASE._read(part)}
    folds = []
    for source, args, parts in sources:
        genres = {i: g for part in parts for i, _, _, g, *_ in source._read(part)}
        rows = source.predict(*args)
        marks = source.assess(rows, *args)
        if rows.keys() != genres.keys() or used.intersection(rows) or not rows.keys() <= tags.keys():
            raise ValueError('Repeated or unaligned historical game')
        used.update(rows)
        fold = {}
        for i, row in rows.items():
            obs = model.observe(genres[i], tags.pop(i))
            y = old.BASE.consensus(marks[i][:2])
            if y == '?' or row['related']:
                continue
            current = row['result']['current']
            evidence = row['evidence']
            if source is first:
                evidence = {lang: {m: {'scores': item['scores'][m + '_983']} for m in ('mini', 'e5')}
                            for lang, item in evidence.items()}
            features = {lang: model.views(evidence, current, lang) for lang in (None, 'en', 'zh')}
            designs = {key: model.design(key, features.get(key, features[None]), current, obs)
                       for key in model.DESIGNS}
            fold[i] = designs, y, current, row['result']['eligible']
        folds.append(fold)
    if tags or list(map(len, folds)) != SIZES:
        raise ValueError('Unexpected training coverage')
    return folds


def fit(folds):
    result = {'control': model.cal.parameters()}
    for key, indices in model.DESIGNS.items():
        examples = [(designs[key], y) for fold in folds for designs, y, _, _ in fold.values()]
        # Match the old ridge on shared terms. Shrink new source interactions more strongly.
        penalties = [0.0001 if i < 3 else 0.001 for i in indices]
        result[key] = model.cal.fit_design(examples, penalties)
    return result


def cross_validate(folds):
    """Development diagnostic only. Never use the in-sample 3.13 control as a fold prediction."""
    reports = []
    for k, held in enumerate(folds):
        params = fit(folds[:k] + folds[k + 1:])
        report = {'n': len(held)}
        for key in model.DESIGNS:
            counts = Counter()
            pairs = []
            for designs, y, current, eligible in held.values():
                p = model.cal.probabilities(designs[key], params[key])
                choice, _ = model.gate(p, current, eligible)
                pairs.append((p, y))
                counts['hits'] += choice == y
                counts['gain'] += current != y == choice
                counts['loss'] += current == y != choice
            report[key] = dict(counts, brier=old.metrics.calibration(pairs)['brier'])
        reports.append(report)
    return reports


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cross-validate', action='store_true')
    args = parser.parse_args()
    folds = historical()
    print(json.dumps(cross_validate(folds) if args.cross_validate else fit(folds), indent=2))


if __name__ == '__main__':
    main()
