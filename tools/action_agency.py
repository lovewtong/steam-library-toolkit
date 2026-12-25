"""Attribute Chinese actions before choosing a playable verb. Offline research only."""
import argparse
import json
from pathlib import Path
import re
import unicodedata

if __package__:
    from . import evidence_review, player_verbs as verbs
else:
    import evidence_review
    import player_verbs as verbs


_HARD = re.compile(r'[。！？!?；;\n.]')
_SPLIT = re.compile(
    r'[，,：:、]|但是|然而|而是|然后|接着|随后|并且|并(?!非|不|没|未|无|行|列|发|肩|吞)|'
    r'以及|或者|同时|之后|以便|借此|从而|为的是')
_PERSON = re.compile(r'玩家们?|你们?|您')
_OTHER = re.compile(
    r'(?:其他|别的|其他的|别家|敌对|敌方|另一位|另一名)玩家|敌人|敌方|敌军|对手|怪物|怪兽|首领|'
    r'村民|守卫|卫兵|守军|商人|居民|同伴|盟友|队友|伙伴|顾客|士兵|部队|军队|手下|宠物|英雄|主人公|'
    r'主角|角色|他(?:们)?|她(?:们)?|它(?:们)?|我们|开发者|机器人|NPC|AI\b', re.I)
_WORLD = re.compile(r'系统|服务器|游戏|剧情|故事|世界|环境|天气|地图|关卡|场景|装备|武器|道具|'
                    r'机关|陷阱|装置|技能|资源|建筑|大门|时间|数值|效果|电脑|程序|任务|事件')
_LEAD = re.compile(
    r'(?:(?:现在|每次|如果|一旦|当|每当|只要|只有|在这里|此时|甚至|当时|接下来|所有的?|'
    r'全部|每个|每一位|每一名|每支|各个|一名|一些|那些|这群|大部分|一群|这些|新出现的|'
    r'这个|该|本|每位|一个|但|而|若|由|只需|作为|[一二三四五六七八九十\d]+[位个名只座支])\s*)+')
_POSSESSIVE = re.compile(r'(?:你们?|您|玩家们?|他|她|它|我们)的')
_OTHER_LINK = re.compile(r'(?:命令|派遣|派出|指挥|要求|让|使|迫使|帮助|带领|雇用|召唤|控制)$')
_COOP = re.compile(r'^(?:与|和|跟|同).{1,12}(?:一起|共同|并肩|合作)')
_BLOCK = re.compile(r'无法|不(?:能|许|准|应|可|必|会|再|得(?!不)|要|该)|从不|绝不|(?<![特分识区级])别(?!的|人|处)|'
                    r'禁止|禁用|请勿|尚未|没有|并非|无需|未能|(?<!不得)不(?!(?:断|停|同|锈钢|远|仅|但|少|懈|时|久|错|管|限|得不))')
_AUTO = re.compile(r'自动|自行|被动|随机触发|无需操作|系统将|系统会|随时间|随时[间机]')
_INTENT = re.compile(r'为了|以便|借此|从而|用来|目的是|旨在|为的是|想要|希望|期望|意在|(?<![起下上过回出进带原])来$|(?<![可所足得])以$')
_STORY = re.compile(r'故事|传说|曾经|剧情|讲述|过场|回放|当年|背景|过去|昔日|历史上|多年前|这是一|在这款|一段|梦见')
_AD = re.compile(r'宣传|愿望单|更新日志|关注|订阅|欢迎|抢先体验|开发者|交流群|评论|联系我们|'
                 r'购买本|本作|支持手柄|全新体验|系列作品|游戏特色')
_NOT_ACTION = re.compile(
    r'体验|拥有|感受|扮演|成为|化身|期待|喜欢|享受|看见|看到|知道|存在|组成|提供|带来|包含|包括|'
    r'产生|出现|提高|增加|成长|降低|减少|上升|影响|导致|变得|变为|获得|得到|取得|达成|使得|遇到|遇|用来|兼具|收到|依靠|了解|带给|具备|'
    r'触发|掉落|生成|发生|消失|变化|恢复|存活|生存|取胜|赢得|获胜|赚钱|失去|揭示|发现自己')
_GENERAL = re.compile(r'选择|决定|进行|利用|使用|运用|开始|通过|尝试|发挥|帮助|实现|完成|保证|挑战|'
                      r'参加|参与|应对|解决|应付|面对|创造|准备|感受|保护|拯救|战斗|冒险')
_NOUN = re.compile(r'的|式|者|性|力|型|类|模式|玩法|机制|系统|方式|概率|效果|技能|等级|能力|'
                   r'奖励|状态|风格|次数|要素|功能|技巧|任务|按钮|速度|规则|画面|伤害|工具|事件|游戏|时间|威力|加成|范围|距离|力道')
_AUX = re.compile(r'必须|可以|能够|需要|只需|试着|亲自|亲手|请|可自由|自由地?|你要|可选择|记得|尽量|务必')
_WEAK = re.compile(r'也许|可能|想象|或许|难道|真的会|似乎|究竟|是否|想不想|不妨猜|愿意')
_NEXT = re.compile(r'并且|再|或|之后|接着|然后|随后|同时|并|和|及|与|、')
_WITHDRAWN = re.compile(r'(?:此|这个|该)?(?:玩法|机制|功能|操作|动作|效果)?(?:已经|已|现已)(?:移除|下架|禁用|取消|废除|删除)')
_ACTION = re.compile(
    r'搜刮|调度|攀爬|挥舞|投放|种下|躲开|追踪|逃跑|越过|潜入|搜救|射箭|瞄准|跳跃|'
    r'阻挡|拆除|闪避|格挡|招架|躲藏|驾驶|飞行|出售|支付|开枪|推开|拉开|运送|'
    r'防守|抵挡|铲除|合并|捕捉|解救|设定|放置|翻越|转动|合成|种植|烹饪|交换|'
    r'开垦|布置|召集|装备|修补|点燃|操作|建造|拼接|投掷|解开|指派|部署|挥动|制造|'
    r'点亮|按住|捡起|收割|浇水|前往|跑动|对付|对抗|使用')


# Local player clauses can be embedded inside a description of an automatic
# effect. Never extend the embedded subject into the result clause.
_EMBED = re.compile(r'(?:当|一旦|随着|只有在|在|每次|只要|如果|允许|让|由|被)(?P<actor>你们?|玩家们?|您)(?!的)')
_END_EMBED = re.compile(r'之后|以后|后(?=才|自动|会|就|便|将|再|$)|时(?:就|才|会|自动)|而自动')
_TIME_END = re.compile(r'(?<![同暂当有平及随实准限顺逆临按定小适耗计即])时(?!间|针)')
_MODIFIER = re.compile(r'既|也|却|但|还|仍|都|更|已|即|才|又|并|却能|但是|不过|赶快|赶紧|千万|赶忙')
_URGENT = re.compile(r'(?:赶快|赶紧|赶忙|马上|立刻|轻轻|小心|亲自|直接|立即|赶在)')
_ENUMERATION = re.compile(r'融合|包含|要素|元素|类型|题材|特色|为主|风格|结合了|为一体|三大|等玩法')
_INSTRUCTION = re.compile(r'每|独自|重新|先|再|赶快|赶紧|赶忙|立刻|迅速|立即|请|就|轻轻|小心|试着')


def _pieces(text):
    """Preserve explicit discourse boundaries; never inherit a subject across sentences."""
    start, cue = 0, ''
    for m in re.finditer(f'(?:{_HARD.pattern})|(?:{_SPLIT.pattern})', text):
        if start < m.start():
            yield start, m.start(), cue
        if _HARD.fullmatch(m[0]):
            cue = ''
        elif m[0] not in '，,：:' or start < m.start():
            cue = m[0]
        start = m.end()
    if start < len(text):
        yield start, len(text), cue


def _subject(text, a, b):
    """Only a leading noun phrase can supply the local subject, never a bare object."""
    p = a
    while p < b and (text[p].isspace() or text[p] in '•·*-：:◆★'):
        p += 1
    while p < b and (text[p] == '\ufe0f' or unicodedata.category(text[p]) == 'So'):
        p += 1
    for rx in (_COOP, _LEAD, _POSSESSIVE, _LEAD):
        match = rx.match(text[p:b])
        if match:
            p += match.end()
    for rx, label in ((_OTHER, 'other'), (_WORLD, 'world'), (_PERSON, 'player')):
        match = rx.match(text, p, b)
        if match and (label != 'player' or not text.startswith('的', match.end())):
            return label, list(match.span())
    return 'unknown', None


def _mentions(text, a, b, tags):
    """Collect independent spans before testing who controls each predicate."""
    found = {}

    def offer(i, j, origin):
        if not a <= i < j <= b or j-i > 12 or not verbs._HAN.fullmatch(text, i, j):
            return
        key = (i, j)
        found.setdefault(key, origin)

    for rx in (verbs.DICTIONARY, _ACTION):
        for hit in rx.finditer(text, a, b):
            offer(*hit.span(), 'lexicon')
    for i in range(a, b):
        if text[i] in verbs._ROOTS:
            suffix = verbs._SUFFIX.match(text, i+1, b)
            if suffix:
                offer(i, suffix.end(), 'compound')
    for i, j in tags:
        offer(i, j, 'pos')
    for prefix in re.finditer(r'(?:却|但是|不过|也)(?:仍然)?(?:能够|可以|能|可)|赶快|赶紧|赶忙|立刻', text[a:b]):
        i = a + prefix.end()
        form = verbs._form(text, i, b, True) if i < b else None
        if form:
            offer(i, form[0], 'slot')
    context = verbs._context(text, a, b)
    if context:
        start, actor, instruction = context
        if text.startswith('反复', start, b):
            start += 2
            if verbs._PREP.match(text, start, b):
                inner = verbs._context(text, start, b)
                start = inner[0] if inner else b
        form = verbs._form(text, start, b, actor is not None or instruction) if start < b else None
        if form:
            offer(start, form[0], 'slot' if form[1] == 'single' else form[1])
    # Select the longest interpretation at a shared start. Discard nested
    # token fragments such as a parser's second character of a directional verb.
    stop = a
    for i, j in sorted(found, key=lambda span: (span[0], -span[1])):
        if i >= stop:
            yield i, j, found[i, j]
            stop = j


def _inside_player_clause(text, match, i, outside):
    marker = text[match.start():match.start('actor')]
    if _END_EMBED.search(text, match.end(), i):
        return False
    # A bare 时 returns to an explicit outside subject. Don't mistake
    # adverbs such as 按时 for the end of a temporal clause.
    temporal = marker not in ('允许', '让', '由', '被')
    return not (temporal and outside and outside[1] <= match.start()
                and _TIME_END.search(text, match.end(), i))


def _decide(text, a, b, cue, subject, mention, earlier, later):
    i, j, source = mention
    actor, span, inherited = subject
    word = text[i:j]
    before = text[a:i].strip()
    after = text[j:b].strip()
    local = text[earlier:i].strip()
    if span and span[1] > i:
        actor, span, inherited = 'unknown', None, False
    # New subjects can enter a single clause through commands or effects.
    for m in _OTHER.finditer(text, earlier, i):
        if (_OTHER_LINK.search(text[a:m.start()]) or text[a:m.start()].endswith(('被', '遭到'))
                or text[m.end():i].startswith(('会', '将', '就会'))):
            actor, span, inherited = 'other', list(m.span()), False
    embedded = list(_EMBED.finditer(text, a, i))
    if (embedded and _inside_player_clause(text, embedded[-1], i, span)
            and not (span and span[0] > embedded[-1].end() and actor == 'other')):
        m = embedded[-1]
        actor, span, inherited = 'player', list(m.span('actor')), False
        if not verbs._negative(text[a:m.start()], _BLOCK) and not _STORY.search(text, a, m.start()):
            before = text[m.end():i]
        local = text[max(m.end(), earlier):i]
    if actor == 'unknown' and not _POSSESSIVE.match(before):
        person = _PERSON.search(text, a, i)
        if person and (person.start() == a or re.search(r'(?:当|如果|只要|允许|让|供|由)$', text[a:person.start()])):
            if text[person.end():person.end()+1] != '的':
                actor, span = 'player', list(person.span())
    directive = bool(_AUX.search(before) or after.endswith('吧'))
    ctx = verbs._context(text, a, b)
    fronted = bool(ctx and ctx[0] == i and ctx[2])
    if actor == 'unknown' and fronted:
        actor = 'player'
    at_head = not before or bool(_INSTRUCTION.fullmatch(before)) or before in ('并', '去', '要', '从头')
    if inherited and actor in ('world', 'other') and at_head and not _NEXT.fullmatch(cue):
        if after.startswith(('你', '自己', '您')) or _URGENT.match(before):
            actor, span, inherited = 'player', None, False
    coordinated = bool(cue and _NEXT.fullmatch(cue) or earlier > a and _NEXT.fullmatch(local))
    if actor == 'unknown' and (at_head or directive or coordinated):
        actor = 'player'
    reasons = ['actor_'+actor if span else 'implied' if actor == 'player' else 'unknown']
    if inherited:
        reasons.append('inherited')
    if coordinated:
        reasons.append('sequence')
    if re.search('当|如果|每次|一旦|若|只要', before):
        reasons.append('conditional')
    if directive and actor == 'player':
        reasons.append('choice')
    elif at_head and actor == 'player':
        reasons.append('instruction')

    def result(status, why, score=0):
        return dict(span=[i, j], actor=actor, actor_span=span, source=source, status=status,
                    reasons=reasons+[why], score=score)

    if (_URGENT.fullmatch(word)
            or source in ('pos', 'slot') and (_MODIFIER.match(word) or _STORY.match(word) or _WEAK.match(word))):
        return result('block', 'modifier')
    if actor == 'other':
        delegated = span and _OTHER_LINK.search(text[a:span[0]])
        return result('block', 'delegate' if delegated else 'actor_other')
    if actor == 'world':
        return result('block', 'actor_world')
    if verbs._negative(before, _BLOCK) or word.startswith(('不', '没', '未')) or _BLOCK.match(word):
        return result('block', 'negation')
    if (_WITHDRAWN.search(text, a, b)
            or re.match(r'[，,。](?:但|但是|不过)?'+_WITHDRAWN.pattern, text[b:])):
        return result('block', 'withdrawn')
    if '被' in local or word.startswith('遭') or re.search(r'遭(?:到|受)?$', before):
        return result('block', 'passive')
    if _AUTO.search(before) or _AUTO.match(word) or word in ('随机', '突然'):
        return result('block', 'automatic')
    if _AD.search(text[a:b]) or word == '购买' and after.startswith('《'):
        return result('block', 'meta')
    if _NOT_ACTION.fullmatch(word) and word not in ('体验', '扮演', '化身', '成为'):
        return result('review', 'outcome')
    if ('、' in text and _ENUMERATION.search(text) and not span and not directive
            or before.endswith(('自己的', '你的', '玩家的', '所需的', '这种', '那种'))
            or re.search(r'关于|名为|擅长|喜欢|享受|热爱', local)
            or word in ('装备', '武器', '技能', '战斗', '操作', '挑战') and not after
            or _NOUN.match(after) and not (word in ('按下', '按住', '点击', '操作') and after.startswith('按钮'))
            and not (word in ('完成', '接受', '领取', '收集', '选择', '强化', '分配')
                                           and after.startswith(('任务', '技能', '奖励')))):
        return result('block', 'nominal')
    if ((not directive and (_STORY.search(before) or re.search('过场|回放', re.split(_HARD, text[:a])[-1])))
            or word in ('扮演', '化身', '成为', '体验')):
        return result('block', 'narrative')
    if ((_INTENT.search(cue+local) and not before.endswith('可以'))
            or before.startswith(('为了', '旨在')) or word == '为了'):
        return result('review', 'objective')
    if ((word == '解锁' and not (at_head or directive))
            or re.search(r'从而|可使|将会|会让|就会|便会|由此|自动', local)):
        return result('review', 'outcome')
    if (source == 'slot' and re.fullmatch(r'负责|终于|已经|随时|一路|只是|将要|即将|尽量|首先|还是|即使|不断|正在|难以|只要|其他', word)
            or word == '通过' and later):
        return result('review', 'modifier')
    if _WEAK.search(text[a:b]) or text[b:b+1] in ('?', '？'):
        return result('review', 'modal')
    if actor == 'unknown':
        return result('review', 'weak')
    if source in ('pos', 'slot') and (verbs._STOP.match(word) or verbs._PREFIX.fullmatch(word)
                                      or _PERSON.fullmatch(word) or _WORLD.fullmatch(word)):
        return result('review', 'weak')
    generic = bool(_GENERAL.fullmatch(word))
    if generic and not (directive or span or at_head and after):
        return result('review', 'generic')
    # A useful alternative is still retained even when outscored. The
    # points express ranking preferences, never a probability of correctness.
    score = 5 if span and not inherited else 2
    score += 2*int(fronted or bool(ctx and ctx[0] == i))
    score += 2*int(directive) + 2*int(at_head) + int(bool(after))
    score += 2 if source in ('lexicon', 'compound') else 0
    score -= 5*int(generic and later) + int(inherited)
    if word in ('使用', '利用', '运用', '通过') and later:
        score -= 3
    score -= 2*int(earlier > a and not local.endswith(('去', '并', '来')))
    score -= 2*int(not after and not span)
    return result('play', 'generic' if generic else 'concrete', score)


def pick(candidates, method='ranked'):
    """Compare the same candidates with gates removed or ordering disabled."""
    if method == 'raw':
        usable = candidates
    elif method == 'actor':
        usable = [c for c in candidates if c['actor'] == 'player']
    elif method in ('first', 'ranked'):
        usable = [c for c in candidates if c['status'] == 'play']
    else:
        raise ValueError('Invalid selection method')
    if method == 'ranked':
        usable = sorted(usable, key=lambda c: (-c['score'], *c['span']))
    return usable[0]['span'] if usable else ['N']


def analyze(text, tags=()):
    """Analyze one already masked sentence. Return alternatives and explicit rejections."""
    candidates = []
    last = ('unknown', None)
    end = 0
    tags = tuple(tags)
    negated = False
    for a, b, cue in _pieces(text):
        if not cue or cue in ('：', ':') or _HARD.search(text, end, a):
            last = ('unknown', None)
            negated = False
        if cue not in ('、', '以及', '或者', '并', '并且'):
            negated = False
        end = b
        actor, span = _subject(text, a, b)
        inherit = actor == 'unknown' and last[1] is not None
        if inherit:
            actor, span = last
        elif span:
            last = (actor, span)
        mentions = list(_mentions(text, a, b, tags))
        for k, mention in enumerate(mentions):
            earlier = mentions[k-1][1] if k else a
            item = _decide(text, a, b, cue, (actor, span, inherit), mention, earlier, k+1 < len(mentions))
            if negated and (not span or inherit):
                item.update(status='block', score=0, reasons=item['reasons'][:-1]+['negation'])
            if item['actor'] == 'other' and item['actor_span'] != span:
                actor, span = last = ('other', item['actor_span'])
                inherit = True
            # Prefer the first supported operation. A later verb needs stronger
            # grounding to displace it. Don't penalize following a tool phrase.
            if item['status'] == 'play' and any(
                    c['status'] == 'play' and 'generic' not in c['reasons'] for c in candidates):
                item['score'] -= 4
            item['reasons'] = list(dict.fromkeys(item['reasons']))
            candidates.append(item)
        negated = (negated and (not span or inherit)) or verbs._negative(text[a:b], _BLOCK)
    return candidates


def inspect(snippets, tagger=None):
    deck = evidence_review.deck(snippets)
    rows = []
    for i, row in enumerate(deck['rows']):
        if row['lang'] != 'zh':
            raise ValueError('Expected Chinese snippets')
        text = row['text']
        previous = verbs.rules(text)
        candidates = analyze(text, tagger(text) if tagger else ())
        rows.append(dict(index=i, candidates=candidates, selected=pick(candidates),
                         previous=previous[0]['span'] if previous else ['N']))
    return dict(digest=deck['digest'], rows=rows, production_enabled=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--jieba', action='store_true')
    parser.add_argument('--html', type=Path)
    args = parser.parse_args()
    try:
        snippets = evidence_review.read(args.input)
        report = inspect(snippets, verbs.jieba_tagger() if args.jieba else None)
        if args.html:
            if __package__:
                from . import agency_report
            else:
                import agency_report
            if args.html.suffix.lower() != '.html':
                parser.error('Use a new .html file')
            page = agency_report.render(snippets, report)
            with args.html.open('x', encoding='utf8', newline='\n') as handle:
                handle.write(page)
        print(json.dumps(report, indent=2, allow_nan=False))
    except (OSError, ValueError, ImportError, RecursionError):
        parser.error('Check Chinese input, optional local tagger or output path')


if __name__ == '__main__':
    main()
