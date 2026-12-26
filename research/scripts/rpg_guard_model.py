"""Offline comparisons for RPG departures. No library reads, suggestions or writes."""
import hashlib
from math import isfinite

if __package__:
    from . import benchmark_priority as prior, rpg_guard
else:
    import benchmark_priority as prior
    import rpg_guard


MODES = ('profile', 'combined')
POLICIES = ('retain', 'baseline', 'threshold', 'evidence')


def fit_cutoffs():
    """Use only out-of-fold RPG scores from the original development panel."""
    data = []
    for i, tags, signals, ranks, y in prior._read('train'):
        key = hashlib.sha256(f'id2-36-fold-v1:{i}'.encode('ascii')).digest()
        data.append((key, prior.model.features(tags, signals, ranks)[1], y))
    if len({x[0] for x in data}) != len(data):
        raise ValueError('Duplicate training identity')
    data.sort(key=lambda item: item[0])
    scores = {name: [] for name in MODES}
    for fold in range(5):
        train = [(x, y) for j, (_, x, y) in enumerate(data) if j % 5 != fold]
        held = [x for j, (_, x, y) in enumerate(data) if j % 5 == fold and y == -1]
        for name in MODES:
            params = prior.model.ridge(train, prior.model.TRIALS[name])
            scores[name].extend(prior.model.score(x, params)[0] for x in held)
    # The discrete upper reference point is a heuristic under shift, not a risk guarantee.
    n = len(scores['combined'])
    k = (9 * (n + 1) + 9) // 10
    if k > n:
        raise ValueError('Insufficient reference RPG scores')
    return {name: round(sorted(scores[name])[k - 1], 10) for name in MODES}


def decide(trial, signals, current, mode, cutoff, *, protected=False):
    """Contrast four hypothetical labels. A deferred row keeps its existing label."""
    if (mode not in MODES or mode not in trial['scores'] or type(protected) is not bool
            or current not in (*prior.model.review.CATEGORIES, '-')
            or type(cutoff) not in (float, int) or not isfinite(cutoff) or cutoff < 0):
        raise ValueError('Invalid decision settings')
    partner, rpg = trial['pair']
    predicted = trial['trials'][mode]
    score = trial['scores'][mode]
    if (rpg != 'R' or predicted not in trial['pair'] or type(score) not in (float, int)
            or not isfinite(score)):
        raise ValueError('Invalid pair prediction')
    check = rpg_guard.screen(signals, partner, score, cutoff)
    labels = dict.fromkeys(POLICIES, current)
    if protected or trial['protected']:
        reason = 'protected'
    elif current not in trial['pair']:
        reason = 'outside_pair'
    elif current == predicted:
        reason = 'agrees'
    elif current != 'R':
        reason = 'toward_rpg'
        for key in ('baseline', 'threshold', 'evidence'):
            labels[key] = predicted
    else:
        labels['baseline'] = predicted
        if score > cutoff:
            labels['threshold'] = predicted
        if check == 'activity_supported':
            labels['evidence'] = predicted
        reason = check
    return {'labels': labels, 'reason': reason, 'margin': score, 'cutoff': cutoff, 'suggestion': None}


def extract(record):
    result = rpg_guard.evidence(record)
    return {k: result[k] for k in ('active', 'mixed')}


def inspect_local(entry):
    """For unseen games require a current category and use no precomputed rankings."""
    if not isinstance(entry, dict) or not {'current', 'tags'} <= entry.keys():
        raise ValueError('Supply a current class and five tags')
    body = {k: v for k, v in entry.items() if k not in ('current', 'tags', 'protected')}
    signals = rpg_guard.evidence(body)
    trial = prior.inspect_local(dict(body, tags=entry['tags']))
    result = decide(trial, {k: signals[k] for k in ('active', 'mixed')}, entry['current'],
                    'profile', fit_cutoffs()['profile'], protected=entry.get('protected', False))
    return dict(result, mode='profile', cues=signals, contributions=trial['contributions']['profile'])
