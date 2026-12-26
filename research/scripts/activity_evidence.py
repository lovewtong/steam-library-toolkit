"""Offline evidence of what players do, distinct from genre names and supporting mechanics."""
import re
import unicodedata

if __package__:
    from . import tag_overlap as prior
else:
    import tag_overlap as prior


actions = prior.previous.actions
A, P, S, RPG = prior.A, prior.P, prior.S, prior.RPG
# A task needs a player subject or an imperative. A named genre is a frame,
# not a task. A purpose clause can identify a mechanic serving another task.
_PLAYER = (r"(?:^|[:–—] *|\b(?:you(?:['’]ll)?|players?) "
           r"(?:(?:must|can|will|should) )?(?:(?:need|have) to )?)")
_ZH = r'(?:^|[:，,]|你|玩家)(?:必须|需要|可以|将要|将)?'
_RULES = {
    'puzzle_focus': (P, 'focus',
        r'\b(?:main focus (?:is|on)|emphasis on|focuses on|core gameplay is) (?:solving )?puzzles?',
        r'(?:核心玩法是|重点在于|专注于)(?:解谜|破解谜题)'),
    'puzzle_task': (P, 'task',
        _PLAYER + r'(?:solve|crack|complete) (?:the |a series of )?(?:(?:logic|physics|spatial|environmental) )?(?:puzzles|riddles)',
        _ZH + r'(?:解决|解开|破解)(?:各种|各类|一系列|逻辑|物理)?(?:谜题|谜语)'),
    'gun_task': (S, 'task',
        _PLAYER + r'(?:(?:shoot|blast|gun down|shoot down) (?:the |your |hordes of |waves of )?'
        r'(?:enemies|foes|aliens|monsters|zombies|targets)|aim and (?:shoot|fire)|aim (?:each|every) shot)',
        _ZH + r'(?:射击|射杀|击落|开火消灭)(?:成群的?|所有的?)?(?:敌人|目标|敌机|丧尸|怪物)'),
    'combat_task': (A, 'task',
        _PLAYER + r'(?:(?:cut|slash|hack) (?:down |through )?(?:hordes of |waves of )?(?:enemies|monsters|foes)'
        r'|(?:use|press) (?:the |your )?(?:\d+ )?attack buttons? to (?:perform|execute|chain) (?:attacks|combos)'
        r'|(?:block|dodge|parry) (?:enemy |incoming )?(?:attacks|strikes) and (?:counter|counterattack))',
        _ZH + r'(?:(?:砍杀|斩杀|劈砍)(?:成群的?|所有的?)?(?:敌人|怪物)|(?:招架|格挡)敌人的?攻击并反击)'),
    'platform_task': (A, 'task',
        _PLAYER + r'(?:jump|leap|dash|hop) (?:from platform to platform|(?:across|between|over) '
        r'(?:the |moving |floating )?(?:platforms|obstacles|gaps|traps))',
        _ZH + r'(?:在(?:移动|浮动)?平台之间跳跃|跳过(?:移动的?)?(?:障碍物|陷阱))'),
    'combat_frame': (A, 'frame',
        r'\b(?:fighting (?:action )?game|beat[- ](?:em|[’\x27]em)[- ]up|hack[- ]and[- ]slash|melee combat|boss battles?)',
        r'(?:格斗游戏|近战格斗|砍杀游戏|首领战斗)'),
    'gun_frame': (S, 'frame',
        r'\b(?:party|platform|arena|arcade|bullet[- ]hell|twin[- ]stick|first[- ]person|third[- ]person|top[- ]down) shooter'
        r'|\bshooting game|(?:\bthis|\bthe game|\[title\]) is a shooter',
        r'(?:射击游戏|第一人称射击|第三人称射击|俯视角射击)'),
    'combo_for_shots': (A, 'support',
        r'\bcombos? (?:to )?(?:power|powers|charge|charges) up your (?:long[- ]range )?(?:gun|shots|shooting)',
        r'连击(?:数|点数)?(?:来|以)?(?:强化|提升)(?:你的)?(?:射击|远程火力)'),
    'gun_mobility': (A, 'support',
        r'\b(?:guns|weapons) (?:are|as) (?:also )?(?:weapons and )?(?:mobility|movement) tools'
        r'|\buse your guns to (?:move through the air|perform aerial maneuvers)',
        r'(?:枪械|武器)(?:也可|可以|还可)(?:用来|用于)(?:移动|跳跃)'),
}
_PATTERNS = {
    lang: {key: re.compile(rf'(?a:(?:{rule[2]})\b)' if lang == 'en' else rule[3])
           for key, rule in _RULES.items()} for lang in ('en', 'zh')
}
_CONTEXT = re.compile(
    r'(?a:\b(?:inspired by|similar to|unlike|fans of|other games|optional|side activity|'
    r'bonus|mini[- ]?games?|cutscene|trailer|example|npcs?|guards?|visitors?|enemy (?:can|will)|'
    r'(?:guards|enemies|they|visitors) (?:can|will|must|shoot|solve)|automatically)\b)'
    r'|灵感来自|类似于|例如|动画中|可选|额外模式|小游戏|敌人(?:可以|会|将)|自动|警卫|系统会')


def _record(lang, field, cue):
    category, role = _RULES[cue][:2]
    return dict(language=lang, field=field, cue=cue, role=role, category=category)


def signals(en_short='', en_long='', zh_short='', zh_long=''):
    """Keep bounded, attributed cues only. Repetition never creates another vote."""
    result = []
    for lang, texts in (('en', (en_short, en_long)), ('zh', (zh_short, zh_long))):
        for field, raw in zip(actions.FIELDS, texts):
            if not isinstance(raw, str) or (lang == 'zh' and not actions.usable_chinese(raw)):
                continue
            text = unicodedata.normalize('NFKC', raw).casefold().replace('‐', '-').replace('‑', '-')
            found = set()
            for sentence in re.split(r'[.!?。！？\n]+', text):
                if actions._MODE.search(sentence):
                    continue
                for part in actions.previous._BREAK.split(sentence):
                    # A following list of presentation features cannot veto an
                    # earlier goal. Keep preceding negation and mode qualifiers.
                    clause = re.split(r', (?:\w+ )?(?:cutscenes?|trailers?)\b', ' '.join(part.split()), maxsplit=1)[0]
                    if _CONTEXT.search(clause) or actions.previous._INCIDENTAL.search(clause):
                        continue
                    positive = prior.previous._NEGATION.split(clause, maxsplit=1)[0]
                    found.update(k for k, pattern in _PATTERNS[lang].items() if pattern.search(positive))
            result.extend(_record(lang, field, k) for k in _RULES if k in found)
    return result


def validate(records, evidence):
    if not isinstance(records, list):
        raise ValueError('Expected activity records')
    seen = set()
    for item in records:
        if not isinstance(item, dict):
            raise ValueError('Malformed activity record')
        lang, field, cue = (item.get(k) for k in ('language', 'field', 'cue'))
        if (lang not in ('en', 'zh') or field not in actions.FIELDS or not isinstance(cue, str)
                or cue not in _RULES or item != _record(lang, field, cue)
                or (lang == 'zh' and field not in evidence['zh_fields']) or (lang, field, cue) in seen):
            raise ValueError('Unrecognized, duplicated or misattributed activity record')
        seen.add((lang, field, cue))
