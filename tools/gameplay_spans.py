"""Locate distinct player actions in anonymous prose. No genre inference or scoring."""
import re


CODES = ('B', 'L', 'P', 'Q', 'E')

# Only one-to-one substitutions. Even case folding can move a source offset.
_WIDTH = str.maketrans({
    **{i: i - 0xFEE0 for i in range(0xFF01, 0xFF5F)},
    **{ord(c): '-' for c in '‐‑‒–—−'},
    **{ord(c): ' ' for c in '\u00a0\u200b\u3000\t'},
})
_HIDE = re.compile(
    r'\[(url|quote|code)(?:=[^\]]*)?\].*?\[/\1\]|<a\b[^>]*>.*?</a>'
    r'|\[[^\]\n]*\]\([^)\n]*\)|(?:[a-z]{2,12}://|www\.)[^\s<>\],;。!]+'
    r'|“[^”]*”|「[^」]*」|《[^》]*》|‘[^’]*’|"[^"\n]*"|(?<!\w)\'[^\'\n]*\'(?!\w)'
    r'|\x60[^\x60]*\x60|^ *>[^\n]*|<[^>\n]+>', re.I | re.S | re.M,
)
# Preserve the subject of a list across commas. An explicit switch to the
# player, or a contrast, begins a fresh scope for negation and attribution.
_BREAK = re.compile(
    r'[.!?;。…\r\n]+|\b(?:but|however|whereas|yet)\b|但是?|然而|而是|却'
    r'|(?:,|\band\b|\bwhile\b|而) *(?=\b(?:you|players?)\b|你|玩家)|, *(?:then\b|然后|随后)', re.I,
)
_STOP = {
    'en': re.compile(
        r"\b(?:no|not(?! +only\b)|never|neither|nor|without|cannot|unable|forbidden|instead of|rather than"
        r"|unlike|similar to|inspired by|fans? of|reviews?|quotes?|guides?|editors?|tools?|maker|tutorials?"
        r"|vehicles?|ships?|spaceships?|cars?|tanks?|turrets?|bases?|soldiers?|units?|troops?|armies|army"
        r"|(?<!defeat )(?<!kill )(?<!fight )(?<!from )(?<!to )(?:npcs?|non[- ]player characters?|ai|"
        r"bots?|enemy|enemies|foes?|monsters?|opponents?|bosses|rivals?))\b|n['’]t\b", re.I,
    ),
    'zh': re.compile(
        r'不(?!仅|只|断|同|停|论|管|时)|未能|禁止|没法|没有|无法|无需|无须|并非|而非|无(?:招募|升级|选择)'
        r'|类似|就像|不像|借鉴|致敬|灵感来自|引用|评论|评测|攻略|教程|工具|编辑器|制作器|maker'
        r'|载具|车辆|坦克|飞船|战舰|飞机|赛车|炮塔|基地|军队|士兵|部队|兵种'
        r'|(?<!击败)(?<!打败)(?<!击杀)(?<!消灭)(?<!击倒)(?<!杀死)(?<!从)(?<!与)(?<!向)'
        r'(?:非玩家角色|敌人|敌方|对手|怪物|电脑|npcs?|boss|ai\b)', re.I,
    ),
}

_HERO = r'(?:characters?|hero(?:es)?|protagonists?|party members?|companions?)'
_DET = r'(?:(?:your|the|an?|own|each|new|unique|different|powerful|more|starting|various|legendary) ){0,3}'
_OWNER = rf"{_DET}(?:{_HERO}['’]s? {_DET})?"
_SKILL = r'(?:skills?|abilit(?:y|ies)|spells?|perks?)(?! (?:trees?|points?))'
_GEAR = r'(?:weapons?|equipment|gear|armou?r|swords?|shields?|guns?|bows?|axes?)'
_EN = {
    'B': rf'(?:choose|select|pick|customi[sz]e|change|switch) (?:from (?:\w+ ){{0,4}})?{_OWNER}'
         r'(?:character )?(?:class(?:es)?|(?:skill|talent) trees?|talents?|speciali[sz]ations?|builds?)'
         rf'|(?:allocate|assign|spend|invest|distribute|redistribute) {_OWNER}(?:skill|ability|talent|stat|attribute) points?'
         rf'|(?:invest|put|spend) {_DET}points? (?:in|into|on) {_DET}(?:skill trees?|skills?|attributes?|talents?)',
    'L': rf'(?:level(?: up)?|develop|upgrade|train|improve) {_DET}{_HERO}'
         r"(?!['’]| (?:skills?|abilit\w+|weapons?|gear|equipment|models?|portraits?|skins?|outfits?|classes?))"
         rf"|(?:raise|increase|improve) {_DET}{_HERO}['’]s (?:level|stats|attributes)"
         rf'|(?:{_HERO} )?(?:levels? up(?=\s*(?:$|and\b|or\b|by\b|as\b|through\b|to\b|in\b|,|:))'
         r'|(?:earn|gain|collect)s? (?:combat )?(?:xp|experience(?: points)?))',
    'P': rf'(?:recruit|enlist|gather|manage|assemble) {_DET}(?:companions?|party members?|adventurers?|heroes)'
         rf'|(?:build|form|assemble|create|manage|customi[sz]e) {_DET}(?:adventuring party|'
         r'(?:party|team|group) of (?:heroes|companions|adventurers|characters)|party(?! (?:of|with|game|mode|chat)))',
    'Q': rf'(?:accept|take on|undertake|complete|finish|resolve|follow|pursue|advance|progress through|embark on) {_DET}'
         r'(?:(?:main and side|main|side|story|branching|narrative)(?:-| )?(?:quests?|missions?)|quest(?:-| )?(?:lines?|chains?))'
         r'|(?:choices?|decisions?|dialogue options?) (?:you make |that |will |can |directly ){0,3}'
         r'(?:alter|change|shape|influence|affect|determine)s? (?:the |your |final |course of ){0,3}'
         r'(?:story|plot|narrative|endings?|relationships?)',
    'E': rf'(?:choose|select|pick|combine|mix and match|customi[sz]e|unlock|enhance|upgrade|improve|level up) {_OWNER}(?:{_SKILL}|{_GEAR})'
         rf'|(?:learn|master) {_OWNER}{_SKILL}|(?:equip|outfit|arm) (?:{_DET}{_HERO} with )?{_DET}{_GEAR}',
}
_ACTOR = r'(?:人物|角色|英雄|主角|同伴|伙伴)'
_SELF = r'(?:你的?|自己的?|每个|不同的?|各种|全新的?|新的?|更多的?|强大的?|独特的?|专属的?){0,3}'
_OWN = rf'{_SELF}(?:{_ACTOR}的?)?{_SELF}'
_ABILITY = r'(?:技能|能力|法术|魔法|招式)(?!点|树|分支)'
_ITEM = r'(?:武器|装备|防具|盔甲|铠甲|护甲|枪械|枪支|刀剑|长剑|盾牌|弓箭)'
_ZH = {
    'B': rf'(?:选择|挑选|自选|自定义|切换|定制|搭配|组合|构建){_OWN}(?:初始|战斗)?'
         r'(?:职业(?!生涯|球|车|选手|联赛)|天赋树?|技能树|技能分支|流派)'
         rf'|(?:分配|投入|消耗|使用|花费|重置){_OWN}(?:自由|可用的?)?(?:技能|天赋|属性|能力)点数?'
         rf'|(?:技能|属性|角色|天赋|自由)加点|(?:为|给){_ACTOR}加点',
    'L': rf'(?:培养|培育|养成|训练|升级|强化){_SELF}{_ACTOR}'
         r'(?!的|装备|技能|能力|武器|皮肤|模型|外观|头像|服装|道具|职业|天赋)'
         rf'|(?:提升|提高|增加){_SELF}{_ACTOR}的?(?:等级|属性|能力值)'
         rf'|{_ACTOR}(?:会|可以|将|也|不断){{0,2}}(?:升级(?!武器|装备|技能|能力|防具)|成长|获得经验值?)'
         r'|(?:获得|赚取|获取|积累)(?:角色|战斗)?经验值?|打怪升级',
    'P': rf'(?:招募|召集|管理|收集){_SELF}(?:伙伴|同伴|冒险者|英雄|角色)'
         rf'|(?:组建起?|打造|管理){_SELF}(?:一支)?(?:英雄|冒险者?|角色|勇者)(?:小队|团队|队伍|团)',
    'Q': rf'(?:接取|接受|领取|完成|执行|推进|解决|承担|跟随){_SELF}(?:一系列|多个|可选的?)?'
         r'(?:(?:主(?:线)?[、和与]?支线|主线|支线|分支|剧情|故事)任务|任务(?:线|链)|主线剧情)'
         r'|(?:选择|抉择|决定|决策|对话选项)(?:都|将|会|能|可以|直接|可能){0,4}'
         r'(?:改变|决定|塑造|影响|左右)(?:着|了|你的?|最终的?|角色的?|故事的?|与\w{1,6}的){0,3}'
         r'(?:剧情|故事|结局|人物关系|角色关系|关系)',
    'E': rf'(?:选择|搭配|组合|解锁|升级|提升|强化|改良|定制){_OWN}(?:{_ABILITY}|{_ITEM})'
         rf'|(?:学习|学会|习得|掌握){_OWN}{_ABILITY}'
         rf'|(?:(?:为|给){_SELF}{_ACTOR})?(?:穿戴|穿上|配备|换上|装备){_SELF}{_ITEM}',
}
_RULES = {
    'en': {k: re.compile(rf'\b(?:{v})\b'.replace(' ', ' +'), re.I) for k, v in _EN.items()},
    'zh': {k: re.compile(v) for k, v in _ZH.items()},
}
_AFTER = {
    'en': re.compile(r' +(?:(?:(?:for|of|on) +(?:a |the |your )?)?(?:vehicles?|cars?|ships?|tanks?|troops?|'
                     r'players?|friends?|units?|buildings?)|factories|factory|shops?|systems?|editors?|tools?|'
                     r'guides?|schedule|(?:is|are) (?:not|unavailable|disabled))\b', re.I),
    'zh': re.compile(r'扮演|工厂|商店|建筑|系统|编辑器|工具|教程|攻略|生产线|栏位?|不可用|已禁用'),
}


def mask_quoted(text: str) -> str:
    """Hide complete quotes, markup and links before taking a character window."""
    return _HIDE.sub(lambda m: '#' * len(m[0]), text.translate(_WIDTH))


def extract(text: str, lang: str) -> list[tuple[str, int, int]]:
    """First non-overlapping hit per code, in source order. Offsets are [start, end)."""
    if not isinstance(text, str) or not isinstance(lang, str) or lang not in _RULES:
        raise ValueError('Expected plain text and language en or zh')
    source = mask_quoted(text)
    result, seen = [], set()
    start = 0
    for boundary in _BREAK.finditer(source + '\n'):
        clause = source[start:boundary.start()]
        stop = _STOP[lang].search(clause)
        hits = []
        for code, pattern in _RULES[lang].items():
            if code in seen:
                continue
            for match in pattern.finditer(clause):
                if stop and match.end() > stop.start():
                    break
                if not _AFTER[lang].match(clause, match.end()):
                    hits.append((match.start(), -match.end(), code))
        for left, neg_right, code in sorted(hits):
            if code not in seen and (not result or start + left >= result[-1][2]):
                result.append((code, start + left, start - neg_right))
                seen.add(code)
        if len(seen) == len(CODES):
            break
        start = boundary.end()
    return result
