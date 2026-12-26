"""Fit secondary RPG heads and calibrate from held-out historical panels only."""
import argparse
from collections import Counter
import json

if __package__:
    from . import benchmark_core_gameplay as study, fit_core_gameplay as older, source_role as model
else:
    import benchmark_core_gameplay as study
    import fit_core_gameplay as older
    import source_role as model


def history():
    text, folds = older.history()
    metadata = {}
    for fold in study.prior.history.historical():
        for i, r in fold.items():
            metadata[i] = model.support(r['genres'], r['tags'], r['cues'])
    for panel in (study.prior, study):
        rows = panel.predict()
        if panel is study:
            marks = panel.assess(rows)
            folds.append({i: marks[i] for i, r in rows.items() if not r['related']})
            for row in panel._read('holdout'):
                if row[0] in folds[-1]:
                    text[row[0]] = model.core.unpack(row[-1])[2]
        for i, r in rows.items():
            if not r['related']:
                metadata[i] = model.support(r['genres'], r['tags'], r['signs'])
    if len(folds) != 8 or set(text) != set(metadata) or set(text) != set().union(*folds):
        raise ValueError('Historical channels do not align')
    return {i: (v['actions'], metadata[i]) for i, v in text.items()}, folds


def targets(marks):
    y = study.metrics.targets(marks)
    main, second, any_role = y['main'], y['secondary'], y['any_role']
    conditional = second if main == 0 else None
    fraction = second if any_role == 1 else None
    return dict(primary=main, conditional=conditional, presence=any_role, fraction=fraction,
                direct=second, common=any_role if second is not None else None,
                rich_any=any_role, rich_fraction=fraction)


def fit_heads(examples, folds, keys):
    if len(set().union(*folds)) != sum(map(len, folds)):
        raise ValueError('Overlapping training folds')
    data = {k: [] for k in keys}
    for fold in folds:
        for i, marks in fold.items():
            text, extra = examples[i]
            for k, y in targets(marks).items():
                if k in data and y is not None:
                    data[k].append((text + extra if k.startswith('rich_') else text, y))
    weights = {k: study.prior.training.fit_binary(v) for k, v in data.items()}
    weights['counts'] = {k: [len(v), sum(y for _, y in v)] for k, v in data.items()}
    return weights


def cross_scores(examples, folds):
    """Each calibration outcome is paired with a score fitted without its entire panel."""
    for j, held in enumerate(folds):
        fit = fit_heads(examples, folds[:j] + folds[j+1:], ('presence', 'fraction'))
        for i, marks in held.items():
            x = examples[i][0]
            value = model.score(x, fit['presence']) * model.score(x, fit['fraction'])
            yield i, value, targets(marks)['direct']


def fit(examples, folds):
    weights = fit_heads(examples, folds, model.HEADS)
    samples = [(model.logit_input(p), y) for _, p, y in cross_scores(examples, folds) if y is not None]
    slope = study.prior.training.fit_binary(samples)
    if slope[1] <= 0:
        raise ValueError('Calibration would reverse order')
    weights['calibration'] = slope
    weights['counts']['calibration'] = [len(samples), sum(y for _, y in samples)]
    return weights


def diagnose_previous():
    """Expose losses in the two stages of the original 3.16 head, before refitting."""
    rows = study.predict()
    marks = study.assess(rows)
    params = model.core.parameters()
    counts = Counter()
    stats = []
    for raw in study._read('holdout'):
        i = raw[0]
        if not study.eligible(rows[i]):
            continue
        x = model.core.unpack(raw[-1])[2]['actions']
        p = model.score(x, params['actions'])
        q = model.score(x, params['conditional'])
        y = targets(marks[i])['direct']
        stats.append((q, y))
        if y == 1:
            counts['low_conditional' if q < .5 else 'suppressed' if (1 - p) * q < .5 else 'detected'] += 1
    return dict(positive_paths=counts, conditional_alone=study.metrics.binary(stats))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--previous', action='store_true')
    args = parser.parse_args()
    print(json.dumps(diagnose_previous() if args.previous else fit(*history()), indent=2, allow_nan=False))
