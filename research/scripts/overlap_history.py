"""Freeze the AppIDs seen through P3-8.10 for offline sampling only."""
import hashlib
import json
from pathlib import Path

if __package__:
    from . import puzzle_sample
else:
    import puzzle_sample


REVIEW_FIXTURES = Path(__file__).resolve().parents[2] / 'tests' / 'fixtures'
_PUZZLE_SHA256 = '06ef0731c080fec5e3114648a426953634b1ff58d0f5a9e5778f94e587c3111e'
_REVIEWS = {
    'batch-01': 6, 'batch-02': 155, 'family-references': 2, 'r1': 31,
    'p1-supplement': 2, 'p2': 117, 'p3-high': 16, 'p3-medium-conflicts': 88,
}
_REVIEW_SHA256 = '75bbbf52edd701b7ffd49d8b5fa9bb9cb38809385b1c0d7496b6da173565f9eb'
EXCLUDED_SHA256 = '5c11f86955e268f1c69e4aabc2a1ddc3efcac90ad0570a397c9cd8d600ab1e6d'


def _digest(ids):
    return hashlib.sha256(','.join(map(str, sorted(ids))).encode('ascii')).hexdigest()


def _review_ids():
    # At ab261f0 all 410 built-in classification_overrides.json app keys were
    # among these 415 IDs. Never let later corrections or local rules alter a draw.
    reviewed = set()
    for name, count in _REVIEWS.items():
        path = REVIEW_FIXTURES / f'classification-{name}.json'
        data = json.loads(path.read_bytes(), object_pairs_hook=puzzle_sample.core.calibration.unique_object)
        rows = data.get('samples') if isinstance(data, dict) else None
        if (not isinstance(rows, list) or len(rows) != count
                or not all(isinstance(row, dict) and puzzle_sample.actions._valid_id(row.get('appid'))
                           for row in rows)):
            raise ValueError(f'Invalid historical AppIDs in {path.name}')
        ids = {row['appid'] for row in rows}
        if len(ids) != count:
            raise ValueError(f'Duplicate historical AppIDs in {path.name}')
        reviewed.update(ids)
    if _digest(reviewed) != _REVIEW_SHA256:
        raise ValueError('Historical review membership changed')
    return reviewed


def excluded():
    """Reserve whole search windows, including unselected and unavailable games."""
    prior = puzzle_sample.excluded()
    puzzle, digest = puzzle_sample.core.calibration._read(puzzle_sample.FIXTURE)
    if digest != _PUZZLE_SHA256:
        raise ValueError('Historical puzzle fixture changed')
    ids = prior.union(aid for entries in puzzle['windows'].values() for aid, _ in entries)
    ids.update(_review_ids())
    if len(ids) != 8666 or _digest(ids) != EXCLUDED_SHA256:
        raise ValueError('Historical exclusion membership changed')
    return ids
