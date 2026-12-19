"""Clause-level, review-only evidence for ambiguous RPG / action or shooter pairs."""
import re
import unicodedata

if __package__:
    from . import priority_evidence as original
else:
    import priority_evidence as original


# An isolated genre tag or a weapon name does not establish the player's activity.
_ACTIVITY = {
    'A': re.compile(
        r'\b(?:platform(?:er|ers|ing| game)|jump(?:ing)? (?:over|across|between|from|through)|'
        r'wall[- ]jump(?:ing)?|double[- ]jump(?:ing)?|parkour|hack[- ](?:and|n)[- ]slash|'
        r"beat[ -]?(?:[’']?em|them)[ -]?up|brawl(?:ing|ers?)?|melee combat|sword(?:play| fighting)|"
        r'fighting game|close[- ]quarters combat|hand[- ]to[- ]hand|parr(?:y|ying)|'
        r'(?:chain|perform|unleash|execute|string together) (?:\w+ ){0,3}combos?|'
        r'slash (?:your way|through)|punch(?:ing)? and kick(?:ing)?)\b'),
    'S': re.compile(
        r"\b(?:shooters?|shoot[ -]?(?:[’']?em|them)[ -]?up|bullet hell|gunplay|gunfights?|"
        r'twin[- ]stick shooting|aim(?:ing)? and (?:shoot|fire)|shooting (?:game|combat|mechanics)|'
        r'you (?:can |must )?shoot|shoot (?:at|your|the|enemies|monsters|down|through)|'
        r'fire (?:\w+ ){0,2}(?:guns?|weapons?|projectiles?|bullets?)|'
        r'blast (?:your way|through)|first[- ]person shooting|third[- ]person shooting)\b|^shoot\b'),
}
_CONTEXT = re.compile(
    r"\b(?:no|not|neither|never|without|cannot|unable|instead of|optional(?:ly)?|mini[- ]?games?|"
    r"tutorials?|coming soon|planned|future update|trailer|side (?:mode|activity)|inspired by|"
    r"may add|for example|automatically|cosmetic|appearance|outfits?|skins?|classroom|school)\b|n['’]t\b")
_OTHER = re.compile(
    r"\b(?:other players?|(?:the )?system|the computer|enemies|opponents?|boss(?:es)?|npcs?|(?:the )?enemy)"
    r" (?:\w+ ){0,2}(?:can|will|shoot\w*|fire\w*|jump\w*|choose\w*|pick\w*|select\w*|assign\w*|"
    r"allocate\w*|gain\w*|level\w*|perform\w*|use\w*)\b")
_ROLE = re.compile(
    r'\b(?:choose|pick|select|assign|speciali[sz]e|mix and match|combine|customi[sz]e|configure|'
    r'reset|invest|distribute|allocate|spend|respec|shape|adjust|tailor|modify|build) '
    r"(?:(?!outfits?\b|weapons?\b|appearance\b|with\b|using\b|while\b|and\b)[\w’'-]+ ){0,6}"
    r'(?:class(?:es)?|attributes|(?:skill|attribute|talent|stat) points?|talents?|skill trees?|'
    r'abilities|skills?|passives?|perks?|speciali[zs]ations?|character builds?)\b|'
    r'\b(?:classes|skills|perks|abilities) to (?:choose|pick|select) from\b|'
    r'\b(?:allocate|spend|assign|invest|distribute) points (?:into|on|in|to|across) (?:your )?'
    r'(?:attributes|skills|stats|abilities)\b')
_HINTS = {
    'growth': r'level(?:s|l?ing)? up|gain (?:experience|xp)|experience points|grow stronger|'
              r'character (?:growth|development|progression)|permanent (?:upgrades?|progression)',
    'kit': r'classes|skill (?:trees?|points?)|talents?|perks?|character builds?|passive skills|'
           r'attributes|speciali[sz]ations?|stat points?',
    'party': r'(?:collect|recruit|train|raise|assemble|level up|develop|manage) (?:\w+ ){0,4}'
             r'(?:companions?|party|characters?|heroes|creatures|allies|team|squad)|party members?',
    'quest': r'quests?|dialogue choices|branching (?:story|narrative)|story[- ]driven',
    'gear': r'loot|equipment|gear|armou?r sets?',
}
_PATTERNS = {**_ACTIVITY, 'route': _ROLE, **{k: re.compile(r'\b(?:' + p + r')\b') for k, p in _HINTS.items()}}
SIGNALS = tuple(_PATTERNS)


def evidence(record):
    """Return observed and contested cues with positions, without titles or text."""
    if not isinstance(record, dict) or set(record) - {'short_description', 'about_the_game'}:
        raise ValueError('Only short_description and about_the_game are accepted')
    hits, seen = [], set()
    for field, part in original.fragments(**record):
        sentences = re.split(r'[.!?;\n]+', unicodedata.normalize('NFKC', part).lower())
        for n, sentence in enumerate(sentences, 1):
            for j, clause in enumerate(re.split(r'\b(?:but|whereas|however)\b', sentence), 1):
                text = ' '.join(clause.split()).strip(' ,*-•')
                if not text or text in seen:
                    continue
                seen.add(text)
                state = 'limited' if _CONTEXT.search(text) or _OTHER.search(text) else 'observed'
                for k, pattern in _PATTERNS.items():
                    if pattern.search(text):
                        hits.append(dict(cue=k, field=field, sentence=n, clause=j, state=state))
    positive = {h['cue'] for h in hits if h['state'] == 'observed'}
    limited = {h['cue'] for h in hits if h['state'] == 'limited'}
    return {'active': [k for k in SIGNALS if k in positive],
            'mixed': [k for k in SIGNALS if k in positive & limited], 'evidence': hits}


def screen(signals, partner, score, cutoff):
    """Return a diagnostic reason for a proposed departure from RPG."""
    if not isinstance(signals, dict) or set(signals) != {'active', 'mixed'}:
        raise ValueError('Expected active and mixed evidence')
    for keys in signals.values():
        if not isinstance(keys, list) or keys != [k for k in SIGNALS if k in keys]:
            raise ValueError('Unrecognized or unordered evidence')
    active, mixed = set(signals['active']), set(signals['mixed'])
    if not mixed <= active or partner not in ('A', 'S'):
        raise ValueError('Invalid evidence or gameplay partner')
    if mixed & {partner, 'route'}:
        return 'conflicting_context'
    if partner not in active:
        return 'activity_unconfirmed'
    if 'route' in active:
        return 'character_choice'
    hints = active.intersection(_HINTS)
    if len(hints) >= 2 and hints & {'growth', 'kit', 'party'}:
        return 'progression_context'
    if hints and score <= cutoff:
        return 'weak_margin_with_rpg_cues'
    return 'activity_supported'
