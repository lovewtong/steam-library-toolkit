"""Replay player-task evidence without titles, account data or store requests."""
import hashlib

if __package__:
    from . import player_tasks, rpg_sample as prior
else:
    import player_tasks
    import rpg_sample as prior


_read = prior.prior._read
HISTORY = prior.PROBE.with_name('classification-player-history.json')
PROBE = prior.PROBE.with_name('classification-player-tasks.json')
REVIEW = prior.PROBE.with_name('classification-player-review.json')
SOURCE = '94e6a7d19ba70c72c4af7d556a4d73965971cc49085bbd7ac500ca8286b6276e'
EXCLUDED = 'c8f1f7581b5c77b1cff4898ef7d06c132aadc5388e039dcc8f65441fa1d86489'
# Actual windows fetched (second tag, first offset, pages). The 1743
# query exhausted its results on the first of two planned pages.
QUERIES = (
    (1646, 600, 4), (4158, 200, 2), (5379, 200, 2), (5395, 200, 2), (1625, 200, 2), (1743, 0, 1),
    (1774, 600, 2), (1663, 200, 3), (3814, 200, 2), (4637, 200, 3), (4255, 0, 3), (5547, 0, 2),
    (620519, 0, 1), (1199779, 0, 1), (1023537, 0, 1), (56690, 0, 1),
)
WINDOWS = tuple(1000 * n + offset + 100 * page for n, (_, offset, pages) in enumerate(QUERIES, 1)
                for page in range(pages))


def _check(condition):
    if not condition:
        raise ValueError('Invalid player task sample')


def excluded():
    previous, digest = _read(prior.PROBE)
    _check(digest == SOURCE)
    ids = prior.excluded()
    ids.update(i for page in previous['windows'].values() for i, _ in page)
    raw = ','.join(map(str, sorted(ids))).encode('ascii')
    _check(len(ids) == 12411 and hashlib.sha256(raw).hexdigest() == EXCLUDED)
    return ids


def draw(windows):
    return prior.draw(windows, excluded(), starts=WINDOWS, seed='slt-p3-8.14-v1')


def verify(row, expected):
    _check(isinstance(row, dict))
    if row.get('state') != 'available':
        prior.verify(row, expected)
        return
    _check('player' in row)
    prior.verify({k: v for k, v in row.items() if k != 'player'}, expected)
    player_tasks.validate(row['player'], row['evidence'])


def probe():
    data, digest = _read(PROBE)
    _check(set(data) == {'windows', 'rows'} and isinstance(data['rows'], list))
    selected, audit = draw(data['windows'])
    for row, expected in zip(data['rows'], selected, strict=True):
        verify(row, expected)
    return data['rows'], digest, audit


def development():
    """Only attach new cues to existing rows. Validate source hashes and AppID order."""
    data, digest = _read(HISTORY)
    dev, old = prior.prior.development()
    previous, activity = prior.prior.probe()
    pairs, rpg, _ = prior.probe()
    _check(set(data) == {'sources', 'records'} and data['sources'] == [old, activity, rpg]
           and rpg == SOURCE and isinstance(data['records'], list))
    groups = {k: [row for row in rows if row['state'] == 'available' and prior.model.pair(row['tags'])]
              for k, rows in {**dev, 'p3812': previous, 'p3813': pairs}.items()}
    result = {name: [] for name in groups}
    rows = ((name, row) for name, group in groups.items() for row in group)
    for (name, row), item in zip(rows, data['records'], strict=True):
        _check(isinstance(item, list) and len(item) == 2 and type(item[0]) is int and item[0] == row['appid'])
        player_tasks.validate(item[1], row['evidence'])
        result[name].append(dict(row, player=item[1]))
    return result, digest
