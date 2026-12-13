"""Reconsider early classifications in a separate, identity-free offline comparison."""
if __package__:
    from . import activity_evidence as activities
else:
    import activity_evidence as activities

from steam_library_toolkit.classification import descriptions


prior = activities.prior
A, P, S, RPG = prior.A, prior.P, prior.S, prior.RPG
calibration = activities.actions.roles.calibration
PAIRS = ({A, P}, {A, S}, {A, RPG})


def _route(case, roles, old):
    if old['reason'] == 'keep_objective':
        return 'objective'
    if old['reason'] != 'keep_prior':
        return 'tag_fallback'
    if old['baseline_reason'] != 'outside_scope':
        return old['baseline_reason']
    if case.v2['decision'] != 'conflict':
        return 'preview_' + case.v2['decision']
    if not case.eligible:
        return 'description_' + case.description['decision']
    if roles:
        return 'role_evidence'
    return 'description_' + case.description['decision']


def _assess(case, old, roles, evidence, activities_seen, tagged):
    """Separate corroboration from vetoes. Neither repetition nor absence is a vote."""
    base = old['choices']['cautious']
    cues = evidence['en'] + evidence['zh']
    support = {r['category'] for r in roles + activities_seen if r['role'] == 'support'}
    focus = {r['category'] for r in roles + activities_seen if r['role'] in ('core', 'focus', 'goal')}
    tasks = {r['category'] for r in activities_seen if r['role'] == 'task'}
    frames = {r['category'] for r in activities_seen if r['role'] == 'frame'}
    frames.update(h['category'] for h in case.description['hits']
                  if not descriptions.is_mechanic(h['term']) and not descriptions.is_weak(h['term']))
    frames.update(h['category'] for h in cues if h['kind'] == 'phrase')
    # Growth alone cannot decide whether the game is primarily an RPG.
    # A build/class choice is separate evidence and must still be considered.
    growth = any(h['cue'] == 'level_character' for h in cues)
    other_actions = {h['category'] for h in cues if h['kind'] == 'action' and h['cue'] != 'level_character'}
    # The older code could return outside_scope before checking language.
    en, zh = ({h['category'] for h in evidence[lang]} for lang in ('en', 'zh'))
    blocked = ((en and zh and en != zh) or
               old['baseline_reason'] in ('language_conflict', 'multiple_categories', 'no_matching_tag')
               or case.description['decision'] == 'conflict')
    candidates = focus | (tasks & frames)
    if old['reason'] != 'keep_prior' or tagged not in PAIRS:
        return base, 'outside_scope', None
    if blocked:
        return base, 'prior_conflict', None
    if not candidates:
        return base, 'no_confirmed_activity', None
    if len(candidates) != 1 or candidates & support or (other_actions | tasks) - candidates - support:
        return base, 'competing_activities', None
    target = next(iter(candidates))
    if target not in tagged:
        return base, 'no_activity_tag', None
    if growth and target == A and RPG in tagged:
        support.add(RPG)
    secondary = next(iter(support)) if len(support) == 1 and support <= tagged else None
    return target, 'explicit_focus' if focus else 'task_and_frame', secondary


def decide(genres, tags, hits, roles, evidence, puzzle, activity):
    old = prior.decide(genres, tags, hits, roles, evidence, puzzle)
    activities.validate(activity, evidence)
    case = calibration.model.extract(genres, tags, hits)
    tagged = set(old['raw_counts'])
    base = old['choices']['cautious']
    # A deliberately loose control opens only the old scope gate. It reuses
    # the previous bilingual candidate rule without the new activity records.
    loose = base
    labels = {h['category'] for lang in ('en', 'zh') for h in evidence[lang]}
    if (old['reason'] == 'keep_prior' and tagged in PAIRS and old['baseline_reason'] == 'outside_scope'
            and len(labels) == 1 and labels <= tagged):
        loose = next(iter(labels))
    chosen, reason, secondary = _assess(case, old, roles, evidence, activity, tagged)
    return {
        'choices': dict(cautious=base, combined=old['choices']['combined'], reopened=loose, activity=chosen),
        'route': _route(case, roles, old), 'prior_reason': old['reason'],
        'baseline_reason': old['baseline_reason'], 'reason': reason,
        'secondary': secondary, 'prior_secondary': old['secondary'],
        'table': case.table, 'description': case.description, 'preview': case.v2,
        'role_decision': activities.actions.roles.decide(case, roles),
        'matches': old['matches'], 'roles': roles, 'evidence': evidence,
        'puzzle': puzzle, 'activity': activity,
    }
