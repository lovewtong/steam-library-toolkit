"""Secondary checks for automatic progression and non-character recipients."""
import re

# Look on both sides of an action, but never leave the local clause or read
# beyond the evaluated window. The word "points" alone does not tell us who benefits.
_BOUNDARY = re.compile(r'[。！？.!?;,，；\n]|\b(?:but|whereas|while)\b|而是|但是|随后', re.I)
_AUTO = {
    'en': re.compile(r'\b(?:automatically|at random|randomly|(?:the )?system (?:will|can|chooses?|assigns?|selects?|allocates?)|auto[- ]?assign\w*|'
                     r'without (?:the )?player input|(?:pre|randomly)[- ]determined)\b', re.I),
    'zh': re.compile(r'系统(?:将|会|为你|自动|随机|分配|选择)|自动|随机|无需(?:手动|操作)|由电脑决定|预先设定'),
}
_RECIPIENT = {
    'en': re.compile(r"\b(?:towers?|turrets?|spaceships?|starships?|buildings?|outposts?|defen[cs]es?|"
                     r"vehicles?|battleships?|fleets?|robots?|mechs?|engines?|cannons?|traps?|drones?|"
                     r"weapons?|machines?|factories|factory|stations?|aircraft|cards?|decks?)\b", re.I),
    'zh': re.compile(r'(?:防御|哨|箭|炮|魔法|机枪|能量|攻击|法术)塔|塔(?:技能|属性|天赋|等级)|'
                     r'(?:为|给|每一?座|你的)塔|飞船|战舰|建筑|战机|机甲|炮台|炮塔|机器人|陷阱|车辆|'
                     r'工厂|发动机|无人机|武器|机械|载具|卡牌|牌组'),
}
_PERSON = {
    'en': re.compile(r"\b(?:hero(?:es)?|characters?|party members?|companions?|protagonists?)\b", re.I),
    'zh': re.compile(r'角色|英雄|队员|同伴|主角|伙伴'),
}


def inspect(text, lang, candidate):
    """Flag ambiguity for a person to check, retaining the original offsets."""
    a, b = candidate['action']
    c, d = candidate['target']
    start, end = min(a, c), max(b, d)
    if not 0 <= start < end <= len(text):
        raise ValueError('Invalid action span')
    left, right = max(0, start - 80), min(len(text), end + 80)
    for split in _BOUNDARY.finditer(text, left, start):
        left = split.end()
    split = _BOUNDARY.search(text, end, right)
    if split:
        right = split.start()
    local = text[left:right]
    flags = []
    if _AUTO[lang].search(local):
        flags.append('automatic_or_random')
    if _RECIPIENT[lang].search(local):
        flags.append('mixed_target' if _PERSON[lang].search(local) else 'non_character_target')
    return dict(context=[left, right], flags=flags)


def review(text, lang, hits):
    checks = [inspect(text, lang, hit) for hit in hits]
    return dict(checks=checks, unflagged=any(not v['flags'] for v in checks))
