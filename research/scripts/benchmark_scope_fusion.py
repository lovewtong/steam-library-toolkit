"""Replay pinned first-edge decisions and run live denial and distractor tests offline."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

if __package__:
    from . import benchmark_frames as prior, evidence_metrics as metrics, relation_fusion as fusion
else:
    import benchmark_frames as prior
    import evidence_metrics as metrics
    import relation_fusion as fusion


PINS = {
    'frozen': 'f50992e0a19b7a46f2cd08a8a88989cb72d2b0ddee385e0bae3c943e00d08049',
    'ratings': '79df1403aa1f3893154c4e5f8328e244821d61811caeba520043d7a08532c920',
    'contrast': 'fe5448627bca5f78e634f92dc85f97416a3c5a0e5f7d2cfb5dcaa330b24ed1f5',
}
METHODS = ('expanded', 'first_old', 'selected')
OLD = ('expanded', 'conditions', 'frames', 'result_only')
ORIGINS = {prefix + key for key in (*OLD, 'scope_hint', 'anchor') for prefix in ('', 'local_')}


def _load(name):
    path = Path(__file__).resolve().parents[1] / 'tests/fixtures' / f'classification-scope326-{name}.json'
    raw = path.read_bytes().replace(b'\r\n', b'\n')
    if hashlib.sha256(raw).hexdigest() != PINS[name]:
        raise ValueError('Unexpected fusion fixture')
    return json.loads(raw)


def _history():
    old = {(r['id'], r['lang']): r for panel in prior.samples().values() for r in panel}
    reserve, votes = prior._load('reserve'), prior._load('reserve-votes')
    if reserve['parent'] != prior.PINS['predictions'] or votes['parent'] != prior.PINS['reserve']:
        raise ValueError('Wrong reserve version')
    labels = {i: [a, b] for i, a, b in votes['rows']}
    for i, lang, _, size, conditions, *_ in reserve['rows']:
        if i not in labels or (i, lang) in old:
            raise ValueError('Invalid reserve key')
        old[i, lang] = dict(size=size, conditions=conditions, labels=labels.pop(i))
    if labels or len(old) != 552:
        raise ValueError('Incomplete history')
    return old


def _candidates(size, original, selected, candidates):
    """Check each interval and preserve provenance, including blocked alternatives."""
    raw, allowed, prior_edges = [], [], []
    for claim, methods, status, reasons, scope in candidates:
        metrics.validate(claim, size)
        if claim == ['N'] or claim in raw or not methods or len(set(methods)) != len(methods) or set(methods) - ORIGINS:
            raise ValueError('Invalid candidate or origin')
        if (status not in ('allow', 'block', 'uncertain') or not reasons
                or (status == 'allow') != (reasons == ['clear'])):
            raise ValueError('Inconsistent decision')
        a, b = scope
        if (type(a) is not int or type(b) is not int
                or not all(0 <= a <= start < end <= b <= size for start, end in claim[1:])):
            raise ValueError('Bad scope')
        raw.append(claim)
        if status == 'allow':
            allowed.append(claim)
        if set(methods).intersection(OLD):
            prior_edges.append(claim)
    if (selected != ['N'] and selected not in allowed) or (selected == ['N'] and len(allowed) == 1):
        raise ValueError('Selection does not match eligible candidates')
    if any(edge not in prior_edges for edge in original) or any(e in original[:i] for i, e in enumerate(original)):
        raise ValueError('Lost or repeated historical candidate')
    return raw, allowed


def samples():
    frozen, votes = _load('frozen'), _load('ratings')
    if (frozen['parent'] != prior.PINS['predictions'] or votes['parent'] != PINS['frozen']
            or votes['reference'] != 'paired AI'):
        raise ValueError('Wrong reference or prediction version')
    old = _history()
    excluded = {i for i, _ in old} | {r[0] for r in prior.previous._read('sample')}
    for key in ('development', 'sampling'):
        excluded.update(r[0] for r in prior.previous.prior._read(key))
    ratings = {}
    for i, a, b in votes['rows']:
        if type(i) is not int or i in ratings or i in excluded:
            raise ValueError('Duplicated or previously used game')
        ratings[i] = [a, b]
    panels, strata = dict(history=[], fresh=[]), Counter()
    for i, lang, group, n, expanded, conditions, original, selected, candidates in frozen['rows']:
        if (type(i) is not int or i <= 0 or lang not in ('en', 'zh')
                or type(n) is not int or not 0 < n <= 360):
            raise ValueError('Invalid source')
        if group == 'old' and (i, lang) in old:
            ref = old.pop((i, lang))
            if ref['size'] != n or ref['conditions'] != conditions or ref.get('expanded', expanded) != expanded:
                raise ValueError('Changed baseline')
            labels, panel = ref['labels'], 'history'
        elif type(group) is int and i in ratings:
            labels, panel = ratings.pop(i), 'fresh'
            strata[lang, group] += 1
        else:
            raise ValueError('Unbound sample')
        metrics.validate(conditions, n)
        for method, claim in [('expanded', expanded), ('conditions', conditions)]:
            if claim != ['N'] and (claim not in original or not any(
                    c[0] == claim and method in c[1] for c in candidates)):
                raise ValueError('Missing baseline origin')
        raw, allowed = _candidates(n, original, selected, candidates)
        row = dict(id=i, size=n, lang=lang, expanded=expanded, selected=selected,
                   first_old=original[0] if original else ['N'])
        row = metrics.assess(row, labels, METHODS)
        row.update(original=original, raw=raw, allowed=allowed, labels=labels)
        panels[panel].append(row)
    counts = {(lang, g): count for lang, targets in [('en', (17, 18, 6, 7)), ('zh', (20, 18, 6, 4))]
              for g, count in enumerate(targets)}
    if ratings or old or strata != counts:
        raise ValueError('Incomplete panels')
    return panels


def score(rows, draws):
    overall = metrics.summarize(rows, METHODS)
    positive = [r for r in rows if r['truth'] in ('G', 'R')]
    overall.update(games=len({r['id'] for r in rows}), positive_games=len({r['id'] for r in positive}),
                   languages={l: metrics.summarize([r for r in rows if r['lang'] == l], METHODS)
                              for l in ('en', 'zh')},
                   paired={b: metrics.paired(rows, 'selected', draws, baseline=b) for b in METHODS[:-1]})
    # Retrospective coverage is an upper bound. It never chooses the prediction.
    overall['pool'] = {
        k: dict(edges=sum(len(r[k]) for r in rows), snippets=sum(bool(r[k]) for r in rows),
                covered=sum(any(all(metrics.agrees(c, v) for v in r['labels']) for c in r[k]) for r in positive))
        for k in ('original', 'raw', 'allowed')}
    # Mutually exclusive first failure on resolved positives, regardless of negative predictions.
    pool = overall['pool']
    overall['breakdown'] = dict(
        no_candidates=sum(not r['raw'] for r in positive),
        wrong_candidates=sum(bool(r['raw']) for r in positive) - pool['raw']['covered'],
        filtered=pool['raw']['covered'] - pool['allowed']['covered'],
        not_selected=pool['allowed']['covered'] - overall['methods']['selected']['hits'],
        hit=overall['methods']['selected']['hits'])
    overall.update(gained=sum(r['hits']['selected'] and not r['hits']['expanded'] for r in positive),
                   lost=sum(r['hits']['expanded'] and not r['hits']['selected'] for r in positive),
                   withheld=sum(bool(r['raw']) and r['selected'] == ['N'] for r in rows),
                   contested=sum(len(r['allowed']) > 1 and r['selected'] == ['N'] for r in rows))
    return overall


def contrast():
    prompts, expected, endpoints, counts, seen = [], [], [], Counter(), set()
    for item in _load('contrast'):
        lang, kind = item['lang'], item['kind']
        counts[lang, kind] += 1
        for key in ('base', 'distractor', 'denied'):
            text = item[key]
            if text in seen:
                raise ValueError('Repeated contrast')
            seen.add(text)
            prompts.append(dict(lang=lang, text=text))
            edge = [kind]
            for verb in (item['source'], item['target']):
                if text.count(verb) != 1:
                    raise ValueError('Ambiguous endpoint')
                start = text.index(verb)
                edge.append([start, start + len(verb)])
            metrics.validate(edge, len(text))
            endpoints.append(edge)
            expected.append(edge if key != 'denied' else ['N'])
    if counts != {(l, k): 8 for l in ('en', 'zh') for k in 'GR'}:
        raise ValueError('Unbalanced contrast set')
    before = prior.study.proposals(prompts)
    after = fusion.audit(prompts)['rows']
    report = {}
    for key, rows in [('expanded', before), ('selected', after)]:
        right = [metrics.agrees(r[key], y) for r, y in zip(rows, expected, strict=True)]
        total = len(right) // 3
        report[key] = dict(total=total, base=sum(right[::3]), distractor=sum(right[1::3]),
                           denied_errors=total-sum(right[2::3]),
                           complete=sum(all(right[i:i+3]) for i in range(0, len(right), 3)))
    # Diagnostic only. Known endpoints bypass extraction and arbitration.
    # Run this after all predictions, keeping it out of end-to-end gates.
    scoped = [fusion.local_scope.judge(p['text'], p['lang'], c)['status'] == 'allow'
              for p, c in zip(prompts, endpoints, strict=True)]
    report['given_endpoints'] = dict(total=len(scoped)//3, base=sum(scoped[::3]),
                                     distractor=sum(scoped[1::3]), denied_errors=sum(scoped[2::3]),
                                     complete=sum(a and b and not c for a, b, c in
                                                  zip(scoped[::3], scoped[1::3], scoped[2::3], strict=True)))
    return report


def run(draws=5000):
    panels = {k: score(v, draws) for k, v in samples().items()}
    stress = contrast()
    probe, synthetic = panels['fresh'], stress['selected']
    bounds = probe['paired']['expanded']['ci95']
    gates = dict(support=probe['positives'] >= 24 and probe['positive_games'] >= 18
                 and min(probe['counts'].get(k, 0) for k in 'GR') >= 6,
                 precision=(probe['methods']['selected']['precision'] or 0) >= .8,
                 languages=all(s['methods']['selected']['predicted'] >= 5 and
                               s['methods']['selected']['precision'] >= .7 for s in probe['languages'].values()),
                 gain=bool(bounds and bounds[0] > 0),
                 contrast=synthetic['complete'] >= .8 * synthetic['total'] and synthetic['denied_errors'] == 0)
    return dict(**panels, contrast=stress, gates=gates, pins=PINS, reference='paired AI',
                production_enabled=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--draws', type=int, default=5000)
    print(json.dumps(run(parser.parse_args().draws), indent=2, allow_nan=False))
