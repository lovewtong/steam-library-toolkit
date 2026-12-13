"""Replay the P3-8.11 draw from ranked search tags before looking at details or labels."""
from collections import Counter
import hashlib
import json

if __package__:
    from . import puzzle_sample
else:
    import puzzle_sample


core = puzzle_sample.core
FIXTURE = puzzle_sample.FIXTURE.with_name('classification-overlap.json')
# Search pairs determine window order. Eligibility uses the observed top five,
# which need not contain both of the tags used to find the game.
QUERIES = (
    ('platform', 5537, 1664), ('platform', 5537, 1625), ('platform', 5537, 5379), ('platform', 5537, 3877),
    ('arpg', 4231, 1646), ('arpg', 4231, 3955), ('arpg', 4231, 1774), ('arpg', 4231, 1628),
    ('shooter', 1774, 1625), ('shooter', 1774, 5395), ('shooter', 1774, 1646), ('shooter', 1774, 5379),
)
STRATA = {
    group: tuple(1000 * q + offset for q, (name, _, _) in enumerate(QUERIES, 1)
                 if name == group for offset in (0, 100, 200))
    for group in ('platform', 'arpg', 'shooter')
}
WINDOWS = {start: group for group, starts in STRATA.items() for start in starts}


def _check(condition):
    if not condition:
        raise ValueError('Invalid overlap sample')


def _matches(group, tags):
    counts = Counter(hit['category'] for hit in core.tag_preview.match_tags(tags))
    if group == 'platform':
        return 5537 in tags and counts['动作/冒险'] >= 1
    if group == 'arpg':
        return 4231 in tags and (counts['射击'] >= 1 or counts['动作/冒险'] >= 1)
    return counts['射击'] >= 2 and len(counts) >= 2


def draw(windows, excluded):
    """Reserve first occurrences across all queries, then rank each stratum independently."""
    _check(isinstance(windows, dict) and set(windows) <= set(map(str, WINDOWS)))
    valid_id = puzzle_sample.actions._valid_id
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
                _check(valid_id(aid) and isinstance(tags, list) and len(tags) <= 5
                       and all(map(valid_id, tags)) and len(tags) == len(set(tags)))
                if aid in seen:
                    continue
                seen.add(aid)
                if _matches(group, tags):
                    candidates.append((group, start, aid))
        candidates.sort(key=lambda row: hashlib.sha256(f'slt-p3-8.11-v1:{row[2]}'.encode()).digest())
        selected.extend(candidates[:24])
    return selected


def verify(row):
    """Validate cohort membership here and reuse the full P3-8.10 record schema."""
    _check(isinstance(row, dict) and type(row.get('window')) is int and row['window'] in WINDOWS
           and row.get('group') == WINDOWS[row['window']])
    # P3-8.10 covers all these windows with different group names. Translate
    # just that field on a copy, retaining every other key for strict validation.
    puzzle_sample.verify({**row, 'group': puzzle_sample.WINDOWS[row['window']]})


def excluded():
    if __package__:
        from . import overlap_history
    else:
        import overlap_history
    return overlap_history.excluded()


def read():
    _check(core.descriptions.RULE_VERSION == 'description-v3'
           and core.tag_preview.RULE_VERSION == 'tag-preview-v2' and core.tag_preview.TOP == 5)
    raw = FIXTURE.read_bytes().replace(b'\r\n', b'\n')
    data = json.loads(raw, object_pairs_hook=core.calibration.unique_object)
    _check(isinstance(data, dict) and set(data) == {'windows', 'rows'} and isinstance(data['rows'], list))
    windows, rows = data['windows'], data['rows']
    ids = excluded()
    expected = draw(windows, ids)
    _check(expected and len(rows) == len(expected))
    for row, (group, start, aid) in zip(rows, expected, strict=True):
        verify(row)
        _check((row['group'], row['window'], row['appid']) == (group, start, aid))
        if row['state'] == 'available':
            first_tags = next(tags for appid, tags in windows[str(start)] if appid == aid)
            _check(row['tags'] == first_tags)
    return rows, {'fixture_sha256': hashlib.sha256(raw).hexdigest(), 'excluded_ids': len(ids)}
