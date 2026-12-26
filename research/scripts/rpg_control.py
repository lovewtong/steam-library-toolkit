"""Additional player-control checks frozen after the first panel, before the second."""
import re
import unicodedata

if __package__:
    from . import rpg_guard as base
else:
    import rpg_guard as base


_PATTERNS = {
    'automatic': re.compile(
        r'\b(?:auto[- ]?(?:attack|aim|battle|combat|shoot|fir)(?:s|ing|e|es)?|'
        r'(?:attacks?|weapons?|spells?|guns?|rifles?|turrets?|combat) (?:\w+ ){0,3}'
        r'(?:on (?:its|their) own|automatic(?:ally)?|by itself)|'
        r'(?:you|player) (?:shoot|attack|fire)s? automatically|automatically (?:shoot|attack|fire)s?|(?:do|does) the fighting for you)\b'),
    'manual': re.compile(
        r'\b(?:manually (?:swing|attack|aim|shoot|fire)|aim (?:your|the) (?:gun|fire|weapon)|'
        r'(?:aim|attack|shoot|fire) manually|actively (?:swing|wield)|pull the trigger)\b'),
    'direct_A': re.compile(
        r'\b(?:platform (?:levels?|adventure|challenges?)|melee (?:attacks?|weapons?|combos?)|'
        r'close combat|bare[- ]hand(?:ed)? combat|martial arts|sword attacks?|dash[- ]punch|'
        r'(?:hack|slash|punch|block|dash|dodge),? (?:\w+ )?(?:and |or )?(?:slash|punch|kick|dash|'
        r'dodge|block|strike|parry|sprint|reposition)|(?:light and )?heavy attacks?)\b'),
    'direct_S': re.compile(
        r'\b(?:shoot (?:\w+ ){0,3}(?:enemies|monsters|zombies|waves|aliens|targets)|'
        r'(?:need|have) to shoot|aim,? (?:and )?fire|(?:shoot|fire) and reload|'
        r'(?:pilot|fly) (?:\w+ ){0,3}(?:ship|fighter)[^.]{0,40}\bshoot|'
        r'(?:reload|aim|fire) (?:\w+ ){0,3}(?:revolver|rifle|pistol|shotgun)|'
        r'(?:bullet[- ]hell|arcade) (?:shmup|stg)|shmup)\b'),
    'broad_A': re.compile(
        r'\b(?:action[- ]adventure|metroidvania|action platform|platform stages?|'
        r'(?:skill[- ]based|first[- ]person|real[- ]time|physical) combat|'
        r'stealth|lurking in the shadows|evade (?:your )?(?:enemies|opponents))\b'),
    'broad_S': re.compile(r'\b(?:ammunition|reload(?:ing)?|gunfire|revolver|rifles?|first[- ]person shooter)\b'),
}
CONTROL = tuple(_PATTERNS)


def detect(record):
    if not isinstance(record, dict) or set(record) - {'short_description', 'about_the_game'}:
        raise ValueError('Only description fields are accepted')
    hits, seen = [], set()
    for part, fragment in base.original.fragments(**record):
        text = unicodedata.normalize('NFKC', fragment).lower()
        for n, segment in enumerate(re.split(r'[.!?;\n]+', text), 1):
            for j, raw in enumerate(re.split(r'\b(?:but|whereas|however|while)\b', segment), 1):
                clause = ' '.join(raw.split()).strip(' ,*-•')
                if not clause or clause in seen:
                    continue
                seen.add(clause)
                for cue, pattern in _PATTERNS.items():
                    if not pattern.search(clause):
                        continue
                    # Automatic combat is a warning. Do not discard that word as a cosmetic qualifier.
                    scope = clause.replace('automatically', '') if cue == 'automatic' else clause
                    if not (base._CONTEXT.search(scope) or base._OTHER.search(scope)):
                        hits.append(dict(cue=cue, field=part, sentence=n, clause=j))
    return {'observed': [c for c in CONTROL if any(h['cue'] == c for h in hits)], 'evidence': hits}


def compare(decision, partner, signals, controls):
    """A second-stage variant. Retain every original intervention outside R departures."""
    if not isinstance(controls, list) or controls != [k for k in CONTROL if k in controls]:
        raise ValueError('Unexpected control cues')
    labels = decision['labels']
    reason = decision['reason']
    if labels['retain'] != 'R' or labels['baseline'] == 'R':
        return labels['baseline'], reason
    active = set(signals['active'])
    if 'automatic' in controls:
        return 'R', 'mixed_control' if 'manual' in controls else 'automatic_combat'
    if {partner, 'route'} & set(signals['mixed']) or 'route' in active:
        return 'R', 'contested_or_choice'
    hints = active.intersection(base._HINTS)
    clear = partner in active or 'direct_' + partner in controls
    broad = 'broad_' + partner in controls
    strong = decision['margin'] > decision['cutoff']
    if not clear and not (broad and strong):
        return 'R', 'activity_unconfirmed'
    if len(hints) >= 2 and hints & {'growth', 'kit', 'party'}:
        if hints != {'gear', 'growth'} or not (clear and strong):
            return 'R', 'progression_context'
    if hints - {'gear'} and not strong:
        return 'R', 'weak_margin_with_rpg_cues'
    return partner, 'direct_control' if clear else 'supported_by_margin'
