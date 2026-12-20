"""Source-aware replay over the frozen bilingual heads. No training labels at inference."""
import hashlib
import json

from steam_library_toolkit.classification.rules import GENRE_RULES
from steam_library_toolkit.classification.tag_preview import GAMEPLAY

if __package__:
    from . import selective_gameplay as previous
else:
    import selective_gameplay as previous


cal = previous.cal
CODES = dict(zip(('动作/冒险', '射击', 'RPG', '策略', '休闲/益智', '模拟经营', '独立/其他', '体育/竞速'),
                 cal.CLASSES, strict=True))
GENRES = {alias.casefold(): CODES[name] for name, aliases in GENRE_RULES for alias in aliases}
# Unlike the genre field, "Indie" is never a tag cue for the other class.
BROAD = {19: 'A', 21: 'A', 597: 'P', 599: 'M', 9: 'T', 122: 'R', 701: 'D', 699: 'D'}
COMPOUND = {4231: 'AR', 5537: 'AP', 17305: 'RT', 21725: 'RT'}
ROLE_TAGS = frozenset(i for i, (_, name) in GAMEPLAY.items() if name == 'RPG') | {122}
PARAMS = cal.PARAMS.with_name('classification-reliability-model.json')
DIGEST = '4c31214225f2afe38aebd4871f777f7523b8f72fbd448c2081df97f596ac227f'
COLUMNS = ('score', 'agreement', 'current', 'specific_genre', 'broad_genre', 'sole_specific',
           'tag', 'tag_aligned', 'tag_conflict')
DESIGNS = dict(refit=(0, 1, 2), genre=tuple(range(6)), tags=(0, 1, 2, 6, 7, 8),
               adaptive=tuple(range(9)), en=tuple(range(9)), zh=tuple(range(9)),
               metadata=tuple(range(2, 9)))


def parameters():
    body = PARAMS.read_bytes().replace(b'\r\n', b'\n')
    if hashlib.sha256(body).hexdigest() != DIGEST:
        raise ValueError('Unexpected reliability coefficients')
    return json.loads(body)


def observe(genres, tags, *, hide_role_tags=False):
    """Max within a family. A compound shares weight and never supplies two full votes."""
    if (not isinstance(genres, list) or any(not isinstance(x, str) for x in genres)
            or not isinstance(tags, list) or len(tags) > 5
            or any(type(t) is not int or not 0 < t <= 0xffffffff for t in tags)
            or len(set(tags)) != len(tags)):
        raise ValueError('Expected genre strings and up to five distinct numeric tags')
    names = {x.strip().casefold() for x in genres}
    mapped = {GENRES[g] for g in names if g in GENRES} - {'N'}
    specific = mapped - {'A', 'P'}
    if names & {'puzzle', '益智', '解谜'}:
        specific.add('P')
    weights, matches = {}, []
    for rank, tag in enumerate(tags, 1):
        if hide_role_tags and tag in ROLE_TAGS:
            continue
        if tag in COMPOUND:
            codes, value = COMPOUND[tag], 0.5
        elif tag in BROAD:
            codes, value = BROAD[tag], 0.6
        elif tag in GAMEPLAY:
            codes, value = CODES[GAMEPLAY[tag][1]], 1.0
        else:
            continue
        strength = round(value * (1 - 0.1 * (rank - 1)), 4)
        for code in codes:
            weights[code] = max(weights.get(code, 0), strength)
        matches.append([rank, tag, codes, strength])
    return dict(specific=sorted(specific), broad=sorted(mapped - specific),
                weights=weights, matches=matches, observed=sum(not hide_role_tags or tag not in ROLE_TAGS for tag in tags))


def views(evidence, current, language=None):
    """A reduced model uses just its real encoder pair, never a substituted translation."""
    if language not in (None, 'en', 'zh'):
        raise ValueError('Unexpected text channel')
    scores = [evidence[lang][name]['scores'] for lang, name in cal.VIEW_KEYS
              if language is None or language == lang]
    return cal.features(scores, current, channels=4 if language is None else 2)


def design(model, x, current, obs):
    columns = DESIGNS[model]
    specific, broad, weights = obs['specific'], obs['broad'], obs['weights']
    rows = []
    for j, c in enumerate(cal.CLASSES):
        score, agreement = (0, 0) if model == 'metadata' else x[j][:2]
        aligned = weights.get(c, 0)
        other = max((v for key, v in weights.items() if key != c), default=0)
        data = (score, agreement, float(c == current), float(c in specific), float(c in broad),
                float(c in specific and len(specific) == 1), aligned,
                aligned if current == c else 0, max(0, other - aligned) if current == c else 0)
        rows.append(tuple(data[k] for k in columns))
    return rows


def forecast(model, current, evidence, obs, params):
    if current not in (*cal.CLASSES, '-') or model not in DESIGNS:
        raise ValueError('Unknown table class or model')
    language = model if model in ('en', 'zh') else None
    x = views(evidence, current, language) if model != 'metadata' else None
    return cal.probabilities(design(model, x, current, obs), params[model])


def gate(probs, current, eligible, *, cost=previous.COST):
    winner = previous._winner(probs)
    if not eligible or current == '-':
        return current, 'locked'
    if winner is None:
        return current, 'tie'
    if winner == current:
        return current, 'keep' if probs[winner] >= previous.MINIMUM else 'uncertain'
    if probs[winner] < previous.MINIMUM:
        return current, 'low_confidence'
    if probs[winner] <= cost * probs[current]:
        return current, 'low_advantage'
    return winner, 'simulate'


def counterevidence(current, choice, direct):
    """A missing extraction is never a veto. Test positive competing goals separately."""
    if current == choice:
        return False
    return ((choice == 'D' and 'M' in direct) or (choice == 'M' and 'D' in direct)
            or (current == 'R' and 'R' in direct)
            or (current == 'T' and choice == 'R' and 'T' in direct))


def decide(current, protected, evidence, signs, genres, tags, params, *, hide_role_tags=False):
    control = previous.decide(current, protected, evidence, signs, params['control'])
    active = control['eligible']
    obs = observe(genres, tags, hide_role_tags=hide_role_tags)
    scores = {'joint': control['forecasts']['joint']}
    labels = {k: control['labels'][k] for k in ('retain', 'selective', 'confident', 'supported')}
    reasons = {}
    for key in DESIGNS:
        scores[key] = forecast(key, current, evidence, obs, params)
        labels[key], reasons[key] = gate(scores[key], current, active)
    direct = control['support']['direct']
    conflict = counterevidence(current, labels['adaptive'], direct)
    labels['counter'] = current if conflict else labels['adaptive']
    p = scores['adaptive']
    return dict(current=current, protected=protected, eligible=active, labels=labels, forecasts=scores,
                candidate=previous._winner(p), observation=obs, direct=direct, conflict=conflict,
                reason=reasons['adaptive'], suggestion=None)
