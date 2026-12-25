"""Rescore the first frozen 3.31 event panel without the source sentences or extractor."""
from collections import Counter
import hashlib
import json
from math import fsum
from pathlib import Path

if __package__:
    from . import agency_calibration as calibration, benchmark_action_agency as ba
else:
    import agency_calibration as calibration
    import benchmark_action_agency as ba


PINS = {
    'controls': 'e34cb0135fe8254c477687123283a5bd42198b7479fb024234529396ae40d5c7',
    'frozen': '7f80382fca01e80fe8b08ed20b39cd406e22ae5efec52294810995ee0a7f08fb',
    'supplement': '5aedc7e7e38b99379319461c724bb87a353a65bd1ad8297152c769915a897b54',
    'ratings': '6c48dff3ebd804ee6ece5fc27d77e1d27918beffdcca2d05aa0c27ea1e302461',
}
METHODS = ('previous', 'selected')
KINDS = dict(delegate='D', trigger='T', resource='R', purpose='P', sequence='S', parallel='A')
CONTROLS = dict(direct='play', automatic='block', delegated='block', excluded='block',
                objective='review', uncertain='review')
EVENT = ('span', 'actor', 'actor_span', 'object_span', 'tool_span', 'control', 'status', 'prior_status', 'reasons')
LINK = ('left', 'right', 'kind', 'cue')


def load(name):
    """Parse the very bytes checked against the LF-normalized public digest."""
    if name not in PINS:
        raise ValueError('Unknown structure fixture')
    path = Path(__file__).resolve().parents[1]/'tests/fixtures'/f'classification-structure331-{name}.json'
    data = path.read_bytes().replace(b'\r\n', b'\n')
    if hashlib.sha256(data).hexdigest() != PINS[name]:
        raise ValueError('Modified structure fixture')
    return json.loads(data)


def _array(value, size=None):
    if not isinstance(value, list) or size is not None and len(value) != size:
        raise ValueError('Unexpected packed record')
    return value


def unpack(events, links):
    """Restore the extractor's two evidence lists, preserving the frozen order and offsets."""
    def records(keys, items):
        return [dict(zip(keys, _array(item, len(keys)), strict=True)) for item in _array(items)]
    return records(EVENT, events), records(LINK, links)


def _span(span, size):
    return (isinstance(span, list) and len(span) == 2 and all(type(n) is int for n in span)
            and 0 <= span[0] < span[1] <= size)


def _index(n, items):
    return type(n) is int and 0 <= n < len(items)


def _evidence(events, links, size):
    """Audit every event and link, including unprobed ones and reverse-order purposes."""
    last = 0
    for e in events:
        span, actor, subject = e['span'], e['actor'], e['actor_span']
        control, status, old = e['control'], e['status'], e['prior_status']
        ba.prior._check(span, size)
        if (span == ['N'] or span[0] < last or not isinstance(actor, str) or actor not in ba.ACTORS
                or not isinstance(control, str) or control not in CONTROLS or CONTROLS[control] != status
                or old is not None and (not isinstance(old, str) or old not in ba.STATES)
                or not _array(e['reasons']) or any(not isinstance(r, str) or not r for r in e['reasons'])):
            raise ValueError('Invalid event')
        for role in (subject, e['object_span'], e['tool_span']):
            if role is not None and (not _span(role, size) or role[0] < span[1] and role[1] > span[0]):
                raise ValueError('Invalid event role')
        if (subject is not None and (subject[1] > span[0] or actor == 'unknown')
                or actor in ('world', 'other') and (subject is None or status != 'block')
                or control == 'direct' and actor != 'player' or control == 'delegated' and actor != 'other'):
            raise ValueError('Invalid event subject')
        last = span[1]
    seen = set()
    for link in links:
        left, right, kind = link['left'], link['right'], link['kind']
        if (not _index(left, events) or not _index(right, events) or left == right
                or not isinstance(kind, str) or kind not in KINDS or (left, right) in seen
                or not _span(link['cue'], size)):
            raise ValueError('Invalid relation')
        seen.add((left, right))


def _game(i, j, size, used):
    if (type(i) is not int or i <= 0 or type(j) is not int or i != j or i in used
            or type(size) is not int or not 1 <= size <= 360):
        raise ValueError('Repeated, invalid or misaligned game')
    used.add(i)


def _link_probe(links, index, votes):
    if (not _index(index, links)
            or any(v not in (*KINDS.values(), 'N', '?') for v in _array(votes, 2))):
        raise ValueError('Invalid relation probe')
    return KINDS[links[index]['kind']], votes


def _panel(archive):
    main, extra, ratings = load('frozen'), load('supplement'), load('ratings')
    plan = main['plan']
    if (main['calibration'] != ba.PINS['replay'] or main['controls'] != PINS['controls']
            or extra['parent'] != PINS['frozen'] or ratings['parent'] != PINS['frozen']
            or ratings['supplement'] != PINS['supplement'] or ratings['reference'] != 'paired AI'
            or plan['algorithm'] != 'structure331'):
        raise ValueError('Unbound structure panel')
    used = ba._history(archive)
    used.update(r[0] for r in ba._load('frozen')['rows'][:180])
    used.update(r[0] for r in ba._load('repeat')['rows'])
    ba._check_exclusions(used, archive, 'structure331|', plan)
    origin = dict(verified_exclusions=len(used), planned_exclusions=plan['excluded'],
                  archive_verified=archive is not None)
    rows, probes, primary, supplement = [], [], [], []
    for packed, reading in zip(_array(main['rows'], 180), _array(ratings['rows']), strict=True):
        i, group, size, previous, selected, events, links, k, m = _array(packed, 9)
        j, answers, votes, relation = _array(reading, 4)
        _game(i, j, size, used)
        events, links = unpack(events, links)
        _evidence(events, links, size)
        for pick in (previous, selected):
            ba.prior._check(pick, size)
        first = next((e['span'] for e in events if e['status'] == 'play'), ['N'])
        if type(group) is not int or group not in range(4) or selected != first:
            raise ValueError('Invalid stratum or first direct action')
        picks = dict(previous=previous, selected=selected)
        for actions in _array(answers, 2):
            _array(actions)
        rows.append(dict(ba._row(i, size, picks, answers), group=group))
        if events:
            for vote in _array(votes, 2):
                _array(vote, 2)
            prediction, votes = ba._probe(events, [k, votes])
            probes.append((prediction, votes, events[k]['prior_status']))
        elif k is not None or votes is not None:
            raise ValueError('Orphan event probe')
        if links:
            primary.append(_link_probe(links, m, relation))
        elif m is not None or relation is not None:
            raise ValueError('Orphan relation probe')
    if (Counter(r['group'] for r in rows) != dict(enumerate((48, 48, 48, 36)))
            or len(probes) != 157 or len(primary) != 26):
        raise ValueError('Unexpected strata or probes')
    for packed, reading in zip(_array(extra['rows'], 7), _array(ratings['extra']), strict=True):
        i, size, events, links, m = _array(packed, 5)
        j, relation = _array(reading, 2)
        _game(i, j, size, used)
        events, links = unpack(events, links)
        _evidence(events, links, size)
        supplement.append(_link_probe(links, m, relation))
    return rows, probes, primary, supplement, origin


def samples(archive=None):
    """Return a fresh set of first-action references for comparisons on the same games."""
    return _panel(archive)[0]


def _relations(probes, games):
    # Rows are the paired references, columns are the predicted relation.
    cells = {label: Counter() for label in (*KINDS.values(), 'N')}
    for predicted, (a, b) in probes:
        if a == b and a != '?':
            cells[a][predicted] += 1
    known = sum(c.total() for c in cells.values())
    exact = sum(c[k] for k, c in cells.items())
    return dict(games=games, probes=len(probes), coverage=ba.prior._ratio(len(probes), games),
                known=known, unresolved=len(probes)-known, exact=exact, precision=ba.prior._ratio(exact, known),
                confusion=cells)


def _calibration(probes):
    """Both Brier scores use the same resolved, unchanged 3.30 candidates."""
    model = calibration.build()
    yes = sum(g['yes'] for g in model['groups'].values())
    base = calibration._rate(yes, model['known'])
    groups = {s: dict(probability=g['probability'], eligible=0, unresolved=0, yes=0, no=0)
              for s, g in model['groups'].items()}
    missing = changed = missing_known = changed_known = unresolved = eligible = accepted = 0
    losses, baseline = [], []
    for (_, status), (a, b), old in probes:
        known = a[1] == b[1] and a[1] != '?'
        unresolved += not known
        if old is None:
            missing += 1
            missing_known += known
        elif ba.STATES[old] != status:
            changed += 1
            changed_known += known
        else:
            eligible += 1
            groups[old]['eligible'] += 1
            estimate = calibration.apply(model, old)
            accepted += estimate['accepted']
            if not known:
                groups[old]['unresolved'] += 1
                continue
            groups[old]['yes' if a[1] == 'Y' else 'no'] += 1
            if estimate['probability'] is not None:
                y = int(a[1] == 'Y')
                losses.append((estimate['probability']-y)**2)
                baseline.append((base-y)**2)
    n, resolved = len(losses), len(probes)-unresolved
    return dict(probes=len(probes), known=resolved, unresolved=unresolved, groups=groups,
                missing=missing, missing_known=missing_known, changed=changed, changed_known=changed_known,
                eligible=eligible, accepted=accepted, scored=n, scored_fraction=ba.prior._ratio(n, resolved),
                base_probability=base, brier=ba.prior._ratio(fsum(losses), n),
                global_brier=ba.prior._ratio(fsum(baseline), n))


def run(archive=None, draws=5000):
    rows, probes, primary, supplement, origin = _panel(archive)
    overall = ba.summarize(rows, METHODS)
    paired = ba.prior.paired(rows, 'selected', 'previous', draws, seed=331)
    selected, previous = (overall['methods'][k] for k in ('selected', 'previous'))
    relations = _relations(primary, len(rows))
    gates = dict(support=overall['positives'] >= 50 and overall['negatives'] >= 25,
                 precision=(selected['precision'] or 0.) >= .8, gain=bool(paired['ci95'] and paired['ci95'][0] > 0),
                 negatives=selected['false_on_negative'] <= previous['false_on_negative'],
                 relation_support=relations['known'] >= 25, relation_precision=(relations['precision'] or 0.) >= .8)
    votes = [(p, v) for p, v, _ in probes]

    def attribution(axis):
        stats = ba.attribution(votes, axis)
        decided = stats['known'] - stats['abstentions']
        return dict(stats, probes=len(votes), coverage=len(votes)/len(rows),
                    decision_coverage=ba.prior._ratio(decided, stats['known']))

    return dict(overall=overall, paired=paired, provenance=origin, gates=gates,
                strata=[ba.summarize([r for r in rows if r['group'] == g], METHODS) for g in range(4)],
                subjects=attribution(0), operability=attribution(1), calibration=_calibration(probes),
                relations=relations, supplement=_relations(supplement, len(supplement)),
                reference='paired AI', human_verified=False, production_enabled=False)
