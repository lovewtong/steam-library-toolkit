"""Replay the P3-8.9 draw independently of page availability and reviewer labels."""
import hashlib
import json

if __package__:
    from . import benchmark_actions as previous
else:
    import benchmark_actions as previous


core = previous.core
FIXTURE = previous.FIXTURE.with_name('classification-ablation.json')
# Window ID = 1000 * query number + page offset. Order decides first occurrence.
STRATA = {
    'narrative': (1000, 1100, 1200, 2000, 3000),
    'combat': (4000, 4100, 5000, 6000),
    'rpg': (7000, 7100, 8000, 9000, 9100, 9200),
}
WINDOWS = {start: group for group, starts in STRATA.items() for start in starts}


def _check(condition):
    if not condition:
        raise ValueError('Invalid ablation sample')


def _matches(group, tags):
    categories = {hit['category'] for hit in core.tag_preview.match_tags(tags)}
    if group == 'rpg':
        return 'RPG' in categories and not categories.isdisjoint(previous.prior.STRATA['combat'][1])
    return previous.prior.STRATA[group][1] <= categories


def draw(windows, excluded):
    """Apply exclusions before tag filters and rank each group across all its windows."""
    _check(isinstance(windows, dict) and set(windows) == set(map(str, WINDOWS)))
    seen, selected = set(excluded), []
    for group, starts in STRATA.items():
        candidates = []
        for start in starts:
            entries = windows[str(start)]
            _check(isinstance(entries, list) and len(entries) <= 100)
            for item in entries:
                _check(isinstance(item, list) and len(item) == 2)
                aid, tags = item
                _check(previous._valid_id(aid) and isinstance(tags, list) and len(tags) <= 5
                       and all(map(previous._valid_id, tags)) and len(tags) == len(set(tags)))
                if aid not in seen:
                    seen.add(aid)
                    if _matches(group, tags):
                        candidates.append((group, start, aid))
        candidates.sort(key=lambda entry: hashlib.sha256(f'slt-p3-8.9-v1:{entry[2]}'.encode()).digest())
        selected.extend(candidates[:36])
    return selected


def verify(row):
    try:
        _check(isinstance(row, dict) and type(row['window']) is int and row['window'] in WINDOWS
               and WINDOWS[row['window']] == row['group'] and previous._valid_id(row['appid']))
        if row['state'] != 'available':
            _check(row['state'] in previous.MISSING and set(row) == {'appid', 'group', 'window', 'state'})
            return
        core._verify_row({k: v for k, v in row.items() if k not in ('roles', 'evidence')})
        previous.prior.gameplay_roles.validate(row['roles'])
        previous.action_evidence.validate(row['evidence'])
    except (TypeError, KeyError) as exc:
        raise ValueError('Malformed ablation record') from exc


def prepare():
    dev87, dev88, source = previous._prepare()
    _check(source['fixture_sha256'] == '6bacca7f35dff3140c6672a2dd0d0521959227d69d5d52eb075d4d8bbec49409')
    # Exclude complete frames, not just the sampled or scored games.
    excluded = previous.prior._excluded()
    for path in (previous.prior.FIXTURE, previous.FIXTURE):
        past = json.loads(path.read_bytes(), object_pairs_hook=core.calibration.unique_object)
        excluded.update(aid for entries in past['windows'].values() for aid, _ in entries)
    _check(len(excluded) == 5202)
    raw = FIXTURE.read_bytes().replace(b'\r\n', b'\n')
    data = json.loads(raw, object_pairs_hook=core.calibration.unique_object)
    _check(isinstance(data, dict) and set(data) == {'windows', 'rows'} and isinstance(data['rows'], list))
    for row in data['rows']:
        verify(row)
    actual = [(row['group'], row['window'], row['appid']) for row in data['rows']]
    _check(len(actual) == 36 * len(STRATA) and actual == draw(data['windows'], excluded))
    # These frozen detail pages agreed with the first search result, including
    # order. A reordered copy would silently change the rank-based policies.
    for row in data['rows']:
        if row['state'] == 'available':
            window = data['windows'][str(row['window'])]
            first_tags = next(tags for aid, tags in window if aid == row['appid'])
            _check(row['tags'] == first_tags)
    return dev87, dev88, data['rows'], {'fixture_sha256': hashlib.sha256(raw).hexdigest(),
                                       'excluded_ids': len(excluded), 'previous_sha256': source['fixture_sha256']}
