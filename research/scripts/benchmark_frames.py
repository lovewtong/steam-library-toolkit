"""Replay frozen first-edge evidence and run a separate bilingual contrast suite locally."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

if __package__:
    from . import benchmark_evidence as previous, evidence_metrics as metrics, semantic_calibration as study
else:
    import benchmark_evidence as previous
    import evidence_metrics as metrics
    import semantic_calibration as study


PINS = {
    'reserve': '0f0a72de618098ce6c62ec1122dc493c1c2be080d7200cac28584fcd65cc54d6',
    'reserve-votes': '70624b9d6ba95a4f338de9aa86f36e77637103d8ff32361f4ff7218339102bdf',
    'challenge': '25a073334d86bb48bd04a42a183867d2735bce43a1fadac3a6932b2fb63dad25',
    'predictions': '29d0547008bda98329f459f4b4efa2849bbe9da1cd981804be5dc69b2a2dc12e',
    'readings': '251bb547556f937d253ba3607bc32b2feb8987179aff9a5ab31e09ce3103cfc1',
}
OUTCOMES = ('conditions', 'frames')
PANEL = ('archive', 'probe')


def _load(name):
    path = Path(__file__).resolve().parents[1] / 'tests/fixtures' / f'classification-frames325-{name}.json'
    raw = path.read_bytes().replace(b'\r\n', b'\n')
    if hashlib.sha256(raw).hexdigest() != PINS[name]:
        raise ValueError('Unexpected frame fixture')
    return json.loads(raw)


def _prior():
    """Join 3.24 votes and anchor the exact predictions originally tested for each task."""
    old = {}
    ratings = {i: dict(en=en, zh=zh) for i, en, zh in previous._read('ratings')}
    for row in previous.predict():
        i, lang = row['id'], row['lang']
        old[i, lang] = row['size'], 'expanded', row['patterns'], ratings[i][lang]
    for panel, votes in [('outcomes', 'follow'), ('confirm', 'adjudication')]:
        ratings = {i: [a, b] for i, a, b in previous._read(votes)}
        for i, lang, _, size, _, candidate in previous._read(panel):
            if (i, lang) in old:
                raise ValueError('Repeated historical sample')
            # The 96-case trial tested a different detector. Only confirm tested conditions.
            old[i, lang] = size, 'conditions' if panel == 'confirm' else None, candidate, ratings[i]
    return old


def samples():
    predictions, readings = _load('predictions'), _load('readings')
    if readings['parent'] != PINS['predictions']:
        raise ValueError('Wrong probe version')
    old = _prior()
    seen = {i for i, *_ in previous._read('sample')} | {i for i, _ in old}
    for key in ('development', 'sampling'):
        seen.update(r[0] for r in previous.prior._read(key))
    votes, strata = {}, Counter()
    for i, a, b in readings['rows']:
        if type(i) is not int or i in seen or i in votes:
            raise ValueError('Unexpected probe identifier')
        votes[i] = [a, b]
    data = {k: [] for k in PANEL}
    for i, lang, n, group, expanded, conditions, frames in predictions['rows']:
        if (type(i) is not int or i <= 0 or lang not in ('en', 'zh')
                or type(n) is not int or not 0 < n <= 360 or conditions[0] not in ('R', 'N')):
            raise ValueError('Invalid evidence row')
        row = dict(id=i, lang=lang, size=n, expanded=expanded, conditions=conditions, frames=frames)
        if group == 'archive':
            if (i, lang) not in old:
                raise ValueError('Unknown or duplicate historical row')
            size, baseline, original, labels = old.pop((i, lang))
            if n != size or (baseline and row[baseline] != original):
                raise ValueError('Old baseline changed')
        elif i in votes:
            strata[lang, group] += 1
            labels = votes.pop(i)
        else:
            raise ValueError('Unbound probe')
        metrics.validate(conditions, n)
        item = metrics.assess(row, labels, study.METHODS)
        item['labels'] = labels
        data['archive' if group == 'archive' else 'probe'].append(item)
    counts = {(l, k): count for l in ('en', 'zh') for k, count in
              [('effect', 18), ('purpose', 12), ('control', 6)]}
    if votes or old or strata != counts:
        raise ValueError('Unexpected strata or missing readings')
    return data


def _outcome(row):
    """Purpose is a negative for an R-only task. Resolve disagreements before collapsing G."""
    frame = row['frames'] if row['frames'][0] == 'R' else ['N']
    item = metrics.assess(dict(row, frames=frame), row['labels'], OUTCOMES)
    if item['truth'] == 'G':
        item['truth'] = 'N'
    return item


def _summary(rows, methods, draws):
    summary = metrics.summarize(rows, methods)
    summary['paired'] = metrics.paired(rows, methods[-1], baseline=methods[0], draws=draws)
    summary['languages'] = {l: metrics.summarize([r for r in rows if r['lang'] == l], methods)
                            for l in ('en', 'zh')}
    return summary


def _gates(result, method):
    measure = result['methods'][method]
    bounds = result['paired']['ci95']
    return dict(support=result['positives'] >= 12 and
                min(x['positives'] for x in result['languages'].values()) >= 3,
                coverage=measure['predicted'] >= 8,
                precision=(measure['precision'] or 0) >= .8,
                lower_bound=bool(bounds and bounds[0] > 0))


def _reserve(data, draws):
    """Second, disjoint sample. G is a hard negative for a result-only prediction."""
    dataset, ratings = _load('reserve'), _load('reserve-votes')
    if dataset['parent'] != PINS['predictions'] or ratings['parent'] != PINS['reserve']:
        raise ValueError('Wrong reserve version')
    seen = {r['id'] for sample in data.values() for r in sample}
    seen.update(i for i, *_ in previous._read('sample'))
    for key in ('development', 'sampling'):
        seen.update(r[0] for r in previous.prior._read(key))
    votes, quotas, rows = {}, Counter(), []
    for i, first, second in ratings['rows']:
        if type(i) is not int or i in seen or i in votes:
            raise ValueError('Repeated game')
        votes[i] = [first, second]
    methods = ('conditions', 'frames', 'open_predicates')
    for i, lang, group, n, baseline, closed, candidate in dataset['rows']:
        if (type(i) is not int or i <= 0 or i not in votes or type(n) is not int or not 0 < n <= 360
                or any(x[0] not in ('N', 'R') for x in (baseline, closed, candidate))):
            raise ValueError('Invalid result row')
        quotas[lang, group] += 1
        row = dict(id=i, lang=lang, size=n, conditions=baseline, frames=closed, open_predicates=candidate)
        item = metrics.assess(row, votes.pop(i), methods)
        item['original'] = item['truth']
        if item['truth'] == 'G':
            item['truth'] = 'N'
        rows.append(item)
    if votes or quotas != {(l, k): n for l in ('en', 'zh') for k, n in
                            [('effect', 42), ('purpose', 5), ('control', 3)]}:
        raise ValueError('Incomplete reserve')
    summary = _summary(rows, methods, draws)
    for key in methods:
        summary['methods'][key]['false_on_goal'] = sum(r['original'] == 'G' and r[key][0] == 'R' for r in rows)
    summary['reference_counts'] = dict(Counter(r['original'] for r in rows if r['original']))
    for item in [summary, *summary['languages'].values()]:
        item['counts']['non_result'] = item['counts'].pop('N', 0)
    summary['result_checks'] = _gates(summary, 'open_predicates')
    return summary


def score(rows, draws=5000):
    mixed = _summary(rows, study.METHODS, draws)
    result = _summary([_outcome(x) for x in rows], OUTCOMES, draws)
    for item in [result, *result['languages'].values()]:
        item['counts']['non_result'] = item['counts'].pop('N', 0)
    gates = _gates(result, 'frames')
    # Retrospective review coverage. We inspected these panels before defining the
    # comparison, so this is neither a selection policy nor an independent gain.
    known = [r for r in rows if r['truth'] is not None]
    visible = dict(frame_only_hits=sum(r['truth'] != 'N' and r['hits']['frames']
                                      and not r['hits']['expanded'] for r in known),
                   expanded_only_hits=sum(r['truth'] != 'N' and r['hits']['expanded']
                                         and not r['hits']['frames'] for r in known),
                   both_hits=sum(r['truth'] != 'N' and r['hits']['expanded']
                                 and r['hits']['frames'] for r in known))
    return dict(games=len({r['id'] for r in rows}), mixed=mixed, results=result, result_checks=gates,
                posthoc=visible)


def contrast():
    prompts, expected, seen, counts = [], [], set(), Counter()
    for row in _load('challenge'):
        l, k, pos, neg = (row[x] for x in ('lang', 'kind', 'positive', 'negative'))
        if k not in ('G', 'R') or l not in ('zh', 'en') or pos == neg or seen & {pos, neg}:
            raise ValueError('Repeated or invalid contrast')
        counts[row['group'], l, k] += 1
        seen.update((pos, neg))
        prompts.extend(dict(lang=l, text=s) for s in (pos, neg))
        label = [k]
        for verb in (row['source'], row['target']):
            if pos.count(verb) != 1:
                raise ValueError('Ambiguous predicate')
            start = pos.index(verb)
            label.append([start, start + len(verb)])
        metrics.validate(label, len(pos))
        expected.append(label)
    groups = ('survival', 'card', 'shooter', 'strategy', 'management', 'puzzle')
    if counts != {(g, l, k): 2 for g in groups for l in ('en', 'zh') for k in 'GR'}:
        raise ValueError('Unbalanced contrast set')
    predictions = study.proposals(prompts)
    stats = {}
    for method in study.METHODS:
        pos = [metrics.agrees(p[method], e) for p, e in zip(predictions[::2], expected, strict=True)]
        neg = [p[method] == ['N'] for p in predictions[1::2]]
        stats[method] = dict(total=len(expected), positive_hits=sum(pos), negative_errors=neg.count(False),
                             complete=sum(a and b for a, b in zip(pos, neg, strict=True)),
                             exact_predicates=sum(p[method] == e for p, e in zip(predictions[::2], expected, strict=True)))
    return stats


def report(draws=5000):
    data = samples()
    return dict(**{k: score(rows, draws) for k, rows in data.items()}, contrasts=contrast(),
                reserve=_reserve(data, draws),
                reference='paired_ai_readings', human_calibration=None, production_enabled=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args()
    data = report()
    if args.json:
        print(json.dumps(data, indent=2, allow_nan=False))
    else:
        for name in PANEL:
            print(name, data[name]['games'], 'games')
            for task in ('mixed', 'results'):
                part = data[name][task]
                print(task, part['positives'], 'positives,', part['unresolved'], 'unresolved')
                for m, v in part['methods'].items():
                    print(m, v['hits'], '/', v['predicted'], 'correct')
        print('Result-only reserve:', data['reserve']['methods'])
        print('Contrasts:', data['contrasts'])
        print('Paired AI readings only. No human verification or category changes.')
