"""Freeze the English review sample independently of ratings and offline model rankings."""
import hashlib

if __package__:
    from . import benchmark_candidates as prior, review_consensus as review, rpg_pairs
else:
    import benchmark_candidates as prior
    import review_consensus as review
    import rpg_pairs


BATCHES = ('tag-holdout', 'fusion', 'calibration', 'core-gameplay', 'gameplay-roles',
           'bilingual-actions', 'ablation', 'puzzle', 'overlap', 'activity', 'rpg-pairs',
           'player-tasks', 'candidates')
TRIALS = ('baseline_brief', 'baseline_short_first', 'grouped_brief', 'grouped_short_first',
          'extended_brief', 'extended_short_first')
PROBE = prior.PROBE.with_name('classification-review-probe.json')
REVIEW = prior.PROBE.with_name('classification-review-ratings.json')
RANKS = prior.PROBE.with_name('classification-review-ranks.json')
RANKS_SHA256 = '30a994d7d03664fdb48cb26f6b902b62e1f308ba78b0b38d62212b7e12283167'
FEATURES_SHA256 = '7c57418e6f435421630812d035cb4716b1fb42706ce3829a1e8a0aff68e61ec9'


def draw():
    """First observation wins, even if a later window contains more appealing tags."""
    pool, seen = {}, set()
    for batch in BATCHES:
        data, _ = prior.sample._read(PROBE.with_name(f'classification-{batch}.json'))
        seen.update(row['appid'] for row in data['rows'])
        if batch in ('tag-holdout', 'candidates'):
            continue
        for window, items in data['windows'].items():
            for aid, tags in items:
                pool.setdefault(aid, (int(window), tags))

    def key(aid):
        return hashlib.sha256(f'id2-recheck-v1:{aid}'.encode('ascii')).digest()

    selected = []
    for name in ('action_rpg', 'shooter_rpg'):
        eligible = [i for i, (_, tags) in pool.items()
                    if i not in seen and rpg_pairs.pair(tags) == name]
        if len(eligible) < 20:
            raise ValueError('Incomplete review draw')
        for i in sorted(eligible, key=key)[:20]:
            window, tags = pool[i]
            selected.append((name, window, i, tags))
    return selected


def probe():
    data, digest = prior.sample._read(PROBE)
    if (digest != FEATURES_SHA256 or set(data) != {'rows', 'related'}
            or not isinstance(data['rows'], list) or not isinstance(data['related'], list)):
        raise ValueError('Unexpected review sample')
    rows = data['rows']
    for row, expected in zip(rows, draw(), strict=True):
        prior.sample.verify(row, expected)
    related = data['related']
    ids = {r['appid'] for r in rows}
    if not all(type(i) is int and i in ids for i in related) or len(set(related)) != len(related):
        raise ValueError('Invalid family exclusions')
    return rows, digest, set(related)


def rankings(rows, trial):
    data, digest = prior.sample._read(RANKS)
    if (digest != RANKS_SHA256 or set(data) != {'rows', 'trials'} or data['trials'] != list(TRIALS)
            or not isinstance(data['rows'], list) or trial not in TRIALS):
        raise ValueError('Unexpected review rankings')
    result = {}
    for row, item in zip(rows, data['rows'], strict=True):
        aid = row['appid']
        if (not isinstance(item, list) or len(item) != len(TRIALS) + 1 or type(item[0]) is not int
                or item[0] != aid or aid in result):
            raise ValueError('Unexpected sample order or identity')
        for ranks in item[1:]:
            if not isinstance(ranks, list) or len(ranks) != 3:
                raise ValueError('Incomplete model rankings')
            for code in ranks:
                review.decode(code)
        result[aid] = dict(zip(('lex', 'fp', 'q8'), item[1 + TRIALS.index(trial)], strict=True))
    return result
