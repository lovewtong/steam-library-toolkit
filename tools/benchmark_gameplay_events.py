"""Recompute 3.28 Chinese event scores without any store text or model downloads."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

if __package__:
    from . import benchmark_action_endpoints as prior, evidence_metrics as metrics
    from . import gameplay_events as events, human_panels
else:
    import benchmark_action_endpoints as prior
    import evidence_metrics as metrics
    import gameplay_events as events
    import human_panels


PINS = {
    'frozen': '627acf94f96089a90cb15f71d6c412af3bb30578987891dd90711d8f32e13cae',
    'contrast': '590f1c54f11279f70b3de705e93c66132049c5d4c0b2fa67bad04b1bc9e620e1',
    'roles': 'b3689148530ba4c12adce883d3f79ed095a474d11c0bee5224b2049b5f591a26',
    'ratings': '166e64d8f49deeb05248abcfb18d5d20f6d39a735e7fe2bc13d4215ad80fc692',
}
METHODS = ('previous', 'events', 'fill')


def _sha(path):
    return hashlib.sha256(path.read_bytes().replace(b'\r\n', b'\n')).hexdigest()


def _load(name):
    path = Path(__file__).resolve().parents[1]/'tests/fixtures'/f'classification-events328-{name}.json'
    if _sha(path) != PINS[name]:
        raise ValueError('Modified event fixture')
    return json.loads(path.read_text(encoding='utf8'))


def _validate(size, selected, nodes, edges):
    def span(p):
        return (isinstance(p, list) and len(p) == 2 and all(type(v) is int for v in p)
                and 0 <= p[0] < p[1] <= size)

    seen = set()
    for node in nodes:
        if (len(node) != 5 or not span(node[0]) or tuple(node[0]) in seen
                or any(p is not None and (not span(p) or metrics.overlap(p, node[0])) for p in node[1:])):
            raise ValueError('Invalid node or argument')
        seen.add(tuple(node[0]))
    used, allowed, order = set(), [], -1
    for kind, x, y, cue, status, reasons in edges:
        if (any(type(v) is not int or not 0 <= v < len(nodes) for v in (x, y))
                or not span(cue) or cue[0] < order or not reasons
                or status not in ('allow', 'uncertain', 'block')):
            raise ValueError('Invalid edge or cue')
        claim = [kind, nodes[x][0], nodes[y][0]]
        metrics.validate(claim, size)
        used.update((x, y))
        order = cue[0]
        if status == 'allow':
            allowed.append(claim)
    if len(used) != len(nodes) or selected != (allowed[0] if allowed else ['N']):
        raise ValueError('Orphan event or unsupported pick')


def _assess(i, size, old, new, labels):
    row = dict(id=i, size=size, previous=old, events=new, fill=new if old == ['N'] else old, labels=labels)
    return metrics.assess(row, labels, METHODS)


def samples(archive=None):
    """Join by game, binding old readings and checking the exclusion set in both languages."""
    frozen, answers = _load('frozen'), _load('ratings')
    if (answers['parent'] != PINS['frozen'] or answers['reference'] != 'paired AI'
            or answers['panel'] != frozen['plan']['panel']):
        raise ValueError('Wrong panel')
    panels = prior.samples()
    prior._provenance(panels, archive)
    exclude = prior._exclusions(r['id'] for r in panels['development'])
    known = {}
    for r in panels['development'] + panels['fresh']:
        exclude.add(r['id'])
        if r['lang'] == 'zh':
            known[r['id']] = r['size'], r['selected'], r['labels']
    for r, v in zip(prior._load('repeat')['rows'], prior._load('replication')['rows'], strict=True):
        if r[:2] != v[:2]:
            raise ValueError('Unaligned prior reading')
        exclude.add(r[0])
        if r[1] == 'zh':
            known[r[0]] = r[3], r[6], v[-1]
    plan = frozen['plan']
    if archive is not None:
        exclude.update(archive)
        digest = hashlib.sha256(('events328|' + str(sorted(exclude))).encode()).hexdigest()
        if digest != plan['exclusion_digest'] or len(exclude) != plan['excluded']:
            raise ValueError('Wrong exclusion set')
    source_match = {k: _sha(Path(__file__).with_name(k+'.py')) == v for k, v in frozen['code'].items()}
    origin = dict(source_match=source_match, verified_exclusions=len(exclude),
                  planned_exclusions=plan['excluded'], archive_verified=archive is not None)
    votes = {i: labels for i, labels in answers['rows']}
    if len(votes) != len(answers['rows']):
        raise ValueError('Duplicate readings')
    records = dict(development=[], fresh=[])
    strata = Counter()
    for i, group, size, old, new, nodes, edges in frozen['rows']:
        if (type(i) is not int or i < 1 or type(size) is not int or not 0 < size <= 360
                or type(group) is not int):
            raise ValueError('Invalid sample')
        if group == -1 and i in known:
            n, prediction, labels = known.pop(i)
            if (n, prediction) != (size, old):
                raise ValueError('Changed baseline')
            panel = 'development'
        elif i in votes and i not in exclude:
            labels = votes.pop(i)
            panel = 'fresh'
            strata[group] += 1
        else:
            raise ValueError('Repeated or unknown game')
        _validate(size, new, nodes, edges)
        record = _assess(i, size, old, new, labels)
        if record['truth'] in ('G', 'R'):
            record['failure'] = _failure(record, nodes, edges)
        records[panel].append(record)
    if known or votes or strata != dict(enumerate((48, 48, 32, 16))):
        raise ValueError('Missing observations')
    return records, origin


def _failure(row, nodes, edges):
    if row['hits']['events']:
        return 'hit'
    if not edges:
        return 'no_pair'
    aligned = withheld = False
    for kind, x, y, cue, status, reasons in edges:
        claim = [kind, nodes[x][0], nodes[y][0]]
        if all(metrics.overlap(claim[1], vote[1]) for vote in row['labels']):
            aligned = True
            if all(metrics.agrees(claim, vote) for vote in row['labels']):
                if status == 'allow':
                    return 'selection'
                withheld = True
    if withheld:
        return 'withheld'
    return 'other_endpoint_or_type' if aligned else 'source'


def score(data, draws=5000):
    result = metrics.summarize(data, METHODS)
    matched = [r for r in data if r['truth'] in ('G', 'R')]
    if matched and all('failure' in r for r in matched):
        result['failure_points'] = dict(Counter(r['failure'] for r in matched))
    exact = [r for r in matched if r['labels'][0] == r['labels'][1]]
    result.update(exact_reference=len(exact), exact_hits={}, paired={}, changes={})
    for method in METHODS:
        result['exact_hits'][method] = sum(r[method] == r['labels'][0] for r in exact)
        if method != 'previous':
            result['paired'][method] = metrics.paired(data, method, draws, baseline='previous')
            result['changes'][method] = {
                'gains': sum(r['hits'][method] and not r['hits']['previous'] for r in matched),
                'losses': sum(r['hits']['previous'] and not r['hits'][method] for r in matched),
                'new_negative_errors': sum(r['truth'] == 'N' and r[method] != ['N']
                                           and r['previous'] == ['N'] for r in data)}
    return result


def contrast(rows):
    seen, inputs, expected = set(), [], []
    for r in rows:
        for form in ('base', 'variant', 'negative'):
            t = r[form]
            if t in seen:
                raise ValueError('Repeated challenge')
            seen.add(t)
            edge = [r['kind']]
            for word in (r['source'], r['target']):
                if not word or t.count(word) != 1:
                    raise ValueError('Ambiguous reference')
                a = t.index(word)
                edge.append([a, a+len(word)])
            metrics.validate(edge, len(t))
            expected.append(['N'] if form == 'negative' else edge)
            inputs.append(dict(lang='zh', text=t))
    report = events.inspect(inputs)
    results = {}
    for method in METHODS:
        edges = []
        for r in report['rows']:
            keep = method == 'previous' or method == 'fill' and r['previous'] != ['N']
            edges.append(r['previous'] if keep else r['selected'])
        hits = [metrics.agrees(e, ref) for e, ref in zip(edges, expected, strict=True)]
        results[method] = dict(total=len(rows), base=sum(hits[::3]), variant=sum(hits[1::3]),
                               negative_errors=len(rows)-sum(hits[2::3]),
                               complete=sum(all(hits[i:i+3]) for i in range(0, len(hits), 3)),
                               exact=sum(e != ['N'] and e == ref for e, ref in zip(edges, expected, strict=True)))
    return results


def roles(fresh):
    """Exploratory, exact source and argument spans on the 60 positive synthetic prompts.

    Score all graph nodes, including those awaiting review. Do not credit the
    many absent arguments as successful extractions or pick a node using its role.
    """
    ref = _load('roles')
    if ref['parent'] != PINS['contrast'] or ref['reference'] != 'paired AI':
        raise ValueError('Wrong role references')
    fields = ('actor', 'object', 'tool', 'place')
    totals = {k: dict(unresolved=0, support=0, predicted=0, hits=0) for k in fields}
    texts = [(r[k], r['source']) for r in fresh for k in ('base', 'variant')]
    located = 0
    for (text, verb), (a, b) in zip(texts, ref['rows'], strict=True):
        i = text.index(verb)
        target = [i, i+len(verb)]
        node = next((n for n in events.graph(text)['nodes'] if n['verb'] == target), None)
        located += node is not None
        for name, x, y in zip(fields, a, b, strict=True):
            if any(p not in (None, '?') and not events.evidence_review._span(text, p) for p in (x, y)):
                raise ValueError('Invalid argument span')
            counts = totals[name]
            if x == '?' or x != y:
                counts['unresolved'] += 1
                continue
            prediction = node[name] if node else None
            counts['support'] += x is not None
            counts['predicted'] += prediction is not None
            counts['hits'] += prediction is not None and prediction == x
    return dict(positive_prompts=len(texts), exact_source=located, roles=totals)


def run(draws=5000, archive=None):
    panels, origin = samples(archive)
    dev = [r for r in prior._load('contrast')['rows'] if r['lang'] == 'zh']
    fresh = _load('contrast')['rows']
    if Counter(r['kind'] for r in fresh) != {'G': 15, 'R': 15}:
        raise ValueError('Unbalanced challenge')
    result = {name: score(data, draws) for name, data in panels.items()}
    result.update(contrast_dev=contrast(dev), contrast_fresh=contrast(fresh), role_probe=roles(fresh),
                  provenance=origin,
                  production_enabled=False, human_verified=False)
    p, c = result['fresh'], result['contrast_fresh']['events']
    ci = p['paired']['events']['ci95']
    result['gates'] = dict(support=p['positives'] >= 32 and min(p['counts'].get(k, 0) for k in 'GR') >= 8,
                           precision=(p['methods']['events']['precision'] or 0) >= .8,
                           lower_bound=bool(ci and ci[0] > 0),
                           no_new_negative_errors=p['changes']['events']['new_negative_errors'] == 0,
                           contrast=c['complete'] >= .8*c['total'] and c['negative_errors'] == 0)
    return result


def compare(snippets, a=None, b=None):
    answers = human_panels.compare(snippets, a, b)
    data = []
    for r, labels, s in zip(events.inspect(snippets)['rows'], answers['rows'], snippets, strict=True):
        votes = [v if v is not None else ['?'] for v in labels]
        data.append(_assess(r['index'], len(s['text']), r['previous'], r['selected'], votes))
    return dict(panel=answers['summary'], pending=answers['needs_review'], independence_verified=False,
                evaluation=score(data) if any(r['truth'] for r in data) else None, production_enabled=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    for flag in ('input', 'a', 'b', 'archive-ids'):
        parser.add_argument('--'+flag, type=Path)
    args = parser.parse_args()
    if args.input and args.archive_ids or not args.input and (args.a or args.b):
        parser.error('Use either a private panel or the frozen benchmark')
    try:
        if args.input:
            result = compare(events.evidence_review.read(args.input), human_panels._load(args.a),
                             human_panels._load(args.b))
        else:
            archive = events.evidence_review.read(args.archive_ids) if args.archive_ids else None
            if args.archive_ids and archive is None:
                parser.error('Expected a list of archive identifiers')
            result = run(archive=archive)
        print(json.dumps(result, indent=2, allow_nan=False))
    except (ValueError, OSError, RecursionError):
        parser.error('Check input files, digests and answer slots')


if __name__ == '__main__':
    main()
