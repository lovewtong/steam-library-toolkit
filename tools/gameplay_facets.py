"""Separate direct play, character choices and progression in English store copy.

Only the review experiment uses these cues. Absence of a cue is not negative
evidence, and none of these functions writes a primary classification.
"""
import re
import unicodedata


RPG = 'RPG'
ACTION = '动作/冒险'
SHOOTER = '射击'
CUES = {
    'action': r'parry|dodge|block attacks|combos?|platformer|platforming|beat.em.up|hack[- ]and[- ]slash',
    'shooting': r'shoot(?:er|ing)?|aim(?:ing)?|fire at|fps|shoot.em.up',
    'growth': r'level(?:l?ing)? up|levelling|leveling|experience points|gain experience|gain xp|grow stronger',
    'equipment': r'equipment|loot|gear|crafting|loadouts?',
    'build': r'classes|class|talents?|skill (?:points?|tree|trees|paths?)|character builds?|specializations?'
             r'|passive (?:abilities|skills)|(?:attribute|stat) points?|upgrade choices|customize your character',
}
_PATTERNS = {key: re.compile(r'\b(?:' + pat + r')\b') for key, pat in CUES.items()}
_OBJECT = re.compile(
    r'\b(?:class(?:es)?|skill(?:s| points?| trees?)?|abilities|talents?|talent trees?|'
    r'(?:attribute|stat) points?|speciali[sz]ations?|character builds?|passives?|perks?|'
    r'character attributes|your build|your character|upgrade choices)\b')
_VERB = re.compile(
    r'\b(?:choos(?:e|es|ing)|pick(?:s|ing)?|select(?:s|ing)?|allocat(?:e|es|ing)|'
    r'distribut(?:e|es|ing)|spend(?:s|ing)?|invest(?:s|ing)?|customi[sz](?:e|es|ing)|'
    r'speciali[sz](?:e|es|ing)|combin(?:e|es|ing)|assign(?:s|ing)?|'
    r'shap(?:e|es|ing)|design(?:s|ing)?|mix and match|build(?:s|ing)?)\b')
_EXCLUDE = re.compile(
    r"\b(?:not|never|without|cannot|no|unable|instead of|automatic(?:ally)?|optional(?:ly)?|"
    r"npc[s]?|companions? only|enemies|enemy|opponents?|boss(?:es)?|other players|"
    r"tutorial|planned|upcoming|trailer|inspired by|cosmetic[s]?|outfits?|appearance|"
    r"classroom|school|in the future|screenshot[s]?|for example)\b|n['’]t\b")
_SUBJECT = re.compile(
    r"(?:^|\b(?:you|players?)(?:['’]ll| (?:can|must|may|will|need to|have to))? |"
    r"\byour (?:task|goal) is to )(?:(?:freely|carefully|then|also|directly) ){0,2}$")
_FIELDS = ('short_description', 'about_the_game')


def sentences(short_description='', about_the_game=''):
    """Stable normalized sentences and exact predicate offsets for local model probes."""
    seen = set()
    for field, text in zip(_FIELDS, (short_description, about_the_game), strict=True):
        if not isinstance(text, str):
            raise ValueError('Expected English description strings')
        text = unicodedata.normalize('NFKC', text).lower()
        for number, raw in enumerate(re.split(r'[.!?\n]+', text), 1):
            sentence = ' '.join(raw.split()).strip(' *-•')
            if sentence and sentence not in seen:
                seen.add(sentence)
                yield field, number, sentence


def evidence(short_description='', about_the_game=''):
    """Yield cues separately from player-attributed choices, with no title or tag inputs."""
    hits, clauses = [], []
    for field, number, text in sentences(short_description, about_the_game):
        cues = [k for k, pattern in _PATTERNS.items() if pattern.search(text)]
        excluded = bool(_EXCLUDE.search(text))
        verb = None
        for match in _VERB.finditer(text):
            if _OBJECT.search(text, match.end(), match.end() + 96):
                verb = match
                break
        if not cues and not verb:
            continue
        subject = bool(verb and _SUBJECT.search(text[:verb.start()]))
        if verb and 'build' not in cues:
            cues.append('build')
        hits.append({
            'field': field, 'sentence': number, 'cues': cues, 'excluded': excluded,
            'choice': bool(verb and subject and not excluded),
        })
        if 'build' in cues:
            clauses.append({'field': field, 'sentence': number, 'text': text,
                            'excluded': excluded, 'predicate': verb.start() if verb else None})
    return hits, clauses


def summarize(hits):
    """Weak signals remain visible even when the sentence cannot establish agency."""
    return {
        'facets': [key for key in CUES if any(key in h['cues'] and not h['excluded'] for h in hits)],
        'choice': any(h['choice'] for h in hits),
    }


def inspect_store(record):
    if not isinstance(record, dict) or set(record) - set(_FIELDS):
        raise ValueError('Expected only short_description and/or about_the_game')
    hits, _ = evidence(**record)
    return {**summarize(hits), 'evidence': hits}


def assess(retained, proposed, features, *, protected=False):
    """Review the risk of losing RPG. Do not accept or apply a replacement class."""
    if type(protected) is not bool or not isinstance(features, dict) or set(features) != {
            'cue', 'choice', 'nli', 'srl'}:
        raise ValueError('Unexpected facet review fields')
    if any(type(features[k]) is not bool for k in ('cue', 'choice')) or any(
            features[k] is not None and type(features[k]) is not bool for k in ('nli', 'srl')):
        raise ValueError('Invalid signal state')
    if features['choice'] and not features['cue']:
        raise ValueError('Choice needs a corresponding cue')
    if protected:
        return {'retained': retained, 'reason': 'protected', 'suggestion': None}
    if retained != RPG or proposed not in (ACTION, SHOOTER):
        reason = 'outside_scope'
    elif any(features[k] for k in ('choice', 'nli', 'srl')):
        reason = 'build_conflict'
    elif features['cue']:
        reason = 'unresolved_cue'
    else:
        reason = 'no_build_evidence'
    return {'retained': retained, 'reason': reason, 'suggestion': None}
