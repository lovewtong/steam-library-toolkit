"""Offline gameplay profile. Text observations do not set the user's main class."""
import re
import unicodedata


CUES = {
    'shoot': r'shoot(?:s|ing|ers?)?|shoot[ -]em[ -]up|bullet hell|gunplay|firefights?|gunfights?|'
             r'aim and fire|fire (?:a |your )?(?:gun|weapon|projectile)s?|twin[- ]stick shooter|fps',
    'action': r'platform(?:ing|ers?| game)|melee|beat[ -]em[ -]up|hack[- ](?:and|n)[- ]slash|'
              r'jump(?:ing)? (?:over|across|from)|parr(?:y|ying)|sword(?:play| fighting)|'
              r'combos?|brawl(?:er|ing)?|hand[- ]to[- ]hand|close[- ]quarters combat|martial arts',
    'growth': r'levels? up|levell?ing up|experience points|gain (?:experience|xp)|grow stronger',
    'gear': r'equipment|loot|gear|loadouts?|craft(?:ing)? (?:items|weapons|armor)',
    'build_hint': r'classes|talents?|skill (?:trees?|points?)|character builds?|speciali[sz]ations?|'
                  r'(?:attribute|stat) points?|passive skills|build variety',
    'strategy': r'tower defense|turn[- ]based tactics|manage (?:your )?resources|command (?:your )?army|'
                r'real[- ]time strategy|manage (?:your )?(?:farm|city|kingdom|shop)',
    'puzzle': r'puzzles?|solve (?:the )?riddles?|logic games?',
    'story': r'branching (?:story|narrative|paths)|narrative[- ]driven|story[- ]driven|dialogue choices',
    'first_person': r'first[- ]person|fps',
    'third_person': r'third[- ]person',
    'top_down': r'top[- ]down|isometric',
    'coop': r'co[- ]?op(?:erative)?|cooperative play',
    'single': r'single[- ]player|solo play',
    'multi': r'multiplayer|pvp|player versus player',
    'explore': r'explor(?:e|ing|ation)|dungeon[- ]crawl(?:er|ing)?',
    'survive': r'surviv(?:e|al|ing)|waves of (?:enemies|monsters)',
}
_PATTERNS = {k: re.compile(r'\b(?:' + v + r')\b') for k, v in CUES.items()}
_NEGATIVE = re.compile(r"\b(?:never|without|cannot|not|no|unable|instead of)\b|n['’]t\b")
_LIMITED = re.compile(r'\b(?:optional(?:ly)?|mini[- ]?games?|tutorial|trailer|may add|planned|'
                      r'future update|for example|inspired by|side (?:mode|activity)|coming soon)\b')
_AUTOMATIC = re.compile(r'\b(?:automatic(?:ally)?|cosmetics?|outfits?|appearance|school|classroom)\b')
_ACTOR = r'(?:^|\b(?:you|players?)(?: (?:can|must|may|will|need to|have to))? |\byour goal is to )'
_CHOOSE = re.compile(
    _ACTOR + r'(?:freely |carefully |then )?(?:choose|pick|select|mix and match|combine|allocate|'
    r'spend|invest|distribute|customi[sz]e|assign|design|build|create|shape|unlock and combine)\b'
    r'(?:(?!\b(?:but|while|because|before|after|then|and the|as the)\b)[^,:!?;]){0,66}?'
    r'\b(?:class(?:es)?|skills?|perks?|talents?|abilities|passives?|builds?|speciali[zs]ations?|'
    r'attributes|skill trees?|(?:skill|attribute|stat|talent) points?)\b')
_OTHERS = re.compile(r'\b(?:other players|enemy|enemies|npc|boss|server|computer|system)\b')
_BRANCH = re.compile(r'\b(?:multiple|various|different|several|unique|\d+|two|three|four|five|six)'
                     r' (?:distinct |playable |character )?(?:classes|builds|skill trees)\b')
_FPS_RATE = re.compile(r'\b(?:\d+|frames per second|target|uncapped|low|high)\s*fps\b')
_FIELDS = ('short_description', 'about_the_game')
SIGNALS = (*CUES, 'choice')


def fragments(short_description='', about_the_game=''):
    """Keep both ends of the long description separate, even at a word boundary."""
    for value in (short_description, about_the_game):
        if not isinstance(value, str):
            raise ValueError('Expected English description strings')
    yield 'short', short_description
    yield 'start', about_the_game[:850]
    yield 'end', about_the_game[max(850, len(about_the_game) - 360):]


def profile(record):
    """Return source locations, including invalidated evidence, with no raw text or identity."""
    if not isinstance(record, dict) or set(record) - set(_FIELDS):
        raise ValueError('Only short_description and about_the_game are accepted')
    seen, evidence = set(), []
    for part, fragment in fragments(**record):
        clean = unicodedata.normalize('NFKC', fragment).lower()
        for number, raw in enumerate(re.split(r'[.!?\n;]+', clean), 1):
            text = ' '.join(raw.split()).strip(' *-•')
            if not text or text in seen:
                continue
            seen.add(text)
            text = _FPS_RATE.sub(' ', text)
            signals = [name for name, regex in _PATTERNS.items() if regex.search(text)]
            if _CHOOSE.search(text) or _BRANCH.search(text):
                signals.append('choice')
            for signal in signals:
                if _NEGATIVE.search(text):
                    state = 'negated_context'
                elif _LIMITED.search(text):
                    state = 'limited_context'
                elif signal == 'choice' and (_AUTOMATIC.search(text) or _OTHERS.search(text)):
                    state = 'unclear_actor_or_choice'
                else:
                    state = 'observed'
                evidence.append(dict(signal=signal, part=part, sentence=number, state=state))
    positive = {e['signal'] for e in evidence if e['state'] == 'observed'}
    limited = {e['signal'] for e in evidence if e['state'] != 'observed'}
    return {
        'observed': [k for k in SIGNALS if k in positive],
        'mixed': [k for k in SIGNALS if k in positive & limited],
        'evidence': evidence,
    }
