"""Compare the previous four votes with matched descriptions of what players do.

The rules never receive a title, AppID, sampling stratum or reader label.
"""
from collections import Counter
import math
import re
import unicodedata

if __package__:
    from . import bilingual_model as old, play_contrasts as contrasts, play_evidence
else:
    import bilingual_model as old
    import play_contrasts as contrasts
    import play_evidence


ENCODERS = ('mini', 'e5')
VIEWS = tuple((lang, name) for lang in old.LANGUAGES for name in ENCODERS)
POLICIES = ('retain', 'vote', 'guard', 'contrast', 'combined')
MARGIN = 0.005


# A style declaration can corroborate an existing vote, never nominate a class.
_STYLE = re.compile(
    r'\b(?:fps|third[- ]person shooter|first[- ]person shooter|twin[- ]stick shooter|'
    r'bullet hell|shoot[- ]?[’\x27]?em[- ]?up)\b|(?:第一人称|第三人称|俯视角|双摇杆|弹幕)射击')
_EXCLUDE = re.compile(
    r"\b(?:not|no|never|neither|without|cannot|optional(?:ly)?|mini[- ]?games?|instead of|"
    r"rather than|frames? per second|\d+\s*fps)\b|n['’]t\b|"
    r'\d+\s*fps|帧率|并非|不是|没有|并无|绝无|无需|无须|不(?:需要|支持|提供|包?含|包括|涉及|具备|存在|属于)|小游戏|可选')


def annotate(text, lang):
    cues = play_evidence.cues(text, lang)
    normalized = unicodedata.normalize('NFKC', text).lower()
    for part in re.split(r'[.!?;\n。！？；]', normalized):
        # A later clause can negate a different mechanic, e.g. "a shooter where you can't see".
        match = _STYLE.search(part)
        if match and not _EXCLUDE.search(part[:match.end()]):
            cues.append('shooter_style')
            break
    return cues


def _inputs(evidence):
    if not isinstance(evidence, dict) or set(evidence) != set(old.LANGUAGES):
        raise ValueError('Paired evidence required')
    cues = set()
    choices = {}
    margins = {k: [] for k in contrasts.PAIRS}
    for lang in old.LANGUAGES:
        row = evidence[lang]
        if not isinstance(row, dict) or set(row) != {*ENCODERS, 'cues'}:
            raise ValueError('Unexpected evidence')
        found = row['cues']
        if not isinstance(found, list) or found != [k for k in (*play_evidence.CUES, 'shooter_style') if k in found]:
            raise ValueError('Invalid action cues')
        cues.update(found)
        choices[lang] = {}
        for name in ENCODERS:
            item = row[name]
            if not isinstance(item, dict) or set(item) != {'scores', 'margins'}:
                raise ValueError('Expected scores and margins')
            choices[lang][name] = old.general.first(old.general.scores(item['scores']))
            if not isinstance(item['margins'], dict) or item['margins'].keys() != margins.keys():
                raise ValueError('Missing or unknown contrast')
            for key in margins:
                v = item['margins'][key]
                if type(v) not in (int, float) or not -2 <= v <= 2 or not math.isfinite(v):
                    raise ValueError('Invalid cosine difference')
                margins[key].append(v)
    return choices, margins, cues


def _actions(cues):
    action = {
        'M': 'manage_team' in cues or {'recruit', 'budget'} <= cues,
        'D': bool(cues & {'play_ball', 'drive_race'}),
        'S': bool(cues & {'aim', 'fire', 'barrage'}),
        'A': bool(cues & {'traverse', 'melee'}),
        'R': bool(cues & {'build', 'quest_choice'}),
    }
    return [c for c in old.CLASSES if action.get(c)]


def _hold(current, proposal, actions, axes, cues):
    if proposal == current:
        return None
    if proposal == 'D' and ('M' in actions or
                            (current == 'M' and 'D' not in actions and axes['DM'] != 'D')):
        return 'unclear_direct_play'
    if proposal == 'S' and current == 'A' and 'S' not in actions:
        if 'shooter_style' not in cues or axes['AS'] != 'S' or 'A' in actions:
            return 'unclear_aiming'
    if current == 'R' and 'R' in actions:
        return 'character_choices'
    if proposal == 'R' and 'R' not in actions:
        return 'unclear_role'
    return None


def decide(current, protected, evidence):
    if current not in (*old.CLASSES, '-') or type(protected) is not bool:
        raise ValueError('Invalid table state')
    choices, margins, cues = _inputs(evidence)
    actions = _actions(cues)
    votes = Counter(choices[l][k] for l, k in VIEWS)
    winner = next((k for k in old.CLASSES if votes[k] >= 3), '?')
    eligible = current != '-' and not protected
    baseline = winner if eligible and winner != '?' else current
    axes = {}
    for key, values in margins.items():
        a, b = key
        axes[key] = (a if sum(x > MARGIN for x in values) >= 3 else
                     b if sum(x < -MARGIN for x in values) >= 3 else '?')
    reason = _hold(current, baseline, actions, axes, cues)
    guard = current if reason else baseline
    rivals = []
    supported = []
    if eligible:
        for pair, alternate in axes.items():
            if baseline not in pair or alternate in ('?', baseline):
                continue
            # Paired comparisons cannot nominate an unrelated class from an arbitrary prompt.
            if sum(votes[c] for c in pair) < 2:
                continue
            if alternate != current and not votes[alternate] and alternate not in actions:
                continue
            rivals.append(alternate)
            if alternate not in actions or baseline in actions:
                continue
            if alternate == 'R' and votes['R'] < 2:
                continue
            supported.append(alternate)
    contrast = rivals[0] if len(rivals) == 1 else baseline
    combined = guard
    if not reason and len(supported) == 1:
        combined = supported[0]
    labels = dict(retain=current, vote=baseline, guard=guard, contrast=contrast, combined=combined)
    return dict(current=current, protected=protected, eligible=eligible, choices=choices,
                votes=dict(votes), winner=winner, axes=axes, actions=actions, hold=reason,
                rivals=rivals, supported=supported, labels=labels, suggestion=None)


def evaluate(texts, models):
    """Embed each description once per encoder. Model runtimes stay optional."""
    if __package__:
        from . import bilingual_inference as local
    else:
        import bilingual_inference as local

    result = {i: {l: dict(cues=annotate(entry[l], l)) for l in old.LANGUAGES}
              for i, entry in texts.items()}
    for name in ENCODERS:
        embed, project = local.load_components(models, name)
        axes = contrasts.directions(embed)
        for i, entry in texts.items():
            for lang in old.LANGUAGES:
                vector = embed(entry[lang])
                result[i][lang][name] = dict(scores=project(vector)[name + '_983'],
                                              margins=contrasts.project(vector, axes))
        del embed, project
    return result
