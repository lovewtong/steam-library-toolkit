"""Replay a held-out bilingual study of character choices, without store text or weights."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
from random import Random

if __package__:
    from . import benchmark_cross_language as previous, character_choices as choices
else:
    import benchmark_cross_language as previous
    import character_choices as choices


PINS = {
    'sampling': 'ea2677d8a062f429e6cb4e41c6cf314f167f011270a8a8c8355fda9427afcc8b',
    'inputs': 'df69ecabd678c31944f26680d1f975713ac94967be23a3553ce472c3d7859260',
    'ratings': '93df8869ae45817f5b1391777ae10ca1aec60c21151768304a33ca24bb03e474',
}
REPLICATION = {
    'sampling': '7f5cefc3a8a96a9062f97cbee19d7c8186fc1c59b4e1679f5441f21f4bc9d3d4',
    'inputs': '66ac2fe6db65db963d652c636de41e66e5d525132d1b5ef0af30f64ad95e882c',
    'ratings': 'e948112ba5b0203bb1230d14d6239c393e6b3a0cebfcc152878ccd7e03d92589',
}
METHODS = ('baseline', 'roles', 'guarded_union', 'semantic', 'roles_or_semantic', 'unflagged')
LANGS = ('en', 'zh')
SIZES = {'focus': 48, 'near': 24, 'other': 24}
EXCLUSIONS = {'negated', 'non_player', 'object', 'reference', 'boundary'}


def _read(key, replication=False):
    pins = REPLICATION if replication else PINS
    stem = 'replication-' if replication else ''
    path = Path(__file__).resolve().parents[1] / 'tests/fixtures' / f'classification-choice321-{stem}{key}.json'
    data = path.read_bytes().replace(b'\r\n', b'\n')
    if hashlib.sha256(data).hexdigest() != pins[key]:
        raise ValueError('Unexpected choice panel')
    value = json.loads(data)
    if key == 'ratings' and value.get('source') != pins['inputs']:
        raise ValueError('Ratings belong to another panel')
    return value['rows']


def sampling(replication=False):
    """Check all historical IDs reconstructible from the public replay files."""
    old = previous.previous.prior
    sources = old.previous.prior, old.previous.previous, old.previous, old, previous.previous, previous
    seen = old.previous.prior.history.all_ids() | {a[0] for src in sources for a in src._read('sampling')}
    if replication:
        seen.update(i for i, _, _ in _read('sampling'))
    sizes = {'focus': 96, 'near': 24} if replication else SIZES
    counts = {k: Counter() for k in sizes}
    selected = {}
    for i, group, status in _read('sampling', replication):
        if (type(i) is not int or i < 1 or i in seen or group not in sizes
                or status not in ('included', 'zh_short', 'related', 'en_identity')):
            raise ValueError('Invalid or duplicate selection')
        seen.add(i)
        counts[group][status] += 1
        if status == 'included':
            selected[i] = group
    if any(sum(counts[k].values()) != n for k, n in sizes.items()):
        raise ValueError('Wrong stratum size')
    return selected, counts


def _channel(record):
    base, actions, rejected, extended, capped, scores, cautions = record
    if (any(not isinstance(v, list) for v in (base, actions, rejected, extended))
            or set(base) - {'legacy', 'broad', 'span'} or len(base) != len(set(base))
            or (set(actions) | set(extended)) - set(choices.KINDS) or set(rejected) - EXCLUSIONS
            or type(capped) is not bool or (not capped and actions != extended)):
        raise ValueError('Unexpected choice record')
    if (not isinstance(cautions, list) or len(cautions) != len(actions)
            or any(not isinstance(c, list) or set(c) - {'automatic_or_random', 'mixed_target', 'non_character_target'}
                   for c in cautions)):
        raise ValueError('Invalid caution')
    semantic = False
    if scores is not None:
        pos, neg, margin, candidate = scores
        if (any(type(v) not in (int, float) for v in scores[:3])
                or not (-1.00001 <= pos <= 1.00001 and -1.00001 <= neg <= 1.00001)
                or not abs(pos - neg - margin) < 2e-7):
            raise ValueError('Invalid prototype scores')
        # Only the stored bit is authoritative within the rounding interval.
        if type(candidate) is not bool:
            raise ValueError('Missing semantic decision')
        eps = 5.01e-8
        if (candidate and (pos < choices.MIN_SIMILARITY - eps or margin < choices.MIN_MARGIN - eps)
                or not candidate and (pos > choices.MIN_SIMILARITY + eps and margin > choices.MIN_MARGIN + eps)):
            raise ValueError('Inconsistent semantic decision')
        semantic = candidate
    # With old source codes alone we cannot localize a conflict to a phrase.
    # Suppress the fallback across this channel only if any blocked action exists.
    flags = dict(baseline=bool(base), roles=bool(actions),
                 guarded_union=bool(actions or (base and not rejected)), semantic=semantic,
                 roles_or_semantic=bool(actions or semantic), unflagged=any(not item for item in cautions))
    return dict(flags=flags, sources=base, actions=actions, rejected=rejected,
                expanded=extended, truncated=capped, scores=scores, cautions=cautions)


def predict(replication=False):
    selected, _ = sampling(replication)
    rows = {}
    for i, first, second, en, zh in _read('inputs', replication):
        if (type(i) is not int or i in rows or i not in selected
                or first not in LANGS or second not in LANGS):
            raise ValueError('Invalid game or language assignment')
        rows[i] = dict(group=selected[i], readers=[first, second], en=_channel(en), zh=_channel(zh),
                       suggestion=None)
    if set(rows) != set(selected) or any(
            abs(len(rows) - 2 * sum(r['readers'][k] == 'en' for r in rows.values())) > 1 for k in (0, 1)):
        raise ValueError('Incomplete or unbalanced assignment')
    return rows


def assess(rows, replication=False):
    result = {}
    for i, en, zh in _read('ratings', replication):
        if (type(i) is not int or i in result or any(not isinstance(v, str) or len(v) != 2
                                                 or set(v) - set('YN?') for v in (en, zh))):
            raise ValueError('Unexpected review')
        result[i] = dict(en=en, zh=zh)
    if set(result) != set(rows):
        raise ValueError('Incomplete reviews')
    return result


def _vote(mark):
    return {'YY': 'Y', 'NN': 'N'}.get(mark, '?')


def _counts(row, marks, method, languages):
    tp = fp = fn = tn = pending_hits = pending_misses = 0
    for lang in languages:
        flag = row[lang]['flags'][method]
        label = _vote(marks[lang])
        if label == '?':
            pending_hits += flag
            pending_misses += not flag
        elif label == 'Y':
            tp += flag
            fn += not flag
        else:
            fp += flag
            tn += not flag
    return tp, fp, fn, tn, pending_hits, pending_misses


def _stats(tp, fp, fn, tn, pending_hits, pending_misses):
    result = previous._metrics(tp, fp, fn)
    # These extremes cover all resolutions, not a statistical confidence interval.
    lower = previous._metrics(tp, fp + pending_hits, fn + pending_misses)['f1']
    upper = previous._metrics(tp + pending_hits, fp, fn)['f1']
    return dict(**result, tn=tn, pending_hits=pending_hits, pending_misses=pending_misses,
                reviews=tp + fp + pending_hits, f1_bounds=[lower, upper])


def scores(rows, marks, languages=LANGS):
    result = {}
    for method in METHODS:
        counts = [_counts(r, marks[i], method, languages) for i, r in rows.items()]
        result[method] = _stats(*map(sum, zip(*counts))) if counts else _stats(0, 0, 0, 0, 0, 0)
    return result


def paired(rows, marks, draws=5000, candidate='roles'):
    """One draw retains the two readings and both languages of a game."""
    if type(draws) is not int or draws < 1:
        raise ValueError('Expected a positive integer')
    games = [tuple(n for m in ('baseline', candidate) for n in _counts(rows[i], marks[i], m, LANGS)[:3])
             for i in sorted(rows)]

    def delta(sample):
        if not sample:
            return None
        a, b, c, d, e, f = map(sum, zip(*sample))
        if not (a + b + c and d + e + f):
            return None
        return 2*d/(2*d + e + f) - 2*a/(2*a + b + c)

    rng = Random(321)
    changes = sorted(v for _ in range(draws)
                     if (v := delta(rng.choices(games, k=len(games)))) is not None)
    return dict(delta=delta(games), seed=321, draws=draws, valid=len(changes),
                ci95=[changes[int(p*(len(changes)-1))] for p in (.025, .975)] if changes else None)


def report(replication=False):
    rows = predict(replication)
    marks = assess(rows, replication)
    candidate = 'guarded_union' if replication else 'roles'
    totals = scores(rows, marks)
    base, current = totals['baseline'], totals[candidate]
    positive_games = sum('YY' in v.values() for v in marks.values())
    diff = paired(rows, marks, candidate=candidate)
    passed = bool(current['tp'] + current['fn'] >= 10 and positive_games >= 5
                  and None not in (current['precision'], base['precision'])
                  and current['precision'] >= base['precision'] and diff['ci95'] and diff['ci95'][0] > 0)
    extended = Counter()
    for r in rows.values():
        for lang in LANGS:
            side = r[lang]
            before, after = bool(side['actions']), bool(side['expanded'])
            extended.update(gained=int(after and not before), lost=int(before and not after),
                            truncated=int(side['truncated']))
    game_hits = {m: sum(any(marks[i][l] == 'YY' and r[l]['flags'][m] for l in LANGS)
                        for i, r in rows.items()) for m in METHODS}
    return dict(n=len(rows), game_hits=game_hits, selection=sampling(replication)[1], candidate=candidate,
                ratings=Counter(v for d in marks.values() for v in d.values()),
                bilingual=previous.agreement(''.join(_vote(m[l]) for l in LANGS) for m in marks.values()),
                positives=positive_games, scores=totals, paired=diff, criteria_met=passed,
                languages={l: scores(rows, marks, [l]) for l in LANGS},
                strata={g: scores({i: r for i, r in rows.items() if r['group'] == g}, marks) for g in sampling(replication)[1]},
                windows=extended, blocked=Counter(k for r in rows.values() for l in LANGS for k in r[l]['rejected']))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--explain', type=int, metavar='APPID')
    parser.add_argument('--replication', action='store_true', help='Separate second panel with a different primary comparison')
    args = parser.parse_args()
    output = report(args.replication) if args.explain is None else predict(args.replication).get(args.explain)
    if output is None:
        parser.error('Not a member of the study')
    print(json.dumps(output, indent=2, allow_nan=False))
