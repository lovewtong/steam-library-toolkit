"""Offline suggestions for games tagged as both narrative and puzzle.

Keep concrete objectives separate from genre phrases. Neither predictions nor
the decision to defer may use an AppID, title, rating or the sampling stratum.
"""
import re
import unicodedata

if __package__:
    from . import benchmark_ablation as ab
else:
    import benchmark_ablation as ab


actions = ab.actions
P, N = actions.P, actions.N


def _instruction(action):
    # Match an imperative or a player assignment. A bare infinitive after
    # another subject ("they were asked to ...") is not a player goal.
    return (
        r"(?:^|[,:] *|\b(?:you(?:['’]ll)?|players?) "
        r"(?:(?:must|can|will|should|may) )?(?:(?:need|have) to )?"
        r"|\b(?:you['’]re|you are|players are|player is) (?:(?:asked|required|trained|expected) to|tasked with) "
        r"|\b(?:asks?|requires?|challenges?|instructs?|tells?) (?:you|players) to "
        r"|\byour (?:task|goal|job|mission|objective) is to "
        r"|\bthe (?:only )?way to (?:escape|advance|progress|win|survive|proceed) is to )"
        r"(?:(?:please|carefully|always|then) ){0,2}"
        # A tool or skill may intervene between the instruction and its purpose.
        r"(?:(?:use|consult|trust|rely on|tap into|draw on) your (?:[a-z-]+ ){1,4}to )?"
        rf"\b(?:{action})"
    )


# Express an observable task. Generic mystery, observation, exploration,
# plot twists and the existence of multiple endings are insufficient.
_RULES = {
    'spot_anomaly': (P,
        r'(?:spot|spotting|detect|detecting|report|reporting|identify|identifying|notice|find|find out|'
        r'finding|photograph|look for|search for|watch for|check for|keep an eye (?:out )?for) '
        r'(?:(?:the|an|all|any|each|every|strange|possible|subtle|unusual|hidden|environmental|'
        r'visual|paranormal|[0-9]+\+?) ){0,3}anomal(?:y|ies)'
        r'|(?:inspect|scan|check|monitor) (?:the |your )?(?:rooms?|street|hallway|surroundings|cameras?) for (?:any )?anomalies',
        r'(?:寻找|发现|找出|辨认|辨别|识别|观察|注意|留意|检查|记录|报告|上报|拍下|检测)(?:到|出)?'
        r'(?:所有的?|任何的?|场景中出现的|环境中的|周围的|细微的?|各种|是否有|出现的|不同的?){0,2}异常(?:之处|现象|情况|变化|物品|事件|行为|物件|点|的位置|(?=$|[\s，。、,！？!?；;：:]|时|后|并|就|则|和|或))'),
    'spot_difference': (P,
        r'(?:spot|find|identify|locate) (?:all |the |all the |[0-9]+ )?differences (?:between|in) '
        r'(?:the |two |these |both ){0,2}(?:pictures|images|scenes|photos|rooms|drawings)'
        r'|(?:compare|examine) (?:the |two ){0,2}(?:pictures|images|scenes) to (?:spot|find) (?:the )?differences',
        r'(?:找出|寻找|发现|分辨)(?:两张|两幅|两个)(?:图片|图画|照片|画面|场景)(?:中|之间)?的?(?:不同|差异)'
        r'|(?:找出|发现)(?:所有|全部|\d+处)(?:不同之处|差异)'),
    'hidden_object_goal': (P,
        r'(?:find|locate|uncover|collect|spot|search for) (?:all |the |all the |[0-9]+\+? )?'
        r'(?:carefully |well[- ]|cleverly )?hidden (?:items|objects|pieces)'
        r'|(?:complete|solve|search|play) (?:the |all |[0-9]+ )?hidden[- ]object (?:scenes|puzzles)',
        r'(?:寻找|找到|找出|搜寻|收集)(?:所有|全部|场景中|清单上|仔细|巧妙|精心){0,3}'
        r'(?:藏起来|隐藏|藏匿)的?(?:物体|物品|物件|道具|拼图碎片)'),
    'puzzle_progress': (P,
        r'(?:solve|complete|crack|work through|solving) (?:each|every|a sequence of|a variety of|'
        r'a series of|all(?: the)?|over [0-9]+|[0-9]+\+?) (?:logic |environmental |different |unique )?(?:puzzles?|riddles?)'
        r'|(?:solve|decipher|crack) (?:the |a )?(?:code|cipher|riddle|puzzle) to (?:unlock|open|escape|progress|advance)'
        r'|(?:align|rotate|turn) (?:the )?(?:mirrors|gears|tiles) to (?:connect|direct|guide|unlock|open)',
        r'(?:解开|破解|解答|完成)(?:每个|每一个|所有的?|各种各样的|一个又一个|一连串的?|\d+个)(?:逻辑|机关|环境)?(?:谜题|谜语)'
        r'|(?:解开|破解)(?:密码|机关|谜题)(?:后|来|才能|以)(?:解锁|开门|打开|通过|进入|逃出|前进)'),
    'dialogue_consequence': (N,
        r"\b(?:your|player(?:['’]s|s['’])?) (?:dialogue (?:choices|options)|decisions|responses) (?:will |can )?"
        r'(?:shape|alter|determine|change|affect|influence) (?:how (?:the )?story (?:ends|unfolds)|'
        r'which ending you (?:get|reach)|the (?:endings?|plot|story|narrative|storyline))'
        r'|' + _instruction(
            r'(?:choose|select) (?:your )?(?:replies|responses|dialogue options) to (?:unlock|change|shape) '
            r'(?:different |the )?(?:endings|story|narrative)'),
        r'(?:(?:你|玩家)的(?:对话(?:中的)?选择|回答|决定|回复)|(?:^|[,:] *)对话(?:中的)?选择)(?:会|可以|将会|将|直接){0,2}'
        r'(?:决定|改变|影响)(?:故事的?走向|剧情的?发展|故事的?结局|最终结局|结局)'),
}
_PATTERNS = {
    'en': {key: re.compile(rf'(?a:(?:{_instruction(en) if category == P else en})\b)')
           for key, (category, en, _) in _RULES.items()},
    'zh': {key: re.compile(zh) for key, (_, _, zh) in _RULES.items()},
}
_NONPLAYER = re.compile(
    r'(?a:\b(?:optionally|optional|example|imagine|rumou?rs?|legends?|scientists?|'
    r'enemy|enemies|background story|npcs?|(?:guards|officials|they|visitors) [^,]{1,64}, *\w+|'
    r'forbidden|prohibited|forbid|banned|automatically|the system|the computer)\b)'
    r'|例如|示例|举例|并非(?:本作|游戏|玩家|你)的?目标|警卫(?:会|将|负责|需要|必须)?(?:寻找|报告|发现)|科学家|可选|自动|传说|敌人|系统会|据说')
_NEGATION = re.compile(actions.previous._NEGATION.pattern + r'|禁止|严禁|不得|勿|切莫|请别')


def _record(lang, field, cue):
    return {'language': lang, 'field': field, 'cue': cue, 'category': _RULES[cue][0]}


def signals(en_short='', en_long='', zh_short='', zh_long=''):
    results = []
    for lang, fields in (('en', (en_short, en_long)), ('zh', (zh_short, zh_long))):
        for field, raw in zip(actions.FIELDS, fields):
            if not isinstance(raw, str) or (lang == 'zh' and not actions.usable_chinese(raw)):
                continue
            text = unicodedata.normalize('NFKC', raw).casefold().replace('‐', '-').replace('‑', '-')
            found = set()
            for sentence in re.split(r'[.!?。！？\n]+', text):
                if actions._MODE.search(sentence):
                    continue
                for part in actions.previous._BREAK.split(sentence):
                    part = ' '.join(part.split())
                    # 'Watch for' is a task. Watching someone else is incidental.
                    if (actions.previous._INCIDENTAL.search(part.replace('watch for ', 'look for '))
                            or actions._SECONDARY.search(part) or _NONPLAYER.search(part)):
                        continue
                    part = _NEGATION.split(part, maxsplit=1)[0]
                    found.update(cue for cue, pattern in _PATTERNS[lang].items() if pattern.search(part))
            results.extend(_record(lang, field, cue) for cue in _RULES if cue in found)
    return results


def validate(records, evidence):
    if not isinstance(records, list):
        raise ValueError('Expected objective records')
    seen = set()
    for item in records:
        if not isinstance(item, dict):
            raise ValueError('Malformed objective')
        lang, field, cue = (item.get(k) for k in ('language', 'field', 'cue'))
        if (lang not in ('en', 'zh') or field not in actions.FIELDS or not isinstance(cue, str)
                or cue not in _RULES or item != _record(lang, field, cue)
                or (lang == 'zh' and field not in evidence['zh_fields']) or (lang, field, cue) in seen):
            raise ValueError('Unrecognized, duplicate or misattributed objective')
        seen.add((lang, field, cue))


def decide(genres, tags, hits, roles, evidence, puzzle):
    """Frozen baseline and majority control, plus a targeted, reviewable alternative."""
    prev = ab.decide(genres, tags, hits, roles, evidence)
    validate(puzzle, evidence)
    full, majority = (prev['choices'][key] for key in ('full', 'majority'))
    choices = dict(full=full, majority=majority, objective=full, combined=majority)
    reason = prev['baseline_reason']
    old = [hit for lang in ('en', 'zh') for hit in evidence[lang]]
    if reason == 'outside_scope' or not {N, P} <= prev['counts'].keys():
        reason = 'outside_scope'
    elif reason in ('multiple_categories', 'language_conflict', 'no_matching_tag'):
        reason = 'prior_conflict'
    elif not puzzle:
        reason = 'no_objective'
    else:
        # Walking simulator describes presentation. It can coexist with a
        # concrete observation task, unlike explicit branching decisions.
        targets = {r['category'] for r in puzzle}
        targets.update(hit['category'] for hit in old if hit['cue'] != 'walking_sim')
        if len(targets) != 1:
            reason = 'conflicting_objectives'
            choices['combined'] = full
        else:
            target = next(iter(targets))
            reason = 'puzzle_goal' if target == P else 'story_decision'
            choices.update(objective=target, combined=target)
    return {'choices': choices, 'reason': reason, 'baseline_reason': prev['baseline_reason'],
            'matches': prev['matches'], 'counts': prev['counts'], 'majority': prev['majority']}
