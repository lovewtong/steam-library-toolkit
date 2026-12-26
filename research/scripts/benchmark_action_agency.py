"""Offline evaluation of attribution, playability and exact Chinese action selection."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

if __package__:
    from . import action_agency as agency, benchmark_player_verbs as prior
else:
    import action_agency as agency
    import benchmark_player_verbs as prior


PINS = {
    'replay': '30145d28b49cf8273d3bab210aac9fbd3f6ad71b9d58c8fa7f05d65dfee33858',
    'frozen': '26eddc4bbfae398e6881bc63c47d8a5b634fe6919fa8dc09a7e46c4f4e6cf41a',
    'contrast': 'c1b50186378c4a12670c54b61a10091565b531c011c27356a27c5a29ca5319b0',
    'ratings': 'c623f351534acacf0803aae9aefbef4f5b1013c2115c530bcd78dc0535ac0a24',
    'repeat': '1b89cd010b22e26c8efbdce039bad134c0bc827c19e8172c47612f8370f65f94',
    'replication': 'fb57a1259262c0e3f0f0a2b61e790fd502f7e9feff77725fa58c499661db1a68',
}
ACTORS = dict(player='P', other='O', world='W', unknown='?')
STATES = dict(play='Y', block='N', review='?')
STEPS = ('raw', 'actor', 'first', 'ranked')
METHODS = ('rules329', 'current', *STEPS, 'with_jieba')


def _load(name):
    path = Path(__file__).resolve().parents[1]/'tests/fixtures'/f'classification-agency330-{name}.json'
    if prior.prior._sha(path) != PINS[name]:
        raise ValueError('Unexpected agency fixture')
    return json.loads(path.read_text(encoding='utf8'))


def _candidates(items, size, tagged):
    last = 0
    sources = ('lexicon', 'slot', 'compound') + (('pos',) if tagged else ())
    for item in items:
        span, actor = item['span'], item['actor_span']
        prior._check(span, size)
        if (span == ['N'] or span[0] < last or item['actor'] not in ACTORS or item['status'] not in STATES
                or item['source'] not in sources or type(item['score']) is not int or not item['reasons']
                or item['status'] == 'play' and item['actor'] != 'player'
                or item['status'] != 'play' and item['score'] != 0):
            raise ValueError('Invalid candidate')
        if actor is not None:
            prior._check(actor, size)
            if actor == ['N'] or actor[1] > span[0] or item['actor'] == 'unknown':
                raise ValueError('Invalid actor span')
        last = span[1]


def _audit(item):
    i, group, size, previous, current, rules, tagged = item
    if (any(type(n) is not int for n in (i, group, size)) or not 1 <= size <= 360
            or group not in range(-1, 4)):
        raise ValueError('Invalid sample')
    prior._check(previous, size)
    prior._check(current, size)
    _candidates(rules, size, False)
    _candidates(tagged, size, True)
    return dict(rules329=previous, current=current, **{k: agency.pick(rules, k) for k in STEPS},
                with_jieba=agency.pick(tagged))


def _probe(items, probe):
    k, pair = probe
    if (type(k) is not int or not 0 <= k < len(items) or len(pair) != 2
            or any(len(v) != 2 or v[0] not in ACTORS.values() or v[1] not in STATES.values() for v in pair)):
        raise ValueError('Invalid probe')
    candidate = items[k]
    return (ACTORS[candidate['actor']], STATES[candidate['status']]), pair


def _row(i, size, picks, pair):
    if len(pair) != 2:
        raise ValueError('Expected two readers')
    for answers in pair:
        if answers in ([['N']], [['?']]):
            continue
        if not 1 <= len(answers) <= 4:
            raise ValueError('Invalid number of actions')
        last = 0
        for span in answers:
            prior._check(span, size)
            if span == ['N'] or span[0] < last:
                raise ValueError('Invalid action order')
            last = span[1]
    a, b = pair
    truth = a[0] if a[0] == b[0] and a[0] != ['?'] else None
    return dict(id=i, picks=picks, truth=truth, agreed=[s for s in a if len(s) == 2 and s in b], oov=False)


def _revisions(post=False):
    repeat = _load('repeat')
    updates = dict(repeat['changes'])
    if (repeat['parent'] != PINS['frozen'] or len(updates) != len(repeat['changes'])
            or any(type(i) is not int or i not in range(300) for i in updates)):
        raise ValueError('Invalid development changes')
    if not post:
        return updates
    # Later fixes changed a secondary development candidate and one synthetic
    # example. Keep them distinct from the revision sent to replication.
    replay = _load('replay')
    if replay['parent'] != PINS['repeat']:
        raise ValueError('Unbound replay')
    original = _load('frozen')['rows']
    for n, items in replay['rows']:
        if type(n) is not int or n not in range(300):
            raise ValueError('Unexpected replay index')
        _candidates(items, original[n][2], False)
        if n < 180 and agency.pick(items) != agency.pick(updates.get(n, original[n][5])):
            raise ValueError('Changed post-freeze selection')
        updates[n] = items
    return updates


def _sources(frozen):
    return {k: prior.prior._sha(Path(__file__).with_name(k+'.py')) == v for k, v in frozen['code'].items()}


def _history(archive):
    exclude = prior._excluded(archive)
    for name in ('frozen', 'repeat'):
        exclude.update(r[0] for r in prior._load(name)['rows'] if r[1] >= 0)
    return exclude


def _check_exclusions(exclude, archive, prefix, plan):
    if archive is not None:
        digest = hashlib.sha256((prefix + str(sorted(exclude))).encode()).hexdigest()
        if len(exclude) != plan['excluded'] or digest != plan['exclusion_digest']:
            raise ValueError('Incomplete archive')


def samples(archive=None):
    frozen, ratings = _load('frozen'), _load('ratings')
    plan = frozen['plan']
    if (ratings['parent'] != PINS['frozen'] or frozen['contrast'] != PINS['contrast']
            or ratings['reference'] != 'paired AI' or ratings['probe_reference'] != 'separate paired AI'
            or ratings['panel'] != plan['panel'] or len(frozen['rows']) != 300):
        raise ValueError('Mismatched references')
    exclude = _history(archive)
    _check_exclusions(exclude, archive, 'agency330|', plan)
    updates = _revisions(post=True)
    seen, rows, probes, revised, indices = set(), [], [], [], []
    for n, (item, (j, pair, probe)) in enumerate(zip(frozen['rows'][:180], ratings['rows'], strict=True)):
        i, group, size = item[:3]
        picks = _audit(item)
        if type(j) is not int or i != j or i <= 0 or i in seen or i in exclude:
            raise ValueError('Repeated or misaligned sample')
        seen.add(i)
        current = updates.get(n, item[5])
        _candidates(current, size, False)
        picks['revised'] = agency.pick(current)
        rows.append(dict(_row(i, size, picks, pair), group=group, playable=sum(
            c['status'] == 'play' for c in item[5])))
        if probe is not None:
            probes.append(_probe(item[5], probe))
            indices.append([n, probe[0]])
            # Select by original span, not by the candidate's possibly changed ordinal.
            target = item[5][probe[0]]['span']
            pos = next((k for k, v in enumerate(current) if v['span'] == target), None)
            revised.append((('?', '?'), probe[1]) if pos is None else _probe(current, [pos, probe[1]]))
    if (Counter(r['group'] for r in rows) != dict(enumerate((44, 44, 48, 44)))
            or indices != frozen['probes'] or len(probes) != 133):
        raise ValueError('Unexpected strata or probes')
    return rows, probes, revised, dict(verified_exclusions=len(exclude), planned_exclusions=plan['excluded'],
                                       archive_verified=archive is not None, initial_source_match=_sources(frozen))


def replication(first, archive):
    frozen, ratings = _load('repeat'), _load('replication')
    plan = frozen['plan']
    if (ratings['parent'] != PINS['repeat'] or ratings['panel'] != plan['panel']
            or ratings['reference'] != 'paired AI' or frozen['baseline'] != _load('frozen')['baseline']):
        raise ValueError('Mismatched replication')
    exclude = _history(archive) | {r['id'] for r in first}
    _check_exclusions(exclude, archive, 'replicate330|', plan)
    verified = len(exclude)
    rows = []
    for item, (j, pair, probe), original in zip(frozen['rows'], ratings['rows'], frozen['original'], strict=True):
        i, group, size = item[:3]
        picks = _audit(item)
        if type(j) is not int or i != j or i <= 0 or i in exclude or probe is not None:
            raise ValueError('Repeated or misaligned replication')
        exclude.add(i)
        prior._check(original, size)
        picks['initial'] = original
        rows.append(dict(_row(i, size, picks, pair), group=group))
    if Counter(r['group'] for r in rows) != dict(enumerate((35, 35, 45, 35))):
        raise ValueError('Unexpected replication strata')
    return rows, dict(verified_exclusions=verified, planned_exclusions=plan['excluded'],
                      archive_verified=archive is not None, source_match=_sources(frozen))


def attribution(probes, axis):
    """True labels are rows. Report abstentions on known cases and unresolved references separately."""
    cells = {k: Counter() for k in (('P', 'O', 'W') if axis == 0 else ('Y', 'N'))}
    for prediction, (a, b) in probes:
        if a[axis] == b[axis] and a[axis] != '?':
            cells[a[axis]][prediction[axis]] += 1
    known = sum(sum(c.values()) for c in cells.values())
    exact = sum(c[k] for k, c in cells.items())
    uncertain = sum(c['?'] for c in cells.values())
    return dict(known=known, unresolved=len(probes)-known, exact=exact, abstentions=uncertain,
                decided_accuracy=prior._ratio(exact, known-uncertain), confusion=cells)


def summarize(rows, methods=METHODS):
    result = prior.summarize(rows, methods)
    del result['outside']
    positives = [r for r in rows if r['truth'] not in (None, ['N'])]
    result['multiple_agreed'] = sum(len(r['agreed']) >= 2 for r in positives)
    for name in methods:
        counts = result['methods'][name]
        del counts['outside_hits']
        counts['accepted_including_alternatives'] = sum(r['picks'][name] in r['agreed'] for r in positives)
    return result


def _best(items):
    playable = [c for c in items if c['status'] == 'play']
    return min(playable, key=lambda c: (-c['score'], c['span']))['span'] if playable else ['N']


def contrast():
    examples = _load('contrast')['rows']
    groups = ('actor', 'automatic', 'negation', 'objective')
    if (Counter(r['group'] for r in examples) != dict.fromkeys(groups, 10)
            or len({r['verb'] for r in examples}) != 40):
        raise ValueError('Unexpected contrast groups')
    snippets, expected = [], []
    for r in examples:
        for field in ('base', 'variant', 'negative'):
            text, verb = r[field], r['verb']
            if not verb or text.count(verb) != 1:
                raise ValueError('Ambiguous contrast target')
            start = text.index(verb)
            snippets.append(dict(lang='zh', text=text))
            expected.append(['N'] if field == 'negative' else [start, start+len(verb)])
    replay = agency.inspect(snippets)['rows']
    output, predictions, updates = {}, [], _revisions()
    post = _revisions(post=True)
    for n, (s, item, now) in enumerate(zip(snippets, _load('frozen')['rows'][180:], replay, strict=True)):
        picks = _audit(item)
        current = updates.get(180+n, item[5])
        picks['revised'] = agency.pick(current)
        current = post.get(180+n, item[5])
        picks['replay'] = _best(current)
        if (item[:3] != [n, -1, len(s['text'])] or current != now['candidates']
                or item[4] != now['previous'] or picks['replay'] != now['selected']):
            raise ValueError('Contrast replay changed')
        predictions.append(picks)
    for name in METHODS+('revised', 'replay'):
        ok = [p[name] == s for p, s in zip(predictions, expected, strict=True)]
        complete = [all(ok[i:i+3]) for i in range(0, 120, 3)]
        output[name] = dict(base=sum(ok[::3]), variant=sum(ok[1::3]), negative_errors=40-sum(ok[2::3]),
                            complete=sum(complete), by_group={
                                g: sum(flag for flag, r in zip(complete, examples) if r['group'] == g)
                                for g in groups})
    return output


def transitions(rows, baseline):
    changed = [r for r in rows if r['picks'][baseline] != r['picks']['ranked']]
    agreed = [r for r in changed if r['truth'] is not None]
    return dict(changed=len(changed), resolved=len(agreed),
                gains=sum(r['truth'] == r['picks']['ranked'] != ['N'] for r in agreed),
                losses=sum(r['truth'] == r['picks'][baseline] != ['N'] for r in agreed),
                fewer_false_positives=sum(r['truth'] == r['picks']['ranked'] == ['N'] for r in agreed),
                new_false_positives=sum(r['truth'] == r['picks'][baseline] == ['N'] for r in agreed))


def _scores(rows, seed, draws, methods, minimum):
    overall = summarize(rows, methods)
    paired = prior.paired(rows, 'ranked', 'rules329', draws, seed=seed)
    ranked = overall['methods']['ranked']
    gates = dict(support=overall['positives'] >= minimum and overall['negatives'] >= minimum//2,
                 precision=(ranked['precision'] or 0.) >= .8,
                 gain=bool(paired['ci95'] and paired['ci95'][0] > 0),
                 negatives=ranked['false_on_negative'] <= overall['methods']['rules329']['false_on_negative'])
    return dict(overall=overall, paired=paired, gates=gates,
                multiple=summarize([r for r in rows if r['truth'] is not None and len(r['agreed']) >= 2], methods),
                strata=[summarize([r for r in rows if r['group'] == g], methods) for g in range(4)],
                changes={k: transitions(rows, k) for k in ('rules329', 'first')})


def run(archive=None, draws=5000):
    rows, probes, revised, audit = samples(archive)
    result = _scores(rows, 330, draws, METHODS+('revised',), 50)
    challenge = contrast()
    result['gates'].update(stability=challenge['ranked']['complete'] >= 32,
                           controls=challenge['ranked']['negative_errors'] == 0)
    second, origin = replication(rows, archive)
    repeat = _scores(second, 331, draws, METHODS+('initial',), 40)
    return dict(**result, contrast=challenge, provenance=audit, replication=dict(**repeat, provenance=origin),
                replay_source_match=_sources(_load('replay')),
                subjects=attribution(probes, 0), operability=attribution(probes, 1),
                revised_subjects=attribution(revised, 0), revised_operability=attribution(revised, 1),
                human_verified=False, production_enabled=False)


def verify_replay(snippets, tagger=None):
    """Check all evidence locally, including blocked candidates. Never return private text."""
    current = agency.inspect(snippets)
    repeat = _load('repeat')
    if current['digest'] == repeat['digest']:
        frozen, updates = repeat, {}
    else:
        frozen, updates = _load('frozen'), _revisions(post=True)
        if current['digest'] != frozen['digest'] or tagger is not None:
            raise ValueError('Expected the development deck with controls or the replication deck')
    for n, (record, item) in enumerate(zip(current['rows'], frozen['rows'], strict=True)):
        expected = updates.get(n, item[5])
        if record['previous'] != item[4] or record['candidates'] != expected or record['selected'] != _best(expected):
            raise ValueError('Rule replay changed')
    if tagger is not None:
        optional = agency.inspect(snippets, tagger)
        for record, item in zip(optional['rows'], frozen['rows'], strict=True):
            if record['candidates'] != item[6] or record['selected'] != _best(item[6]):
                raise ValueError('Tagger replay changed')
    return dict(rows=len(snippets), rules_match=True, tagger_match=True if tagger else None,
                production_enabled=False)


def compare(snippets, a=None, b=None, tagger=None):
    """Score only exact double readings on a local, privately reviewed deck."""
    panel = prior.verb_review.compare(snippets, a, b)
    result = agency.inspect(snippets, tagger)
    rows = []
    for i, (r, votes) in enumerate(zip(result['rows'], panel['rows'], strict=True)):
        picks = dict(current=r['previous'], **{k: agency.pick(r['candidates'], k) for k in STEPS})
        a_vote, b_vote = votes
        truth = a_vote if a_vote == b_vote and a_vote != ['?'] else None
        rows.append(dict(id=i, picks=picks, truth=truth, oov=False))
    evaluation = None
    if panel['summary']['agreed']:
        evaluation = prior.summarize(rows, rows[0]['picks'])
        del evaluation['outside']
        for stats in evaluation['methods'].values():
            del stats['outside_hits']
    return dict(digest=result['digest'], panel=panel['summary'], evaluation=evaluation,
                with_tagger=tagger is not None, independence_verified=False, production_enabled=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    for flag in ('input', 'a', 'b', 'archive-ids', 'replay'):
        parser.add_argument('--'+flag, type=Path)
    parser.add_argument('--jieba', action='store_true')
    args = parser.parse_args()
    if (sum(map(bool, (args.input, args.archive_ids, args.replay))) > 1
            or not args.input and (args.a or args.b) or not (args.input or args.replay) and args.jieba):
        parser.error('Separate private scoring, replay and the frozen benchmark')
    try:
        read = agency.evidence_review.read
        if args.replay:
            result = verify_replay(read(args.replay), agency.verbs.jieba_tagger() if args.jieba else None)
        elif args.input:
            def answer(path):
                if not path:
                    return None
                data = read(path)
                if not isinstance(data, dict):
                    raise ValueError('Expected a reader export')
                return data
            result = compare(read(args.input), answer(args.a), answer(args.b),
                             agency.verbs.jieba_tagger() if args.jieba else None)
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
