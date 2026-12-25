"""Reproduce directed-edge scores and run original contrast pairs offline."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

if __package__:
    from . import benchmark_relations as prior, evidence_metrics as metrics
    from . import mechanism_evidence as lexical, mechanism_patterns as patterns, relation_links
else:
    import benchmark_relations as prior
    import evidence_metrics as metrics
    import mechanism_evidence as lexical
    import mechanism_patterns as patterns
    import relation_links


PINS = {
    'confirm': '72b684219840129f94a6002c172a961d53bcf1a9972201dbf71d1b85a64406e1',
    'adjudication': '98da1aa419be69e327c0ee4e506fe92c669f35964691590a599f2422d45a90ff',
    'outcomes': 'd5fb09c45c2ea598601a31e24cff7244e3d24488a46dddd3f1cdbcf9082c7f7b',
    'follow': 'f7cb984b9b5c146e5b9ee311c7d1e38b89260c36c7c26bd59e7f6a6818f571bc',
    'sample': '075334c17f9128d9d3ce137a8d8e7b080c3aa4bf16590e01187e6cabeefe0056',
    'inputs': 'c75af7b1245ae15b3295cd50e6367d9f8e5d651e0376093e1e7433e2dbed7a62',
    'patterns': '247d18a82c9c1e0c034f01951ccb12b5c71e18ffe9cb8e107dfbc757e04e3c1f',
    'ratings': 'b465b49753609d27be19f624966f92619821096e7af5b48443018f64780e565b',
    'contrast': '42c4390d739f05470d37a07422ce303cb4dd9098bbe7a2eb408a392dd1b00607',
    'replica': 'c618e886fd257e1c8879a63222822fe58cad70577c7dc72afd75ef7ab095ef7c',
}
FAMILIES = prior.FAMILIES[:-1]
LANGS = ('en', 'zh')


def _read(key):
    path = Path(__file__).resolve().parents[1] / 'tests/fixtures' / f'classification-evidence324-{key}.json'
    raw = path.read_bytes().replace(b'\r\n', b'\n')
    if hashlib.sha256(raw).hexdigest() != PINS[key]:
        raise ValueError('Unexpected evidence fixture')
    data = json.loads(raw)
    parent = {'adjudication': 'confirm', 'follow': 'outcomes', 'ratings': 'patterns', 'patterns': 'inputs', 'inputs': 'sample'}.get(key)
    if parent and data.get('source') != PINS[parent]:
        raise ValueError('Broken panel binding')
    return data['rows']


def _index(key, expected):
    pairs = {}
    for i, en, zh in _read(key):
        if type(i) is not int or i not in expected or i in pairs:
            raise ValueError('Unknown or repeated ID')
        pairs[i] = dict(en=en, zh=zh)
    if pairs.keys() != expected.keys():
        raise ValueError('Incomplete panel')
    return pairs


def sampling():
    seen = {row[0] for row in prior._read('sampling') + prior._read('development')}
    sizes, selected = Counter(), {}
    for i, group, kind, state in _read('sample'):
        if (type(i) is not int or i <= 0 or i in seen or group not in FAMILIES
                or kind not in ('purpose', 'result', 'other') or state not in ('included', 'zh_no_sentence')):
            raise ValueError('Invalid game or group')
        seen.add(i)
        sizes[group] += 1
        if state == 'included':
            selected[i] = group
    if sizes != dict.fromkeys(FAMILIES, 16):
        raise ValueError('Unexpected strata')
    return selected


def predict():
    groups = sampling()
    first = _index('inputs', groups)
    second = _index('patterns', groups)
    predictions = []
    for i, group in groups.items():
        for lang in LANGS:
            n, trace, initial, links = first[i][lang]
            if (type(n) is not int or not 0 < n <= lexical.LIMIT or type(links) is not int or links < 0
                    or (initial == ['N']) != (links == 0)):
                raise ValueError('Invalid input size or link count')
            row = dict(id=i, group=group, lang=lang, size=n, trace=trace, lexicon=initial,
                       patterns=second[i][lang])
            for m in metrics.METHODS:
                metrics.validate(row[m], n)
            if links and initial != row['patterns']:
                raise ValueError('Fallback replaced an existing edge')
            predictions.append(row)
    return predictions


def assess(predictions):
    ratings = _index('ratings', {r['id']: True for r in predictions})
    return [metrics.assess(r, ratings[r['id']][r['lang']]) for r in predictions]


def extract(text, lang):
    events = lexical.facts.extract(text, lang)['events']
    old = relation_links.trace(text, lang, events)
    trace = ['N']
    if old:
        edge = old[0]
        trace = ['G' if edge['kind'] == 'goal' else 'R', events[edge['source']]['action'], edge['phrase']]

    def first(rows):
        return [rows[0][key] for key in ('kind', 'source', 'target')] if rows else ['N']

    return dict(trace=trace, lexicon=first(lexical.evidence(text, lang)), patterns=first(patterns.evidence(text, lang)))


def contrast(key):
    results = {m: dict(total=0, positive_hits=0, negative_hits=0, complete=0) for m in metrics.METHODS}
    seen, counts = set(), Counter()
    for group, lang, text, kind, left, right, negative in _read(key):
        if group not in FAMILIES or lang not in LANGS or text == negative or {text, negative} & seen:
            raise ValueError('Unexpected contrast pair')
        seen.update((text, negative))
        counts[group, lang] += 1
        expected = [kind, left, right]
        metrics.validate(expected, len(text))
        pos, neg = extract(text, lang), extract(negative, lang)
        for m, item in results.items():
            metrics.validate(pos[m], len(text))
            metrics.validate(neg[m], len(negative))
            hit = metrics.agrees(pos[m], expected)
            fp = neg[m] != ['N']
            item['total'] += 1
            item['positive_hits'] += hit
            item['negative_hits'] += fp
            item['complete'] += hit and not fp
    if any(counts[g, l] != (3 if key == 'contrast' else 2) for g in FAMILIES for l in LANGS):
        raise ValueError('Incomplete contrast set')
    return results


def outcome_trial(confirm=False):
    """Follow-up on a separate set of archived snippets. Only R is positive here."""
    first = {i for i, *_ in _read('sample')} | {r[0] for r in prior._read('development')}
    first.update(r[0] for r in prior._read('sampling'))
    if confirm:
        first.update(r[0] for r in _read('outcomes'))
    quotas = [42, 12, 6] if confirm else [30, 10, 8]
    panel = {}
    counts = Counter()
    for i, lang, group, n, trace, candidate in _read('confirm' if confirm else 'outcomes'):
        if (type(i) is not int or i <= 0 or i in first or i in panel or lang not in LANGS
                or type(n) is not int or not 0 < n <= lexical.LIMIT):
            raise ValueError('Unexpected follow-up row')
        for edge in (trace, candidate):
            metrics.validate(edge, n)
            if edge[0] == 'G':
                raise ValueError('Only R or abstention allowed')
        counts[lang, group] += 1
        panel[i] = dict(id=i, lang=lang, size=n, previous=trace, outcomes=candidate)
    for lang in LANGS:
        if [counts[lang, group] for group in ('focus', 'adjacent', 'other')] != quotas:
            raise ValueError('Invalid follow-up stratum')
    if len(panel) != 2*sum(quotas):
        raise ValueError('Incomplete follow-up')
    rows = []
    for i, a, b in _read('adjudication' if confirm else 'follow'):
        if type(i) is not int or i not in panel:
            raise ValueError('Unknown or repeated follow-up rating')
        row = panel.pop(i)
        scored = metrics.assess(row, [a, b], methods=('previous', 'outcomes'))
        # Resolve G and N separately before treating both as negatives for R.
        scored['reference'] = scored['truth']
        if scored['truth'] == 'G':
            scored['truth'] = 'N'
        rows.append(scored)
    if panel:
        raise ValueError('Incomplete follow-up ratings')

    def scores(sample):
        result = metrics.summarize(sample, methods=('previous', 'outcomes'))
        result['reference_counts'] = dict(Counter(r['reference'] for r in sample if r['reference']))
        result['counts']['non_result'] = result['counts'].pop('N', 0)
        return result

    summary = scores(rows)
    by_lang = {l: scores([r for r in rows if r['lang'] == l]) for l in LANGS}
    stats = metrics.paired(rows, 'outcomes', baseline='previous')
    m = summary['methods']['outcomes']
    gate = dict(support=summary['positives'] >= 12 and all(x['positives'] >= 3 for x in by_lang.values()),
                coverage=m['predicted'] >= 8, precision=(m['precision'] or 0.) >= .8,
                lower_bound=bool(stats['ci95'] and stats['ci95'][0] > 0))
    return dict(overall=summary, languages=by_lang, paired=stats, gate=gate)


def report():
    predictions = predict()
    panels = {k: contrast(k) for k in ('contrast', 'replica')}
    data = metrics.report(assess(predictions), panels)
    data['outcome_trial'] = outcome_trial()
    data['confirmation'] = outcome_trial(True)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args()
    data = report()
    if args.json:
        print(json.dumps(data, indent=2, allow_nan=False))
        return
    panel = data['overall']
    print('Dual AI readings:', panel['counts'], 'unresolved:', panel['unresolved'])
    for key, r in panel['methods'].items():
        print(key, 'hits / predicted / positive:', r['hits'], r['predicted'], panel['positives'])
    print('Research gates:', data['gates'])
    print('Separate outcome trial:', data['outcome_trial']['overall'])
    print('Outcome confirmation:', data['confirmation']['overall'])
    print('Exploratory only. No library or category updates.')


if __name__ == '__main__':
    main()
