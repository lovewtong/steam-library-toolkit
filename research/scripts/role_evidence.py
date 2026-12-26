"""Observable RPG wording and player actions in a single anonymous description."""
import re


CODES = frozenset({'explicit', 'hybrid', 'quest', 'party', 'build', 'growth', 'choice'})

# Use one-to-one translations so that offsets also index the unmodified source.
# In particular, masking must never case-fold or normalize the surrounding prose.
_WIDTH = str.maketrans({
    **{i: i - 0xFEE0 for i in range(0xFF01, 0xFF5F)},
    **{ord(c): '-' for c in '‐‑‒–—−'},
    **{ord(c): ' ' for c in '\u200b\u3000'},
})
_MENTION = re.compile(
    r'(?<![a-z])(?:(?:(?:mmo[acjst]?|tt|[cdjkmstw])[\s._-]*|a[._-]*)?r[\s._-]*p[\s._-]*gs?'
    r'|role[\s_-]*play(?:ing)?(?:[\s_-]*games?)?)(?=$|[^a-z]|maker(?![a-z]))'
    r'|角\s*色\s*扮\s*演(?:[类類]?[游遊][戏戲])?', re.I,
)


def strip_mentions(text: str) -> str:
    """Blank just the genre names, preserving original offsets and action text."""
    masked = list(text)
    for match in _MENTION.finditer(text.translate(_WIDTH)):
        masked[match.start():match.end()] = ' ' * len(match[0])
    return ''.join(masked)


# Resolve genre evidence locally. A tool name, comparison or audience is not
# a self-description. Keep names independent of the description's language.
_REFERENCE = re.compile(
    r'\b(?:like|unlike|inspired by|based on|similar to|homage to|imitation of|reminiscent of|style of|fans? of)\b'
    r'|\b(?:fire|shoot|wield|launch|equip) (?:an? |the |your )?$'
    r'|类似|如同|仿佛|就像|不像|借鉴|致敬|灵感来自|发射|火箭筒'
)
_NOT_GENRE = re.compile(
    r'^[\s-]*(?:maker|engine|editor|inspired|like|style|fans?|lovers?|enthusiasts?|as|launcher|free)(?![a-z])'
    r'|^\s*的?(?:制作|製作|引擎|编辑器|爱好者|粉丝|风格|式|一样|那样|般|启发|灵感|致敬|火箭筒)'
)
_WEAK = re.compile(
    r'^[\s-]*(?:elements?|mechanics?|systems?|features?|aspects?|progression|components?|hybrid|lite)(?![a-z])'
    r'|^\s*(?:类|式)?的?(?:元素|要素|机制|系统|成分|特色|玩法|养成|混合)'
)
_MIX = re.compile(
    r'\b(?:hybrid|cross between|shooters?|platformers?|puzzlers?|simulators?|fps|rts|strategy|tower defense)\b'
    r'|射击|平台跳跃|解谜|模拟经营|即时战略|塔防|策略'
    r'|(?<!\d)[+/&]\s*rpg\b|\brpg\s*[+/&]'
    r'|(?:\b(?:and|meets|with)|与|和|融合了?|结合了?)\s*rpg\b|\brpg\s*(?:meets\b|融合|结合)'
)


def _genre(clause: str) -> str | None:
    for mention in re.finditer(r'\brpg\b', clause):
        before = clause[max(0, mention.start() - 64):mention.start()]
        after = clause[mention.end():mention.end() + 64]
        if _REFERENCE.search(before) or _NOT_GENRE.search(after):
            continue
        if _WEAK.search(after) or _MIX.search(clause):
            return 'hybrid'
        return 'explicit'
    return None


# Class or point allocation is evidence of building a character. Simply gaining
# experience, raising a level or unlocking an ability need not involve a choice.
_EN = {
    'quest': r'(?:accept|undertake|take on|pursue|complete|resolve|finish|embark on) '
             r'(?:(?:a|the|your|new|various|different|story|main|side|optional) ){0,3}quests?'
             r'|side[- ]?quests?|quest[- ]?lines?|quest (?:chains?|branches?)'
             r'|branching (?:quests?|storylines?|stories|narratives?|paths?)',
    'party': r'(?:recruit|enlist|gather) (?:(?:new|unique|your|more|different) ){0,2}(?:companions?|allies|party members?|heroes)'
             r'|(?:assemble|form|create|build|recruit|customi[sz]e|manage) (?:a |the |your |own |adventuring ){0,3}'
             r'(?:party(?! (?:game|mode|planner))|team of (?:heroes|adventurers|companions))',
    'build': r'(?:choose|select|pick|customi[sz]e|change) (?:your |a |the |starting |character |own ){0,3}'
             r'(?:class(?:es)?(?! of (?:car|vehicle))|talents?|skill trees?|speciali[sz]ations?)'
             r'|(?:choose|pick|select) from (?:\w+ ){0,4}classes'
             r'|(?:allocate|assign|spend|distribute|invest) (?:your )?(?:skill|stat|talent|attribute|ability) points?'
             r'|(?:character|hero) builds?|(?:branching|customi[sz]able) (?:skill|talent) trees?',
    'growth': r'level up|(?:level|upgrade|improve) (?:your |the |a )?(?:characters?|heroes|hero|skills?|abilities)'
              r'|(?:gain|earn|collect) (?:experience(?: points)?|xp)'
              r'|(?:learn|unlock|master) (?:new |powerful |unique |more ){0,2}(?:skills?|abilities|perks?)',
    'choice': r'(?:choices?|decisions?) (?:that |you make |will |can |directly ){0,3}'
              r'(?:(?:has|have|with) (?:real |lasting |far-reaching )?consequences|matters?'
              r"|(?:affects?|changes?|shapes?|determines?|influences?|alters?) (?:the |your |each |game['’]s ){0,2}"
              r'(?:world|story|narrative|plot|ending|outcome|fate|destiny|relationships?|future|course)s?)',
}
_ZH = {
    'quest': r'(?:接受|接取|领取|执行|完成|解决|选择)(?:各种|不同的?|大量|多个|一系列|剧情|冒险|主线|支线)?任务'
             r'|(?:主线|支线|分支|剧情)任务|任务(?:链|线|分支)|(?:剧情|故事)分支|分支(?:剧情|故事|路线)',
    'party': r'(?:招募|召集|结交|收集)(?:各种|新的?|不同的?|独特的?|更多)?(?:伙伴|同伴|队友|英雄|冒险者)'
             r'|(?:组建起?|打造|组一支|组起)(?:你的?|自己的?|一支|专属的?|属于你的?|强大的?){0,3}'
             r'(?:队伍|(?:冒险|英雄|勇者)(?:队|小队|队伍|团队|团))',
    'build': r'(?:选择|挑选|自选|自定义|切换|定制|搭配|组合)(?:你的?|自己的?|角色的?|不同的?|初始){0,2}'
             r'(?:职业(?!生涯|球|车|选手|联赛)|天赋|技能树|技能分支|技能组合)'
             r'|(?:分配|投入|消耗)(?:你的?|角色的?|自由)?(?:技能|属性|能力|天赋)点|(?:属性|角色|技能|自由)加点'
             r'|(?:角色|职业)(?:构筑|流派)|(?:分支|多样的?)技能树',
    'growth': r'(?:获得|赚取|积累|获取)(?:角色)?经验值?|(?:提升|提高)(?:你的?|角色的?|英雄的?)?(?:等级|技能)'
              r'|(?:升级|培养)(?:你的?|自己的?)?(?:角色|英雄|技能)|(?:角色|英雄|技能)(?:升级|成长)|打怪升级'
              r'|(?:学习|解锁|习得|掌握)(?:新的?|更多|强大的?|独特的?){0,2}(?:技能(?!树)|能力|天赋)',
    'choice': r'(?:选择|决定|抉择|决策)(?:都|将|会|能|直接|可以|可能|将会|所做的){0,4}'
              r'(?:(?:带来|产生|导致|造成|有)(?:不同的?|深远的?|相应的?)?(?:后果|结局|结果)'
              r'|(?:影响|改变|决定|塑造|左右)(?:了|着|你的?|角色的?|故事的?|剧情的?|最终的?){0,3}'
              r'(?:世界|故事|剧情|结局|命运|走向|发展|结果|关系|未来))',
}
_ACTIONS = {
    'en': {code: re.compile(rf'\b(?:{rule})\b') for code, rule in _EN.items()},
    'zh': {code: re.compile(rule) for code, rule in _ZH.items()},
}
_BREAK = re.compile(r'[.!?;。…\r\n]+|\b(?:but|however|whereas)\b|但是?|然而|而是')
_NEGATIVE = re.compile(
    r"\b(?:no|non|never|not(?! only)|neither|cannot|without|instead of|rather than)\b|n['’]t\b"
    r'|不(?:是|含|能|会|可|用|必|需要|支持)|并非|没有|无法|无需|非\s*rpg'
)
_OTHER = re.compile(
    r'\b(?:enemies|enemy|npcs?|monsters?|opponents?) (?:can |will )?(?=level|unlock|gain|choose|recruit|complete)'
    r'|(?<!击败)(?<!打败)(?<!击杀)(?<!消灭)(?<!击倒)(?<!射击)(?<!射杀)(?:敌人|敌方|怪物|对手)'
    r'(?:也|将|会|能|可以){0,2}(?=升级|解锁|招募|获得|完成|选择)'
)


def cues(text: str, lang: str) -> list[str]:
    """Return distinct evidence codes, never a classification or source span."""
    if not isinstance(text, str) or lang not in ('en', 'zh'):
        raise ValueError('Expected plain text and language en or zh')
    # Canonicalize names before splitting so that dotted initials stay intact.
    value = _MENTION.sub(' rpg ', text.translate(_WIDTH)).casefold()
    found = set()
    for part in _BREAK.split(value):
        clause = _NEGATIVE.split(' '.join(part.split()), maxsplit=1)[0]
        if genre := _genre(clause):
            found.add(genre)
        actions = _OTHER.split(clause, maxsplit=1)[0]
        for code, rule in _ACTIONS[lang].items():
            if rule.search(actions):
                found.add(code)
    return sorted(found)
