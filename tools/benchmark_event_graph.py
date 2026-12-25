"""Rescore anonymous readings or compare a new, privately labelled Chinese batch."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

if __package__:
    from . import edge_methods as methods, edge_review, structure_metrics as prior
else:
    import edge_methods as methods
    import edge_review
    import structure_metrics as prior


xp = methods.experiment
review = xp.graph.base.evidence_review
PIN = 'f33a1a0ac6b2d9560db32aa68ea45a64f8b389d00318df7bb9f701a909535001'
NAMES = ('panel', 'replication', 'transfer')
COUNTS = (92, 108, 67)


def _read(name, pin):
    path = Path(__file__).resolve().parents[1]/'tests/fixtures'/f'classification-edge332-{name}.json'
    data = path.read_bytes().replace(b'\r\n', b'\n')
    if hashlib.sha256(data).hexdigest() != pin:
        raise ValueError('Unexpected edge fixture')
    return json.loads(data)


def _protocol():
    meta = _read('protocol', PIN)
    if (meta['parent'] != prior.PINS['frozen'] or meta['extra'] != prior.PINS['supplement']
            or tuple(meta['methods']) != methods.STRUCTURE or tuple(meta['models']) != xp.models.MODELS
            or tuple(meta['taggers']) != methods.TAGGERS or meta['primary'] != ['graph', 'chains', 'pairs_jieba']
            or meta['ud'] != xp.graph.base.agency.verbs.dependency_probe.MODELS['zh'][1]):
        raise ValueError('Invalid experiment lineage')
    return meta


def _load(name, protocol):
    if name not in (*NAMES, 'contrasts'):
        raise ValueError('Unknown panel')
    fixture = _read(name, protocol['pins'][name])
    synthetic = name == 'contrasts'
    if (fixture['reference'] != ('independent AI' if synthetic else 'paired AI')
            or not synthetic and fixture['source'] != name):
        raise ValueError('Invalid panel')
    return fixture


def _vote(item, size, prediction):
    pick, edges = item
    return xp.metrics.validate_vote(dict(pick=pick, edges=edges), size, prediction=prediction)


def _predictions(size, packed, text=None):
    tagged, votes, labels = packed
    tags = dict(zip(methods.TAGGERS, tagged, strict=True))
    for spans in tags.values():
        if (not isinstance(spans, list) or any(not prior._span(s, size) for s in spans)
                or any(a[1] > b[0] for a, b in zip(spans, spans[1:]))):
            raise ValueError('Invalid tagger evidence')
    output = {key: _vote(item, size, True) for key, item in zip(methods.STRUCTURE, votes, strict=True)}
    if text is not None and (len(text) != size or methods.predict(text, tags) != output):
        raise ValueError('Relation replay changed')
    return xp.filtered(output, dict(zip(xp.models.MODELS, labels, strict=True)))


def _history(protocol, archive):
    # First check every earlier panel against its own reviewed exclusions.
    prior.samples(archive)
    older = prior.ba._history(archive)
    older.update(row[0] for row in prior.ba._load('frozen')['rows'][:180])
    older.update(row[0] for row in prior.ba._load('repeat')['rows'])
    earlier = {row[0] for row in prior.load('frozen')['rows']}
    older.update(earlier)
    older.update(row[0] for row in prior.load('supplement')['rows'])
    prior.ba._check_exclusions(older, archive, 'edge332|', protocol)
    return older, earlier


def _natural(name, fixture, older, earlier, done):
    data = fixture['rows']
    counts = Counter()
    rows = []
    for game, size, group, votes, *packed in data:
        if (type(game) is not int or game <= 0 or game in done or
                (game in older if name == 'panel' else game not in earlier)):
            raise ValueError('Unexpected or repeated game')
        counts[game] += 1
        rows.append(dict(game=game, size=size, votes=[_vote(v, size, False) for v in votes],
                         predictions=_predictions(size, packed), stratum=group))
    if (len(rows) != COUNTS[NAMES.index(name)] or
            name == 'panel' and (len(counts) != 51 or max(counts.values()) > 2)
            or name != 'panel' and len(counts) != len(rows)):
        raise ValueError('Incorrect game counts')
    done.update(counts)
    return rows


def endpoint_coverage(records, fixture):
    """Separate POS omissions from errors after both exact verb spans were available."""
    result = {}
    for i, key in enumerate(methods.TAGGERS):
        bins = {str(n): dict(reference=0, hits=0) for n in range(3)}
        for row, packed in zip(records, fixture['rows'], strict=True):
            a, b = (vote['edges'] for vote in row['votes'])
            if a != b or a is None or a == ['?']:
                continue
            tags = packed[4][i]
            predicted = row['predictions']['pairs_'+key]['edges']
            for edge in a:
                n = sum(span in tags for span in (edge[:2], edge[3:]))
                bins[str(n)]['reference'] += 1
                bins[str(n)]['hits'] += int(edge in predicted)
        result[key] = bins
    return result


def _sentences(fixture):
    """The public synthetic panel has one fully annotated relation per positive."""
    if Counter(r[0] for r in fixture['rows']) != dict.fromkeys(xp.metrics.KINDS, 6):
        raise ValueError('Incorrect contrast mix')
    seen = set()
    for i, (kind, base, rewrite, negative, *predictions) in enumerate(fixture['rows']):
        for j, (item, packed) in enumerate(zip((base, rewrite, negative), predictions, strict=True)):
            if j == 2:
                text = item
                vote = dict(pick=['N'], edges=[])
            else:
                text, left, right = item
                if any(not w or text.count(w) != 1 for w in (left, right)):
                    raise ValueError('Invalid target span')
                a, b = text.index(left), text.index(right)
                # Chronology and textual order differ for fronted time clauses.
                # Both steps are playable. A fronted goal, in contrast, is not a step.
                first = [b, b+len(right)] if kind in ('S', 'A') and b < a else [a, a+len(left)]
                mark = dict(pick=first, edges=[[a, a+len(left), kind, b, b+len(right)]])
                vote = xp.metrics.validate_vote(mark, len(text))
            if text in seen:
                raise ValueError('Duplicate contrast')
            seen.add(text)
            yield i, text, vote, packed


def contrasts(protocol):
    panel = _load('contrasts', protocol)
    groups = {m: [] for m in methods.METHODS}
    samples = []
    for i, text, expected, packed in _sentences(panel):
        samples.append(dict(lang='zh', text=text))
        for key, actual in _predictions(len(text), packed, text).items():
            groups[key].append(actual == expected)
    if review.deck(samples)['digest'] != panel['digest']:
        raise ValueError('Wrong contrast sentences')
    return {k: dict(groups=36, base=sum(g[::3]), rewrite=sum(g[1::3]), negative_errors=36-sum(g[2::3]),
                    complete=sum(all(g[i:i+3]) for i in range(0, len(g), 3))) for k, g in groups.items()}


def _development(protocol):
    rows = prior.samples()
    for row, pick, ref in zip(rows, protocol['rows'], prior.load('frozen')['rows'], strict=True):
        prior.ba.prior._check(pick, ref[2])
        row['picks']['graph'] = pick
    return prior.ba.summarize(rows, ('previous', 'selected', 'graph'))


def run(archive=None, draws=5000):
    protocol = _protocol()
    older, earlier = _history(protocol, archive)
    done, batches = set(), {}
    for name, candidate in zip(NAMES, protocol['primary'], strict=True):
        fixture = _load(name, protocol)
        rows = _natural(name, fixture, older, earlier, done)
        scores = xp.metrics.summarize(rows, methods.METHODS, draws=draws)
        # Segmentation and sentence-level filters never change the graph pick.
        scores.update(endpoint_coverage=endpoint_coverage(rows, fixture),
                      games=len({r['game'] for r in rows}), challenger=candidate,
                      strata=dict(Counter(str(r['stratum']) for r in rows)))
        batches[name] = scores
    return dict(batches=batches, contrasts=contrasts(protocol), development=_development(protocol),
                checked_exclusions=len(older), planned_exclusions=protocol['excluded'],
                archive_verified=archive is not None, source_match=prior.ba._sources(protocol),
                human_verified=False, production_enabled=False)


def _taggers(folder):
    verbs = xp.graph.base.agency.verbs
    return dict(jieba=verbs.jieba_tagger(), ud=verbs.ud_tagger(folder))


def replay(snippets, *, tag_models=None, encoders=None, xnli=None):
    """Rebuild every rule, using frozen POS spans unless local models are requested."""
    protocol = _protocol()
    deck = review.deck(snippets)
    if deck['digest'] == prior.load('frozen')['digest']:
        if tag_models or encoders or xnli:
            raise ValueError('No optional models in the previous pick comparison')
        if [item['pick'] for item in xp.graph.inspect(snippets)['rows']] != protocol['rows']:
            raise ValueError('Previous first-action replay changed')
        return dict(panel='development', matched=len(snippets), live_taggers=[], live_models=[],
                    production_enabled=False)
    for name in (*NAMES, 'contrasts'):
        panel = _load(name, protocol)
        if deck['digest'] == panel['digest']:
            break
    else:
        raise ValueError('Unrecognized material')
    tags = _taggers(tag_models) if tag_models else {}
    packed = ([p for _, _, _, p in _sentences(panel)] if name == 'contrasts'
              else [r[4:] for r in panel['rows']])
    for item, p in zip(deck['rows'], packed, strict=True):
        text = item['text']
        _predictions(len(text), p, text)
        if tags and [tag(text) for tag in tags.values()] != p[0]:
            raise ValueError('Changed verb boundaries')
    checked = []
    for index, key in enumerate(xp.models.MODELS):
        folder = xnli if key == 'xnli' else encoders
        if folder:
            live = xp.models.probe(snippets, xp.models.load(folder, key))
            if live['rows'] != [p[2][index] for p in packed]:
                raise ValueError('Changed sentence type')
            checked.append(key)
    return dict(panel=name, matched=len(packed), live_taggers=list(tags), live_models=checked,
                production_enabled=False)


def compare(snippets, a=None, b=None, *, tag_models=None, html=None, method='chains'):
    deck = review.deck(snippets)
    votes = edge_review.compare(snippets, a, b)['rows']
    taggers = _taggers(tag_models) if tag_models else {}
    records = []
    for i, (s, v) in enumerate(zip(deck['rows'], votes, strict=True), 1):
        text = s['text']
        tags = {k: fn(text) for k, fn in taggers.items()} if taggers else None
        predictions = methods.predict(text, tags)
        records.append(dict(game=i, size=len(text), predictions=predictions, votes=v))
    available = methods.STRUCTURE if taggers else methods.RULES
    if method not in available or method == 'basic':
        raise ValueError('Unavailable method')
    # Private decks do not expose game IDs. Never report a per-game interval.
    scores = xp.metrics.summarize(records, available, draws=1)
    for report in scores.values():
        report.pop('paired')
    if html:
        if __package__:
            from . import edge_report
        else:
            import edge_report
        if html.suffix.lower() != '.html':
            raise ValueError('Expected a new HTML path')
        page = edge_report.render(snippets, records, method=method)
        with html.open('x', encoding='utf8', newline='\n') as stream:
            stream.write(page)
    return dict(digest=deck['digest'], scores=scores, independence_verified=False,
                unit='sentence', production_enabled=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group()
    for key in ('archive-ids', 'input', 'replay'):
        mode.add_argument('--'+key, type=Path)
    for key in ('a', 'b', 'html', 'tag-models', 'encoders', 'xnli'):
        parser.add_argument('--'+key, type=Path)
    parser.add_argument('--method', choices=methods.STRUCTURE[1:])
    args = parser.parse_args()
    if ((args.a or args.b or args.html or args.method) and not args.input
            or (args.encoders or args.xnli) and not args.replay
            or args.tag_models and not (args.input or args.replay)):
        parser.error('Check comparison and replay options')
    try:
        def answers(path):
            if not path:
                return None
            data = review.read(path)
            if data is None:
                raise ValueError('Empty answers')
            return data

        if args.input:
            result = compare(review.read(args.input), answers(args.a), answers(args.b),
                             html=args.html, tag_models=args.tag_models, method=args.method or 'chains')
        elif args.replay:
            result = replay(review.read(args.replay), tag_models=args.tag_models,
                            encoders=args.encoders, xnli=args.xnli)
        else:
            archive = review.read(args.archive_ids) if args.archive_ids else None
            if args.archive_ids and not isinstance(archive, list):
                raise ValueError('Invalid archive')
            result = run(archive)
        print(json.dumps(result, indent=2, allow_nan=False))
    except (ValueError, ImportError, OSError, RecursionError):
        parser.error('Check materials, references, answer slots, optional models and output path')


if __name__ == '__main__':
    main()
