"""Offline, advisory main-category rules for normalized store descriptions."""
import re
import unicodedata

from steam_library_toolkit.classification.rules import GENRE_RULES


RULE_VERSION = 'description-v2'

# Match English tokens at ASCII word boundaries, including next to Chinese
# characters. Keep the fields and the category searches independent: even
# overlapping signals from two categories must veto a suggestion.
_PHRASES = {
    '射击': (
        r'(?P<person>first|third)[ -]person (?:[a-z-]{1,24} ){0,2}shooter|'
        r'(?:co[ -]?op|tactical|multiplayer|arena|hero|extraction|looter|military|'
        r"competitive|team[ -]based|twin[ -]stick|space|boomer) shooter|shoot [’']?n[’']? loot|fps|tps",
        r'第[一三]人[称稱]射[击擊]|战术射击|英雄射击|撤离射击|竞技射击|合作射击|多人射击|'
        r'太空射击|双摇杆射击|动作射击|射击游戏|射擊遊戲'),
    '休闲/益智': (
        r'puzzle[ -](?:game|platformer|adventure)|puzzler|logic puzzles?|match[ -](?:3|three)|jigsaw puzzle',
        r'(?:解[谜謎密]|益智|拼[图圖])[游遊][戏戲]|解谜冒险|三消游戏|三消玩法|宝石消除|平台解谜|逻辑谜题'),
    '动作/冒险': (
        r'action[ -]adventure|metroidvania|survival[ -]crafting|survival[ -]horror|'
        r"beat [’']?em up|action platformer|souls[ -]?like",
        r'动作冒险|動作冒險|横版动作|横板动作|横向卷轴动作|类银河战士恶魔城|'
        r'类魂游戏|魂类游戏|探索生存|生存建造|生存制作|生存恐怖游戏'),
    '独立/其他': (
        r'visual novel|interactive (?:fiction|novel|movie|drama)',
        r'视觉小说|視覺小說|互动小说|互动电影|互动影视|交互式小说|互動電影'),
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
        r'即时战略|即时策略|回合制战术|回合制策略|策略游戏|战略游戏|卡组构筑|牌组构筑|卡牌构筑|'
        r'塔防游戏|塔防策略|卡牌游戏|卡牌对战'),
    'RPG': (
        r'action[ -]rpg|jrpg|role[ -]playing game|crpg|mmorpg',
        r'动作角色扮演|日式角色扮演|角色扮演[游遊][戏戲]|大型多人在线角色扮演|动作类? ?rpg(?![a-z0-9_])'),
}
_PATTERNS = {
    category: re.compile(rf'(?a:\b(?:{english})\b)|{chinese}')
    for category, (english, chinese) in _PHRASES.items()
}

MAX_HITS_PER_FIELD = len(_PATTERNS)

# "FPS" is also a unit. Restrict the performance checks to the immediate
# context of each occurrence so a later genre phrase can still be found.
_BEFORE_FPS = re.compile(
    r'(?:\d|[帧幀](?:率|数|[/每]秒)?|提高|提升|降低|稳定|锁定|解锁|显示|优化|高|低|'
    r'(?a:\b)(?:frame[ -]?rate|frames per second|high|low|higher|lower|steady|stable|smooth|'
    r'adjustable|variable|customizable|adjust|unlock|limit|monitor|target|average|'
    r'unlocked|uncapped|unlimited|capped|locked|boost|increase|improve|show|display|max|min)'
    r'(?: your)?)\W*$')
_AFTER_FPS = re.compile(
    r'\W*(?:(?:(?:up )?to |of |at )?\d|(?:每秒)?[帧幀]|'
    r'提升|提高|上升|下降|降低|上限|限制|优化|翻倍|显示|计数|锁定|达到|高达|解锁|可调|'
    r'(?:unlock(?:er|ed|ing)?|monitor|overlay|settings?|adjustment|target)(?a:\b)|'
    r'(?:boost(?:er)?s?|increases?|drops?|count(?:er)?|limit(?:er)?|cap|lock|'
    r'performance|optimization|frame[ -]?rate|frames per second)(?a:\b))')


# These are local exclusions, not a sentence parser. Don't let a negation in
# an earlier clause silence a later positive genre statement.
_NEGATED_END = re.compile(
    r"(?:"
    r"(?a:\b(?:not|no|never|without|unlike|(?:is|are|was|does|do)n['’]t|rather than|instead of)\s+"
    r"(?!(?:only|just|merely|simply)\b)(?:(?!(?:but|and|yet|instead|it|this)\b)[a-z-]+ ){0,6}"
    r"|(?:\bnon-))|(?:不是|并非|並非|不属于|不屬於|并不包含|不含|没有|沒有|不同于|有别于)"
    r"(?:(?!而是|但|却|不过)[\u3400-\u9fff]){0,8})[\s\"“‘]*$")
_INCIDENTAL = re.compile(
    r'^(?:游戏|遊戲)?(?:式的?|的)?(?:元素|迷你游戏|小游戏|小遊戲|模式之一)|'
    r'^[ -]+(?:game[ -]+)?(?:elements?|mini[ -]?games?|side[ -]?quests?|inspired)\b')
_WEAK = frozenset(('fps', 'tps', 'rts', '城市建造', 'city-building', 'city building'))


def _best_term(pattern, text):
    fallback = None
    for match in pattern.finditer(text):
        before = text[max(0, match.start() - 64):match.start()]
        after = text[match.end():match.end() + 40]
        if _NEGATED_END.search(before) or _INCIDENTAL.match(after):
            continue
        if match.group() == 'fps' and (_BEFORE_FPS.search(before) or _AFTER_FPS.match(after)):
            continue
        if match.group() in _WEAK:
            fallback = fallback or match.group()
            continue
        if match.lastgroup == 'person':
            # Never copy free-form modifiers into the audit record.
            return f"{match['person']}-person shooter"
        return match.group()
    return fallback


def _normalized_text(value):
    text = ' '.join(unicodedata.normalize('NFKC', value).casefold().split())
    return text.replace('‐', '-').replace('‑', '-')


def has_description_phrase(value):
    """Check vocabulary coverage before context exclusions, for offline diagnostics only."""
    text = _normalized_text(value)
    return any(pattern.search(text) for pattern in _PATTERNS.values())


def extract_hits(short_description='', about_the_game=''):
    """Return at most one vocabulary phrase per field and category, short first."""
    hits = []
    for field, value in (('short_description', short_description), ('about_the_game', about_the_game)):
        text = _normalized_text(value)
        for category, pattern in _PATTERNS.items():
            term = _best_term(pattern, text)
            if term:
                hits.append({'field': field, 'category': category, 'term': term})
    return hits


def _labels(values):
    if not isinstance(values, (list, tuple)) or not all(isinstance(v, str) for v in values):
        return set()
    return {v.strip().casefold() for v in values}


def _support(category, hits, labels, name, tags):
    """Secondary fields can corroborate an explicit description, never nominate a class."""
    sources = [field for field in ('short_description', 'about_the_game')
               if any(h['field'] == field for h in hits)]
    # Indie is a publishing attribute, not corroboration of a visual novel.
    if category != '独立/其他' and any(cat == category and any(a.casefold() in labels for a in aliases)
                                     for cat, aliases in GENRE_RULES):
        sources.append('genre')
    if isinstance(name, str) and name:
        title = {h['category'] for h in extract_hits(name) if h['term'] not in _WEAK}
        if title == {category}:
            sources.append('title')
    if category == '策略':
        sources.extend('tag:' + tag for tag in sorted(_labels(tags) & {'卡牌', '回合制', '即时战略'}))
    return sources


def decide(main_category, hits, *, reviewed=False, genres=(), name='', tags=()):
    """Apply this version's review rules to evidence produced by extract_hits."""
    categories = {hit['category'] for hit in hits}
    result = {'decision': 'no_signal', 'candidate': None, 'hits': hits, 'confidence': 'none'}
    if reviewed:
        result['decision'] = 'reviewed'
    elif len(categories) > 1:
        result['decision'] = 'conflict'
    elif categories:
        category = categories.pop()
        labels = _labels(genres)
        sources = _support(category, hits, labels, name, tags)
        result['support'] = sources
        short = 'short_description' in sources
        long = 'about_the_game' in sources
        supported = 'genre' in sources or 'title' in sources
        # A specific shooter phrase in the summary plus an Action genre can
        # explain an RPG/strategy priority collision. Bare acronyms cannot.
        explicit_shooter = any(h['field'] == 'short_description' and h['term'] not in _WEAK for h in hits)
        cross_genre = category == '射击' and main_category != '动作/冒险'
        if cross_genre and explicit_shooter and labels & {'action', '动作'}:
            sources.append('action_genre')
        if category == main_category:
            result['decision'] = 'unchanged'
        elif cross_genre and 'action_genre' not in sources:
            result['decision'] = 'guarded'
        elif not short and not (supported or any(s.startswith('tag:') for s in sources)):
            result['decision'] = 'guarded'
        elif not short and hits[0]['term'] in _WEAK:
            result['decision'] = 'guarded'
        else:
            explicit = any(hit['term'] not in _WEAK for hit in hits)
            confidence = 'high' if short and long and supported and explicit else 'medium' if short else 'low'
            result.update(decision='suggest', candidate=category, confidence=confidence)
    return result


def suggest(main_category, short_description='', about_the_game='', *, reviewed=False, genres=(), name='', tags=()):
    """Preview a possible main-category change without updating any classification."""
    return decide(main_category, extract_hits(short_description, about_the_game), reviewed=reviewed,
                  genres=genres, name=name, tags=tags)
