"""Offline, identity-free comparison of raw tag votes and overlapping gameplay facets."""
from collections import Counter

if __package__:
    from . import puzzle_objectives as previous
else:
    import puzzle_objectives as previous


A, P, S = previous.actions.A, previous.P, previous.actions.S
RPG = 'RPG'
PLATFORM = {1625, 5379, 5395, 3877, 1628}
COMBAT = {1646, 4158, 1743, 3955, 4736, 6506}
# Facets are gameplay hypotheses, not additional independent votes. A
# compound never certifies either component as a standalone player goal.
COMPOUNDS = {
    5537: ((P, 'puzzle'), (A, 'platform')),
    4231: ((RPG, 'role_playing'), (A, 'combat')),
}
GENRES = {'Action': A, 'RPG': RPG, 'Strategy': '策略', 'Simulation': '模拟经营',
          'Sports': '体育/竞速', 'Racing': '体育/竞速'}


def facets(match):
    tag, label = match['tag_id'], match['category']
    if tag in COMPOUNDS:
        return COMPOUNDS[tag]
    if tag in PLATFORM:
        key = 'platform'
    elif tag in COMBAT:
        key = 'combat'
    else:
        # A parent and any of its narrower tags occupy one slot. For
        # categories without a finer mapping keep a single slot too.
        key = {S: 'shooting', P: 'puzzle', RPG: 'role_playing'}.get(label, 'other')
    return ((label, key),)


def collapse(matches):
    """Return inspectable groups and all contributing tag IDs, including duplicates in meaning."""
    groups = {}
    for match in matches:
        for label, key in facets(match):
            groups.setdefault((label, key), []).append(match['tag_id'])
    return [{'category': label, 'family': key, 'tags': ids,
             'standalone': any(i not in COMPOUNDS for i in ids)}
            for (label, key), ids in groups.items()]


def decide(genres, tags, hits, roles, evidence, puzzle):
    old = previous.decide(genres, tags, hits, roles, evidence, puzzle)
    choices = dict(old['choices'])
    original = choices['objective']
    families = collapse(old['matches'])
    votes = Counter(entry['category'] for entry in families)
    winner = next((k for k, n in votes.items() if n * 2 > len(families)), None)
    standalone = Counter(f['category'] for f in families if f['standalone'])
    genre_support = {GENRES[g] for g in genres if g in GENRES}
    choices.update(collapsed=original, cautious=original)
    secondary = None
    if puzzle:
        # Even outside the earlier puzzle/narrative pair, a specific player
        # task makes the record ineligible for a tag-only fallback.
        reason = 'keep_objective'
    elif old['baseline_reason'] != 'no_evidence':
        reason = 'keep_prior'
    else:
        # Ablation: how far would family counting by itself take us?
        choices['collapsed'] = winner or original
        if winner and winner != original:
            # Require two distinct standalone families plus a matching
            # store genre. A game can list several genres; table order
            # alone may have selected a different one (e.g. RPG + Action).
            if standalone[winner] >= 2 and winner in genre_support:
                choices['cautious'] = winner
                reason = 'supported_change'
            else:
                reason = 'insufficient_support'
        else:
            reason = 'retained_majority' if winner else 'split_support'
        primary = choices['cautious']
        alternatives = set(votes) - {primary}
        if primary not in votes:
            secondary_reason = 'primary_unrepresented'
        elif len(alternatives) != 1:
            secondary_reason = 'multiple_alternatives'
        else:
            other = next(iter(alternatives))
            if standalone[other] or other in genre_support:
                secondary = other
                secondary_reason = 'single_supported_alternative'
            else:
                secondary_reason = 'compound_only'
    if reason in ('keep_prior', 'keep_objective'):
        secondary_reason = 'protected'
    return {'choices': choices, 'reason': reason, 'secondary': secondary,
            'secondary_reason': secondary_reason, 'baseline_reason': old['baseline_reason'],
            'objective_reason': old['reason'], 'matches': old['matches'],
            'raw_counts': old['counts'], 'families': families, 'votes': dict(votes),
            'genre_support': sorted(genre_support), 'winner': winner}
