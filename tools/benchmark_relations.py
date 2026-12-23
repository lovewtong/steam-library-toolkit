
"""Replay the independent, paired RPG relations study without models or Steam access."""
import argparse
from collections import Counter
import hashlib
import json
import math

if __package__:
    from . import benchmark_gameplay_loops as previous, relation_metrics as metrics, relation_policy as policy
else:
    import benchmark_gameplay_loops as previous
    import relation_metrics as metrics
    import relation_policy as policy


PINS = {
    'sampling': '13964a276aaf6a226e4da9aa0ce7beace3f28a9f41f64506feda2af134122526',
    'development': '9ee6a1cfad74cccea6098bc7f475523707bf3f5e1a3afbf3216317c2f5e1acc8',
    'inputs': 'c4ab660fbfa5ee6dd4f25fbfb430d8dcd143b84d6a0e807898e0bfe1c27386bc',
    'ratings': '5cf1a91a29278f5faebd6c1c73b06a6e381dd8b8f625c46440cbb3867c3ce1b6',
}
FAMILIES = ('survival', 'cards', 'shooting', 'strategy', 'management', 'puzzle', 'other')


def _read(key):
    path = previous.model.PARAMS.with_name(f'classification-relations323-{key}.json')
    data = path.read_bytes().replace(b'\r\n', b'\n')
    if hashlib.sha256(data).hexdigest() != PINS[key]:
        raise ValueError('Unexpected relation fixture')
    obj = json.loads(data)
    parent = {'ratings': 'inputs', 'inputs': 'sampling'}.get(key)
    if parent and obj.get('source') != PINS[parent]:
        raise ValueError('Mismatched panel')
    return obj['rows']


def sampling():
    history = previous.history
    older = history.previous.previous.prior
    sources = (older.previous.prior, older.previous.previous, older.previous, older,
               previous.priority, history.previous, history)
    seen = older.previous.prior.history.all_ids() | {r[0] for s in sources for r in s._read('sampling')}
    seen.update(r[0] for r in history._read('sampling', True))
    for confirm in (False, True):
        seen.update(r[0] for r in previous._read('sampling', confirm))
    counts = {k: Counter() for k in FAMILIES}
    selected = {}
    for i, group, kind, state in _read('sampling'):
        if (type(i) is not int or i <= 0 or i in seen or group not in counts
                or kind not in ('rpg', 'growth', 'near') or (group == 'other' and kind != 'rpg')):
            raise ValueError('Invalid or repeated game')
        seen.add(i)
        if state == 'included':
            selected[i] = group
        elif state != 'related' and not state.startswith(('en_', 'zh_')):
            raise ValueError('Unknown exclusion')
        counts[group][state] += 1
    if any(sum(row.values()) != 24 for row in counts.values()):
        raise ValueError('Incomplete sample')
    return counts, selected


def _scores(lang, vectors):
    models = metrics.MODELS[lang]
    if not isinstance(vectors, list) or len(vectors) != len(models):
        raise ValueError('Wrong model panel')
    for model, scores in zip(models, vectors):
        minimum = 0 if model == 'nli' else -1
        if (not isinstance(scores, list) or len(scores) != 3 or
                any(type(v) not in (float, int) or not math.isfinite(v) or not minimum <= v <= 1
                    for v in scores)):
            raise ValueError('Invalid model scores')
        yield model, scores


def development():
    known, marks, inputs = {}, {}, {}
    for confirm in (False, True):
        _, old, scope = previous.predict(previous._read('model'), confirm)
        votes = previous._assess(confirm)
        if old.keys() != votes.keys() or known.keys() & old.keys():
            raise ValueError('Invalid historical panel')
        for i, pair in old.items():
            known[i] = ('repeat' if confirm else 'first', pair, scope.get(i))
            marks[i] = votes[i]
    examples = {(l, m): [] for l in metrics.LANGS for m in metrics.MODELS[l]}
    rows = []
    for i, en, zh in _read('development'):
        if type(i) is not int or i not in known:
            raise ValueError('Unexpected development game')
        group, old, scope = known.pop(i)
        for lang, (base, label, flags, vectors) in zip(metrics.LANGS, (en, zh)):
            if base != old[lang]['declaration'] or (scope and scope[lang] != label):
                raise ValueError('Baseline mismatch')
            y = metrics.reference(marks[i][lang])
            rows.append(dict(id=i, lang=lang, group=group, truth=y, **policy.decide(base, label, flags)))
            for m, scores in _scores(lang, vectors):
                examples[lang, m].append((scores, y))
    if known:
        raise ValueError('Missing development game')
    for group in ('first', 'repeat'):
        inputs[group] = metrics.summary([r for r in rows if r['group'] == group])
    return inputs, {key: metrics.fit(records) for key, records in examples.items()}


def predict():
    """Finish every prediction before opening new ratings. Family and ID are for joining only."""
    counts, selected = sampling()
    diagnostics, calibration = development()
    predictions = {}
    for i, en, zh in _read('inputs'):
        if type(i) is not int or i not in selected:
            raise ValueError('Unexpected test game')
        family = selected.pop(i)
        channels = {}
        for lang, (base, scope, flags, vectors) in zip(metrics.LANGS, (en, zh)):
            row = dict(id=i, lang=lang, group=family, **policy.decide(base, scope, flags))
            for m, scores in _scores(lang, vectors):
                row[m] = metrics.CLASSES[scores.index(max(scores))]
                row[m + '_adjusted'] = metrics.adjusted(scores, calibration[lang, m])
            channels[lang] = row
        review = bool(policy.reconcile(channels)['review'])
        predictions[i] = {l: dict(r, review=review) for l, r in channels.items()}
    if selected:
        raise ValueError('Incomplete prediction panel')
    return counts, diagnostics, predictions


def assess(predictions):
    pending = predictions.copy()
    rows = []
    for i, en, zh in _read('ratings'):
        if type(i) is not int or i not in pending:
            raise ValueError('Unknown or repeated rating')
        pair = pending.pop(i)
        for lang, votes in zip(metrics.LANGS, (en, zh)):
            rows.append(dict(pair[lang], truth=metrics.reference(votes)))
    if pending:
        raise ValueError('Missing rating')
    return rows


def report(draws=5000):
    counts, diagnostics, predictions = predict()
    return dict(sampling=counts, development=diagnostics, test=metrics.report(assess(predictions), draws))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--json', action='store_true', help='Include all metrics and resampling details')
    args = parser.parse_args()
    result = report()
    if args.json:
        print(json.dumps(result, indent=2, allow_nan=False))
        return
    test = result['test']
    print('Independent dual AI readings, human validation pending')
    print('Games:', test['agreement']['total'], 'unresolved windows:', test['pooled']['unresolved'])
    for name, table in [('pooled', test['pooled']), ('en', test['languages']['en'])]:
        print(name, '  C F1   S F1   N F1   macro')
        for method, stats in table['methods'].items():
            scores = [stats['classes'][c]['f1'] for c in metrics.CLASSES] + [stats['macro']]
            print(f'{method:14}', '  '.join(f'{v:.4f}' if v is not None else '   n/a' for v in scores))
    print('Paired secondary F1:', test['paired'])
    print('Gate:', test['statistical_gate'])
    print('Manual review:', test['agreement']['review_games'], 'games. No automatic classifications.')


if __name__ == '__main__':
    main()
