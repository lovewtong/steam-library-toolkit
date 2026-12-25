"""Local role cues for the offline primary-gameplay experiment. No title or ID inputs."""
import re
import unicodedata

if __package__:
    from . import benchmark_calibration as calibration
else:
    import benchmark_calibration as calibration


ACTION = '动作/冒险'
SHOOTER = '射击'
PUZZLE = '休闲/益智'
STORY = '独立/其他'
_FIELDS = ('short_description', 'about_the_game')
_TOPICS = {
    'melee': (ACTION, r'melee(?: combat| attacks)?|close[- ]quarters combat', r'近战(?:格斗|攻击)?|近身格斗'),
    'shooting': (SHOOTER, r'shooting|gunplay|ranged (?:combat|attacks|weapons)|firearms|guns', r'射击|远程(?:战斗|攻击)|枪战'),
    'puzzle': (PUZZLE, r'puzzle[- ]solving|solving puzzles|puzzles?', r'解谜|解密玩法|谜题'),
    'narrative': (STORY, r'storytelling|(?:branching |interactive )?(?:story|narrative)|dialogue choices',
                  r'互动叙事|叙事|故事|剧情|对话选择'),
}
# Keep modifiers immediately adjacent to the activity. The object of a genre
# compound ("melee-focused shooter") is not necessarily the activity in focus.
_CUES = {}
for _name, (_category, _en, _zh) in _TOPICS.items():
    _CUES[_name + '_core'] = (_category, 'core',
        rf'(?:{_en})(?:[- ]focused| (?:is|are) (?:central|the (?:core|main focus|focus)|at the core))'
        rf'|(?:focuses on|focused on|cent(?:ers|res) on|main focus is|core gameplay is) (?:{_en})',
        rf'(?:以(?:{_zh})为(?:主|核心|中心)|(?:{_zh})(?:是核心|是主要玩法|为主)|(?:核心玩法是|主打)(?:{_zh}))')
    _CUES[_name + '_support'] = (_category, 'support',
        rf'(?:{_en}) (?:is|are) (?:only |purely |just )?(?:secondary|supportive|optional|a side activity|'
        rf'(?:used )?(?:(?:purely|only) )?for support|an optional (?:activity|mini[- ]?game))'
        rf'|(?:{_en}) (?:plays?|serves?) (?:only )?a (?:supporting|secondary|minor) role'
        rf'|optional (?:{_en})(?: mini[- ]?games?)?',
        rf'(?:(?:{_zh})(?:仅|只|仅仅)?(?:作为辅助|是辅助|起辅助作用|为辅|是可选的)|辅以(?:{_zh})|可选的?(?:{_zh})小游戏)')
_CUES.update({
    'narrative_frame': (STORY, 'frame',
        r'visual novel(?:[- ]style)? (?:storytelling|presentation|format|scenes?|style|elements)'
        r'|(?:told|presented) (?:as|through|in) (?:a )?visual novel|escape[- ]room visual novel',
        r'视觉小说(?:式|风格|形式|般的叙事)|以视觉小说(?:的)?形式|密室逃脱视觉小说'),
    'puzzle_task': (PUZZLE, 'task',
        r'(?:solve|solving|complete|crack|unravel) (?:the |a |an |a series of )?'
        r'(?:(?:intricate|challenging|logic|complex|environmental|interactive|spatial|physics|point-and-click) ){0,2}'
        r'(?:puzzles?|riddles?|puzzle[- ]dungeons?)|(?:point-and-click|logic) puzzles'
        r'|(?:find|collect|combine) (?:the )?clues (?:to|and) (?:escape|unlock|solve)',
        r'(?:解开|破解|解决)(?:各种|一系列|复杂的?)?谜题|(?:收集|寻找|找到)线索(?:并|来|以)逃(?:生|脱)'),
    'puzzle_progression': (PUZZLE, 'goal',
        r'(?:solve|solving|complete) (?:the |a |each |a series of )?(?:puzzles?|riddles?) '
        r'(?:in order )?to (?:progress|advance|escape|move forward|unlock the next|continue)'
        r'|(?:must|need to) solve (?:the |a |each )?(?:puzzles?|riddles?)',
        r'(?:解开谜题|解谜)(?:才能|来|以)(?:过关|推进|前进|逃脱)|必须解开谜题'),
    'consequential_choices': (STORY, 'goal',
        r'(?:your |dialogue |player )?choices (?:will |can )?(?:shape|determine|change|alter|affect|influence) '
        r'(?:the |your )?(?:narrative|story|plot|ending|endings)|(?:choose|decide) how the story ends',
        r'(?:你的选择|对话选项|剧情选择)(?:将会?|会)?(?:影响|改变|决定)(?:剧情|故事|结局)'),
})
_PATTERNS = {key: re.compile(rf'(?a:\b(?:{en})\b)|(?:{zh})') for key, (_, _, en, zh) in _CUES.items()}
_BREAK = re.compile(r'[.!?;。！？；\n]+|(?a:\b(?:but|yet|whereas|while)\b)|但(?:是)?|而是|然而|却')
_NEGATIVE = re.compile(
    r"(?a:\b(?:no|not|never|without|cannot|[a-z]+n['’]t|rather than|instead of|unlike|avoid)\b)"
    r'|不(?!仅|但|止)|并非|无需|没有|无须')
_INCIDENTAL = re.compile(
    r'(?a:\b(?:cutscenes?|flashbacks?|backstory|once upon a time|used to|years ago|watch(?:ing)?|'
    r'side (?:quest|mission)s?|(?:optional|bonus|challenge|arcade|multiplayer) (?:mode|level)s?|in (?:this|the|a) [a-z-]+ mode)\b)'
    r'|背景故事|过场动画|剧情中|多年前|曾经|支线|(?:可选|额外|挑战|多人)模式|模式中')
_OPTIONAL = re.compile(r'(?a:\b(?:optional(?:ly)?|mini[- ]?games?)\b)|可选|小游戏')


def signals(short_description='', about_the_game=''):
    """Return ordered, deduplicated cues. Never store the source prose."""
    result = []
    for field, value in zip(_FIELDS, (short_description, about_the_game)):
        if not isinstance(value, str):
            continue
        text = unicodedata.normalize('NFKC', value).casefold().replace('‐', '-').replace('‑', '-')
        found = set()
        for part in _BREAK.split(text):
            clause = ' '.join(part.split())
            if not clause or _INCIDENTAL.search(clause):
                continue
            clause = _NEGATIVE.split(clause, maxsplit=1)[0]
            for fragment in re.split('[,，]', clause):
                optional = _OPTIONAL.search(fragment)
                for key, pattern in _PATTERNS.items():
                    if key in found or (optional and _CUES[key][1] != 'support'):
                        continue
                    if pattern.search(fragment):
                        found.add(key)
        for cue, (category, role, _, _) in _CUES.items():
            if cue in found:
                result.append(dict(field=field, cue=cue, category=category, role=role))
    return result


def validate(roles):
    if not isinstance(roles, list):
        raise ValueError('Expected role records')
    seen = set()
    for hit in roles:
        if not isinstance(hit, dict) or set(hit) != {'field', 'cue', 'category', 'role'}:
            raise ValueError('Unexpected role fields')
        field, key = hit['field'], hit['cue']
        if (field not in _FIELDS or not isinstance(key, str) or key not in _CUES
                or _CUES[key][:2] != (hit['category'], hit['role']) or (field, key) in seen):
            raise ValueError('Unknown, inconsistent or duplicate role')
        seen.add((field, key))


def decide(case, roles):
    """Compare the previous rule, an explicit veto, and tagged primary alternatives."""
    validate(roles)
    base = calibration.preview_prediction(case.table, case.v2)
    prior = calibration._corroborated(case)
    result = dict(v2=base, corroborated=prior, guard=prior, roles=prior)
    if not case.eligible:
        return dict(result, reason='outside_scope')
    by_role = {role: {x['category'] for x in roles if x['role'] == role}
               for role in ('core', 'support', 'frame', 'task', 'goal')}
    core, support = by_role['core'], by_role['support']
    veto = prior in support or bool(core - {prior})
    if veto:
        result.update(guard=base, roles=base)
    goals = by_role['goal']
    if len(core | goals) > 1 or (core | goals) & support:
        return dict(result, reason='conflicting_evidence')
    tag = calibration.model.FEATURES.index('tag')
    tagged = {label for label, features in case.candidates.items() if features[tag]}
    # Only contrast the pair actually described. No inference from the absence of an action.
    if tagged not in ({ACTION, SHOOTER}, {PUZZLE, STORY}) or (core | goals) - tagged:
        return dict(result, reason='veto' if veto else 'no_unique_pair')
    explicit = core & tagged
    if explicit and support & (tagged - explicit):
        return dict(result, roles=next(iter(explicit)), reason='explicit_pair')
    if tagged == {STORY, PUZZLE}:
        task = PUZZLE in by_role['task'] and STORY in by_role['frame']
        if (task or PUZZLE in goals) and PUZZLE not in support and STORY not in core | goals:
            return dict(result, roles=PUZZLE, reason='puzzle_goal' if PUZZLE in goals else 'task_over_frame')
        if STORY in goals and PUZZLE in support:
            return dict(result, roles=STORY, reason='choice_over_optional_puzzle')
    return dict(result, reason='veto' if veto else 'insufficient_relation')
