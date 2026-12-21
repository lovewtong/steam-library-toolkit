"""Binary player action/object observations from already masked bilingual prose."""
import re

if __package__:
    from . import core_actions
else:
    import core_actions


# Keep object families separate. A feature does not prescribe its sign or weight.
_OWN = r"(?:(?:your|the|an?|own|each|all|new|main|character['’]s|hero['’]s) ){0,3}"
_SELF = r'(?:你的?|自己的?|每个|各个|主力|不同的?|全新的?|专属的?){0,2}'
_UP = rf'(?:upgrade|improve|enhance|level up|reinforce) {_OWN}'
_RAISE = rf'(?:升级|强化|改良|改进|提升){_SELF}'
_PERSON = r'(?:characters?|heroes|hero|protagonists?|party members?|companions?)'
_ACTOR = r'(?:人物|角色|英雄|主角|同伴|伙伴)'

_EN = {
    'character_growth': rf'(?:level(?: up)?|advance|develop|upgrade|train) {_OWN}{_PERSON}'
                        r"(?!['’]| (?:equipment|gear|weapons?|skins?|outfits?|models?|portraits?))"
                        rf'|{_OWN}{_PERSON} (?:levels? up|gains? (?:xp|experience(?: points)?))'
                        rf"|(?:increase|raise|improve) {_OWN}{_PERSON}['’]s (?:level|stats|attributes)",
    'point_allocation': rf'(?:allocate|assign|spend|invest|distribute|redistribute) {_OWN}'
                        r'(?:skill|ability|talent|stat|attribute|character) points?'
                        rf'|(?:invest|put|spend) {_OWN}points? (?:in|into|on) {_OWN}'
                        r'(?:skill trees?|attributes?|skills?|talents?)',
    'quest_progress': r'(?:accept|complete|finish|take on|undertake|resolve|follow|pursue) '
                      r'(?:(?:an?|the|your|new|optional|main|story|branching|different) ){0,3}'
                      r'(?:side[- ]?)?quest(?:s|[- ]?(?:lines?|chains?))?',
    'companion_recruitment': r'(?:recruit|enlist|gather|befriend) '
                             r'(?:(?:an?|your|new|unique|more|different|powerful|loyal) ){0,3}'
                             r'(?:companions?|party members?|allies|adventurers?|heroes)'
                             r'|(?:assemble|form|build) (?:a |your |own ){0,2}party of (?:heroes|adventurers)',
    'story_choice': r'(?:choices?|decisions?|dialogue options?) (?:you make |that |will |can |directly ){0,3}'
                    r'(?:shape|alter|change|affect|influence|determine|decide)s? '
                    r'(?:the |your |final |course of ){0,3}(?:story|plot|narrative|endings?|fate|relationships?)',
    'equipment_upgrade': rf'(?:{_UP}|(?:reforge|enchant) {_OWN})'
                         r'(?:weapons?|gear|equipment|armou?r|guns?|swords?|shields?|tools?)',
    'vehicle_upgrade': rf'(?:{_UP}|(?:modify|tune) {_OWN})'
                       r'(?:vehicles?|cars?|trucks?|ships?|spaceships?|bikes?|aircraft|tanks?|engines?)',
    'facility_upgrade': rf'(?:{_UP}|(?:expand|renovate) {_OWN})'
                        r'(?:base|buildings?|facilities|facility|shops?|stores?|factories|factory|farms?|'
                        r'restaurants?|hotels?|workshops?|production lines?|warehouses?)(?! (?:stats?|attributes?))',
    'unit_growth': rf'(?:{_UP}|(?:train|promote|level) {_OWN})'
                   r'(?:units?|soldiers?|troops|armies|army|squads?|battalions?|fleets?)(?! tests?)',
    'social_deduction': r'(?:identify|expose|unmask|find|vote out|eliminate) (?:an? |the |hidden |secret ){0,3}'
                        r'(?:impost[eo]rs?|traitors?|saboteurs?|spies|spy|liars?)'
                        r"|(?:deduce|guess|discover|reveal) (?:other |each |another |the )?players?['’]s? "
                        r'(?:hidden |secret |true )?(?:roles?|identit(?:y|ies))',
}
_ZH = {
    'character_growth': rf'(?:培养|培育|养成|训练|升级|强化){_SELF}{_ACTOR}'
                        r'(?!的|装备|技能|武器|皮肤|模型|外观|头像|服装|道具)'
                        rf'|{_ACTOR}(?:会|可以|将|也){{0,2}}(?:升级(?!武器|装备|技能)|成长|获得经验值?)'
                        rf'|(?:提升|提高|增加){_SELF}{_ACTOR}的?(?:等级|属性|能力值)',
    'point_allocation': rf'(?:分配|投入|消耗|使用|花费|重置){_SELF}(?:角色的?|自由|可用的?)?'
                        r'(?:技能|天赋|属性|能力)点数?|(?:技能|属性|角色|天赋|自由)加点'
                        r'|(?:为|给)(?:角色|英雄|主角|人物)加点',
    'quest_progress': r'(?:接取|接受|领取|完成|执行|推进|解决|承担)(?:新的?|各种|多个|不同的?|一系列|可选的?){0,2}'
                      r'(?:(?:主线|支线|分支|剧情|故事|冒险)任务|任务(?:线|链))',
    'companion_recruitment': rf'(?:招募|召集|结交|收集){_SELF}(?:新的?|更多|独特的?|各种)?'
                             r'(?:伙伴|同伴|队友|冒险者|英雄|盟友)'
                             r'|(?:组建|组建起|打造)(?:一支|你的|自己的)?(?:英雄|冒险)(?:小队|团队|队伍)',
    'story_choice': r'(?:选择|抉择|决定|决策|对话选项)(?:都|将|会|能|可以|直接|可能){0,4}'
                    r'(?:改变|决定|塑造|影响|左右)(?:着|了|你的?|最终的?|角色的?|故事的?){0,3}'
                    r'(?:剧情|故事|结局|命运|人物关系|角色关系)',
    'equipment_upgrade': rf'(?:{_RAISE}|(?:附魔|重铸){_SELF})(?:(?:角色|英雄|人物|主角)的?)?'
                         r'(?:武器|装备|防具|盔甲|护甲|枪械|枪支|刀剑|盾牌|工具)',
    'vehicle_upgrade': rf'(?:{_RAISE}|改装{_SELF})(?:车辆|赛车|汽车|载具|卡车|飞船|舰船|战舰|飞机|坦克|引擎)',
    'facility_upgrade': rf'(?:{_RAISE}|(?:扩建|扩充|翻新){_SELF})'
                        r'(?:基地|建筑|设施|商店|店铺|工厂|农场|餐厅|酒店|车间|生产线|仓库)',
    'unit_growth': rf'(?:{_RAISE}|(?:训练|培养|晋升){_SELF})(?:作战|战斗|军事)?'
                   r'(?:单位(?!测试)|兵种|士兵|部队|军队|军团|小队|舰队)',
    'social_deduction': r'(?:找出|识破|辨认|揪出|揭露|投票淘汰|票选出)(?:隐藏的?|潜伏的?|真正的?|队伍中的?){0,2}'
                        r'(?:内鬼|叛徒|冒名者|冒充者|伪装者|卧底|间谍|说谎者)'
                        r'|(?:推断|推理|猜测|猜出|识破|揭露)(?:其他|每位|每个|对方|他人|玩家){1,3}的?(?:真实|隐藏)?身份',
}
CODES = tuple(_EN)
_RULES = {
    'en': {code: re.compile(rf'\b(?:{rule})\b') for code, rule in _EN.items()},
    'zh': {code: re.compile(rule) for code, rule in _ZH.items()},
}

# The shared player filter knows only its own verbs. Also stop at other
# subjects introducing new verbs, keeping any earlier player actions.
_STOP = {
    'en': re.compile(r"\b(?:npcs?|non[- ]player characters?|enemies|enemy|monsters?|opponents?|rivals?|"
                     r"boss(?:es)?|ai)(?:['’]s?)? (?!and\b|to\b|for\b)|\b(?:unable to|forbidden to)\b"),
    'zh': re.compile(r'(?<!击败)(?<!消灭)(?<!击杀)(?<!打败)(?<!击倒)(?<!射击)(?<!射杀)(?:非玩家角色|敌人|敌方|对手|怪物|电脑|npcs?)'
                     r'|不(?!仅|断|同|停|时|论|管)|未能|禁止|没法'),
}


def extract(texts: dict[str, str]) -> list[str]:
    """Deduplicate observations across both languages. Return no text or decisions."""
    if (not isinstance(texts, dict) or texts.keys() != _RULES.keys()
            or any(not isinstance(t, str) for t in texts.values())):
        raise ValueError('Expected masked English and Chinese strings')
    found = set()
    for lang, rules in _RULES.items():
        for clause in core_actions.player_clauses(texts[lang], lang):
            text = _STOP[lang].split(clause, maxsplit=1)[0]
            for code, pattern in rules.items():
                if code not in found and pattern.search(text):
                    found.add(code)
    return sorted(found)
