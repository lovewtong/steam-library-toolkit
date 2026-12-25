"""Exact action spans, held-out contrast triples and private double readings. Offline only."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
from random import Random

if __package__:
    from . import benchmark_gameplay_events as prior, player_verbs as verbs, verb_review
else:
    import benchmark_gameplay_events as prior
    import player_verbs as verbs
    import verb_review


PINS = {
    'boundaries': '0c066577a54ee0ab9ca47a4b3dd111deeb99a73992908980e370128440b317fa',
    'repeat': '6a597b00c8b152fca87c1a4c557106830c4983eeeddfe4d20fb356a72303543c',
    'replication': 'b54bac036c6a9f9986122d5f245a1bb8469bf85582e7d0d10fa98dc017d3c18a',
    'contrast': 'a92cd79205d21c8170b920241ef1918ba071f14e0de71d4f1c9fde45a1c922b9',
    'frozen': '82d59ba41d64aeabd7ec89e4093c3a8110fa3844492622f6f495cc7ed650c6ba',
    'ratings': 'e4e6227a8156a133de7476878892416fbf74531d60458bc2d7dde96124db0f81',
}
METHODS = ('events328', 'dictionary', 'rules', 'jieba', 'with_jieba', 'ud', 'with_ud')


def _load(name):
    path = Path(__file__).resolve().parents[1]/'tests/fixtures'/f'classification-verbs329-{name}.json'
    if prior._sha(path) != PINS[name]:
        raise ValueError('Modified verb fixture')
    return json.loads(path.read_text(encoding='utf8'))


def _check(span, size, reading=False):
    if span == ['N'] or reading and span in (['?'], None):
        return
    if (not isinstance(span, list) or len(span) != 2 or any(type(n) is not int for n in span)
            or not 0 <= span[0] < span[1] <= size or span[1]-span[0] > verb_review.LIMIT):
        raise ValueError('Invalid verb span')


def _audit(packed, repeat=False):
    if repeat:
        i, group, size, picks, raw, jieba, ud = packed
    else:
        i, group, size, previous, picks, raw, jieba, ud = packed
    if (type(i) is not int or type(group) is not int or type(size) is not int or not 0 < size <= 360
            or set(picks) != set(METHODS[1:])):
        raise ValueError('Invalid sample')
    predictions = dict(picks) if repeat else dict(events328=previous, **picks)
    for p in predictions.values():
        _check(p, size)

    def unpack(items, tags):
        result = []
        last = -1
        for span, origin in items:
            _check(span, size)
            if span == ['N'] or span[0] < last or origin not in tags:
                raise ValueError('Invalid candidate')
            last = span[1]
            result.append(dict(span=span, origin=origin))
        return result

    def verify(name, candidates):
        if picks[name] != (candidates[0]['span'] if candidates else ['N']):
            raise ValueError('Inconsistent first action')

    rules = unpack(raw, ('single', 'slot', 'lexicon', 'compound'))
    verify('rules', rules)
    for k, data in [('jieba', jieba), ('ud', ud)]:
        tagged = unpack(data, ('pos',))
        verify(k, tagged)
        verify('with_'+k, verbs.combine(rules, tagged))
    return predictions


def _row(i, size, picks, votes, listed):
    if len(votes) != 2 or len(listed) != 2:
        raise ValueError('Expected two references')
    for span, flag in zip(votes, listed, strict=True):
        _check(span, size, True)
        if span is not None and len(span) == 2:
            if type(flag) is not bool:
                raise ValueError('Missing dictionary flag')
        elif flag is not None:
            raise ValueError('Unexpected dictionary flag')
    for p in picks.values():
        _check(p, size)
    a, b = votes
    if a == b and listed[0] != listed[1]:
        raise ValueError('Same span has conflicting flags')
    truth = a if a == b and a != ['?'] else None
    return dict(id=i, picks=picks, truth=truth, oov=bool(truth and listed[0] is False))


def _excluded(archive):
    history, _ = prior.samples(archive)
    old = prior.prior.samples()
    exclude = prior.prior._exclusions(r['id'] for r in old['development'])
    exclude.update(r['id'] for panel in old.values() for r in panel)
    exclude.update(r[0] for r in prior.prior._load('repeat')['rows'])
    exclude.update(r['id'] for panel in history.values() for r in panel)
    if archive is not None:
        exclude.update(archive)
    return exclude


def samples(archive=None):
    frozen, ratings = _load('frozen'), _load('ratings')
    plan = frozen['plan']
    if (ratings['parent'] != PINS['frozen'] or frozen['contrast'] != PINS['contrast']
            or ratings['reference'] != 'paired AI' or ratings['panel'] != plan['panel']
            or frozen['model'] != verbs.dependency_probe.MODELS['zh'][1]):
        raise ValueError('Wrong panel or model')
    exclude = _excluded(archive)
    if archive is not None:
        digest = hashlib.sha256(('verbs329|' + str(sorted(exclude))).encode()).hexdigest()
        if digest != plan['exclusion_digest'] or len(exclude) != plan['excluded']:
            raise ValueError('Incorrect exclusion set')
    seen, rows, counts = set(), [], Counter()
    for item, (j, pair, flags) in zip(frozen['rows'][:180], ratings['rows'], strict=True):
        i, group, size = item[:3]
        picks = _audit(item)
        if type(j) is not int or i != j or i <= 0 or i in seen or i in exclude:
            raise ValueError('Repeated or unaligned game')
        seen.add(i)
        counts[group] += 1
        rows.append(_row(i, size, picks, pair, flags))
    if counts != dict(enumerate((42, 66, 36, 36))):
        raise ValueError('Unexpected strata')
    source = {k: prior._sha(Path(__file__).with_name(k+'.py')) == v for k, v in frozen['code'].items()}
    return rows, dict(verified_exclusions=len(exclude), planned_exclusions=plan['excluded'],
                      archive_verified=archive is not None, source_match=source)


def _ratio(n, d):
    return n/d if d else None


def summarize(rows, methods):
    known = [r for r in rows if r['truth'] is not None]
    positive = [r for r in known if r['truth'] != ['N']]
    output = dict(total=len(rows), unresolved=len(rows)-len(known), positives=len(positive),
                  negatives=len(known)-len(positive), outside=sum(r['oov'] for r in positive), methods={})
    for name in methods:
        found = [r for r in known if r['picks'][name] != ['N']]
        exact = negative = partial = other = outside = 0
        for r in found:
            guess, truth = r['picks'][name], r['truth']
            if truth == ['N']:
                negative += 1
            elif truth == guess:
                exact += 1
                outside += r['oov']
            elif guess[0] < truth[1] and truth[0] < guess[1]:
                partial += 1
            else:
                other += 1
        output['methods'][name] = dict(hits=exact, outside_hits=outside, predicted=len(found),
            false_on_negative=negative, boundary_errors=partial, different=other,
            unverified=sum(r['truth'] is None and r['picks'][name] != ['N'] for r in rows),
            precision=_ratio(exact, len(found)), recall=_ratio(exact, len(positive)),
            f1=_ratio(2*exact, len(found)+len(positive)))
    return output


def paired(rows, method='rules', baseline='dictionary', draws=5000, *, seed=329):
    if type(draws) is not int or draws <= 0 or len({r['id'] for r in rows}) != len(rows):
        raise ValueError('Require positive draws and one observation per game')
    data = []
    for r in sorted(rows, key=lambda x: x['id']):
        if r['truth'] is None:
            continue
        vector = []
        positive = r['truth'] != ['N']
        for name in (baseline, method):
            p = r['picks'][name]
            vector.extend((2*int(positive and p == r['truth']), int(positive)+(p != ['N'])))
        data.append(vector)

    def delta(group):
        a, b, c, d = map(sum, zip(*group))
        return (c/d if d else 0.) - (a/b if b else 0.)

    result = dict(seed=seed, draws=draws, games=len(data), baseline=baseline, method=method, delta=None, ci95=None)
    if any(r['truth'] not in (None, ['N']) for r in rows):
        rng = Random(seed)
        dist = sorted(delta(rng.choices(data, k=len(data))) for _ in range(draws))
        result.update(delta=delta(data), ci95=[dist[(draws-1)//40], dist[(39*draws-1)//40]])
    return result


def contrast():
    examples = _load('contrast')['rows']
    if len({r['verb'] for r in examples}) != 40 or len(examples) != 40:
        raise ValueError('Expected forty distinct target verbs')
    snippets, expected = [], []
    for r in examples:
        for field in ('base', 'variant', 'negative'):
            text, verb = r[field], r['verb']
            if not verb or text.count(verb) != 1:
                raise ValueError('Non-unique verb')
            a = text.index(verb)
            expected.append(['N'] if field == 'negative' else [a, a+len(verb)])
            snippets.append(dict(lang='zh', text=text))
    reports = verbs.inspect(snippets)['rows']
    picks = []
    for i, (item, snippet, r) in enumerate(zip(_load('frozen')['rows'][180:], snippets, reports, strict=True)):
        p = _audit(item)
        candidates = [[v['span'], v['origin']] for v in r['proposals']]
        if (item[:3] != [i, -1, len(snippet['text'])] or item[5] != candidates or
                any(p[k] != r['picks'][k] for k in ('rules', 'dictionary'))):
            raise ValueError('Contrast replay changed')
        picks.append(p)
    # Retain the original contrast group scores. Independently re-read each
    # variant because a contiguous complement can change the verb boundary.
    ref = _load('boundaries')
    if ref['parent'] != PINS['contrast'] or ref['reference'] != 'paired AI':
        raise ValueError('Wrong boundary references')
    checked = []
    for snippet, pair in zip(snippets, ref['rows'], strict=True):
        a, b = pair
        _check(a, len(snippet['text']))
        if a != b:
            raise ValueError('Unresolved boundary comparison')
        checked.append(a)
    output = {}
    for name in METHODS:
        ok = [r[name] == v for r, v in zip(picks, expected, strict=True)]
        reviewed = [r[name] == v for r, v in zip(picks, checked, strict=True)]
        output[name] = dict(reviewed_complete=sum(all(reviewed[i:i+3]) for i in range(0, 120, 3)),
                            base=sum(ok[::3]), variant=sum(ok[1::3]), negative_errors=40-sum(ok[2::3]),
                            complete=sum(all(ok[i:i+3]) for i in range(0, 120, 3)),
                            lengths={k: sum(ok[i] for i in range(120) if i%3 != 2
                                          and len(examples[i//3]['verb']) == k) for k in range(1, 5)})
    return dict(total=40, methods=output, changed_references=sum(a != b for a, b in zip(expected, checked)),
                verbs_by_length=dict(Counter(len(r['verb']) for r in examples)))


def replication(first, archive=None):
    frozen, ratings = _load('repeat'), _load('replication')
    plan = frozen['plan']
    if (frozen['parent'] != PINS['frozen'] or ratings['parent'] != PINS['repeat']
            or ratings['reference'] != 'paired AI' or ratings['panel'] != plan['panel']):
        raise ValueError('Mismatched replication')
    exclude = _excluded(archive) | {r['id'] for r in first}
    verified = len(exclude)
    if archive is not None:
        digest = hashlib.sha256(('replica329|' + str(sorted(exclude))).encode()).hexdigest()
        if digest != plan['exclusion_digest'] or verified != plan['excluded']:
            raise ValueError('Incorrect replication exclusions')
    rows, counts = [], Counter()
    for item, (j, pair, flags) in zip(frozen['rows'], ratings['rows'], strict=True):
        i, group, size = item[:3]
        picks = _audit(item, repeat=True)
        if type(j) is not int or i != j or i <= 0 or i in exclude:
            raise ValueError('Repeated or unaligned replication')
        exclude.add(i)
        counts[group] += 1
        rows.append(_row(i, size, picks, pair, flags))
    if counts != dict(enumerate((35, 55, 30, 30))):
        raise ValueError('Wrong replication mix')
    return rows, verified


def run(archive=None, draws=5000):
    rows, source = samples(archive)
    overall, synthetic = summarize(rows, METHODS), contrast()
    delta = paired(rows, draws=draws)
    rules, challenge = overall['methods']['rules'], synthetic['methods']['rules']
    gates = dict(support=overall['positives'] >= 50 and overall['outside'] >= 20,
                 precision=(rules['precision'] or 0.) >= .8, outside=rules['outside_hits'] >= 5,
                 gain=bool(delta['ci95'] and delta['ci95'][0] > 0),
                 consistency=challenge['complete'] >= 32 and challenge['negative_errors'] == 0)
    repeat, source['replication_exclusions'] = replication(rows, archive)
    second = summarize(repeat, METHODS[1:])
    second['paired'] = paired(repeat, method='jieba', draws=draws)
    ci = second['paired']['ci95']
    focus = second['methods']['jieba']
    second['gates'] = dict(support=second['positives'] >= 40 and second['outside'] >= 15,
                           precision=(focus['precision'] or 0.) >= .8, outside=focus['outside_hits'] >= 5,
                           gain=bool(ci and ci[0] > 0))
    return dict(overall=overall, paired=delta, contrast=synthetic, provenance=source, gates=gates,
                exploratory_jieba=paired(rows, method='jieba', draws=draws), replication=second,
                no_event=summarize([r for r in rows if r['picks']['events328'] == ['N']], METHODS),
                human_verified=False, production_enabled=False)


def compare(snippets, a=None, b=None, taggers=None):
    panel = verb_review.compare(snippets, a, b)
    predictions = verbs.inspect(snippets, taggers)
    rows = []
    for i, (s, r, votes) in enumerate(zip(snippets, predictions['rows'], panel['rows'], strict=True)):
        t = s['text']
        flags = [bool(verbs.DICTIONARY.fullmatch(t[slice(*v)])) if v and len(v) == 2 else None for v in votes]
        rows.append(_row(i, len(t), r['picks'], votes, flags))
    return dict(digest=predictions['digest'], panel=panel['summary'], production_enabled=False,
                independence_verified=False, evaluation=summarize(rows, rows[0]['picks'])
                if panel['summary']['agreed'] else None)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    for flag in ('input', 'a', 'b', 'archive-ids'):
        parser.add_argument('--'+flag, type=Path)
    parser.add_argument('--jieba', action='store_true')
    parser.add_argument('--models', type=Path)
    args = parser.parse_args()
    if args.input and args.archive_ids or not args.input and (args.a or args.b or args.jieba or args.models):
        parser.error('Use private materials or the frozen benchmark')
    try:
        read = verbs.evidence_review.read
        if args.input:
            def answer(path):
                if not path:
                    return None
                data = read(path)
                if not isinstance(data, dict):
                    raise ValueError('Expected a reader export')
                return data
            taggers = {}
            if args.jieba:
                taggers['jieba'] = verbs.jieba_tagger()
            if args.models:
                taggers['ud'] = verbs.ud_tagger(args.models)
            result = compare(read(args.input), answer(args.a), answer(args.b), taggers)
        else:
            archive = read(args.archive_ids) if args.archive_ids else None
            if args.archive_ids and not isinstance(archive, list):
                raise ValueError('Expected a timing archive')
            result = run(archive)
        print(json.dumps(result, indent=2, allow_nan=False))
    except (ValueError, OSError, RecursionError, ImportError):
        parser.error('Check input, digest, and answer slots')


if __name__ == '__main__':
    main()
