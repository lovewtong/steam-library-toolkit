"""Reproduce the P3-8.10 draw before consulting page states, evidence or ratings."""
from collections import Counter
import hashlib
import json

if __package__:
    from . import benchmark_ablation as previous, puzzle_objectives
else:
    import benchmark_ablation as previous
    import puzzle_objectives


core = previous.core
actions = previous.sample.previous
FIXTURE = previous.sample.FIXTURE.with_name('classification-puzzle.json')
# Every query has a first page and up to three consecutive follow-up pages.
STRATA = {
    group: tuple(1000 * q + offset for q in queries for offset in (0, 100, 200, 300))
    for group, queries in (('narrative', range(1, 7)), ('majority', range(7, 13)))
}
WINDOWS = {start: group for group, starts in STRATA.items() for start in starts}


def _check(condition):
    if not condition:
        raise ValueError('Invalid puzzle sample')


def excluded():
    """Reserve every ID seen in earlier search results, including unsampled games."""
    ids = actions.prior._excluded()
    for path, digest in (
        (actions.prior.FIXTURE, '52fdf751d738c172fc1a7b5afce11259a91ec631f393ac8f8b4d5075a0380a25'),
        (actions.FIXTURE, '6bacca7f35dff3140c6672a2dd0d0521959227d69d5d52eb075d4d8bbec49409'),
        (previous.sample.FIXTURE, 'b2d3b4734af3e7791deb659d19acff37e6af0a847ef67eb2d66d80afcf8ae106'),
    ):
        raw = path.read_bytes().replace(b'\r\n', b'\n')
        _check(hashlib.sha256(raw).hexdigest() == digest)
        past = json.loads(raw, object_pairs_hook=core.calibration.unique_object)
        ids.update(aid for entries in past['windows'].values() for aid, _ in entries)
    _check(len(ids) == 6053)
    return ids


def _matches(group, tags):
    hits = core.tag_preview.match_tags(tags)
    counts = Counter(hit['category'] for hit in hits)
    if group == 'narrative':
        return actions.prior.STRATA['narrative'][1] <= counts.keys()
    return (len(counts) >= 2 and 2 * max(counts.values()) > len(hits)
            and not {'射击', 'RPG', '动作/冒险'}.isdisjoint(counts))


def draw(windows, excluded):
    """First occurrence wins across both groups, even if its tags fail the filter."""
    _check(isinstance(windows, dict) and set(windows) <= set(map(str, WINDOWS)))
    seen, selected = set(excluded), []
    for group, starts in STRATA.items():
        candidates = []
        for start in starts:
            if start % 1000:
                if str(start) not in windows:
                    continue
                _check(windows.get(str(start - 100)))
            entries = windows.get(str(start))
            _check(isinstance(entries, list) and len(entries) <= 100)
            for item in entries:
                _check(isinstance(item, list) and len(item) == 2)
                aid, tags = item
                _check(actions._valid_id(aid) and isinstance(tags, list) and len(tags) <= 5
                       and all(map(actions._valid_id, tags)) and len(tags) == len(set(tags)))
                if aid in seen:
                    continue
                seen.add(aid)
                if _matches(group, tags):
                    candidates.append((group, start, aid))
        candidates.sort(key=lambda row: hashlib.sha256(f'slt-p3-8.10-v1:{row[2]}'.encode()).digest())
        selected.extend(candidates[:48])
    return selected


def verify(row):
    try:
        _check(isinstance(row, dict) and type(row['window']) is int and row['window'] in WINDOWS
               and row['group'] == WINDOWS[row['window']] and actions._valid_id(row['appid']))
        if row['state'] != 'available':
            _check(row['state'] in actions.MISSING and set(row) == {'appid', 'group', 'window', 'state'})
            return
        core._verify_row({k: v for k, v in row.items() if k not in ('roles', 'evidence', 'puzzle')})
        actions.prior.gameplay_roles.validate(row['roles'])
        actions.action_evidence.validate(row['evidence'])
        puzzle_objectives.validate(row['puzzle'], row['evidence'])
    except (KeyError, TypeError) as exc:
        raise ValueError('Malformed puzzle record') from exc


def read():
    _check(core.descriptions.RULE_VERSION == 'description-v3'
           and core.tag_preview.RULE_VERSION == 'tag-preview-v2' and core.tag_preview.TOP == 5)
    raw = FIXTURE.read_bytes().replace(b'\r\n', b'\n')
    data = json.loads(raw, object_pairs_hook=core.calibration.unique_object)
    _check(isinstance(data, dict) and set(data) == {'windows', 'rows'} and isinstance(data['rows'], list))
    windows, rows = data['windows'], data['rows']
    ids = excluded()
    expected = draw(windows, ids)
    _check({group for group, _, _ in expected} == set(STRATA) and len(rows) == len(expected))
    for row, (group, start, aid) in zip(rows, expected, strict=True):
        verify(row)
        _check((row['group'], row['window'], row['appid']) == (group, start, aid))
        if row['state'] == 'available':
            first_tags = next(tags for appid, tags in windows[str(start)] if appid == aid)
            _check(row['tags'] == first_tags)
    return rows, {'fixture_sha256': hashlib.sha256(raw).hexdigest(), 'excluded_ids': len(ids)}
