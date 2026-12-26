"""Second-stage simulation. Designed after the first gameplay panel, tested on a new draw."""

if __package__:
    from . import play_semantics as initial
else:
    import play_semantics as initial


def refine(result, evidence):
    """Do not suppress a clear vote on the sole basis that an action was not extracted."""
    current = result['current']
    labels = result['labels']
    vote = labels['vote']
    votes = result['votes']
    if not result['eligible']:
        return current, 'protected_or_unknown'
    if result['hold'] and votes.get(current, 0):
        # A minority supports the existing class. Keep a switch backed by a matching contrast
        # unless the description gives direct evidence for the original class too.
        axis = next((k for k in result['axes'] if set(k) == {current, vote}), None)
        if axis and (result['axes'][axis] != vote or current in result['actions']):
            return current, 'minority_conflict'
    if result['winner'] != '?':
        return vote, 'keep_vote'
    # With split votes, require two model views, a directional contrast and a compatible cue.
    style = any('shooter_style' in item['cues'] for item in evidence.values())
    candidates = [c for c in result['rivals'] if votes.get(c, 0) >= 2 and
                  (c in result['actions'] or (c == 'S' and style))]
    if len(candidates) == 1 and current not in result['actions']:
        return candidates[0], 'supported_split'
    return current, 'unresolved'


def decide(current, protected, evidence):
    result = initial.decide(current, protected, evidence)
    choice, reason = refine(result, evidence)
    result['labels']['selective'] = choice
    result['selective_reason'] = reason
    return result
