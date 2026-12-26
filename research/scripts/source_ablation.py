"""Hold the strictly masked text fixed while toggling three observed inputs."""
from itertools import combinations, permutations
from math import fsum

if __package__:
    from . import core_gameplay as core
else:
    import core_gameplay as core


model = core.role_model
base = model.base
SOURCES = ('current', 'genres', 'tags')
PATTERNS = {'none': (), **{'+'.join(c): c for n in (1, 2) for c in combinations(SOURCES, n)},
            'all': SOURCES}


def _state(raw, visible, specific):
    if raw is None:
        return 'missing'
    if not raw:
        return 'empty'
    if not visible:
        return 'masked'
    return 'other_support' if specific else 'weak'


def _contributions(margins):
    """Average the incremental log odds over all six orders, including interactions."""
    values = {frozenset(v): margins[k] for k, v in PATTERNS.items()}
    changes = {s: [] for s in SOURCES}
    for order in permutations(SOURCES):
        active = frozenset()
        for s in order:
            added = active | {s}
            changes[s].append(values[added] - values[active])
            active = added
    return {s: fsum(deltas) / len(deltas) for s, deltas in changes.items()}


def explain(row, previous):
    """Measure model dependence, without using the natural or lexical text predictions."""
    evidence, _, _ = core.unpack(row['features'])
    cues = {lang: [c for c in items if c in model.SIGNS]
            for lang, items in row['features'][1].items()}
    current, protected = row['lexical']['current'], row['lexical']['protected']
    if type(protected) is not bool or current not in (*core.cal.CLASSES, '-'):
        raise ValueError('Invalid table state')
    genres, tags = row.get('genres'), row.get('tags')
    raw = [] if genres is None else genres
    ids = [] if tags is None else tags
    base.observe(raw, ids)  # Validate even the entries that will be hidden.
    visible = [g for g in raw if base.GENRES.get(g.strip().casefold()) != 'R']
    obs = base.observe(visible, ids, hide_role_tags=True)
    specific = any(t not in base.BROAD and t not in base.COMPOUND for _, t, _, _ in obs['matches'])
    states = dict(current={'-': 'missing', 'R': 'role_support'}.get(current, 'other_support'),
                  genres=_state(genres, visible, obs['specific']),
                  tags=_state(tags, obs['observed'], specific))

    forecasts, margins = {}, {}
    for key, active in PATTERNS.items():
        original = current if 'current' in active else '-'
        # Hide entire compound tags in place so later tags keep their original ranks.
        sources = base.observe(visible if 'genres' in active else [],
                               ids if 'tags' in active else [], hide_role_tags=True)
        design = model.design(original, evidence, cues, sources)['robust']
        # Work in logits for the margin so an underflowing probability is harmless.
        logits = [sum(a * b for a, b in zip(x, previous['robust'], strict=True)) for x in design]
        forecasts[key] = dict(zip(core.cal.CLASSES, core.cal._softmax(logits), strict=True))
        margins[key] = logits[model.ROLE] - max(v for j, v in enumerate(logits) if j != model.ROLE)

    winner = {key: base.previous._winner(p) for key, p in forecasts.items()}
    gate, reasons = {}, {}
    for cost in (1, 2, 4):
        gate[str(cost)], reasons[str(cost)] = base.gate(forecasts['all'], current, not protected, cost=cost)
    return dict(winner=winner, forecasts=forecasts, margins=margins, gate=gate, reasons=reasons,
                contributions=_contributions(margins), observations=states, sources=obs, suggestion=None)
