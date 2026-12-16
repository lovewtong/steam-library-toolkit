"""Review-only second pass for player choice. Never used by the frozen ranker."""
import re
import unicodedata

if __package__:
    from . import priority_evidence as original
else:
    import priority_evidence as original


_HINT = re.compile(
    r'\b(?:class(?:es)?|class system|character class|talents?|perks?|skill ?(?:trees?|points?|branches?)|'
    r'branch(?:es)? of skills|character builds?|builds|speciali[sz]ations?|passive skills|'
    r'customi[sz]able (?:skills|abilities|characters?)|(?:attribute|stat|talent) points?)\b')
_ROLE = r'(?:class(?:es)?|speciali[sz]ations?|skills?|perks?|talents?|abilities|passives?|attributes|stats)'
_POINTS = r'(?:skill|attribute|stat|talent) points?'
_CHOICE = r'(?:choose|pick|select|allocate|spend|assign|invest|distribute|mix and match|combine|customi[sz]e)'
_WHO = (r'(?:^|\b(?:you|players?)(?: (?:can|may|will|must|need to|have to))? |'
        r'\byou(?:ve|[’\']ve|[’\']ll) |^(?:before|after|at|on|during|when) [^,]{1,60}, )')
_DIRECT = re.compile(
    _WHO + r'(?:freely |carefully |then |also )?' + _CHOICE + r'\b(?: up to)?'
    r'(?: (?!and\b|while\b|before\b|after\b|without\b|but\b|with\b|to\b|using\b|that\b)'
    r"[\w’'-]+){0,6} (?:" + _ROLE + '|' + _POINTS + r')\b')
_ALLOCATION = re.compile(
    _WHO + r'(?:can )?(?:use|spend|invest|allocate|distribute|assign) (?:your |earned |these )?'
    + r'(?:' + _POINTS + r'\b.{0,85}\b(?:to|on|in|between|across)\b'
    r'|points (?:to|on|in|between|across) (?:your )?' + _ROLE + r'\b)')
_OPTIONS = re.compile(
    r'\b(?:classes|perks|speciali[sz]ations|talents|abilities|skills) to (?:choose|pick|select) from\b|'
    r'\b(?:your pick (?:from|of)|you (?:can )?(?:decide|control) (?:which|how))\b[^.!?;]{0,68}'
    r'\b(?:classes|skills|perks|abilities|builds?|skill ?trees?)\b|'
    r'\b(?:classes|skill ?trees?) (?:that |which )?you can (?:modify|customi[sz]e|adjust)\b')
_CUSTOM = re.compile(
    r'\b(?:customi[sz](?:e|ing)|tune|tuning|set up|setting up|adjust|modify|reset|respec)'
    r' (?:your |their |the |character |hero ){0,3}(?:builds?|skill ?trees?|skill sets?|skills|stats|attributes)\b|'
    r'\bcustomi[sz]able (?:skills|abilities|skill ?trees?|stats)\b')
_CONTEXT = re.compile(
    r"\b(?:other players?|enemy|enemies|opponents?|npcs?|boss(?:es)?|server|computer|system|"
    r"companion[s]?|cosmetics?|outfits?|appearance|skin[s]?|classroom|school|automatic(?:ally)?|"
    r"instead of|only the game|no longer|unable to)\b|n['’]t\b")
_PATTERNS = (('direct', _DIRECT), ('points', _ALLOCATION), ('options', _OPTIONS), ('configure', _CUSTOM))


def detect(record):
    """Keep hints, rejected contexts and clear expressions separate for inspection."""
    if not isinstance(record, dict) or set(record) - {'short_description', 'about_the_game'}:
        raise ValueError('Only description fields are accepted')
    seen, hits = set(), []
    for part, fragment in original.fragments(**record):
        normalized = unicodedata.normalize('NFKC', fragment).lower()
        for number, raw in enumerate(re.split(r'[.!?\n;]+', normalized), 1):
            sentence = ' '.join(raw.split()).strip(' *-•')
            if not sentence or sentence in seen:
                continue
            seen.add(sentence)
            reason = next((k for k, pattern in _PATTERNS if pattern.search(sentence)), None)
            if not reason and not _HINT.search(sentence):
                continue
            if original._NEGATIVE.search(sentence) or original._LIMITED.search(sentence) or _CONTEXT.search(sentence):
                state = 'excluded'
            else:
                state = 'explicit' if reason else 'hint'
            hits.append({'part': part, 'sentence': number, 'state': state, 'reason': reason or 'vocabulary'})
    states = {x['state'] for x in hits}
    if 'explicit' in states and 'excluded' in states:
        status = 'mixed'
    elif 'explicit' in states:
        status = 'explicit'
    elif 'hint' in states:
        status = 'hint'
    else:
        status = 'unobserved'
    return {'status': status, 'evidence': hits}
