"""Offline checks of action/RPG and shooter/RPG evidence, without identity or ratings."""
import re

if __package__:
    from . import benchmark_activity as baseline
else:
    import benchmark_activity as baseline


A, S, RPG = baseline.model.A, baseline.model.S, baseline.model.RPG
PAIRS = {'action_rpg': A, 'shooter_rpg': S}
TAG = 4231
BUILD = {'choose_class', 'allocate_points'}
_COMPOUND = re.compile(r'action[ -]rpg|arpg|[动動]作角色扮演|[动動]作(?:[类類]|[题題]材)? ?rpg', re.IGNORECASE)


def pair(tags):
    """The actual five tags decide membership. A query name never does."""
    if (not isinstance(tags, list) or len(tags) != 5 or TAG not in tags
            or not all(type(tag) is int and 0 < tag < 2**32 for tag in tags) or len(set(tags)) != 5):
        return None
    classes = {m['category'] for m in baseline.sample.core.tag_preview.match_tags(tags)}
    return next((key for key, label in PAIRS.items() if classes == {RPG, label}), None)


def _frame_categories(old, as_frozen):
    # A compound Action RPG is present by design and cannot break the tie.
    descriptions = baseline.sample.core.descriptions
    frames = {h['category'] for h in old['activity'] if h['role'] == 'frame'}
    for hit in old['description']['hits']:
        term = hit['term']
        compound = term.replace('-', ' ') == 'action rpg' if as_frozen else _COMPOUND.fullmatch(term)
        if not compound and not descriptions.is_weak(term) and not descriptions.is_mechanic(term):
            frames.add(hit['category'])
    return frames


def _review(old, partner, as_frozen):
    frames = _frame_categories(old, as_frozen)
    en, zh = (old['evidence'][lang] for lang in ('en', 'zh'))
    cues = en + zh
    build = {h['cue'] for h in cues if h['cue'] in BUILD}
    growth = any(h['cue'] == 'level_character' for h in cues)
    tasks = {h['category'] for h in old['activity'] if h['role'] == 'task'}
    roles = old['roles'] + old['activity']
    support = {h['category'] for h in roles if h['role'] == 'support'}
    focus = {h['category'] for h in roles if h['role'] in ('focus', 'core', 'goal')}
    active = {h['category'] for h in cues if h['kind'] == 'action' and h['cue'] != 'level_character'}
    languages = [{h['category'] for h in hits} for hits in (en, zh)]
    pair_labels = {RPG, partner}
    # A single point allocation or character level is common in action games.
    # Count distinct build decisions, never repetitions or translations.
    candidates = focus | (tasks & frames)
    if build == BUILD or (build and RPG in frames):
        candidates.add(RPG)
    context = {
        'frames': sorted(frames), 'player_tasks': sorted(tasks), 'focus': sorted(focus),
        'build_decisions': sorted(build), 'leveling': growth, 'support': sorted(support),
        'other_actions': sorted(active - tasks), 'candidates': sorted(candidates),
    }
    if old['puzzle']:
        reason = 'protected_objective'
    elif (old['description']['decision'] == 'conflict' or
          old['baseline_reason'] in ('multiple_categories', 'language_conflict', 'no_matching_tag') or
          (all(languages) and languages[0] != languages[1])):
        reason = 'prior_conflict'
    elif (tasks | active | frames | focus) - pair_labels:
        reason = 'outside_pair'
    elif len(candidates) > 1 or candidates & support or (candidates and (active | tasks) - candidates - support):
        reason = 'competing_activities'
    elif not candidates:
        reason = 'insufficient_activity'
    else:
        target = next(iter(candidates))
        if target == partner and growth:
            support.add(RPG)
        secondary = next(iter(support)) if len(support) == 1 and support <= pair_labels else None
        return context, 'supported', target, secondary
    return context, reason, None, None


def decide(genres, tags, hits, roles, evidence, puzzle, activity, *, as_frozen=False):
    group = pair(tags)
    if not group:
        raise ValueError('Expected a five-tag action/RPG or shooter/RPG pair')
    old = baseline.model.decide(genres, tags, hits, roles, evidence, puzzle, activity)
    context, reason, suggestion, secondary = _review(old, PAIRS[group], as_frozen)
    base = old['choices']['activity']
    frames = context['frames']
    # Deliberately weak controls. Neither is used to fill an abstention.
    frame = frames[0] if len(frames) == 1 and frames[0] in (RPG, PAIRS[group]) else base
    # A weaker lead belongs in review, not in the accepted recommendations.
    hint = frame if reason == 'insufficient_activity' and frame != base else None
    choices = dict(cautious=old['choices']['cautious'], activity=base, first=old['matches'][0]['category'],
                   frame=frame, selective=suggestion or base)
    return {
        'pair': group, 'choices': choices, 'reason': reason, 'suggestion': suggestion,
        'secondary': secondary, 'needs_review': suggestion is None, 'review_hint': hint,
        'supporting_evidence': context,
        'previous_route': old['route'], 'previous_reason': old['reason'],
        'previous_eligible': (old['prior_reason'] == 'keep_prior'
                              and {m['category'] for m in old['matches']} in baseline.model.PAIRS),
        'matches': old['matches'], 'activity': activity, 'evidence': evidence, 'roles': roles,
        'description': old['description'], 'puzzle': puzzle,
    }
