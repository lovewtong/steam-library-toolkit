"""Replay versioned endpoint evidence and run live, unlisted-verb contrast sets."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

if __package__:
    from . import dependency_probe as parser_study, human_panels
    from . import benchmark_scope_fusion as prior, evidence_metrics as metrics, inspect_endpoints as study
else:
    import dependency_probe as parser_study
    import human_panels
    import benchmark_scope_fusion as prior
    import evidence_metrics as metrics
    import inspect_endpoints as study


PINS = {
    'repeat': '927e89895c5bbcec2738cb180f09972ed5dac28c04df1ba08436f5d056b8449d',
    'replication': '9d8d9abe9b6a9c166436a818a97808388e270cd57bf0f3e6eef7a12d9bdbe738',
    'contrast': '49f95a0c195765476e8f17fed0434ac1bc6ac2dbffda3b8f2c0669e9e4655197',
    'frozen': '0b226947b2f831c5c420f9420cc4c98a216ddb496b9c5d5cdd9f5657748075d0',
    'ratings': '5804bfac3c05a6d0ea0d376387b45d03833bf9f2bbe69d39f50efce69ce5d7c5',
}
ARCHIVE_SHA256 = '94a0a008aa7a295a8438eca0ef4ef22fe2391ae4823f6733ef4b29b2cf9315df'
METHODS = ('previous', 'first_old', 'closed', 'selected')


def _load(key):
    path = Path(__file__).resolve().parents[1] / 'tests/fixtures' / f'classification-predicates327-{key}.json'
    raw = path.read_bytes().replace(b'\r\n', b'\n')
    if hashlib.sha256(raw).hexdigest() != PINS[key]:
        raise ValueError('Wrong endpoint fixture')
    return json.loads(raw)


def _validate(record):
    n = record['size']
    pool = []
    for edge, pattern, sk, tk, state, reasons, scope in record['candidates']:
        metrics.validate(edge, n)
        if (edge == ['N'] or pattern not in ('purpose', 'means', 'effect', 'condition')
                or (pattern in ('purpose', 'means')) != (edge[0] == 'G')
                or type(sk) is not bool or type(tk) is not bool or state not in ('allow', 'uncertain', 'block')
                or not reasons or (state == 'allow') != (reasons == ['clear'])
                or any(c['claim'] == edge for c in pool)):
            raise ValueError('Bad pattern, disposition or duplicate')
        a, b = scope
        if (type(a) is not int or type(b) is not int or
                not all(0 <= a <= l < r <= b <= n for l, r in edge[1:])):
            raise ValueError('Invalid evidence bounds')
        pool.append(dict(claim=edge, source_known=sk, target_known=tk, status=state))
    for name in METHODS:
        metrics.validate(record[name], n)
    for name in ('closed', 'selected'):
        if study.choose(record['previous'], pool, closed=name == 'closed') != record[name]:
            raise ValueError('Wrong selection')
    for edge, flags in zip(record['labels'], record['vocab'], strict=True):
        if len(flags) != len(edge)-1 or any(type(v) is not bool for v in flags):
            raise ValueError('Wrong endpoint vocabulary flags')


def _exclusions(ids):
    result = set(ids)
    result.update(r[0] for r in prior.prior.previous._read('sample'))
    for k in ('development', 'sampling'):
        result.update(r[0] for r in prior.prior.previous.prior._read(k))
    return result


def _provenance(panels, archive):
    frozen, extra = _load('frozen'), _load('repeat')
    code = dict(frozen['code'], dependency_probe=extra['code'])
    observed = {k: hashlib.sha256(Path(__file__).with_name(k + '.py').read_bytes().replace(
        b'\r\n', b'\n')).hexdigest() == v for k, v in code.items()}
    excluded = _exclusions(r['id'] for r in panels['development'])
    plan = frozen['plan']
    result = dict(source_match=observed, public_excluded=len(excluded), planned_excluded=plan['excluded'],
                  archive_verified=False)
    if archive is None:
        return result
    if (not isinstance(archive, list) or len(archive) != 824 or
            any(type(i) is not int or i <= 0 for i in archive) or len(set(archive)) != 824):
        raise ValueError('Invalid timing archive')
    # The union alone cannot distinguish substitutions among the public exclusions.
    canonical = json.dumps(sorted(archive), separators=(',', ':')).encode()
    if hashlib.sha256(canonical).hexdigest() != ARCHIVE_SHA256:
        raise ValueError('Wrong timing archive membership')
    excluded.update(archive)
    digest = hashlib.sha256(('predicate327|' + str(sorted(excluded))).encode()).hexdigest()
    fresh = {r['id'] for r in panels['fresh']}
    repeat = {r[0] for r in extra['rows']}
    if (len(excluded) != plan['excluded'] or digest != plan['exclusion_digest']
            or excluded & (fresh | repeat) or len(excluded | fresh) != extra['selection']['excluded']):
        raise ValueError('Wrong archive or previously seen game')
    result['archive_verified'] = True
    return result


def samples():
    frozen, votes = _load('frozen'), _load('ratings')
    if (frozen['parent'] != prior.PINS['frozen'] or votes['parent'] != PINS['frozen']
            or votes['previous'] != prior.PINS['ratings'] or votes['reference'] != 'paired AI'):
        raise ValueError('Mismatched studies')
    old = {(r['id'], r['lang']): r for rows in prior.samples().values() for r in rows}
    seen = {i for i, l in old} | {r[0] for r in prior.prior.previous._read('sample')}
    for k in ('development', 'sampling'):
        seen.update(r[0] for r in prior.prior.previous.prior._read(k))
    panels = dict(development=[], fresh=[])
    strata = Counter()
    for data, ref in zip(frozen['rows'], votes['rows'], strict=True):
        i, lang, group, size, baseline, closed, selected, candidates = data
        j, language, simple, vocab, labels = ref
        if (type(i) is not int or i <= 0 or type(j) is not int or i != j or lang != language
                or lang not in ('zh', 'en') or type(size) is not int or not 0 < size <= 360):
            raise ValueError('Mismatched observation')
        if group == 'old' and (i, lang) in old:
            prev = old.pop((i, lang))
            if (labels is not None or (size, baseline, simple) !=
                    (prev['size'], prev['selected'], prev['first_old'])):
                raise ValueError('Changed past predictions or answers')
            labels = prev['labels']
            panel = 'development'
        elif type(group) is int and i not in seen:
            seen.add(i)
            strata[lang, group] += 1
            panel = 'fresh'
        else:
            raise ValueError('Repeated or unknown game')
        row = dict(id=i, lang=lang, size=size, previous=baseline, selected=selected, first_old=simple,
                   closed=closed, candidates=candidates, vocab=vocab, labels=labels)
        row = metrics.assess(row, labels, METHODS)
        _validate(row)
        panels[panel].append(row)
    if old or strata != {(l, g): n for l in ('en', 'zh') for g, n in enumerate((30, 26, 12, 12))}:
        raise ValueError('Insufficient observations')
    return panels


def _matches(row, method, side):
    return row[method][0] != 'N' and all(metrics.overlap(row[method][side], v[side]) for v in row['labels'])


def failure_point(row):
    """First bottleneck on a positive reference. Never used to select an edge."""
    if row['hits']['previous']:
        return 'retained'
    if row['hits']['selected']:
        return 'gained'
    if not row['candidates']:
        return 'missing'
    matching = [c for c in row['candidates'] if all(metrics.agrees(c[0], v) for v in row['labels'])]
    if not matching:
        return 'wrong_pair'
    if not any(c[4] == 'allow' for c in matching):
        return 'filtered'
    return 'protected' if row['previous'] != ['N'] else 'tie'


def score(rows, draws):
    report = metrics.summarize(rows, METHODS)
    positive = [r for r in rows if r['truth'] in ('G', 'R')]
    endpoints = {}
    for side, name in enumerate(('source', 'target'), 1):
        groups = {}
        for key, flags in [('unlisted', 0), ('mixed', 1), ('listed', 2)]:
            part = [r for r in positive if sum(v[side-1] for v in r['vocab']) == flags]
            groups[key] = dict(total=len(part),
                               located={m: sum(_matches(r, m, side) for r in part) for m in METHODS},
                               hit={m: sum(r['hits'][m] for r in part) for m in METHODS})
        endpoints[name] = groups
    extra = [r for r in rows if r['previous'] == ['N'] and r['selected'] != ['N']]
    report.update(
        breakdown=dict(Counter(failure_point(r) for r in positive)),
        games=len({r['id'] for r in rows}), endpoints=endpoints,
        added=dict(total=len(extra), unverified=sum(not r['truth'] for r in extra),
                   correct=sum(r['hits']['selected'] for r in extra),
                   negative=sum(r['truth'] == 'N' for r in extra),
                   wrong_edge=sum(r['truth'] in ('G', 'R') and not r['hits']['selected'] for r in extra)),
        lost=sum(r['hits']['previous'] and not r['hits']['selected'] for r in positive),
        languages={l: metrics.summarize([r for r in rows if r['lang'] == l], METHODS) for l in ('en', 'zh')},
        paired={m: metrics.paired(rows, 'selected', draws, baseline=m) for m in METHODS[:-1]})
    return report


def contrast():
    snippets, expected, denied, seen, strata = [], [], [], set(), Counter()
    for example in _load('contrast')['rows']:
        lang, k = example['lang'], example['kind']
        strata[lang, k] += 1
        if study.action_endpoints.known(example['source'], lang):
            raise ValueError('Listed action in open-vocabulary challenge')
        for name in ('base', 'variant', 'negative'):
            s = example[name]
            if s in seen:
                raise ValueError('Repeated item')
            seen.add(s)
            snippets.append(dict(text=s, lang=lang))
            edge = [k]
            for word in (example['source'], example['target']):
                if s.count(word) != 1:
                    raise ValueError('Ambiguous target')
                i = s.index(word)
                edge.append([i, i+len(word)])
            metrics.validate(edge, len(s))
            if name == 'negative':
                denied.append(edge)
            expected.append(['N'] if name == 'negative' else edge)
    if strata != {(l, k): 12 for l in ('en', 'zh') for k in 'GR'}:
        raise ValueError('Unbalanced challenge')
    predictions = study.inspect(snippets)['rows']
    result = {}
    for method in ('previous', 'closed', 'selected'):
        correct = [metrics.agrees(row[method], edge) for row, edge in zip(predictions, expected, strict=True)]
        complete = [all(correct[i:i+3]) for i in range(0, len(correct), 3)]
        # Some edits include a different, valid event. Retain the strict
        # abstention check and count false assertions of the specified pair separately.
        specific = sum(metrics.agrees(r[method], edge)
                       for r, edge in zip(predictions[2::3], denied, strict=True))
        result[method] = dict(denied_pair_hits=specific, total=len(complete), base=sum(correct[::3]), variant=sum(correct[1::3]),
                              negative_errors=len(complete)-sum(correct[2::3]), complete=sum(complete),
                              by_language={l: sum(ok and x['lang'] == l for x, ok in
                                                   zip(snippets[::3], complete, strict=True)) for l in ('en', 'zh')})
    return result


def replication(panels, draws):
    observations, answers = _load('repeat'), _load('replication')
    if (observations['parent'] != PINS['frozen'] or answers['parent'] != PINS['repeat']
            or answers['reference'] != 'paired AI' or
            observations['models'] != {l: list(v) for l, v in parser_study.MODELS.items()}):
        raise ValueError('Bad optional parser comparison')
    seen = _exclusions(r['id'] for v in panels.values() for r in v)
    rows, strata = [], Counter()
    methods = (*METHODS, 'syntax')
    for data, votes in zip(observations['rows'], answers['rows'], strict=True):
        i, lang, group, size, baseline, closed, selected, candidates, pairs, verbs, supported, syntax = data
        j, language, first, vocab, labels = votes
        if (type(i) is not int or i <= 0 or i in seen or type(j) is not int or i != j or lang != language
                or type(group) is not int or type(size) is not int or not 0 < size <= 360):
            raise ValueError('Repeated or unbound replication game')
        seen.add(i)
        strata[lang, group] += 1
        row = dict(id=i, lang=lang, size=size, previous=baseline, selected=selected, first_old=first,
                   closed=closed, syntax=syntax, candidates=candidates, vocab=vocab, labels=labels)
        row = metrics.assess(row, labels, methods)
        _validate(row)
        if any(type(a) is not int or type(b) is not int or not 0 <= a < b <= size for a, b in verbs):
            raise ValueError('Invalid verb interval')
        for pair in pairs:
            metrics.validate(pair, size)
            if pair == ['N'] or not all(span in verbs for span in pair[1:]):
                raise ValueError('Missing parsed verb')
        if supported is not parser_study.supports_endpoints(selected, verbs):
            raise ValueError('Wrong parser support')
        expected = selected if baseline != ['N'] or supported else study.choose(
            ['N'], [dict(claim=edge, status='allow') for edge in pairs])
        if expected != syntax:
            raise ValueError('Changed dependency decision')
        rows.append(row)
    if strata != {(l, g): n for l in ('en', 'zh') for g, n in enumerate((20, 32, 4, 4))}:
        raise ValueError('Wrong replication strata')
    novel = [r for r in rows if r['truth'] in ('G', 'R') and not any(v[0] for v in r['vocab'])]
    report = metrics.summarize(rows, methods)
    report.update(languages={l: metrics.summarize([r for r in rows if r['lang'] == l], methods)
                             for l in ('en', 'zh')},
                  unlisted=dict(total=len(novel), hit={m: sum(r['hits'][m] for r in novel) for m in methods}),
                  paired={m: metrics.paired(rows, 'syntax', draws, baseline=m) for m in ('previous', 'selected')},
                  rules_delta=metrics.paired(rows, 'selected', draws, baseline='previous'))
    return report


def run(draws=5000, archive=None):
    panels = samples()
    scores = {k: score(v, draws) for k, v in panels.items()}
    scores['replication'] = replication(panels, draws)
    contrasts = contrast()
    f, c = scores['fresh'], contrasts['selected']
    novel = f['endpoints']['source']['unlisted']
    interval = f['paired']['previous']['ci95']
    gates = dict(support=f['positives'] >= 32 and min(f['counts'].get(t, 0) for t in 'GR') >= 8,
                 novel=novel['total'] >= 12, precision=(f['methods']['selected']['precision'] or 0) >= .8,
                 languages=all(x['methods']['selected']['predicted'] >= 5 and
                               x['methods']['selected']['precision'] >= .7 for x in f['languages'].values()),
                 gain=bool(interval and interval[0] > 0),
                 transfer=novel['hit']['selected'] - novel['hit']['previous'] >= 3 and not f['lost'],
                 contrast=c['complete'] >= .8 * c['total'] and not c['negative_errors'])
    return dict(**scores, contrast=contrasts, gates=gates, provenance=_provenance(panels, archive),
                reference='paired AI', pins=PINS, production_enabled=False)


def compare(snippets, a, b):
    """Aggregate answer sheets only after inspecting the unlabelled input."""
    predictions = study.inspect(snippets)
    forms = human_panels.compare(snippets, a, b)
    methods = ('previous', 'closed', 'selected')
    assessed = []
    for item, row, labels in zip(snippets, predictions['rows'], forms['rows'], strict=True):
        votes = [v if v is not None else ['?'] for v in labels]
        assessed.append(metrics.assess(dict(row, size=len(item['text'])), votes, methods))
    return dict(digest=predictions['digest'], agreement=forms['summary'],
                scores=metrics.summarize(assessed, methods) if forms['summary']['agreed'] else None,
                independence_verified=False, production_enabled=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--draws', type=int, default=5000)
    parser.add_argument('--archive-ids', type=Path, help='Optional private array of 824 timing archive IDs')
    parser.add_argument('--input', type=Path)
    parser.add_argument('--a', type=Path)
    parser.add_argument('--b', type=Path)
    args = parser.parse_args()
    if bool(args.input) != bool(args.a or args.b) or args.draws < 1 or (args.input and args.archive_ids):
        parser.error('Use positive draws or supply --input and at least one answer sheet')
    try:
        archive_ids = study.evidence_review.read(args.archive_ids) if args.archive_ids else None
        if args.archive_ids and archive_ids is None:
            parser.error('Expected a list of archive identifiers')
        result = (compare(study.evidence_review.read(args.input), human_panels._load(args.a),
                          human_panels._load(args.b)) if args.input else run(args.draws, archive_ids))
        print(json.dumps(result, indent=2, allow_nan=False))
    except (ValueError, OSError, RecursionError):
        parser.error('Check fixture versions, input and answer sheet assignments')
