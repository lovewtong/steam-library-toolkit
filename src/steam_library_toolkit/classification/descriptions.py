"""Offline, advisory main-category rules for normalized store descriptions."""
import re
import unicodedata

from steam_library_toolkit.classification.mechanics import PAIRS
from steam_library_toolkit.classification.rules import GENRE_RULES


RULE_VERSION = 'description-v3'

# Match English tokens at ASCII word boundaries, including next to Chinese
# characters. Keep the fields and the category searches independent: even
# overlapping signals from two categories must veto a suggestion.
_PHRASES = {
    '射击': (
        r'(?P<dual>first(?:[ -]person|-)?(?: and | or | ?/ ?)third[ -]person|'
        r'third(?:[ -]person|-)?(?: and | or | ?/ ?)first[ -]person) shooter|'
        r'(?P<person>first|third)[ -]person (?:[a-z-]{1,24} ){0,2}shooter|'
        r'(?P<overhead>top[ -]down|overhead) (?:(?:twin[ -]stick|arcade|action) )?shooter|'
        r'(?P<side>side[ -](?:scrolling|view)) (?:(?:arcade|action) )?shooter|'
        r'(?:co[ -]?op|tactical|multiplayer|arena|hero|extraction|looter|military|'
        r"competitive|team[ -]based|twin[ -]stick|space|boomer) shooter|shoot [’']?n[’']? loot|fps|tps",
        r'(?P<dual_zh>第一人[称稱][和与與或、/]第三人[称稱]|第三人[称稱][和与與或、/]第一人[称稱])射[击擊]|'
        r'(?:第[一三]人[称稱]|俯[视視瞰](?:[视視]?角)?|[侧側][视視]角?|[横橫](?:版|向[卷捲][轴軸]))'
        r'(?:[战戰][术術]|[双雙][摇搖]杆)?射[击擊]|战术射击|英雄射击|撤离射击|竞技射击|合作射击|多人射击|'
        r'太空射击|双摇杆射击|动作射击|射击游戏|射擊遊戲'),
    '休闲/益智': (
        r'puzzle[ -](?:game|platformer|adventure)|puzzler|logic puzzles?|match[ -](?:3|three)|jigsaw puzzle',
        r'(?:解[谜謎密]|益智|拼[图圖])[游遊][戏戲]|解谜冒险|三消游戏|三消玩法|宝石消除|平台解谜|逻辑谜题'),
    '动作/冒险': (
        r'action[ -]adventure|metroidvania|survival[ -]crafting|survival[ -]horror|'
        r"beat [’']?em up|action platformer|souls[ -]?like|"
        r'(?:2(?:\.5)?d|3d|precision|side[ -]scrolling) platform(?:er| game)|platforming game|'
        r'(?:a|this|the) (?:(?:challenging|classic|retro|fast[ -]paced|co[ -]?op) )?platformer|2d arcade adventure',
        r'动作冒险|動作冒險|横版动作|横板动作|横向卷轴动作|类银河战士恶魔城|'
        r'类魂游戏|魂类游戏|探索生存|生存建造|生存制作|生存恐怖游戏|'
        r'平[台臺]跳[跃躍]|平[台臺](?:[动動]作|合作)[游遊][戏戲]'),
    '独立/其他': (
        r'visual novel|interactive (?:fiction|novel|movie|drama)|gal[ -]?game',
        r'视觉小说|視覺小說|互动小说|互动电影|互动影视|交互式小说|互動電影'),
    '体育/竞速': (
        r'racing (?:game|simulator|simulation|sim)|race car|rally simulator|football simulator|sports game',
        r'赛车游戏|竞速游戏|赛车模拟|模拟赛车|拉力赛模拟|体育游戏|足球模拟'),
    '模拟经营': (
        r'city[ -]build(?:er|ing)|colony (?:sim|management)|'
        r'(?:management|farming|business|life|dating|raising) (?:sim|simulator|simulation)|'
        r'(?:business|shop|restaurant) management game|tycoon',
        r'城市建造|城市建设游戏|殖民地模拟|殖民地管理|管理模拟|经营模拟|模拟经营|农场模拟|生活模拟|模拟生活|大亨游戏|'
        r'(?:[经經][营營]|[养養]成)[类類]?[游遊][戏戲]|[经經][营營][养養]成|'
        r'(?:[恋戀][爱愛]|模[拟擬])[养養]成|[养養]成模[拟擬]|模擬經營|'
        r'(?P<management>管理(?:(?![不无無沒没非]|元素|模式|小[游遊][戏戲])[\u3400-\u9fff]){1,12}的模[拟擬][游遊][戏戲])'),
    # Deck building supports strategy only. It does not imply a card tag.
    '策略': (
        r'real[ -]time strategy|turn[ -]based (?:tactics|strategy)|deck[ -]?build(?:er|ing)|'
        r'4x strategy|tower defen[cs]e|rts|card (?:games?|battlers?|battles?)|auto[ -]?battler|auto[ -]chess',
        r'即时战略|即时策略|回合制战术|回合制策略|策略游戏|战略游戏|卡组构筑|牌组构筑|卡牌构筑|'
        r'塔防游戏|塔防策略|塔防 ?rogue[ -]?li(?:ke|te)(?![a-z0-9_])|卡牌游戏|卡牌对战|自走棋'),
    'RPG': (
        r'(?:action|tactical|strategy|turn[ -]based|party[ -]based)[ -]rpg|arpg|jrpg|role[ -]playing game|crpg|mmorpg',
        r'动作角色扮演|日式角色扮演|角色扮演[游遊][戏戲]|大型多人在线角色扮演|'
        r'(?:[动動]作|[战戰][术術棋]|策略|回合制|日式|校[园園]|武[侠俠]|[组組][队隊])'
        r'(?:[类類]|[题題]材)? ?rpg(?![a-z0-9_])'),
}
_PATTERNS = {
    category: re.compile(rf'(?a:\b(?:{english})\b)|{chinese}')
    for category, (english, chinese) in _PHRASES.items()
}

MAX_HITS_PER_FIELD = len(_PATTERNS)

# A mechanic must connect two specific actions directly, in the same clause.
# Only the canonical pair goes into the evidence, even for a variant or synonym.
_MECHANICS = {
    '策略': (
        ('build towers and repel waves of enemies',
         r'(?a:\bbuild (?:(?:defensive|defen[cs]e) )?towers(?:,? and| to) '
         r'(?:repel|fend off|defend against) waves of enemies\b)'),
        ('建造防御塔抵御多波敌人',
         r'(?:建造|放置|布置)防[御禦]塔[,、]?(?:并|並|来|來|以)?(?:抵[御禦]|[击擊]退|阻[挡擋])'
         r'(?:一波又一波|一波波|多波)的?[敌敵]人'),
    ),
    '模拟经营': (
        ('plant crops and raise livestock',
         r'(?a:\b(?:plant|grow) crops,? and (?:raise|tend) (?:livestock|farm animals)\b)'),
        ('种植作物并饲养牲畜',
         r'[种種]植[农農]?作物[,、]?(?:并|並|和|及)?[饲飼][养養](?:牲畜|家畜)'),
    ),
}
_MECHANIC_PATTERNS = {
    category: tuple((term, re.compile(pattern)) for term, pattern in _MECHANICS.get(category, ()) + pairs)
    for category, pairs in PAIRS.items()
}
_MECHANIC_TERMS = frozenset(term for pairs in _MECHANIC_PATTERNS.values() for term, _ in pairs)


def is_mechanic(term):
    """Whether this evidence is a pair of actions instead of a genre phrase."""
    return term in _MECHANIC_TERMS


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
    r"(?a:\b(?:not|no|never|without|unlike|cannot|(?:is|are|was|does|do|ca|wo)n['’]t|rather than|instead of)\s+"
    r"(?!(?:only|just|merely|simply)\b)(?:(?!(?:but|and|yet|instead|it|this)\b)[a-z-]+ ){0,6}"
    r"|(?:\bnon-))|(?:不是|并非|並非|不属于|不屬於|并不包含|不含|没有|沒有|不同于|有别于|"
    r"无需|無需|不必|不能|不要|不需要|不会|不會)"
    r"(?:(?!而是|但|却|不过)[\u3400-\u9fff]){0,8})[\s\"“’']*$")
_INCIDENTAL_PREFIX = re.compile(
    r'(?a:\b(?:mini[ -]?game|side[ -]?quest|side mission|(?:bonus|optional) (?:game )?mode)\b'
    r'(?: where you| in which you| lets you|,? you can| features?)?)'
    r'[\s:,"“’\'-]*(?:(?:an?|the) ["“’\']?)?$|(?a:\belements? of (?:an? )?)$|'
    r'(?:融入|加入了|辅以|輔以|穿插|点缀|點綴)(?:了|一些|少量)?\s*$|'
    r'(?:小游戏|小遊戲|支线任务|支線任務|次要玩法|可[选選]模式)[中里裡]?的?(?:,?你?可以)?[\s:,]*$')
_INCIDENTAL = re.compile(
    r'^["”’\']*(?:(?:游戏|遊戲)?(?:式的?|的|作为|作為)?(?:元素|迷你游戏|小游戏|小遊戲|模式之一|支线任务|支線任務)|'
    r'(?:仅|僅|只)?(?:是|为|為|作为|作為)(?:一个|一個)?可[选選]模式|'
    r' (?:is (?:only )?|(?:only )?(?:as|in) )(?:an? )?(?:optional|bonus) (?:game )?mode(?a:\b)|'
    r'[ -]+(?:game[ -]+)?(?:only )?(?:(?:in|as|for) (?:an? |the )?)?(?:optional |bonus )?'
    r'(?:elements?|mini[ -]?games?|side[ -]?quests?|side missions?|inspired)(?a:\b))')
# Require both sides of "optional <genre> mode" so optional features elsewhere
# in the sentence cannot suppress a positive genre claim.
_MODE_PREFIX = re.compile(r'(?:(?a:\b(?:optional|bonus) )|(?:可[选選]|[额額]外)的?\s*)["“’\']?$')
_MODE_SUFFIX = re.compile(r'^["”’\']?(?: (?:game )?modes?(?a:\b)|\s*(?:游戏|遊戲)?模式)')
_WEAK = frozenset(('fps', 'tps', 'rts', '城市建造', 'city-building', 'city building'))


def is_weak(term):
    """Check for ambiguous abbreviations and weak genre references."""
    return term in _WEAK or re.fullmatch(r"shoot [’']?n[’']? loot", term) is not None


def _explicit(term):
    return not (is_weak(term) or is_mechanic(term))


def broad_only(hits):
    """Repeating a generic shooter label or a style comparison adds no specificity."""
    return bool(hits) and all(h['term'] in ('射击游戏', '射擊遊戲', '类魂游戏', '魂类游戏',
                                            'soulslike', 'souls-like', 'souls like') for h in hits)


def _matches(pattern, text):
    for match in pattern.finditer(text):
        before = text[max(0, match.start() - 64):match.start()]
        after = text[match.end():match.end() + 40]
        if (_NEGATED_END.search(before) or _INCIDENTAL_PREFIX.search(before) or _INCIDENTAL.match(after)
                or (_MODE_SUFFIX.match(after) and _MODE_PREFIX.search(before))):
            continue
        if match.group() == 'fps' and (_BEFORE_FPS.search(before) or _AFTER_FPS.match(after)):
            continue
        yield match


def _shooter_term(match):
    # Preserve v2's canonical person terms. Never copy free-form modifiers.
    if match.lastgroup == 'person':
        return f"{match['person']}-person shooter"
    if match.lastgroup == 'overhead':
        return 'top-down shooter'
    if match.lastgroup == 'side':
        return 'side-scrolling shooter'
    return match.group()


def _view(term):
    if term.startswith(('first-person ', '第一人')):
        return '第一人称'
    if term.startswith(('third-person ', '第三人')):
        return '第三人称'
    if term.startswith(('top-down ', '俯')):
        return '俯视'
    if term.startswith(('side-scrolling ', '横', '橫', '侧', '側')):
        return '侧视'
    return None


def perspective(hits):
    """Summarize explicit shooter views only. Acronyms contain no view evidence."""
    views = set()
    for hit in hits:
        if hit['category'] != '射击':
            continue
        for term in hit['term'].split(' / '):
            match = _PATTERNS['射击'].fullmatch(term)
            if match and (view := _view(_shooter_term(match))):
                views.add(view)
    if len(views) > 1:
        return '多视角'
    return next(iter(views), '未知')


def _best_term(category, text):
    fallback = explicit = view_term = None
    for match in _matches(_PATTERNS[category], text):
        if is_weak(match.group()):
            fallback = fallback or match.group()
            continue
        if match.lastgroup == 'management':
            # Keep the management signal, never the object the player manages.
            return '管理模拟'
        if category != '射击':
            return match.group()
        if match.lastgroup == 'dual':
            return 'first-person shooter / third-person shooter'
        if match.lastgroup == 'dual_zh':
            return '第一人称射击 / 第三人称射击'
        term = _shooter_term(match)
        explicit = explicit or term
        if _view(term):
            # Two distinct views prove a mixed view and fit a single bounded hit.
            if view_term and _view(view_term) != _view(term):
                return f'{view_term} / {term}'
            view_term = view_term or term
    if view_term or explicit or fallback:
        return view_term or explicit or fallback
    for term, pattern in _MECHANIC_PATTERNS.get(category, ()):
        if next(_matches(pattern, text), None):
            return term
    return None


def _normalized_text(value):
    text = ' '.join(unicodedata.normalize('NFKC', value).casefold().split())
    return text.replace('‐', '-').replace('‑', '-').replace('‘', '’')


def has_description_phrase(value):
    """Check vocabulary coverage before context exclusions, for offline diagnostics only."""
    text = _normalized_text(value)
    return (any(pattern.search(text) for pattern in _PATTERNS.values()) or
            any(pattern.search(text) for pairs in _MECHANIC_PATTERNS.values() for _, pattern in pairs))


def extract_hits(short_description='', about_the_game=''):
    """Return at most one vocabulary phrase per field and category, short first."""
    hits = []
    for field, value in (('short_description', short_description), ('about_the_game', about_the_game)):
        text = _normalized_text(value)
        for category in _PATTERNS:
            term = _best_term(category, text)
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
        title = {h['category'] for h in extract_hits(name) if _explicit(h['term'])}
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
        # A specific shooter phrase in the summary plus an Action genre can
        # explain an RPG/strategy priority collision. Bare acronyms cannot.
        explicit_shooter = any(h['field'] == 'short_description' and _explicit(h['term']) for h in hits)
        cross_genre = category == '射击' and main_category != '动作/冒险'
        if category == '射击' and explicit_shooter and labels & {'action', '动作'}:
            sources.append('action_genre')
        supported = any(s in sources for s in ('genre', 'title', 'action_genre'))
        if category == main_category:
            result['decision'] = 'unchanged'
        elif cross_genre and 'action_genre' not in sources:
            result['decision'] = 'guarded'
        elif not short and not (supported or any(s.startswith('tag:') for s in sources)):
            result['decision'] = 'guarded'
        elif not short and is_weak(hits[0]['term']):
            result['decision'] = 'guarded'
        else:
            explicit = all(_explicit(hit['term']) for hit in hits)
            # Action can refine Action/Adventure to Shooter. It cannot settle
            # a conflict with a more specific genre such as Strategy or RPG.
            strong = short and long and supported and explicit and not cross_genre and not broad_only(hits)
            confidence = 'high' if strong else 'medium' if short else 'low'
            result.update(decision='suggest', candidate=category, confidence=confidence)
    return result


def suggest(main_category, short_description='', about_the_game='', *, reviewed=False, genres=(), name='', tags=()):
    """Preview a possible main-category change without updating any classification."""
    return decide(main_category, extract_hits(short_description, about_the_game), reviewed=reviewed,
                  genres=genres, name=name, tags=tags)
