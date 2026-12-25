"""Compare character decisions in anonymous descriptions. No genre or writeback."""

import argparse
import json
from pathlib import Path
import re

if __package__:
    from . import choice_context, cross_language as prior
else:
    import choice_context
    import cross_language as prior

# Every rule identifies a decision and its target, preserving source coordinates.
# Keep the more permissive topic search separate from positive evidence.
KINDS = ('class', 'points', 'branch', 'build')
_END = re.compile(r'[!?;。\r\n]+|(?<!\d)\.(?=\s|$)')
_DET = r"(?:(?:the|from|among|one|out|of|a|an|your|own|each|different|initial|starting|many|unique|numerous|various|available|distinct|playable|\d+|[a-z]+teen|two|three|four|five|six|seven|eight|nine|ten|twelve|several|possible|diverse|range|variety|fantasy|classic|powerful) ){0,7}"
_PERSON = r"(?:character|hero|protagonist|companion|party member|adventurer|champion)"
_PICK = r'(?:choos(?:e|ing)|select(?:ing)?|pick(?:ing)?|customi[sz](?:e|ing)|decid(?:e|ing) on|chang(?:e|ing)|switch(?:ing)?(?: between)?|unlock(?:ing)?)'
_POINT = r'(?:distribut(?:e|ing)|assign(?:ing)?|allocat(?:e|ing)|spend(?:ing)?|invest(?:ing)?|redistribut(?:e|ing)|put(?:ting)?)'
_ACTOR = r'(?:角色|人物|主角|英雄|队员|同伴|伙伴|冒险者|勇者)'
_SELF = rf'(?:(?:你|您|自己|每个|每名|每位|各个|不同|初始|可用|专属|心仪|喜爱|喜欢|适合|{_ACTOR})的?){{0,5}}'
_SELECT = r'(?:选择|挑选|选取|选定|自由选|决定|自定义|切换|转变|定制|搭配|组合|规划|专攻)'
_HERO_PATH = r'(?:战士|法师|弓箭手|牧师|盗贼|游侠|刺客|骑士|术士|猎人|剑士)'
_EN = (
    ('points', _POINT, rf' {_DET}', r'(?:skill|ability|stat|attribute|talent|perk|character|experience) points?'),
    ('points', _POINT, rf' {_DET}points? (?:in|into|to|on|among|between|across) {_DET}',
     r'(?:attributes?|skills?|stats?|traits?|talents?|strength|dexterity|intelligence|perks?)'),
    ('class', _PICK, rf" {_DET}(?:{_PERSON}(?:['’]s)? )?", r'(?:sub[- ]?)?class(?:es)?|archetypes?|speciali[sz]ations?'),
    ('class', r'creat(?:e|ing)(?: and (?:develop|upgrade|customi[sz]e))?', rf' {_DET}{_PERSON}s? (?:from|based on|as) {_DET}', r'classes|archetypes?'),
    ('class', r'classes|speciali[sz]ations', r' (?:for you )?to ', r'choose from|pick from', True),
    ('branch', r'choose|select|pick', rf' {_DET}path (?:through|in|on) {_DET}', r'(?:skill|talent|perk) trees?'),
    ('branch', _PICK, rf" {_DET}(?:{_PERSON}(?:['’]s)? )?(?:path through {_DET})?",
     r'(?:skill|talent|ability|passive|perk) (?:trees?|paths?|branches)|talents?|perks?'),
    ('branch', r'speciali[sz]e|develop|shape|guide|plan|decide|direct|chart|customi[sz]e',
     rf" (?:how )?{_DET}{_PERSON}(?:['’]s)? ", r'growth|progression|development|advances|evolves|progresses'),
    ('branch', r'choose|decide', rf' (?:whether to |between |to )?(?:become |play as )?{_DET}',
     r'(?:warrior|mage|rogue|archer|cleric|wizard|knight) (?:or|and) (?:a |an )?(?:warrior|mage|rogue|archer|cleric|wizard|knight)'),
    ('build', r'create|design|customi[sz]e|craft|shape|plan|experiment with', rf' {_DET}',
     r'(?:character|hero|class) builds?'),
)
_ZH = (
    ('points', r'分配|投入|分派|重置|加|使用|花费|消耗', _SELF, r'(?:技能|天赋|能力|属性|特质|特性|职业)点(?:数)?'),
    ('points', r'为|给|向', rf'{_SELF}(?:某些|多个|指定的|不同的)?(?:特征|特质|技能|天赋|属性|能力)', r'加点|分配点数'),
    ('points', r'为|给|向', rf'{_SELF}(?:的)?(?:属性|特质|特性|技能|天赋)?', r'加点|分配点数'),
    ('points', r'自由|手动|自主|自定义', _SELF, r'加点|分配点数'),
    ('class', _SELECT, rf'{_SELF}(?:[一二三四五六七八九十百多\d]+(?:种|个|大|类))?(?:不同的?)?(?:初始|战斗)?',
     r'(?:子|副|进阶|基础|初始)?职业|职阶|专精(?:方向)?|角色原型'),
    ('class', r'转职|就职', r'(?:为|成|成为|到)', rf'{_HERO_PATH}|[多各]种职业'),
    ('class', r'原型|职业|职阶', r'中(?:自由|进行)?', r'挑选|选择', True),
    ('class', r'原型|职业|职阶', r'中', rf'(?:创建|培养)(?:和升级)?{_ACTOR}', True),
    ('branch', r'天赋|天赋分支|技能分支', r'中(?:自由|进行)?', r'选择|挑选', True),
    ('class', r'职业|职阶|角色原型', r'(?:供|可供|任由|可由|任|可)(?:你|您|玩家)?(?:自由|任意|自行)?', r'选(?:择|取)?|挑选', True),
    ('branch', _SELECT, _SELF,
     r'(?:技能|天赋|能力)(?:树|分支|路线)|天赋(?!点)|(?:角色|英雄)?(?:发展|成长|培养|转职|进阶)(?:路径|路线|方向|分支)'),
    ('branch', r'选择|决定|规划|定制|培养|决定了|引导', rf'{_SELF}(?:如何|的)?',
     rf'{_ACTOR}(?:的)?(?:发展|成长|职业|天赋)(?:路径|路线|方向|分支)'),
    ('branch', r'选择|决定|培养', rf'{_SELF}(?:成为|转职为|发展成|走向)?',
     rf'{_HERO_PATH}(?:还是|或是|或|与|和){_HERO_PATH}'),
    ('build', r'构建|打造|定制|创造|创建|设计', r'(?:你的?|独特的?|自己的?|专属的?){0,3}', rf'{_ACTOR} *(?:build|构筑|流派)'),
    ('build', r'构建|打造|定制|创建|规划|搭配|设计', rf'{_SELF}(?:独特的?)?', rf'{_ACTOR}(?:的)?(?:战斗)?流派|角色构筑'),
)


def _compile(lang, rules):
    for kind, verb, middle, target, *direction in rules:
        # Some constructions name the target before the action.
        if direction and direction[0]:
            expr = rf'(?P<object>{verb}){middle}(?P<action>{target})'
        else:
            expr = rf'(?P<action>{verb}){middle}(?P<object>{target})'
        if lang == 'en':
            expr = r'\b' + expr.replace(' ', ' +') + r'\b'
        yield kind, re.compile(expr, re.I)


_RULES = {'en': tuple(_compile('en', _EN)), 'zh': tuple(_compile('zh', _ZH))}
_SCOPE = {
    'en': re.compile(
        r"(?P<other>\b(?:enemies|enemy|foes?|boss(?:es)?|monsters?|npc[s]?|bots?|ai|opponents?|rivals?|"
        r"villains?|non[- ]player characters?)\b)|(?P<player>\b(?:you|players?)\b)"
        r"|(?P<negative>\b(?:not(?! only)|never|cannot|unable|without|rather than|instead of|neither|no|"
        r"forbidden|unavailable|don't|can't|won't)\b|n['’]t\b)|(?P<contrast>\b(?:but|however|yet)\b)", re.I),
    'zh': re.compile(
        r'(?P<other>敌人|敌方|对手|怪物|电脑|机器人|非玩家角色|(?<![a-z])(?:boss|npcs?|ai)(?![a-z]))|(?P<player>你|您|玩家)'
        r'|(?P<negative>不(?!仅|同|断|论|停|只)|无法|未能|没有|无需|禁止|无须|没法|不能|并非|而非|不可)'
        r'|(?P<contrast>但是?|然而|却|而是)', re.I),
}
_UNRELATED = {
    'en': re.compile(r"\b(?:ships?|vehicles?|cars?|buildings?|tanks?|turrets?|bases?|planes?|aircraft|"
                     r"weapons?|guns?|armou?r|swords?|fleets?|troops?|armies|units?|monsters?|"
                     r"trains?|races?|equipment|cards?|decks?|teams?|squads?|schools?|students?|classes of)\b", re.I),
    'zh': re.compile(r'载具|车辆|战舰|飞船|飞机|坦克|炮塔|建筑|基地|武器|装备|兵种|军队|舰队|单位|队伍|小队|卡牌|卡组|牌组|赛车|学校|课程|班级'),
}
_REFERENCE = re.compile(
    r'\b(?:review|guide|editor|creator tool|tutorial|walkthrough|fans of|similar to|unlike|inspired by|'
    r'for example in|modding|compared to|guidebook)\b|编辑器|开发工具|教程|评测|评论|攻略|类似|不同于|灵感来自|模仿|借鉴', re.I)
_TOPIC = re.compile(
    r'\b(?:class(?:es)?|subclass(?:es)?|archetypes?|professions?|talents?|speciali[sz]\w*|'
    r'allocat\w*|attribute\w*|builds?|skills?|perks?|progression|heroes|companions?|branches|paths?|character|advances|points?|growth|develop\w*|warrior|mage|cleric|rogue|wizard|archer|knight)\b'
    r'|职业|原型|天赋|加点|点数|技能|构筑|流派|成长|特质|分支|专精|职阶|英雄|角色|队员|转职', re.I)
_SUFFIX = re.compile(
    r'^(?: +(?:of|for|on|to)(?: +(?:the|your|a|an))? +(?:vehicles?|ships?|cards?|weapons?|units?|guns?|'
    r'tanks?|machines?|bases?|buildings?|troops?|squads?|teams?|equipment|cars?|students?|decks?)\b'
    r'| +(classroom|room|schedule|trip|editor|selection screen|guide|system|of weapons|of cars)\b'
    r'| +(?:is|are) +(?:not|unavailable|disabled)\b|生涯|球|联赛|赛车|选手|运动员|学校|课程|体验|病|技能|装备|'
    r'武器|大赛|队伍|编辑器|介绍|展示|攻略|系统|不可用|已禁用|无法使用)', re.I)


def _scope(left, lang):
    actor, negative = 'implied', False
    for m in _SCOPE[lang].finditer(left):
        if m.lastgroup == 'other':
            actor = 'other'
        elif m.lastgroup == 'player':
            # A new subject can restore agency. "Then" on its own cannot.
            if not re.search(r"(?:to|for|lets?|prevents?|allows?|orders?) +$|(?:对|阻止|禁止|不让|让)$", left[:m.start()], re.I):
                actor = 'player'
                if re.search(r'[,，] *(?:then )?$|(?:and|while|whereas) +$|(?:而|随后)$', left[:m.start()], re.I):
                    negative = False
        elif m.lastgroup == 'negative':
            negative = True
        elif m.lastgroup == 'contrast':
            negative = False
    return actor, negative


def _check(left, right, match, lang, clipped):
    actor, negative = _scope(left, lang)
    if negative:
        return actor, 'negated'
    if actor == 'other':
        return actor, 'non_player'
    if _REFERENCE.search(left):
        return actor, 'reference'
    if _SUFFIX.search(right):
        return actor, 'object'
    # The previous comma or conjunction may delimit an unrelated loadout.
    local = re.split(r'[,，]|\band\b|\bthen\b|随后|然后', left, flags=re.I)[-1]
    if _UNRELATED[lang].search(local + match):
        return actor, 'object'
    if clipped and len(right.strip()) < 15 and not re.search(r'[,，:、]', right):
        return actor, 'boundary'
    return actor, None


def clauses(text, limit):
    """Use only the requested prefix. Never peek at the suffix to break a tie."""
    t = text[:limit]
    start = 0
    for split in _END.finditer(t):
        yield start, t[start:split.start()], False
        start = split.end()
    if start < len(t):
        yield start, t[start:], len(text) > limit


_FOLD = str.maketrans('選擇職業創建與從點賦為給屬級戰鬥樹徑發專進員劃決種類任務學轉隨後隊敵們徵',
                      '选择职业创建与从点赋为给属级战斗树径发专进员划决种类任务学转随后队敌们征')


def extract(masked, lang, limit=prior.WINDOW):
    """Return offsets, actor, action, object and exclusions. No source prose."""
    if not isinstance(masked, str) or not isinstance(lang, str) or lang not in _RULES:
        raise ValueError('Expected masked text and a supported language')
    if type(limit) is not int or not 0 < limit <= prior.LIMIT:
        raise ValueError('Invalid channel or limit')
    accepted, excluded = [], []
    for start, clause, clipped in clauses(masked, limit):
        candidates = []
        for rank, (kind, rule) in enumerate(_RULES[lang]):
            for m in rule.finditer(clause):
                candidates.append((m.start(), -m.end(), rank, kind, m))
        previous = -1
        for a, neg_b, _, kind, m in sorted(candidates, key=lambda r: r[:3]):
            if a < previous:
                continue
            previous = -neg_b
            actor, reason = _check(clause[:a], clause[previous:], m[0], lang, clipped)
            item = dict(kind=kind, actor=actor,
                        action=[start + i for i in m.span('action')],
                        target=[start + i for i in m.span('object')])
            if reason:
                excluded.append(dict(item, reason=reason))
            else:
                accepted.append(item)
    return dict(hits=accepted, rejected=excluded)


# A matched number of positive and contrastive examples for each language.
_PROBES = {
    'en': (
        ('Select a class when creating your hero.', 'You can choose a hero to join your team.'),
        ('Distribute attribute points to specialize your character.', 'Heroes level up automatically and gain experience.'),
        ('Choose talents along different skill tree branches.', 'Each hero comes with a unique set of abilities.'),
        ('Decide which path each companion follows as they grow.', 'Equip your team with powerful weapons.'),
        ('Create a custom character build with perks and classes.', 'Build a deck of cards and combine skills.'),
    ),
    'zh': (
        ('创建角色时可以自由选择职业。', '挑选一位英雄加入你的队伍。'),
        ('分配属性点来决定角色的专精方向。', '英雄会自动升级并获得经验。'),
        ('从技能树的不同分支中选择天赋。', '每位英雄都拥有独特的专属技能。'),
        ('决定每一位同伴的成长路线。', '为队伍装备强大的武器。'),
        ('搭配天赋和职业，构建独特的角色流派。', '构筑卡组并组合技能。'),
    ),
}
MIN_SIMILARITY = .75
MIN_MARGIN = .04


def semantic_ranker(embed):
    """Optional prototype retrieval for comparison only. It never accepts an action."""
    probes = {k: [(embed(pos), embed(neg)) for pos, neg in pairs] for k, pairs in _PROBES.items()}

    def rank(masked, lang):
        best = None
        for start, clause, _ in clauses(masked, prior.WINDOW):
            if not _TOPIC.search(clause):
                continue
            for a, b in prior._segments(clause):
                text = clause[a:b]
                if not _TOPIC.search(text):
                    continue
                vec = embed(text)
                positive, negative = [max(float(vec @ pair[j]) for pair in probes[lang]) for j in (0, 1)]
                margin = positive - negative
                if best is None or margin > best['margin']:
                    best = dict(span=[start+a, start+b], positive=positive, negative=negative, margin=margin)
        if best is None:
            return None
        # Compare the highest-margin clause to both cutoffs before rounding.
        # Replay stores this decision instead of thresholding rounded cosines.
        best['candidate'] = best['positive'] >= MIN_SIMILARITY and best['margin'] >= MIN_MARGIN
        return {k: round(v, 7) if isinstance(v, float) else v for k, v in best.items()}
    return rank


def analyze(pair, rank=None):
    old = prior.analyze(pair)
    channels = {}
    for lang in prior.LANGUAGES:
        masked = prior.spans.mask_quoted(pair[lang]).translate(_FOLD)
        base = old['channels'][lang]['combined'].get('B', [])
        prefix = extract(masked, lang)
        cautions = choice_context.review(masked[:prior.WINDOW], lang, prefix['hits'])
        fallback = bool(base and not prefix['hits'] and not prefix['rejected'])
        channels[lang] = dict(baseline=base, prefix=prefix, review=cautions,
                              guarded_union=bool(prefix['hits']) or fallback, unchecked_baseline=fallback,
                              expanded=extract(masked, lang, prior.LIMIT),
                              truncated=len(masked) > prior.WINDOW, capped=len(masked) > prior.LIMIT,
                              topic=bool(_TOPIC.search(masked[:prior.WINDOW])),
                              semantic=rank(masked, lang) if rank else None)
    return dict(channels=channels, suggestion=None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--models', type=Path, help='Optional pinned E5 model directory')
    args = parser.parse_args()
    try:
        pairs = prior.runtime.read_entry(args.input)
        if not isinstance(pairs, list) or not pairs:
            raise ValueError('Expected a non-empty array')
        rank = None
        if args.models:
            rank = semantic_ranker(prior.runtime.load_components(args.models, 'e5')[0])
        print(json.dumps([analyze(pair, rank) for pair in pairs], indent=2, allow_nan=False))
    except (OSError, ImportError, ValueError, TypeError):
        parser.error('Check anonymous descriptions and optional pinned model files')


if __name__ == '__main__':
    main()
