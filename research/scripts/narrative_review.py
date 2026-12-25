"""Exploratory review prompts for indirect choice language. Never a class prediction."""
import re
import unicodedata

if __package__:
    from . import cost_risk as risk
else:
    import cost_risk as risk


_SOCIAL = (r'(?:diplomacy|conversation system|negotiat(?:e|ing|ions?)|persua(?:de|ding|sion)|'
           r'dialogue|talk(?:ing)?|brib(?:e|ing|ery))')
_VIOLENCE = r'(?:beat (?:\w+ )?up|brawl\w*|shoot(?:ing)?|violence|fight(?:ing)?|kill(?:ing)?|armed combat)'
_LINK = r'\b.{0,88}\b(?:or|alternatively|instead of|rather than)\b.{0,44}\b'
_PROMPTS = {
    'social_or_force': re.compile(r'\b(?:' + _SOCIAL + _LINK + _VIOLENCE + '|' +
                                  _VIOLENCE + _LINK + _SOCIAL + r')\b'),
    'decide_fate': re.compile(r'\b(?:choose|determine|decide|shape|change|influence)\b.{0,32}\b'
                              r'(?:fate|destiny|ending|storyline|course of the story)s?\b'),
    'branching': re.compile(r'\b(?:branching (?:storylines?|plots?|quests?|narratives?)|'
                            r'(?:decisions?|choices?)\b.{0,40}\b(?:consequences|different endings))\b'),
}


def prompts(body):
    if not isinstance(body, dict) or body.keys() - {'short_description', 'about_the_game'}:
        raise ValueError('Expected only store descriptions')
    found = set()
    for _, part in risk.multi.model.text.fragments(**body):
        for clause in re.split(r'[.!?;\n]|,\s+(?=(?:you|your|the player)\b)', unicodedata.normalize('NFKC', part).lower()):
            clause = ' '.join(clause.split())
            if (risk.other_actor(clause)
                    or risk.multi.rpg_guard._CONTEXT.search(clause.replace('instead of', ''))):
                continue
            found.update(name for name, pattern in _PROMPTS.items() if pattern.search(clause))
    return [key for key in _PROMPTS if key in found]


def validate(cues, extra):
    if (not isinstance(cues, list) or cues != [k for k in risk._ROLE if k in cues]
            or not isinstance(extra, list) or extra != [k for k in _PROMPTS if k in extra]):
        raise ValueError('Malformed narrative signals')


def hold(result, extra):
    """Simulate sending contested RPG exits for review. No queue entry for protected rows."""
    validate(result['cues'], extra)
    return bool(result['eligible'] and result['current'] == 'R'
                and result['labels']['singleton'] != 'R' and extra)
