"""Reconcile RPG scores and explain a read-only review priority for bilingual games."""
import argparse
import json
from pathlib import Path

if __package__:
    from . import role_context, role_recovery as recovery
else:
    import role_context
    import role_recovery as recovery


TASKS = recovery.TASKS
ACTOR_EVIDENCE = frozenset({'character_growth', 'point_allocation', 'quest_progress',
                            'companion_recruitment', 'story_choice'})
METHODS = ('observed', 'paired', 'contextual', 'projected')


def project(scores):
    """Closest point on (m+s,m,s), m,s >= 0, m+s <= 1 under squared loss."""
    if (not isinstance(scores, dict) or scores.keys() != set(TASKS)
            or any(type(x) not in (float, int) or not 0 <= x <= 1 for x in scores.values())):
        raise ValueError('Expected three finite scores in [0, 1]')
    a, m, s = (scores[k] for k in TASKS)
    delta = (a - m - s) / 3
    # Orthogonal projection on the plane, or on the violated edge. For
    # inputs in the unit cube at most one of the three constraints fails.
    if m + delta < 0:
        m, s = 0., (a + s) / 2
    elif s + delta < 0:
        m, s = (a + m) / 2, 0.
    elif m + s + 2 * delta > 1:
        m = (1 + m - s) / 2
        s = 1 - m
    else:
        m, s = m + delta, s + delta
    return dict(any_role=min(1., m + s), main=m, secondary=s)


def inspect(texts):
    if not isinstance(texts, dict) or texts.keys() != {'en', 'zh'}:
        raise ValueError('Both language channels required')
    return {lang: role_context.inspect_text(texts[lang], lang) for lang in ('en', 'zh')}


def _bits(readings, key):
    return [int(any(c in r[key] for r in readings.values())) for c in ('explicit', 'hybrid')]


def evaluate(record, readings, params, *, related=False):
    """Score the natural record. Two languages never count as two evidence families."""
    text, codes, fields = record
    current, protected, genres, tags, original = fields
    if type(related) is not bool or readings.keys() != {'en', 'zh'}:
        raise ValueError('Invalid reading pair')
    for r in readings.values():
        if r.keys() != {'original', 'contextual', 'flags'}:
            raise ValueError('Unexpected context field')
        for k, allowed in [('original', ('explicit', 'hybrid')), ('contextual', ('explicit', 'hybrid')),
                           ('flags', role_context.FLAGS)]:
            if r[k] != sorted(set(r[k])) or any(c not in allowed for c in r[k]):
                raise ValueError('Invalid context evidence')
    if list(original) != _bits(readings, 'original'):
        raise ValueError('Source and reading declarations disagree')
    revised = _bits(readings, 'contextual')
    scores = {}
    for key, declarations in (('observed', original), ('paired', original), ('contextual', revised)):
        obs = recovery.observe(current, protected, genres, tags, declarations, 'natural')
        x = recovery.design(text, codes, obs)['observed']
        weights = params['observed' if key == 'observed' else 'paired']
        scores[key] = {t: recovery.previous.score(x, weights[t]) for t in TASKS}
    scores['projected'] = project(scores['contextual'])
    actor = sorted(ACTOR_EVIDENCE.intersection(codes))
    support = dict(catalog=any(obs['support'][:2]), declaration=any(revised), gameplay=bool(actor))
    eligible = obs['eligible'] and current != 'R' and not related
    if not eligible:
        status = 'excluded'
    elif scores['projected']['any_role'] < .5:
        status = 'below_cutoff'
    elif sum(support.values()) < 2:
        status = 'single_or_no_family'
    else:
        status = 'priority'
    return dict(current=current, eligible=eligible, status=status, support=support,
                mechanics=codes, actor=actor, readings=readings, changed=list(original) != revised,
                scores=scores, suggestion=None)


def replay(entries, models):
    encoded = recovery.encode(entries, models)
    params = recovery.parameters()
    return [evaluate(recovery.unpack(item), inspect(recovery.core.role_inference.text.prepare(entry)[1]),
                     params) for entry, item in zip(entries, encoded, strict=True)]


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input', type=Path, required=True)
    p.add_argument('--models', type=Path, required=True)
    args = p.parse_args()
    try:
        print(json.dumps(replay(recovery.core.runtime.read_entry(args.input), args.models),
                         indent=2, allow_nan=False))
    except (ImportError, ValueError, OSError):
        p.error('Check local models and anonymous bilingual records')
