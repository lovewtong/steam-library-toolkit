"""Refit shared weights with four equally weighted source patterns per historical game."""
import argparse
import json

from steam_library_toolkit.classification.rules import genre_category

if __package__:
    from . import role_history, role_model as model
else:
    import role_history
    import role_model as model


def conditional_label(marks):
    # Disagreement is never a negative. A primary RPG is outside this conditional task.
    if marks[0] != marks[1] or marks[0] in ('?', 'R'):
        return None
    return {'YY': 1, 'NN': 0}.get(marks[2:])


def masked_genres(genres):
    return [g for g in genres if model.base.GENRES.get(g.strip().casefold()) != 'R']


def variants(row):
    """Recompute the table input after masking. Keep protected identities immutable."""
    for scenario in model.SCENARIOS[:-1]:
        genres = row['genres']
        current = row['current']
        if scenario in ('genre', 'both'):
            genres = masked_genres(genres)
            if not row['protected']:
                current = model.base.CODES.get(genre_category(genres)[0], '-')
        tags = [] if scenario == 'no_tags' else row['tags']
        obs = model.base.observe(genres, tags, hide_role_tags=scenario == 'both')
        yield model.design(current, row['evidence'], row['cues'], obs)


def fit_binary(examples):
    """Regularized logistic regression for the secondary task, without a class-prior assumption."""
    if {y for _, y in examples} != {0, 1}:
        raise ValueError('Need observed secondary positives and negatives')
    n = len(examples[0][0])
    weights = [0.] * n
    reg = [len(examples) * (0.0001 if j == 0 else 0.002) for j in range(n)]
    for _ in range(35):
        grad = [v * w for v, w in zip(reg, weights)]
        hessian = [[reg[i] if i == j else 0. for j in range(n)] for i in range(n)]
        for x, y in examples:
            p = model.side_probability(x, weights)
            for i, a in enumerate(x):
                grad[i] += (p - y) * a
                variance = a * p * (1 - p)
                for j, b in enumerate(x):
                    hessian[i][j] += variance * b
        if max(map(abs, grad)) < 1e-8:
            return [round(v, 9) for v in weights]
        step = model.cal._solve(hessian, grad)
        scale = max(1., max(map(abs, step)) / 3)
        weights = [w - d / scale for w, d in zip(weights, step)]
    raise ValueError('Conditional fit did not converge')


def fit(folds):
    rows = {}
    for fold in folds:
        if rows.keys() & fold.keys():
            raise ValueError('Historical fold overlap')
        rows.update(fold)
    examples = {k: [] for k in ('refit', 'dropout', 'robust', 'secondary')}
    for row in rows.values():
        marks = row['marks']
        if marks[0] == '?' or marks[0] != marks[1]:
            continue
        side = conditional_label(marks)
        for j, design in enumerate(variants(row)):
            for key in ('dropout', 'robust'):
                examples[key].append((design[key], marks[0]))
            if j == 0:
                examples['refit'].append((design['refit'], marks[0]))
            if side is not None:
                examples['secondary'].append((design['secondary'], side))
    ridge = [0.0001] * 3 + [0.001] * 6
    terms = ridge + [0.002] * len(model.SIGNS)
    return dict(primary_n=len(examples['refit']), secondary_n=len(examples['secondary']) // 4,
                secondary_positives=sum(y for _, y in examples['secondary']) // 4,
                baseline=model.base.parameters()['adaptive'],
                refit=model.cal.fit_design(examples['refit'], ridge),
                dropout=model.cal.fit_design(examples['dropout'], ridge),
                robust=model.cal.fit_design(examples['robust'], terms),
                secondary=fit_binary(examples['secondary']))


def validate(folds):
    """Development only. Readers with uncertain outcomes still take up review slots."""
    reports = []
    for j, held in enumerate(folds):
        params = fit(folds[:j] + folds[j + 1:])
        pairs = []
        for i, r in held.items():
            z = model.decide(r['current'], r['protected'], r['evidence'], r['cues'], r['genres'], r['tags'], params)
            if z['eligible'] and z['current'] != 'R':
                marks = r['marks']
                pairs.append((i, z, marks[:2] == 'RR', conditional_label(marks)))
        out = {'n': len(pairs)}
        measures = {'refit': lambda r: r['forecasts']['refit']['R'],
                    'main': lambda r: r['role']['main'], 'secondary': lambda r: r['role']['secondary']}
        for key, score in measures.items():
            order = sorted(pairs, key=lambda t: (-score(t[1]), t[0]))
            out[key] = dict(primary=[k for k, t in enumerate(order, 1) if t[2]],
                            secondary=[k for k, t in enumerate(order, 1) if t[3] == 1])
        reports.append(out)
    return reports


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cross-validate', action='store_true')
    args = parser.parse_args()
    history = role_history.historical()
    print(json.dumps(validate(history) if args.cross_validate else fit(history), indent=2))
