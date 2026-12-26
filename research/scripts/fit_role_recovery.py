"""Train independent RPG review scores. Keep a game's interventions in its own panel."""
import argparse
import hashlib
import json

if __package__:
    from . import benchmark_source_role as study, fit_source_role as prior, role_recovery as model
else:
    import benchmark_source_role as study
    import fit_source_role as prior
    import role_recovery as model


HISTORY = '04c2fe4339efd2c688e8a1092b2b01d3016bd27448789bf96167604da7df14e9'
TRAIN_VIEWS = ('natural', 'natural', 'genre', 'tag', 'name', 'hidden')


def historical():
    """Join old frozen text, natural catalog evidence, and the ninth panel by game."""
    text, folds = prior.history()
    fields = {}
    for panel in study.prior.history.historical():
        for i, r in panel.items():
            fields[i] = (r['current'], r['protected'], r['genres'], r['tags'])
    for source in (study.prior, study.previous, study):
        rows = source.predict()
        if source is study:
            labels = source.assess(rows)
            folds.append({i: labels[i] for i, r in rows.items() if not r['related']})
        for i, r in rows.items():
            if not r['related']:
                record = r['result']
                fields[i] = (record['current'], record['protected'], r['genres'], r['tags'])
                if source is study:
                    text[i] = (model.core.unpack(r['features'])[2]['actions'],
                               study.model.support(r['genres'], r['tags'], r['signs']))
    if (len(folds) != 9 or set(text) != set(fields) or set(text) != set().union(*folds)
            or len(text) != sum(map(len, folds))):
        raise ValueError('Historical games do not align')
    for i, (x, support) in text.items():
        fields[i] += (support[2:],)
        if model.observe(*fields[i], 'natural')['support'] != support:
            raise ValueError('Inconsistent source reconstruction')
    return {i: (x, fields[i]) for i, (x, _) in text.items()}, folds


def history():
    path = model.PARAMS.with_name('classification-recovery-history.json')
    body = path.read_bytes().replace(b'\r\n', b'\n')
    if hashlib.sha256(body).hexdigest() != HISTORY:
        raise ValueError('Unexpected historical mechanics')
    raw = json.loads(body)['rows']
    text, folds = historical()
    if (len(raw) != len(text) or any(type(i) is not int for i, _ in raw)
            or {i for i, _ in raw} != text.keys()):
        raise ValueError('Repeated or missing historical game')
    return {i: (text[i][0], codes, text[i][1]) for i, codes in raw}, folds


def fit(records, folds):
    if len(set().union(*folds)) != sum(map(len, folds)):
        raise ValueError('Overlapping panels')
    data = {k: {t: [] for t in model.TASKS} for k in model.METHODS[1:]}
    for panel in folds:
        for i, marks in panel.items():
            text, codes, fields = records[i]
            targets = study.metrics.targets(marks)
            views = {v: model.observe(*fields, v) for v in dict.fromkeys(TRAIN_VIEWS)}
            if not views['natural']['eligible']:
                continue
            designs = {v: model.design(text, codes, obs) for v, obs in views.items()}
            for task, y in targets.items():
                if y is None:
                    continue
                for k, x in designs['natural'].items():
                    data[k][task].append((x, y))
                # Even when some sources are absent, each game has the same total weight.
                data['paired'][task].extend((designs[v]['observed'], y) for v in TRAIN_VIEWS)
    weights = {k: {t: study.prior.training.fit_binary(examples) for t, examples in targets.items()}
               for k, targets in data.items()}
    weights['counts'] = {t: [len(d), sum(y for _, y in d)] for t, d in data['observed'].items()}
    return weights


def cross_validate(records, folds):
    """Development only. Hold out an entire historical panel and all its derived views."""
    older = model.previous.parameters()
    methods = model.METHODS[1:]
    data = {s: {t: {m: [] for m in methods} for t in model.TASKS} for s in ('natural', 'hidden')}
    for j, panel in enumerate(folds):
        params = fit(records, folds[:j] + folds[j+1:])
        for i, marks in panel.items():
            views = model.predict(records[i], params, older)['views']
            if not views['natural']['eligible']:
                continue
            scenario = 'hidden' if views['natural']['current'] == 'R' else 'natural'
            obs = views[scenario]
            if not obs['eligible'] or obs['current'] == 'R':
                continue
            for task, y in study.metrics.targets(marks).items():
                for m in methods:
                    data[scenario][task][m].append((obs['scores'][m][task], y))
    return {s: {t: {m: study.metrics.binary(v) for m, v in methods.items()}
                for t, methods in tasks.items()} for s, tasks in data.items()}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cross-validate', action='store_true')
    fn = cross_validate if parser.parse_args().cross_validate else fit
    print(json.dumps(fn(*history()), allow_nan=False, indent=2))
