"""Player predicates for the offline RPG experiment. Keep evidence, never store text."""
import re
import unicodedata

if __package__:
    from . import action_evidence as actions
else:
    import action_evidence as actions


A, S, RPG = actions.A, actions.S, 'RPG'

# A player subject, a stated objective or an imperative starts a task.
# Do not inherit the subject across an arbitrary comma or "and".
_PLAYER = (r"(?:^|\b(?:you(?:['’]ll)?|players?) (?:(?:can|must|will|should) )?(?:(?:need|have) to )?"
           r"|\byour (?:goal|task|objective|mission) is to |\b(?:requires?|asks?|challenges?) you to )"
           r"(?:(?:carefully|precisely|manually|repeatedly|then) ){0,2}")
_ZH = r'(?:^|你|玩家|你的目标是)(?:需要|必须|可以|将要|将)?(?:亲自|手动|不断|反复|精准)?'
# Do not treat a generic encounter as proof of either direct control or a particular style.
_RULES = {
    'timed_combat': (A, 'task',
        r'(?:time|chain|combine|link|master|perform|execute|land) (?:your |together |the )?'
        r'(?:perfect timing and )?'
        r'(?:(?:light|heavy|powerful|perfect|devastating|melee|combo|basic|special|precise|well-timed) ){0,2}'
        r'(?:attacks?|combos?|parries|dodges?|strikes?|counterattacks?)'
        r'|(?:dodge|block|deflect|parry|evade) (?:the |your |enemy |incoming |their ){0,2}(?:attacks?|strikes?|blows?)',
        r'(?:格挡|闪避|躲避|招架|弹反)(?:对手|敌人|敌方|怪物|来袭)?的?(?:攻击|重击|招式)'
        r'|(?:打出|衔接|释放|组合|施展)(?:华丽的?|连续的?|强力的?|轻重)?(?:连招|连击|组合技)'),
    'traversal': (A, 'task',
        r'(?:climb|scale|jump (?:up|over)|leap (?:over|across)|dash (?:over|across)) '
        r'(?:the |a |between |over )?(?:moving |steep |floating |dangerous )?(?:walls?|platforms?|cliffs?|gaps?|obstacles?)'
        r'|(?:use|master) (?:your |the )?(?:gliding|jumping|dashing|wall[- ]jump) (?:action |ability )?'
        r'(?:with (?:[a-z-]+ ){1,3})?(?:skillfully )?to (?:reach|cross|clear) (?:the |a )?(?:goal|gap|finish line|platforms?)',
        r'(?:攀爬|爬上|跃过|跳过|飞跃|跨越)(?:陡峭的?|移动的?|悬浮的?)?(?:墙壁|高墙|悬崖|障碍物|平台|深渊)'),
    'aimed_play': (S, 'task',
        r'(?:aim at|take aim at|target|shoot at|fire at|line up shots? (?:at|on)) '
        r'(?:the |your |moving |waves of |hordes of ){0,2}(?:targets?|enemies|foes|aliens|monsters|zombies|enemy ships)'
        r'|(?:aim|line up|time|land|take) (?:your |each |every |precise |careful ){1,2}shots?'
        r'|(?:shoot|blast|fire) your way through (?:waves of |hordes of )?(?:enemies|aliens|monsters|zombies)'
        r'|(?:fire|launch|cast|shoot) (?:your |magic |powerful )?(?:shots|spells|projectiles|arrows) at (?:the )?(?:enemies|targets|foes)'
        r'|(?:aim|shoot) (?:and |then )(?:shoot|reload|fire|dodge)',
        r'(?:瞄准|射击|击落)(?:远处的?|移动的?|成群的?|一波波的?)?(?:敌机|敌人|目标|怪物|僵尸|靶子)|瞄准(?:并|再)(?:射击|开火)'),
    'repeated_shots': (S, 'task',
        r'(?:each|every) shot you (?:take|fire)',
        r'你(?:的)?每一次(?:射击|瞄准)'),
    'encounter': (A, 'encounter',
        r'(?:fight|defeat|battle|face|slay|beat|take on|overcome|survive|shatter|slash through|cut through) '
        r'(?:a |the |your |against )?(?:(?:powerful|nightmarish|dangerous|mighty|fierce|endless|demonic|challenging) ){0,2}'
        r'(?:boss(?:es)?|hordes|waves of (?:enemies|monsters|foes))',
        r'(?:对抗|直面|迎战|击败|挑战|战胜)(?:各种|成群的?|一波波的?|强大的?|凶猛的?)?(?:首领|头目|boss|敌群|兽群|怪物)'),
    'class_choice': (RPG, 'build',
        r'(?:select|pick|choose|switch between) (?:from |between )?(?:your |a |one of |the ){0,2}'
        r'(?:[0-9]+ |two |three |four |five |six |several |many )?(?:distinct |different |unique |playable )?'
        r'(?:(?:starting|character|hero) )?class(?:es)?(?! (?:in school|at school))',
        r'(?:自由)?(?:选择|切换|挑选)(?:你的|自己的)?(?:初始|角色|战斗)?职业'),
    'skill_path': (RPG, 'build',
        r'(?:(?:select|pick|choose) (?:your |a )?(?:character |starting )?class and )?'
        r'(?:invest|put|spend|distribute|assign|allocate) (?:your |earned |available |[0-9]+ ){0,2}'
        r'(?:(?:talent|attribute|stat|skill) points|points (?:in|into|on) (?:your |the )?(?:skills|stats|attributes|talents))'
        r'|(?:choose|unlock|develop|customize) (?:your |a |the )?(?:skill tree|talent tree|specialization)',
        r'(?:(?:选择|挑选)(?:初始|角色)?职业并)?(?:分配|投入|消耗)(?:你的|自己的|获得的|\d+)?(?:技能|天赋|属性)点'
        r'|(?:选择|解锁|定制)(?:你的)?(?:技能树|专精|天赋树)'),
    'growth': (RPG, 'growth',
        r'(?:upgrade|strengthen|power up|level up|improve|develop) (?:your |a |the )?'
        r'(?:characters?|heroes|hero|party members?)|level up(?=$|,| and | to | by )',
        r'(?:提升|强化|升级|培养)(?:你的|自己的)?(?:角色|英雄|人物)(?:等级|属性|技能)?'),
    'melee_style': (A, 'frame',
        r'hack[- ](?:and|n)[- ]slash|beat[ -]?[’\x27]?em[ -]?up|melee combat|fighting game|'
        r'hand[- ]to[- ]hand combat',
        r'近战格斗|格斗游戏|砍杀(?:游戏|战斗|玩法)'),
    'traversal_style': (A, 'frame', r'jump[- ]action game|precision platformer', r'平台跳跃(?:游戏|玩法)'),
    'ranged_style': (S, 'frame',
        r"(?:shoot|blast)[ -]?[’']?em[ -]?up|(?:spell[- ]shooting|shooting survivor|twin[- ]stick shooting) "
        r'(?:action|game)|(?:looter|tactical|multiplayer|side[- ]scrolling|space|vertical|horizontal) shooter',
        r'射击(?:生存|闯关|街机)游戏|卷轴射击|射击玩法'),
    'rpg_support': (RPG, 'support',
        r'(?:with|featuring) (?:light |some |minor )?rpg (?:elements|mechanics)|rpg elements are secondary',
        r'(?:辅以|带有|含有)(?:少量|轻度)?(?:rpg|角色扮演)(?:要素|元素)'),
}
_EXCLUDE = re.compile(
    r'(?a:\b(?:automatically|automatic|auto[- ]?(?:aim|shoot(?:ing)?|fires?|attacks?|battler)|idle|'
    r'non[- ]player|optional(?:ly)?|for example|inspired by|similar to|fans of|trailer|'
    r'background story|spectator|instead of|in the style of|npcs?|as an example|tutorial only|'
    r'other players|camera|photography|photos?|basketball|soccer|golf|classroom|school|lectures?)\b)'
    r'|自动|可选|挂机|例如|灵感来自|类似于|预告片|剧情中|旁观|支线|仅在教程|拍照|摄影')
_NEGATIVE = re.compile(actions.previous._NEGATION.pattern + r'|禁止|不得|无须|勿|别再')
_PATTERNS = {}
for _lang, _column in (('en', 2), ('zh', 3)):
    _PATTERNS[_lang] = {}
    for _cue, _rule in _RULES.items():
        _prefix = ''
        if _rule[1] not in ('frame', 'support') and _cue != 'repeated_shots':
            _prefix = _PLAYER if _lang == 'en' else _ZH
        _pat = _prefix + '(?:' + _rule[_column] + ')'
        _PATTERNS[_lang][_cue] = re.compile(rf'(?a:\b{_pat}\b)' if _lang == 'en' else _pat)


def _record(lang, field, cue):
    category, role = _RULES[cue][:2]
    return dict(language=lang, field=field, cue=cue, category=category, role=role)


def signals(en_short='', en_long='', zh_short='', zh_long=''):
    result = []
    for lang, texts in (('en', (en_short, en_long)), ('zh', (zh_short, zh_long))):
        for field, raw in zip(actions.FIELDS, texts):
            if not isinstance(raw, str) or (lang == 'zh' and not actions.usable_chinese(raw)):
                continue
            text = unicodedata.normalize('NFKC', raw).casefold().replace('‐', '-').replace('‑', '-')
            found = set()
            for sentence in re.split(r'[.!?。！？\n]+', text):
                if (actions._MODE.search(sentence) or actions.previous._INCIDENTAL.search(sentence)
                        or _EXCLUDE.search(sentence)):
                    continue
                for part in actions.previous._BREAK.split(sentence):
                    clause = ' '.join(part.split()).lstrip('•▶- ')
                    if _NEGATIVE.search(clause):
                        continue
                    found.update(key for key, pat in _PATTERNS[lang].items() if pat.search(clause))
            result.extend(_record(lang, field, key) for key in _RULES if key in found)
    return result


def validate(records, evidence):
    if not isinstance(records, list):
        raise ValueError('Expected a list of player tasks')
    seen = set()
    for r in records:
        if not isinstance(r, dict):
            raise ValueError('Invalid player evidence')
        lang, field, cue = (r.get(k) for k in ('language', 'field', 'cue'))
        if (lang not in ('en', 'zh') or field not in actions.FIELDS or not isinstance(cue, str)
                or cue not in _RULES or r != _record(lang, field, cue)
                or (lang == 'zh' and field not in evidence['zh_fields']) or (lang, field, cue) in seen):
            raise ValueError('Unknown, duplicated or misattributed player evidence')
        seen.add((lang, field, cue))
