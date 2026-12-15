"""Replay three development sets and a separate, singly reviewed public probe."""
import hashlib
import json

if __package__:
    from . import activity_evidence, benchmark_overlap as previous
else:
    import activity_evidence
    import benchmark_overlap as previous


sample = previous.sample
core = previous.prior.core
HISTORY = sample.FIXTURE.with_name('classification-activity-history.json')
PROBE = sample.FIXTURE.with_name('classification-activity.json')
RATINGS = sample.FIXTURE.with_name('classification-activity-review.json')
OVERLAP_SHA256 = '55f69bc3bbdd7e05e99332f56ef1c4d9e9f75deea157c40da706c440bf7d1959'
EXCLUDED_SHA256 = '23c22eb2a91c2ee8046a95f93f8149d3c4566913fb174690b11ab1165d050dfd'


def _check(condition):
    if not condition:
        raise ValueError('Invalid activity sample')


def _read(path):
    raw = path.read_bytes().replace(b'\r\n', b'\n')
    obj = json.loads(raw, object_pairs_hook=core.calibration.unique_object)
    _check(isinstance(obj, dict))
    return obj, hashlib.sha256(raw).hexdigest()


def development():
    """Attach only fresh evidence. No primary or secondary ratings can be replaced."""
    extra, digest = _read(HISTORY)
    prior = previous.prior
    ablation, supplement = prior.development()
    puzzle, pmeta = prior.sample.read()
    overlap, ometa = sample.read()
    sources = {
        'p389': (ablation, [_read(prior.sample.previous.sample.FIXTURE)[1], supplement]),
        'p3810': (puzzle, [pmeta['fixture_sha256']]),
        'p3811': (overlap, [ometa['fixture_sha256']]),
    }
    _check(set(extra) == set(sources))
    result = {}
    for name, (rows, hashes) in sources.items():
        data = extra[name]
        _check(isinstance(data, dict) and set(data) == {'sources', 'records'}
               and data['sources'] == hashes and isinstance(data['records'], list))
        available = [r for r in rows if r['state'] == 'available']
        cues = {}
        for row, pair in zip(available, data['records'], strict=True):
            _check(isinstance(pair, list) and len(pair) == 2 and type(pair[0]) is int and pair[0] == row['appid'])
            activity_evidence.validate(pair[1], row['evidence'])
            cues[row['appid']] = pair[1]
        result[name] = [dict(r, activity=cues[r['appid']]) if r['appid'] in cues else r for r in rows]
    return result, digest


def excluded():
    old, digest = _read(sample.FIXTURE)
    _check(digest == OVERLAP_SHA256)
    ids = sample.excluded()
    ids.update(aid for page in old['windows'].values() for aid, _ in page)
    raw = ','.join(map(str, sorted(ids))).encode('ascii')
    _check(len(ids) == 10621 and hashlib.sha256(raw).hexdigest() == EXCLUDED_SHA256)
    return ids


def draw(windows, ids):
    # Same tag pairs, first-seen policy and SHA order as P3-8.11.
    # The new search sorts by review count. Do not backfill small strata.
    ranked = sample.draw(windows, ids)
    return [item for name in sample.STRATA for item in [x for x in ranked if x[0] == name][:12]]


def probe():
    data, digest = _read(PROBE)
    _check(set(data) == {'windows', 'rows'} and isinstance(data['rows'], list))
    windows = data['windows']
    expected = draw(windows, excluded())
    _check({g for g, _, _ in expected} == set(sample.STRATA))
    for row, (group, start, aid) in zip(data['rows'], expected, strict=True):
        _check(isinstance(row, dict) and (row.get('group'), row.get('window'), row.get('appid')) == (group, start, aid)
               and not {'labels', 'secondary'} & row.keys())
        if row.get('state') == 'available':
            _check('activity' in row)
            # Reuse the old feature schema. Unknown labels are only placeholders
            # here, never treated as two ratings or added to a prediction row.
            features = {k: v for k, v in row.items() if k != 'activity'}
            sample.verify(dict(features, labels=[None, None], secondary=[None, None]))
            activity_evidence.validate(row['activity'], row['evidence'])
            _check(row['tags'] == next(tags for i, tags in windows[str(start)] if i == aid))
        else:
            sample.verify(row)
    return data['rows'], digest


def single_review(rows, source, *, path=None):
    data, digest = _read(RATINGS if path is None else path)
    _check(set(data) == {'source_sha256', 'ratings'} and data['source_sha256'] == source
           and isinstance(data['ratings'], list))
    ids = [r['appid'] for r in rows if r['state'] == 'available']
    labels = set(core.MAIN_TO_PRIMARY) - {'其他'}
    result = {}
    for aid, item in zip(ids, data['ratings'], strict=True):
        _check(isinstance(item, list) and len(item) == 3 and type(item[0]) is int and item[0] == aid)
        _, primary, secondary = item
        _check(all(v is None or (isinstance(v, str) and v in labels) for v in (primary, secondary))
               and (secondary is None or primary and primary != secondary))
        result[aid] = (primary, secondary)
    return result, digest
