"""Extract observable actions from one anonymous, genre-masked description."""
import re
import unicodedata

if __package__:
    from . import role_evidence
else:
    import role_evidence


CODES = ('identity', 'specialize', 'consequence', 'command', 'reflex', 'manage')

# Require a role, a build decision, or a choice tied to an outcome. Mere
# advancement, a list of skills, or multiple endings does not establish one.
_EN = {
    'identity': r'(?:play as|take (?:on )?the role of|step into the shoes of|assume the role of) '
                r'(?!(?:a )?(?:team|group|many|much|long|often|you|part|one of the teams)\b)[a-z]+'
                r'|(?:create|design|customi[sz]e) (?:your |an? |own |main |playable ){0,3}(?:character|hero|protagonist)',
    'specialize': r"(?:choose|pick|select|customi[sz]e|change) (?:your |own |a |the |starting |character(?:[’']s)? ){0,3}"
                  r'(?:class(?:es)?(?! (?:of (?:car|vehicle)|room))|talents?|skill trees?|speciali[sz]ations?)'
                  r'|(?:choose|pick|select) from (?:\w+ ){0,4}classes'
                  r'|(?:allocate|assign|spend|invest|distribute) (?:your )?(?:skill|attribute|stat|talent|ability) points?'
                  r'|(?:mix and match|combine|customi[sz]e) (?:your |different |unique ){0,2}(?:skills|abilities|talents)',
    'consequence': r'(?:choices?|decisions?) (?:that |you make |will |can |directly ){0,3}'
                   r'(?:(?:has|have|with) (?:real |lasting |far-reaching )?consequences'
                   r'|(?:affect|change|shape|determine|influence|alter)s? (?:the |your |final |course of ){0,3}'
                   r'(?:world|story|narrative|plot|ending|outcome|fate|destiny|relationship|future)s?)',
    'command': r'(?:command|direct|deploy|control|lead|position|order|issue orders to) '
               r'(?:(?:an?|the|your|own|entire|military|elite|of|group|squad|army|team) ){0,4}'
               r'(?:troops|units|armies|army|forces|soldiers|battalions?|squads?|fleets?|platoons?|divisions?)',
    'reflex': r'(?:dodge|evade|parry|block|deflect) (?:the |enemy |incoming |their ){0,3}'
              r'(?:bullets|shots|attacks?|blows?|strikes?|projectiles|missiles|obstacles|arrows)'
              r'|(?:aim and shoot|shoot|fire) (?:at )?(?:the |your |moving |incoming ){0,2}(?:enemies|targets|opponents)'
              r'|jump over (?:the |moving ){0,2}(?:obstacles|gaps|traps)',
    'manage': r'(?:manage|allocate|balance|distribute|budget) (?:your |the |limited |scarce |available ){0,3}'
              r'(?:resources|supplies|finances|budgets?|economy|production|workforce|staff)'
              r'|(?:run|operate|manage) (?:an? |your |own |the ){0,3}'
              r'(?:business|company|shop|store|factory|restaurant|farm|city|colony|empire|hospital|hotel)',
}
_ZH = {
    'identity': r'(?:扮演|化身为?)(?!游戏|者|的)[\u4e00-\u9fffA-Za-z]+'
                r'|(?:创建|创造|定制|自定义|设计)(?:你的?|自己的?|专属的?|一个|一名|可玩){0,3}(?:角色|英雄|主角)',
    'specialize': r'(?:选择|挑选|自选|自定义|切换|定制|搭配|组合)(?:你的?|自己的?|角色的?|不同的?|初始){0,2}'
                  r'(?:职业(?!生涯|球|车|选手|联赛)|天赋|技能树|技能分支|技能组合|专精)'
                  r'|(?:分配|投入|消耗)(?:你的?|角色的?|自由)?(?:技能|属性|能力|天赋)点'
                  r'|(?:搭配|组合|定制)(?:各种|不同的?|你的?|角色的?){0,2}(?:技能|能力)|(?:属性|角色|技能|自由)加点',
    'consequence': r'(?:选择|决定|抉择|决策)(?:都|将|会|能|直接|可以|可能|所做的){0,4}'
                   r'(?:(?:带来|产生|导致|造成|有)(?:不同的?|深远的?|相应的?)?(?:后果|结局|结果)'
                   r'|(?:影响|改变|决定|塑造|左右)(?:了|着|你的?|角色的?|故事的?|剧情的?|最终的?){0,3}'
                   r'(?:世界|故事|剧情|结局|命运|走向|发展|结果|关系|未来))',
    'command': r'(?:指挥|率领|调遣|部署|统率|统领|调度|控制)(?:你的?|自己的?|一支|不同的?|多支|作战|战斗|军事){0,3}'
               r'(?:部队|军队|大军|军团|士兵|小队|舰队|单位|兵种)|(?:向|给)(?:部队|士兵|单位|小队)下达指令',
    'reflex': r'(?:躲避|闪避|避开|格挡|弹反|招架)(?:来自|敌人?的?|敌方的?|对手的?|来袭的?|飞来?的?|各种){0,3}'
              r'(?:子弹|弹幕|攻击|炮火|投射物|障碍物?|导弹|箭矢)|(?:射击|射杀|瞄准并射击)(?:移动的?)?(?:目标|敌人|对手)'
              r'|跳过(?:各种)?(?:障碍物?|陷阱)',
    'manage': r'(?:管理|分配|调配|平衡|规划)(?:你的?|自己的?|有限的?|稀缺的?|各种|生产){0,3}'
              r'(?:资源|物资|预算|资金|经济|生产|财务|员工|人力)|(?:经营|运营|管理)(?:你的?|自己的?|一座|一家|一间){0,3}'
              r'(?:企业|公司|店铺|商店|工厂|餐厅|农场|城市|殖民地|帝国|医院|酒店)',
}
_RULES = {
    'en': {code: re.compile(rf'\b(?:{rule})\b') for code, rule in _EN.items()},
    'zh': {code: re.compile(rule) for code, rule in _ZH.items()},
}
_BREAK = re.compile(r'[.!?;。\r\n]+|\b(?:but|however|whereas)\b|但是?|然而|而是')
_REFERENCE = re.compile(r'\b(?:films?|movies?|trailers?|actors?|documentar(?:y|ies))\b|电影|影片|演员|预告片|纪录片')
_NEGATIVE = re.compile(
    r"\b(?:no|never|not(?! only)|neither|cannot|without|instead of|rather than)\b|n['’]t\b"
    r'|不(?:是|含|能|会|可|用|必|需要|支持|再|要|允许|(?=选择|升级|扮演|分配|部署|指挥|管理|闪避|经营|创建|招募|完成|获得|解锁|影响|改变))|并非|没有|无法|无需|禁止'
)
# A hostile actor is a subject before a verb, but can also be the object of
# shooting or dodging. Keep earlier actions in the same sentence.
_OTHER = {
    'en': re.compile(r"\b(?:enemies|enemy|npcs?|monsters?|opponents?|rivals?|bosses|ai)(?:['’]s?)? "
                     r'(?:can |also |will |may |must |often |themselves ){0,3}'
                     rf'(?=(?:{"|".join((*_EN.values(), *role_evidence._EN.values()))})\b)'),
    'zh': re.compile(r'(?<!击败)(?<!打败)(?<!击杀)(?<!消灭)(?<!击倒)(?<!射击)(?<!射杀)'
                     r'(?:敌人|敌方|怪物|对手|电脑|非玩家角色|npcs?) ?(?:(?:也|将|会|能|可以|的) ?){0,3}'
                     rf'(?=(?:{"|".join((*_ZH.values(), *role_evidence._ZH.values()))}))'),
}


def player_clauses(text, lang):
    """Restrict both old and new action rules to plausible player clauses."""
    if not isinstance(text, str) or not isinstance(lang, str) or lang not in _RULES:
        raise ValueError('Expected plain text and language en or zh')
    for part in _BREAK.split(unicodedata.normalize('NFKC', text).casefold()):
        clause = ' '.join(part.split())
        if _REFERENCE.search(clause):
            continue
        clause = _NEGATIVE.split(clause, maxsplit=1)[0]
        clause = _OTHER[lang].split(clause, maxsplit=1)[0]
        if clause:
            yield clause


def actions(text: str, lang: str) -> list[str]:
    """Return sorted, deduplicated evidence codes, never a genre or source text."""
    found = set()
    for clause in player_clauses(text, lang):
        found.update(code for code, rule in _RULES[lang].items() if rule.search(clause))
    return sorted(found)
