"""Replay the two RPG strata using actual ranked gameplay tags before consulting details."""
import hashlib

if __package__:
    from . import action_evidence, benchmark_actions, gameplay_roles, puzzle_objectives
    from . import rpg_pairs as model
else:
    import action_evidence
    import benchmark_actions
    import gameplay_roles
    import puzzle_objectives
    import rpg_pairs as model


prior = model.baseline.sample
PROBE = prior.PROBE.with_name('classification-rpg-pairs.json')
REVIEW = prior.PROBE.with_name('classification-rpg-pairs-review.json')
SOURCE = '51578503ed67d31eef6a916d53bd292218819a873432a3d4744dd8758cbacae8'
EXCLUDED = 'ef489d23adcb09e9351debb92c8f03f2a66966b3b975b62e59d9dc9ee1af75f0'
# Each query combines tag 4231 with (second tag, initial offset, pages of 100).
# The tag used to find the item may be outside the observed top five.
QUERIES = (
    (1646, 300, 3), (1628, 300, 1), (4158, 0, 2), (5379, 0, 2), (1625, 0, 2), (5395, 0, 2),
    (1774, 300, 3), (1663, 0, 2), (3814, 0, 2), (4637, 0, 2), (353880, 0, 2), (4758, 0, 2),
)
WINDOWS = tuple(1000 * n + offset + 100 * page for n, (_, offset, pages) in enumerate(QUERIES, 1)
                for page in range(pages))
PER_PAIR = 20


def _check(condition):
    if not condition:
        raise ValueError('Invalid RPG pair sample')


def excluded():
    data, digest = prior._read(prior.PROBE)
    _check(digest == SOURCE)
    ids = prior.excluded()
    ids.update(i for entries in data['windows'].values() for i, _ in entries)
    raw = ','.join(map(str, sorted(ids))).encode('ascii')
    _check(len(ids) == 11415 and hashlib.sha256(raw).hexdigest() == EXCLUDED)
    return ids


def draw(windows, excluded_ids, *, starts=WINDOWS, seed='slt-p3-8.13-v1'):
    _check(isinstance(windows, dict) and set(windows) == set(map(str, starts)))
    valid = benchmark_actions._valid_id
    seen = set()
    eligible = {key: [] for key in model.PAIRS}
    count = 0
    for start in starts:
        rows = windows[str(start)]
        _check(isinstance(rows, list) and len(rows) <= 100)
        for entry in rows:
            _check(isinstance(entry, list) and len(entry) == 2)
            aid, tags = entry
            _check(valid(aid) and isinstance(tags, list) and len(tags) <= 5
                   and all(map(valid, tags)) and len(set(tags)) == len(tags))
            count += 1
            if aid in seen:
                continue
            seen.add(aid)
            if aid in excluded_ids:
                continue
            group = model.pair(tags)
            if group:
                eligible[group].append((group, start, aid, tags))
    selected = []
    for pool in eligible.values():
        pool.sort(key=lambda r: hashlib.sha256(f'{seed}:{r[2]}'.encode()).digest())
        selected.extend(pool[:PER_PAIR])
    return selected, {
        'windows': len(windows), 'records': count, 'distinct': len(seen),
        'history': len(excluded_ids), 'unseen': len(seen - excluded_ids),
        'eligible': {name: len(pool) for name, pool in eligible.items()},
    }


def verify(row, expected):
    group, window, aid, tags = expected
    _check(isinstance(row, dict) and row.get('group') == group and type(row.get('window')) is int
           and row['window'] == window and type(row.get('appid')) is int and row['appid'] == aid)
    if row.get('state') != 'available':
        _check(set(row) == {'appid', 'group', 'window', 'state'}
               and row['state'] in benchmark_actions.MISSING)
        return
    _check(set(row) == {'appid', 'window', 'state', 'group', 'actions', *model.baseline.FEATURES}
           and row['tags'] == tags and model.pair(tags) == group)
    # Validate the existing feature schemas. The single rating is stored
    # elsewhere and must never be replicated as two independent readings.
    base = {k: row[k] for k in ('appid', 'window', 'state', 'group', 'genres', 'tags', 'hits', 'actions')}
    prior.core._verify_row(dict(base, labels=[None, None], secondary=[None, None]))
    gameplay_roles.validate(row['roles'])
    action_evidence.validate(row['evidence'])
    puzzle_objectives.validate(row['puzzle'], row['evidence'])
    prior.activity_evidence.validate(row['activity'], row['evidence'])


def probe():
    data, digest = prior._read(PROBE)
    _check(set(data) == {'windows', 'rows'} and isinstance(data['rows'], list))
    selected, audit = draw(data['windows'], excluded())
    _check(all(n >= PER_PAIR for n in audit['eligible'].values()))
    for row, expected in zip(data['rows'], selected, strict=True):
        verify(row, expected)
    return data['rows'], digest, audit
