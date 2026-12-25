"""Compare role-aware conflict checks and extra player evidence on the same RPG pairs."""
if __package__:
    from . import player_tasks, rpg_pairs as prior
else:
    import player_tasks
    import rpg_pairs as prior


A, S, RPG = prior.A, prior.S, prior.RPG
# Mappings identify the same decision in the two extractors. A translation,
# repetition or a second spelling of a cue cannot create a second decision.
_BUILD = {'choose_class': 'class', 'class_choice': 'class',
          'allocate_points': 'points', 'skill_path': 'points'}


def _assess(old, extra=None):
    partner = prior.PAIRS[old['pair']]
    pair = {RPG, partner}
    ctx = old['supporting_evidence']
    frames = set(ctx['frames'])
    tasks = set(ctx['player_tasks'])
    focus = set(ctx['focus'])
    support = set(ctx['support'])
    growth = ctx['leveling']
    build = set()
    languages = {'en': set(), 'zh': set()}
    active = set()
    styles = set()
    for lang, labels in languages.items():
        for item in old['evidence'][lang]:
            cue, label = item['cue'], item['category']
            if cue == 'level_character':
                continue
            # In the new extractor, an unattributed verb can still veto a
            # change but cannot by itself establish a player's build choice.
            if extra is None and cue in _BUILD:
                build.add(_BUILD[cue])
            if item['kind'] == 'action':
                active.add(label)
            else:
                styles.add(label)
            labels.add(label)
    # Rebuild conflicts from the evidence even if the older decision returned
    # early. Growth is weak everywhere. A class or skill choice is not.
    for item in old['activity'] + (extra or []):
        role, label, cue = item['role'], item['category'], item['cue']
        if role == 'support':
            support.add(label)
        elif role == 'growth':
            growth = True
        elif role != 'encounter':
            languages[item['language']].add(label)
            if role == 'frame':
                frames.add(label)
            if role == 'task':
                tasks.add(label)
            if role == 'build':
                build.add(_BUILD[cue])
                active.add(RPG)
    # A boss or a wave of enemies is ambiguous without a separate melee style.
    cues = {item['cue'] for item in extra or []}
    if {'encounter', 'melee_style'} <= cues:
        tasks.add(A)
    candidates = focus | (tasks & frames)
    if len(build) >= 2 or (build and RPG in frames):
        candidates.add(RPG)
    en, zh = (labels - support for labels in languages.values())
    competing = (active | tasks | styles | frames | focus) - support
    details = {
        'frames': sorted(frames), 'tasks': sorted(tasks), 'focus': sorted(focus),
        'build': sorted(build), 'growth': growth, 'support': sorted(support),
        'active': sorted(active), 'styles': sorted(styles), 'candidates': sorted(candidates),
        'en': sorted(en), 'zh': sorted(zh),
    }
    if old['puzzle']:
        reason = 'protected_objective'
    elif old['description']['decision'] == 'conflict':
        reason = 'description_conflict'
    elif competing - pair:
        reason = 'outside_pair'
    elif en and zh and en != zh:
        reason = 'language_conflict'
    elif len(candidates) > 1 or candidates & support or len(competing) > 1:
        reason = 'competing_activities'
    elif not candidates:
        reason = 'insufficient_activity'
    else:
        reason = 'supported'
    target = next(iter(candidates)) if reason == 'supported' else None
    if target == partner and growth:
        support.add(RPG)
    secondary = next(iter(support)) if target and len(support) == 1 and support <= pair else None
    base = old['choices']['activity']
    hint = None
    if reason == 'insufficient_activity' and len(competing) == 1:
        label = next(iter(competing))
        if label != base and label in (frames | tasks):
            hint = label
    return {'reason': reason, 'primary': target or base, 'suggestion': target,
            'secondary': secondary, 'hint': hint, 'evidence': details}


def decide(genres, tags, hits, roles, evidence, puzzle, activity, player):
    """Compare the frozen rule, the same inputs with uniform checks, and the new signals."""
    old = prior.decide(genres, tags, hits, roles, evidence, puzzle, activity)
    player_tasks.validate(player, evidence)
    base = {
        'reason': old['reason'], 'primary': old['choices']['selective'],
        'suggestion': old['suggestion'], 'secondary': old['secondary'], 'hint': old['review_hint'],
        'evidence': old['supporting_evidence'],
    }
    return {
        'pair': old['pair'], 'previous_route': old['previous_route'], 'fallback': old['choices']['activity'],
        'previous': base, 'uniform': _assess(old), 'player': _assess(old, player),
        'signals': player, 'activity': activity, 'actions': evidence, 'roles': roles,
        'description': old['description'], 'matches': old['matches'], 'puzzle': puzzle,
    }
