"""Compare Chinese event extraction against frozen readings and independent contrasts."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

if __package__:
    from . import event_structure as engine, structure_metrics as metrics
else:
    import event_structure as engine
    import structure_metrics as metrics


PINS = {
    'holdout': '0c2d3652ca4a69bc8ad89c3d5a969527d6b84a8a359a640e02bc9b53c9fb8692',
    'revised': 'b17ac809725dc0914a05545e0aa526e02090d34cdbf4ab1bb8899df4007ba5e1',
    'transfer': 'fea50bccaeb17b94d62603ec7cd05175befc4416f9d59a9bc36d554d6929950b',
    'syntax': 'e633eb4812070c48c4fa1ee561db01a95137e6a5e6ad98f4d48c0b05fd4d7873',
    'tags': '4132377dd6e088fb17c52a641aab6535f3548cbe5410825d15fa86102eb3cee6',
}
MODES = dict(selected={}, revised=dict(refine=True), syntax=dict(syntax=True))
PANELS = ('controls', 'holdout', 'transfer')
RELATIONS = ('sequence', 'delegate', 'trigger', 'purpose', 'resource')


def _load(name):
    if name in metrics.PINS:
        return metrics.load(name)
    if name not in PINS:
        raise ValueError('Unexpected fixture')
    path = Path(__file__).resolve().parents[1]/'tests/fixtures'/f'classification-structure331-{name}.json'
    data = path.read_bytes().replace(b'\r\n', b'\n')
    if hashlib.sha256(data).hexdigest() != PINS[name]:
        raise ValueError('Modified structure contrast')
    return json.loads(data)


def _decks():
    seen = set()
    for name in PANELS:
        deck = _load(name)
        if name == 'holdout' and deck['parent'] != metrics.PINS['controls']:
            raise ValueError('Unbound contrast panel')
        if (deck['reference'] != 'independent AI' or
                Counter(r['relation'] for r in deck['rows']) != dict.fromkeys(RELATIONS, 5 if name == 'transfer' else 6)):
            raise ValueError('Invalid contrast mix')
        data = []
        for r in deck['rows']:
            for key in ('base', 'variant', 'negative'):
                t = r[key]
                if (t in seen or any(not r[k] or t.count(r[k]) != 1 for k in ('left', 'right'))
                        or t.index(r['left'])+len(r['left']) > t.index(r['right'])):
                    raise ValueError('Duplicate or ambiguous example')
                seen.add(t)
                data.append(dict(lang='zh', text=t))
        yield name, deck['rows'], data


def _target(t, r):
    return [[t.index(r[k]), t.index(r[k])+len(r[k])] for k in ('left', 'right')]


def _matches(t, ref, row):
    left, right = _target(t, ref)
    events = row['events']
    return row['selected'] == left and any(
        link['kind'] == ref['relation'] and events[link['left']]['span'] == left
        and events[link['right']]['span'] == right for link in row['links'])


def _counts(groups):
    return dict(groups=len(groups), base=sum(a for a, b, c in groups),
                variant=sum(b for a, b, c in groups), negative_errors=sum(not c for a, b, c in groups),
                complete=sum(all(g) for g in groups))


def contrasts():
    output = {}
    for name, examples, snippets in _decks():
        # In these six triples the first verb precedes a command, but does
        # not issue it. Keep original scores alongside a separate sensitivity check.
        exclude = [i for i, r in enumerate(examples) if name == 'holdout' and r['relation'] == 'delegate']
        entry = dict(excluded_groups_1_based=[i+1 for i in exclude], methods={})
        for mode, options in MODES.items():
            rows = engine.inspect(snippets, **options)['rows']
            groups = []
            for j, ref in enumerate(examples):
                a, b, c = rows[3*j:3*j+3]
                for record, key in zip((a, b, c), ('base', 'variant', 'negative')):
                    metrics._evidence(record['events'], record['links'], len(ref[key]))
                groups.append((_matches(ref['base'], ref, a), _matches(ref['variant'], ref, b),
                               c['selected'] == ['N'] and not c['links']))
            entry['methods'][mode] = dict(**_counts(groups),
                by_kind={k: _counts([g for r, g in zip(examples, groups) if r['relation'] == k])
                         for k in RELATIONS},
                screened=_counts([g for i, g in enumerate(groups) if i not in exclude]))
        output[name] = entry
    return output


def tag_coverage(taggers=None):
    """Count exact verb boundaries, never credit an unlinked pair as a relation."""
    fixture = _load('tags')
    if (fixture['panels'] != [metrics.PINS['controls'], PINS['holdout']]
            or fixture['model'] != engine.agency.verbs.dependency_probe.MODELS['zh'][1]):
        raise ValueError('Wrong tagger panel or model')
    data = [(name, field, r, r[field]) for name, examples, _ in _decks() if name != 'transfer'
            for r in examples for field in ('base', 'variant')]
    result = {}
    for (name, field, ref, t), tags in zip(data, fixture['rows'], strict=True):
        targets = _target(t, ref)
        predicted = [e['span'] for e in engine.extract(t, refine=True)['events']]
        if tags[0] != predicted:
            raise ValueError('Revised event boundaries changed')
        stats = result.setdefault(name, {}).setdefault(field, {})
        for method, positions in zip(('revised', 'jieba', 'ud'), tags, strict=True):
            if taggers and method != 'revised' and taggers[method](t) != positions:
                raise ValueError('Local tagger positions changed')
            if any(not metrics._span(p, len(t)) for p in positions):
                raise ValueError('Bad tagger span')
            r = stats.setdefault(method, dict(sentences=0, targets=0, predicted=0, matched=0, both=0))
            hits = sum(span in positions for span in targets)
            r['sentences'] += 1
            r['targets'] += 2
            r['matched'] += hits
            r['predicted'] += len(positions)
            r['both'] += int(hits == 2)
    return result


def _versions():
    source = _load('frozen')
    for name, parent, key in (('revised', metrics.PINS['frozen'], 'holdout'),
                              ('syntax', PINS['revised'], 'transfer')):
        fixture = _load(name)
        if (fixture['digest'] != source['digest'] or fixture['parent'] != parent
                or fixture[key] != PINS[key]):
            raise ValueError('Wrong development revision')
        yield name, fixture


def run(archive=None, draws=5000):
    result = metrics.run(archive, draws)
    rows = metrics.samples(archive)
    fixed = _load('frozen')['rows']
    for name, fixture in _versions():
        for r, base, (pick, ev, edges) in zip(rows, fixed, fixture['rows'], strict=True):
            events, links = metrics.unpack(ev, edges)
            metrics._evidence(events, links, base[2])
            if pick != next((e['span'] for e in events if e['status'] == 'play'), ['N']):
                raise ValueError('Inconsistent direct selection')
            r['picks'][name] = pick
    result['development'] = metrics.ba.summarize(rows, MODES)
    result['contrasts'] = contrasts()
    result['tag_coverage'] = tag_coverage()
    source = _load('syntax')
    result['frozen_source_match'] = metrics.ba._sources(source)
    # Whitespace, temporal modifiers, fronted subjects and sentence-boundary fixes.
    # The original prediction fixtures remain bound to their original hashes.
    source['code']['event_refinement'] = 'e96997139da162574f8001b07d15931d97ab8318a32b33215f5da752d1d2b6f0'
    source['code']['event_structure'] = '568bc38643338656f5fd14088740161788a9222d5482a663fec90dfaaad9ba1b'
    source['code']['action_agency'] = 'faafee41b7bc66712c374d40c61b071b9f000c01e6d067c36c75131ed6b32187'
    result['source_match'] = metrics.ba._sources(source)
    initial = result['contrasts']['controls']['methods']['selected']
    result['gates'].update(complete=initial['complete'] >= 24, controls=initial['negative_errors'] == 0)
    return result


def verify(snippets):
    """Reconstruct all stored event and relationship positions from a private local deck."""
    digest = engine.evidence_review.deck(snippets)['digest']
    main, extra = _load('frozen'), _load('supplement')
    if digest == main['digest']:
        records = {name: r['rows'] for name, r in _versions()}
        records['selected'] = [r[4:7] for r in main['rows']]
    elif digest == extra['digest']:
        records = {'selected': [[None, *r[2:4]] for r in extra['rows']]}
    else:
        raise ValueError('Unrecognized deck')
    for key, rows in records.items():
        now = engine.inspect(snippets, **MODES[key])
        for i, (q, (selected, ev, links)) in enumerate(zip(now['rows'], rows, strict=True)):
            if ((q['events'], q['links']) != metrics.unpack(ev, links)
                    or selected is not None and (q['selected'] != selected or q['previous'] != main['rows'][i][3])):
                raise ValueError('Evidence changed')
    return dict(rows=len(snippets), matched=list(records), production_enabled=False)


def compare(snippets, a, b, **options):
    panel = metrics.ba.prior.verb_review.compare(snippets, a, b)
    predicted = engine.inspect(snippets, **options)
    rows = []
    for i, (r, (x, y)) in enumerate(zip(predicted['rows'], panel['rows'], strict=True)):
        truth = x if x == y and x != ['?'] else None
        rows.append(dict(id=i, truth=truth, agreed=[truth] if truth and len(truth) == 2 else [], oov=False,
                         picks={key: r[key] for key in metrics.METHODS}))
    evaluation = None
    if panel['summary']['agreed']:
        evaluation = metrics.ba.summarize(rows, metrics.METHODS)
        del evaluation['multiple_agreed']
        for r in evaluation['methods'].values():
            del r['accepted_including_alternatives']
    return dict(digest=predicted['digest'], panel=panel['summary'], evaluation=evaluation,
                independence_verified=False, production_enabled=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group()
    for name in ('input', 'replay', 'archive-ids', 'tag-models'):
        mode.add_argument('--'+name, type=Path)
    for name in ('a', 'b'):
        parser.add_argument('--'+name, type=Path)
    options = parser.add_mutually_exclusive_group()
    options.add_argument('--refine', action='store_true')
    options.add_argument('--syntax', action='store_true')
    args = parser.parse_args()
    if not args.input and (args.a or args.b or args.syntax or args.refine):
        parser.error('Use --input for private comparison')
    read = engine.evidence_review.read
    try:
        if args.input:
            def answer(path):
                if not path:
                    return None
                data = read(path)
                if not isinstance(data, dict):
                    raise ValueError('Expected an answer sheet')
                return data
            result = compare(read(args.input), answer(args.a), answer(args.b), refine=args.refine, syntax=args.syntax)
        elif args.replay:
            result = verify(read(args.replay))
        elif args.tag_models:
            verbs = engine.agency.verbs
            result = tag_coverage(dict(jieba=verbs.jieba_tagger(), ud=verbs.ud_tagger(args.tag_models)))
        else:
            archive = read(args.archive_ids) if args.archive_ids else None
            if args.archive_ids and not isinstance(archive, list):
                raise ValueError('Expected a timing archive')
            result = run(archive)
        print(json.dumps(result, indent=2, allow_nan=False))
    except (ValueError, OSError, ImportError, RecursionError):
        parser.error('Check materials, references, local models and answer slots')


if __name__ == '__main__':
    main()
