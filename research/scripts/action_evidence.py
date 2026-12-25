"""Bilingual gameplay evidence for offline experiments only. Do not infer locale from a URL."""
import re
import unicodedata

if __package__:
    from . import gameplay_roles as roles, gameplay_signals as previous
else:
    import gameplay_roles as roles
    import gameplay_signals as previous


FIELDS = ('short_description', 'about_the_game')
P, N, A, S = roles.PUZZLE, roles.STORY, roles.ACTION, roles.SHOOTER

# Preserve the old identifiers. A phrase can identify a style without describing any action.
_ACTIONS = {
    **previous._RULES,
    'qualified_puzzle': (P,
        r'(?:solve|solving|complete|crack|untangle) (?:a |the |a series of )?'
        r'(?:(?:pixel|mind[- ]bending|brain[- ]teasing|brain[- ]tickling|argument|word|spatial|'
        r'math|exciting|accessible|challenging|clever|unique|tricky|ingenious|handcrafted|cryptic|'
        r'numerous|difficult|varied|mechanical|inventive|elaborate|visual|creative)[, ]+){1,3}(?:puzzles?|riddles?)',
        r'(?:破解|解开|解答|解决)(?:各种|各类|复杂的?|重重|不同的?|一系列|精巧的?|烧脑的?|'
        r'巧妙的?|机关|逻辑|推理|像素|棘手的?|具有挑战性的?){1,3}(?:谜题|谜团|难题|谜语)'),
    'escape_rooms': (P,
        r'escape (?:from )?(?:the |a |multiple )?(?:life[- ]threatening |locked )?puzzle rooms?'
        r'|(?:solve|complete|tackle) (?:the |a |multiple )?escape rooms?',
        r'(?:解开|破解)(?:机关|谜题).{0,6}逃(?:离|出)(?:危机四伏的?)?密室'),
    'decode_words': (P,
        r'(?:deduce|decipher|infer|figure out) (?:the )?meanings? of (?:the |unknown )?(?:words|symbols|glyphs)',
        r'(?:推理|推断|推测|解读)出?[^。，]{0,10}(?:词语|辞藻|单词|词汇|符号|文字)的?(?:含义|意义|意思)'),
    'match_testimony': (P,
        r'(?:match|compare|cross[- ]reference) (?:the )?(?:clues|evidence|statements|testimonies) '
        r'(?:against|to|with) (?:the )?(?:statements|evidence|testimonies|clues)'
        r'|(?:find|spot|identify|expose) (?:internal |logical )?contradictions',
        r'(?:寻找|找出|发现|识破)(?:证词|言辞|供词|陈述|逻辑)(?:中|里)?的?(?:矛盾|漏洞)|将证据与证词(?:匹配|比对)'),
    'arrange_objects': (P,
        r'(?:drag|sort|arrange|reorder) (?:them|(?:the )?(?:pieces|objects|tiles|cards|fragments|symbols)) '
        r'(?:in|into) (?:the )?(?:correct|right|chronological) order'
        r'|(?:deduce|deducing|infer) the (?:correct )?placement of (?:furniture|objects|pieces)',
        r'(?:拖动|排列|排序|拼接|还原|拖拽)[^。，]{0,10}(?:正确的?顺序|正确的?位置)|按正确的?顺序(?:排列|拼接)'),
    'combine_words': (P,
        r'(?:combine|combining|pick) (?:two |three )?words to (?:create|make|form) (?:items|objects|new words)',
        r'(?:组合|拼合|选择)(?:两|三)个(?:单词|词语)(?:来|以)?(?:生成|创建|制造|合成)(?:物品|道具|新词)'),
    'reconstruct_story': (N,
        r'(?:piece together|reconstruct) (?:the |a )?(?:story|narrative|past) (?:from|through|using) '
        r'(?:scattered |environmental |hidden )?(?:notes|letters|storytelling|memories|documents|recordings)',
        r'(?:通过|从)(?:散落的?|隐藏的?)?(?:笔记|信件|记录|录音|记忆)[^。，]{0,6}(?:拼凑|还原|重构)(?:出)?(?:故事|过去)'),
    'branch_by_choice': (N,
        r'(?:unlock|discover|experience) (?:multiple |different |branching )?(?:endings|outcomes|paths) '
        r'(?:based on|depending on) (?:your |the )?(?:choices|decisions|actions|how you play(?:ed)?)',
        r'(?:根据|取决于)(?:你|玩家)的?(?:抉择|选择|决定)[^。，]{0,8}(?:结局|分支|路线)'),
    'clear_stage': (A,
        r'(?:defeat|beat) all (?:the )?enemies (?:in the (?:room|dungeon|level) )?to '
        r'(?:open a portal|reach the next|advance to|clear the stage)',
        r'(?:击败|打败|消灭)(?:所有|全部)(?:敌人|怪物)(?:才能|即可|以)(?:过关|通关|进入下一|开启传送门)'),
    'cross_obstacles': (A,
        r'(?:jump|dash|leap|wall[- ]jump) (?:over|across|between) (?:the |deadly |moving )?(?:obstacles|gaps|chasms|traps)',
        r'(?:跳跃|跳过|跃过|跨越|冲过)(?:移动的?|致命的?|一道道)?(?:障碍物?|陷阱|深渊)'),
    'master_style': (A,
        r'master (?:a |the |your |different |multiple )?(?:unique |ultimate )?(?:fighting|combat) styles?',
        r'(?:精通|掌握|熟练运用)(?:多种|独特的?|不同的?)?(?:格斗|战斗)风格'),
    'aim_in_game': (S,
        r'aim (?:every|each|your) shot|aiming at (?:waves of |the )?(?:enemies|monsters|aliens)',
        r'(?:瞄准|瞄準)(?:每一枪|游戏中的敌人|屏幕上的目标)'),
}
_PHRASES = {
    'story_branches': (N,
        r'branching (?:narrative|storylines?|story|gameplay paths|dialogue)|choose[- ]your[- ]own[- ]adventure',
        r'(?:分支|多线|多分支)(?:叙事|故事|剧情|对话)|剧情分支'),
    'walking_sim': (N, r'walking simulator', r'步行模拟(?:游戏|器)|走路模拟器'),
    'deduction_game': (P, r'(?:deduction|logic|escape room|escape-room) game', r'(?:推理|逻辑|密室逃脱|推理解谜)游戏'),
    'action_style': (A, r'hack[- ](?:and|n)[- ]slash|(?:fast[- ]paced |skill[- ]based )?melee combat'
                     r'|(?:2d |3d |precision )?platforming challenges|action roguelike combat',
                     r'近战格斗|近战战斗|砍杀(?:战斗|玩法|游戏)|平台跳跃(?:挑战|玩法|游戏)'),
    'shooter_style': (S, r'(?:defensive|zombie|arcade|survival|twin[- ]stick|top[- ]down|'
                      r'side[- ]?scroll(?:ing)?|vertical|horizontal|multiplayer|arena|space|bullet hell|'
                      r'first[- ]person|third[- ]person|run[- ]and[- ]gun) shooter|shooting game',
                      r'射击(?:游戏|玩法|团队对战游戏|rogue(?:lite|like)游戏)|(?:横版|俯视角|第一人称|第三人称|街机)射击'),
}
_RULES = {**_ACTIONS, **_PHRASES}
_PATTERNS = {lang: {key: re.compile(rf'(?a:\b(?:{rule[1]})\b)' if lang == 'en' else rule[2])
                    for key, rule in _RULES.items()} for lang in ('en', 'zh')}
_SECONDARY = re.compile(
    r'(?a:\b(?:inspired by|in the style of|fans of|side activity|(?:survival|multiplayer|challenge) mode|'
    r'optional mode|unlike|other games|the enemy|enemies (?:can|will|must)|enemies shoot)\b)'
    r'|类似于|灵感来自|致敬|模式中|敌人(?:会|将|可以)|仅供|只在')
_MODE = re.compile(r'(?a:\b(?:survival|bonus|optional|multiplayer|challenge) modes?\b)|'
                   r'(?:额外|可选|生存|多人|挑战)模式')


def usable_chinese(value):
    """Conservative script check per field, not proof of language or translation quality."""
    if not isinstance(value, str):
        return False
    value = re.sub(r'\[(?:title|link)\]', '', value)
    han = len(re.findall(r'[\u3400-\u9fff]', value))
    return (han >= 12 and 2 * han >= sum(c.isalpha() for c in value)
            and not re.search(r'[\u3040-\u30ff\uac00-\ud7af]', value))


def _record(field, key):
    return {'field': field, 'cue': key, 'category': _RULES[key][0],
            'kind': 'action' if key in _ACTIONS else 'phrase'}


def _extract(lang, fields):
    hits = []
    for field, text in fields.items():
        if not isinstance(text, str):
            continue
        found = set()
        text = unicodedata.normalize('NFKC', text).casefold().replace('‐', '-').replace('‑', '-')
        # A mode description may continue after a colon or semicolon.
        sentences = re.split(r'[.!?。！？\n]+', text)
        for part in (part for s in sentences if not _MODE.search(s) for part in previous._BREAK.split(s)):
            clause = ' '.join(part.split())
            if not clause or previous._INCIDENTAL.search(clause) or _SECONDARY.search(clause):
                continue
            clause = previous._NEGATION.split(clause, maxsplit=1)[0]
            for key, pat in _PATTERNS[lang].items():
                if key not in found and pat.search(clause):
                    found.add(key)
        hits.extend(_record(field, k) for k in _RULES if k in found)
    return hits


def signals(en_short='', en_long='', zh_short='', zh_long=''):
    en = dict(zip(FIELDS, (en_short, en_long)))
    zh = {k: v for k, v in zip(FIELDS, (zh_short, zh_long)) if usable_chinese(v)}
    return {'en': _extract('en', en), 'zh': _extract('zh', zh), 'zh_fields': list(zh)}


def validate(evidence):
    if not isinstance(evidence, dict) or set(evidence) != {'en', 'zh', 'zh_fields'}:
        raise ValueError('Expected separate English and Chinese signals')
    fields = evidence['zh_fields']
    if not isinstance(fields, list) or fields != [f for f in FIELDS if f in fields]:
        raise ValueError('Unexpected Chinese coverage')
    for lang in ('en', 'zh'):
        if not isinstance(evidence[lang], list):
            raise ValueError('Expected signal list')
        seen = set()
        for item in evidence[lang]:
            if not isinstance(item, dict):
                raise ValueError('Malformed action record')
            key, field = item.get('cue'), item.get('field')
            if (not isinstance(key, str) or key not in _RULES or field not in FIELDS
                    or (lang == 'zh' and field not in fields) or item != _record(field, key)
                    or (field, key) in seen):
                raise ValueError('Unrecognized, duplicated or inconsistent action record')
            seen.add((field, key))


def decide(case, role_hits, evidence):
    """A single aligned candidate may replace a no-signal fallback. Repetition gives no weight."""
    validate(evidence)
    before = roles.decide(case, role_hits)
    old = before['roles']
    out = dict(v2=before['v2'], roles=old, english=old, bilingual=old)
    if not case.eligible or role_hits or case.description['decision'] != 'no_signal':
        return dict(out, reason='outside_scope')
    tag = roles.calibration.model.FEATURES.index('tag')
    tagged = {label for label, vector in case.candidates.items() if vector[tag]}
    en, zh = ({hit['category'] for hit in evidence[lang]} for lang in ('en', 'zh'))
    if len(en) == 1 and en <= tagged:
        out['english'] = next(iter(en))
    combined = en | zh
    if not combined:
        return dict(out, reason='no_evidence')
    if len(combined) > 1:
        return dict(out, reason='language_conflict' if en and zh and en != zh else 'multiple_categories')
    if not combined <= tagged:
        return dict(out, reason='no_matching_tag')
    out['bilingual'] = next(iter(combined))
    return dict(out, reason='both' if en and zh else 'english_only' if en else 'chinese_only')
