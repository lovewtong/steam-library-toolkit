"""Local, directed evidence in a fixed text window. No store titles or label lookups."""
import re

if __package__:
    from . import gameplay_loops as prior, role_context
else:
    import gameplay_loops as prior
    import role_context


WINDOW = prior.choices.prior.WINDOW
MASK = prior.choices.prior.spans.mask_quoted
MENTION = role_context.evidence._MENTION
_BOUNDARY = re.compile(r'[.;!?\n。…]+|\b(?:but|however|whereas|yet)\b|但是?|然而|而是|却', re.I)
_NEGATED = re.compile(
    r"\b(?:not(?! only)|no|never|without|instead of|unlike|cannot|rather than|unable to)\b|n['’]t\b"
    r"|\bnon-\s*$|没有|不能|不必|不是|并非|无需|无法|不含|非\s*$|不(?:会|支持|可|需要|用)", re.I)
_CITATION = re.compile(
    r'\b(?:for fans of|inspired by|similar to|compared to|review|editor|creator of|award for|based on)\b'
    r'|类似|借鉴|灵感来自|前作|制作工具|编辑器|致敬|相比|评测|攻略', re.I)
# Only modifiers of RPG. "An RPG with deckbuilding elements" points the other way.
_ELEMENT = re.compile(
    r'^(?:[ -]+(?:game +)?(?:(?:and|&|/|,)[ ]*(?:[\w-]+ +){1,3})?'
    r'(?:elements?|aspects?|mechanics?|systems?|features?|components?|progression|influences?)\b'
    r'| *(?:类|式)?(?:游戏)?(?: *(?:与|和|及|、|/|&|以及) *[a-zA-Z\u4e00-\u9fff-]{1,9}?)? *的?'
    r'(?:要素|元素|机制|成分|成长系统|养成系统))', re.I)
_TOUCH = re.compile(r'\b(?:a (?:touch|dash|hint|sprinkle|bit) of|elements? of|aspects? of|mechanics of|light|minor|some|optional|slight) *$'
                    r'|(?:少量|轻度|些许|一些|部分|可选的?) *$', re.I)
_ADDED = re.compile(
    r'\b(?:with|add(?:s|ed|ing)?|featur(?:es|ing)|includ(?:es?|ing)|incorporat(?:es?|ing)|'
    r'contains?|integrat(?:es?|ing)|plus|including)\b(?: +[\w-]+){0,4} *$'
    r'|(?:带有|具有|包含|融入|加入|增加|增添|附带|结合|融合|添加)[^。！？，,]{0,14}$', re.I)
_PASS = re.compile(
    r'\b(?:can (?:be )?(?:finished|completed|beaten)|(?:complete|finish|beat) (?:the|this) game)'
    r'[^.!?]{0,25}\bwithout\b|(?:不用|无需|不使用|不靠)[^。！？]{0,28}(?:通关|过关|完成关卡)', re.I)
_SELF = re.compile(r'\bin this (?:[\w-]+ +){0,4}$|在这(?:款|部)[^，,。！？]{0,16}$', re.I)
_PLAYER = re.compile(r'^[ ,]*(?:you|players?)\b|^ *(?:游戏)?中[，, ]*(?:玩家|你|您)', re.I)
_INVALID_TAIL = re.compile(r'^\s*(?:游戏)?(?:的)?(?:为灵感|为原型|为蓝本|爱好者|制作工具|开发工具|粉丝|编辑器|'
                           r'maker\b|editor\b|inspired\b|fans?\b|launcher\b)', re.I)


def clauses(text):
    start = 0
    for m in _BOUNDARY.finditer(text):
        if m.start() > start:
            yield start, text[start:m.start()]
        start = m.end()
    if start < len(text):
        yield start, text[start:]


def declarations(masked):
    """Each qualifier is scoped to its own mention. Spans are Unicode [start, end)."""
    found = []
    for start, part in clauses(masked):
        for m in MENTION.finditer(part):
            left, right = part[max(0, m.start() - 80):m.start()], part[m.end():m.end() + 80]
            if (_NEGATED.search(left) or _CITATION.search(left) or _INVALID_TAIL.search(right)
                    or role_context.evidence._REFERENCE.search(left.casefold())):
                continue
            noun = _ELEMENT.match(right)
            weak = _TOUCH.search(left)
            if not (noun or weak):
                # A second, independent self-description can contradict a modifier.
                head = _SELF.search(left)
                if head and _PLAYER.search(right):
                    found.append(dict(kind='self', mention=[start + m.start(), start + m.end()],
                                      evidence=[start + m.start() - len(left) + head.start(), start + m.end()]))
                continue
            added = _ADDED.search(left)
            begin = min([m.start()] + [m.start() - len(left) + x.start() for x in (weak, added) if x])
            end = m.end() + (noun.end() if noun else 0)
            found.append(dict(kind='added' if weak or added else 'element',
                              mention=[start + m.start(), start + m.end()],
                              evidence=[start + begin, start + end]))
    return found


# The action must govern the target, not just occur in the same sentence.
_TARGETS = {
    'en': {
        'growth': (r'level up|train|develop|upgrade|customize|customise|strengthen|improve|build',
                   r'characters?|heroes|hero|adventurers?|companions?|champions?'),
        'build': (r'allocate|spend|assign|invest|distribute|specialize in|advance in|progress through|upgrade',
                  r'(?:skill|talent|attribute|stat|ability) (?:points?|trees?|branches?)'),
        'choice': (r'choose|pick|equip|combine|mix|select|customize|customise|unlock|learn',
                   r'abilities|skills?|talents?|perks?|speciali[sz]ations?|classes|passive bonuses'),
        'gear': (r'upgrade|craft|customize|modify|equip|level up|improve|enhance',
                 r'weapons?|armou?r|guns?|cards?|towers?|bases?|vehicles?|equipment|ships?'),
        'survival': (r'gather|collect|harvest|build|craft', r'resources|supplies|shelters?|tools|food'),
        'cards': (r'build|assemble|combine|play|draw|collect|upgrade', r'cards?|decks?'),
        'shooting': (r'shoot|snipe|fire at|aim at', r'enemies|targets?|monsters?|opponents?|foes'),
        'strategy': (r'command|deploy|manage|direct|defend|position|lead', r'troops|units|armies|army|fleet|base|towers?'),
        'management': (r'manage|operate|grow|run|build|expand', r'farms?|restaurants?|business|shops?|city|colony|factories|factory'),
        'puzzle': (r'solve|crack|complete|decipher', r'puzzles?|riddles?|mysteries|codes?|logic problems'),
    },
    'zh': {
        'growth': (r'培养|培育|强化|提升|升级|养成|训练|定制|打造|构建', r'角色|英雄|人物|伙伴|队员|冒险者'),
        'build': (r'分配|升级|投入|解锁|选择|消耗|点亮|规划', r'技能树|天赋树|技能点|天赋点|属性点|属性'),
        'choice': (r'搭配|组合|学习|选择|挑选|解锁|装备|更换|装上|自定义', r'技能|天赋|能力|职业|专长|专精|特质'),
        'gear': (r'升级|制造|定制|强化|改装|打造|解锁', r'武器|炮塔|基地|战舰|装备|车辆|卡牌|护甲'),
        'survival': (r'收集|采集|制作|搭建|建造|搜集', r'资源|工具|庇护所|物资|食物'),
        'cards': (r'组建|构筑|打出|组合|收集|抽取|升级', r'卡组|牌组|卡牌|手牌'),
        'shooting': (r'射击|狙击|瞄准|射杀', r'敌人|目标|对手|怪物'),
        'strategy': (r'指挥|部署|率领|派遣|布置|保卫', r'军队|部队|军团|单位|舰队|基地|防御塔'),
        'management': (r'经营|管理|运营|建造|扩建', r'餐厅|商店|城市|农场|公司|殖民地|工厂'),
        'puzzle': (r'解开|解决|破解|完成|破译', r'谜题|谜团|谜语|难题|密码|机关'),
    },
}
_GAP = {
    'en': r' +(?:(?:your|the|a|an|each|own|their|new|different|unique|special|various|powerful|'
          r'favorite|favourite|passive|permanent|custom|challenging|complex|more|skillful|many|\d+) +){0,6}',
    'zh': r'(?:自己|不同|各种|各类|喜欢|心仪|强大|全新|独特|复杂|多种|额外|专属|你|您|的|新|一|个|座|名|类|种|家|[一二三四五六七八九十\d]){0,9}',
}


def _rule(lang, action, target):
    edge = r'\b' if lang == 'en' else ''
    expr = f'(?P<action>{action}){_GAP[lang]}(?P<object>{target})'
    return re.compile(edge + expr + edge, re.I)


_RULES = {l: [(name, _rule(l, *expr)) for name, expr in entries.items()] for l, entries in _TARGETS.items()}
_GOAL = re.compile(r'\b(?:in order to|so (?:that )?you can|to) +(?=[a-z])|以便|用以|以此|来(?=解|完|打|战|通|击|增|提|抵)', re.I)
_EFFECT = re.compile(r'\b(?:which (?:allows|lets|unlocks)|allowing you to|letting you|granting|unlocking)\b'
                     r'|进而|使你|让你|从而|即可|就能|便能', re.I)
_END = re.compile(r'[,，:：#]|\b(?:but|while|however)\b', re.I)
_WRONG = re.compile(r'^(?: +(?:of|for|on) +(?:the |your )?(?:towers?|cards?|weapons?|units?|vehicles?|ships?)\b'
                    r"|(?:['’]s)? +(?:skins?|appearance|weapons?|models?|equipment|cards?|portraits?)\b"
                    r'|的?(?:树模型|模型|外观|皮肤|武器|装备|装扮|造型|卡牌|卡组|配音|贴图|编辑器))', re.I)


def _complement(marker, right, start):
    match = marker.search(right)
    if not match or _END.search(right[:match.start()]) or re.search(
            r'\b(?:and|then|when|or|while)\b|然后|随后|并|或者|以及|再去|接着|同时', right[:match.start()], re.I):
        return None
    # "allowing you to ..." is an effect. The embedded infinitive belongs
    # to that effect, not to a second independent purpose of the first verb.
    effect = _EFFECT.search(right)
    if marker is _GOAL and effect and effect.start() < match.start():
        return None
    phrase = _END.split(right[match.end():], 1)[0].rstrip()
    if not phrase or _NEGATED.search(phrase):
        return None
    return [start + match.end() + len(phrase) - len(phrase.lstrip()), start + match.end() + len(phrase)]


def events(masked, lang):
    """Keep an unknown subject implicit. Do not infer a result from mere proximity."""
    rows = []
    for start, part in clauses(masked):
        for family, rule in _RULES[lang]:
            for m in rule.finditer(part):
                left, right = part[:m.start()], part[m.end():]
                actor, negated = prior.choices._scope(left, lang)
                if (actor == 'other' or negated or _CITATION.search(left) or _WRONG.match(right)
                        or _NEGATED.search(left[-48:])):
                    continue
                if family in ('growth', 'choice', 'build') and (
                        re.search(r'\b(?:weapons?|cards?|towers?|units?|vehicles?|guns?|ships?)\s*$', left, re.I)
                        or re.search(r'(?:炮塔|单位|武器|装备|载具|卡牌|战舰)(?:的)?$', left)):
                    continue
                clause_end = start + m.end()
                rest = right[:96]
                if len(rest) < len(right):
                    rest = rest[:max(rest.rfind(' '), 0)]
                rows.append(dict(mechanism=family, actor=actor,
                                 action=[start + n for n in m.span('action')],
                                 object=[start + n for n in m.span('object')],
                                 goal=_complement(_GOAL, rest, clause_end),
                                 result=_complement(_EFFECT, rest, clause_end)))
    return sorted(rows, key=lambda r: r['action'])


def extract(text, lang):
    if type(text) is not str or lang not in _RULES or len(text) > 50000:
        raise ValueError('Expected plain English or Chinese text')
    masked = MASK(text[:WINDOW])
    return dict(declarations=declarations(masked), events=events(masked, lang),
                optional=[list(m.span()) for m in _PASS.finditer(masked)])
