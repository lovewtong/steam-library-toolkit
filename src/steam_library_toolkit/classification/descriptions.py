"""Offline, advisory main-category rules for normalized store descriptions."""
import re


RULE_VERSION = 'description-v1'

# Match English tokens at ASCII word boundaries, including next to Chinese
# characters. Keep the fields and the category searches independent: even
# overlapping signals from two categories must veto a suggestion.
_PHRASES = {
    '射击': (
        r'(?P<person>first|third)[ -]person (?:[a-z-]{1,24} ){0,2}shooter|'
        r'(?:co[ -]?op|tactical|multiplayer|arena|hero|extraction|looter|military|'
        r'competitive|team[ -]based) shooter|fps|tps',
        r'第一人称射击|第三人称射击|战术射击|英雄射击|撤离射击|竞技射击|合作射击|多人射击|射击游戏'),
    '休闲/益智': (
        r'puzzle[ -](?:game|platformer|adventure)|puzzler|logic puzzles?|match[ -]3',
        r'解谜游戏|解密游戏|益智游戏|解谜冒险|三消游戏|三消玩法|平台解谜|逻辑谜题'),
    '独立/其他': (
        r'visual novel|interactive (?:fiction|novel|movie|drama)',
        r'视觉小说|互动小说|互动电影|互动影视|交互式小说'),
    '体育/竞速': (
        r'racing (?:game|simulator|simulation|sim)|race car|rally simulator|football simulator|sports game',
        r'赛车游戏|竞速游戏|赛车模拟|模拟赛车|拉力赛模拟|体育游戏|足球模拟'),
    '模拟经营': (
        r'city[ -]build(?:er|ing)|colony (?:sim|management)|'
        r'(?:management|farming|business|life) (?:sim|simulator|simulation)|tycoon',
        r'城市建造|城市建设游戏|殖民地模拟|殖民地管理|管理模拟|经营模拟|模拟经营|农场模拟|生活模拟|模拟生活|大亨游戏'),
    # Deck building supports strategy only. It does not imply a card tag.
    '策略': (
        r'real[ -]time strategy|turn[ -]based (?:tactics|strategy)|deck[ -]?build(?:er|ing)|'
        r'4x strategy|tower defen[cs]e|rts|card (?:games?|battlers?|battles?)',
        r'即时战略|即时策略|回合制战术|回合制策略|卡组构筑|牌组构筑|卡牌构筑|塔防游戏|塔防策略|卡牌游戏|卡牌对战'),
    'RPG': (
        r'action[ -]rpg|jrpg|role[ -]playing game|crpg|mmorpg',
        r'动作角色扮演|日式角色扮演|角色扮演游戏|大型多人在线角色扮演|动作类?rpg(?![a-z0-9_])'),
}
_PATTERNS = {
    category: re.compile(rf'(?a:\b(?:{english})\b)|{chinese}')
    for category, (english, chinese) in _PHRASES.items()
}

# "FPS" is also a unit. Restrict the performance checks to the immediate
# context of each occurrence so a later genre phrase can still be found.
_BEFORE_FPS = re.compile(
    r'(?:\d|[帧幀](?:率|数|[/每]秒)?|提高|提升|降低|稳定|锁定|解锁|显示|优化|高|低|'
    r'\b(?:frame[ -]?rate|frames per second|high|low|higher|lower|steady|stable|smooth|'
    r'unlocked|uncapped|unlimited|capped|locked|boost|increase|improve|show|display|max|min)'
    r'(?: your)?)\W*$')
_AFTER_FPS = re.compile(
    r'\W*(?:(?:(?:up )?to |of |at )?\d|(?:每秒)?[帧幀]|'
    r'提升|提高|上升|下降|降低|上限|限制|优化|翻倍|显示|计数|锁定|达到|高达|'
    r'(?:boost(?:er)?s?|increases?|drops?|count(?:er)?|limit(?:er)?|cap|lock|'
    r'performance|optimization|frame[ -]?rate|frames per second)\b)')


def _first_term(pattern, text):
    for match in pattern.finditer(text):
        if match.group() == 'fps':
            before = text[max(0, match.start() - 40):match.start()]
            after = text[match.end():match.end() + 40]
            if _BEFORE_FPS.search(before) or _AFTER_FPS.match(after):
                continue
        if match.lastgroup == 'person':
            # Never copy free-form modifiers into the audit record.
            return f"{match['person']}-person shooter"
        return match.group()
    return None


def extract_hits(short_description='', about_the_game=''):
    """Return at most one vocabulary phrase per field and category, short first."""
    hits = []
    for field, value in (('short_description', short_description), ('about_the_game', about_the_game)):
        text = value.casefold()
        for category, pattern in _PATTERNS.items():
            term = _first_term(pattern, text)
            if term:
                hits.append({'field': field, 'category': category, 'term': term})
    return hits


def decide(main_category, hits, *, reviewed=False):
    """Apply this version's review rules to evidence produced by extract_hits."""
    categories = {hit['category'] for hit in hits}
    result = {'decision': 'no_signal', 'candidate': None, 'hits': hits, 'confidence': 'none'}
    if reviewed:
        result['decision'] = 'reviewed'
    elif len(categories) > 1:
        result['decision'] = 'conflict'
    elif categories:
        category = categories.pop()
        if category == main_category:
            result['decision'] = 'unchanged'
        elif category == '射击' and main_category != '动作/冒险':
            result['decision'] = 'guarded'
        else:
            short = any(hit['field'] == 'short_description' for hit in hits)
            result.update(decision='suggest', candidate=category, confidence='medium' if short else 'low')
    return result


def suggest(main_category, short_description='', about_the_game='', *, reviewed=False):
    """Preview a possible main-category change without updating any classification."""
    return decide(main_category, extract_hits(short_description, about_the_game), reviewed=reviewed)
