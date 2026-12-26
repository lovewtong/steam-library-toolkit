"""Separate the main class, secondary RPG evidence and the read-only decision."""
import hashlib
import json
from math import exp

if __package__:
    from . import metadata_reliability as base, role_evidence
else:
    import metadata_reliability as base
    import role_evidence


cal = base.cal
PARAMS = base.PARAMS.with_name('classification-role-model.json')
DIGEST = '07db9808a55334339ebec7db4bff920a8f039efaf85e2a1aee4fae7686ba2c2e'
ROLE = cal.CLASSES.index('R')
SIGNS = ('explicit', 'hybrid', 'quest', 'party', 'build', 'growth', 'choice')
HEADS = ('adaptive', 'refit', 'dropout', 'robust')
POLICIES = ('retain', *HEADS, 'guarded')
SCENARIOS = ('natural', 'no_tags', 'genre', 'both', 'lexical')


def parameters():
    data = PARAMS.read_bytes().replace(b'\r\n', b'\n')
    if hashlib.sha256(data).hexdigest() != DIGEST:
        raise ValueError('Unexpected role coefficients')
    return json.loads(data)


def channels(cues):
    if not isinstance(cues, dict) or cues.keys() != {'en', 'zh'}:
        raise ValueError('Expected both cue channels')
    codes = set()
    for items in cues.values():
        if (not isinstance(items, list) or any(c not in role_evidence.CODES for c in items)
                or items != sorted(set(items))):
            raise ValueError('Invalid or repeated role cue')
        codes.update(items)
    return tuple(int(key in codes) for key in SIGNS)


def design(current, evidence, cues, obs):
    x = base.views(evidence, current)
    basic = base.design('adaptive', x, current, obs)
    signs = channels(cues)
    # One vector of cue indicators for the R logit, not seven additional votes.
    extra = [row + tuple(value * int(j == ROLE) for value in signs) for j, row in enumerate(basic)]
    margin = x[ROLE][0] - max(row[0] for j, row in enumerate(x) if j != ROLE)
    side = (1, 10 * margin, x[ROLE][1], int('R' in obs['specific']), obs['weights'].get('R', 0), *signs)
    return dict(refit=basic, dropout=basic, robust=extra, secondary=side)


def sigmoid(z):
    e = exp(-abs(z))
    return 1 / (1 + e) if z >= 0 else e / (1 + e)


def side_probability(x, weights):
    return sigmoid(sum(a * b for a, b in zip(x, weights, strict=True)))


def partition(primary, conditional):
    """P(secondary) = P(non-R primary) P(RPG mechanics | non-R primary)."""
    if any(type(v) not in (int, float) or not 0 <= v <= 1 for v in (primary, conditional)):
        raise ValueError('Expected probabilities')
    side = (1 - primary) * conditional
    return dict(main=primary, secondary=side, absent=(1 - primary) * (1 - conditional),
                any_role=primary + side)


def decide(current, protected, evidence, cues, genres, tags, params, *, hide_role_tags=False):
    if type(protected) is not bool:
        raise ValueError('Missing protection status')
    obs = base.observe(genres, tags, hide_role_tags=hide_role_tags)
    xs = design(current, evidence, cues, obs)
    active = current != '-' and not protected
    scores = {'adaptive': cal.probabilities(xs['refit'], params['baseline'])}
    for key in HEADS[1:]:
        scores[key] = cal.probabilities(xs[key], params[key])
    labels = {'retain': current}
    for k, p in scores.items():
        labels[k], _ = base.gate(p, current, active)
    p = scores['robust']
    conditional = side_probability(xs['secondary'], params['secondary'])
    role = partition(p['R'], conditional)
    winner = base.previous._winner(p)
    signs = sorted(set(cues['en'] + cues['zh']))
    # A second, asymmetric gate only tests switches involving RPG under weak evidence.
    weak = ('explicit' not in signs and 'R' not in obs['weights']
            and len(set(signs) & {'quest', 'choice', 'party', 'build'}) < 2)
    cautious = ((winner == 'R' and weak) or (current == 'R' and role['any_role'] >= 0.5))
    cost = 4 if cautious else 2
    labels['guarded'], reason = base.gate(p, current, active, cost=cost)
    return dict(current=current, protected=protected, eligible=active, labels=labels, forecasts=scores,
                role=role, conditional=conditional, cues=signs, sources=obs, candidate=winner,
                guarded_reason=reason, cost=cost, suggestion=None)
