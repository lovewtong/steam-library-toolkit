"""Matched descriptions contrast control of an activity with a different role in the same setting."""

# Ordered as left and right class. Each pair changes what the player repeatedly does.
PAIRS = {
    'DM': (
        ('On the football pitch you dribble, pass and shoot to score goals.',
         'At the football club you recruit players, set tactics and negotiate contracts.'),
        ('At the race track you steer, brake, drift and overtake to set the fastest lap.',
         'At the race track you hire drivers, plan pit stops and invest in car development.'),
        ('In a sports league you control an athlete, time each shot and win matches.',
         'In a sports league you manage a team, schedule training and balance the budget.'),
        ('During the tournament you compete by serving, returning shots and hitting the ball.',
         'During the tournament you coach the team, decide the lineup and arrange transfers.'),
    ),
    'AS': (
        ('Against waves of enemies you dodge, parry and chain melee strikes.',
         'Against waves of enemies you aim, fire and reload weapons.'),
        ('In a city under attack you climb buildings, sneak past guards and fight up close.',
         'In a city under attack you track distant targets and shoot them with a rifle.'),
        ('To survive each level you jump across platforms, evade traps and time your attacks.',
         'To survive each level you shoot incoming waves and dodge patterns of bullets.'),
        ('During battles you block blows and combine punches, kicks and sword attacks.',
         'During battles you aim down the sights, conserve ammunition and fire at moving targets.'),
    ),
    'RA': (
        ('Between dungeon battles you develop a hero by choosing a class and allocating skill points.',
         'In dungeon battles you control a hero by dodging attacks and timing sword combos.'),
        ('Exploring the ruins, you shape your character through quest decisions and branching talents.',
         'Exploring the ruins, you leap across obstacles, climb walls and evade patrols.'),
        ('Throughout a fantasy adventure you build a party, equip companions and specialize their skills.',
         'Throughout a fantasy adventure you move, dodge and defeat bosses in close combat.'),
    ),
    'RS': (
        ('In a world at war you shape your hero through lasting quest choices and skill trees.',
         'In a world at war you aim a gun, shoot enemies and reload behind cover.'),
        ('As a space mercenary you choose a class, spend attribute points and build your character.',
         'As a space mercenary you track moving targets and shoot enemies with accurate bursts.'),
        ('In hostile territory you recruit companions and develop a party through quests and talents.',
         'In hostile territory you aim weapons and blast through waves of enemies.'),
    ),
    'RT': (
        ('Over a long campaign you develop individual heroes through quests, classes and equipment.',
         'Over a long campaign you command armies, position units and capture territory.'),
        ('As the leader you shape your party through dialogue choices and branching character builds.',
         'As the leader you allocate resources, plan moves and issue orders to your troops.'),
        ('During an invasion you develop a hero by choosing talents and completing personal quests.',
         'During an invasion you deploy defenders, construct fortifications and coordinate attacks.'),
    ),
}


def directions(embed):
    """Mean of paired differences, in the encoder's own space. Inputs are unit vectors."""
    return {key: sum(embed(a) - embed(b) for a, b in pairs) / len(pairs)
            for key, pairs in PAIRS.items()}


def project(vector, axes):
    """Return signed mean cosine differences, never interpreted as probabilities."""
    return {key: round(float(vector @ axis), 7) for key, axis in axes.items()}
