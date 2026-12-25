"""Extract the first Chinese player action without requiring a second event.

Offsets address Unicode code points in the masked snippet. Rules have no model
dependency. Optional segmentation supplies separate baselines and a challenger.
"""
import argparse
import json
from pathlib import Path
import re
import unicodedata

if __package__:
    from . import dependency_probe, evidence_review, gameplay_frames
else:
    import dependency_probe
    import evidence_review
    import gameplay_frames


DICTIONARY = gameplay_frames._ACTION['zh']
_BREAK = re.compile(r'[。！？!?;；，,、：:\n]|但是|然而|随后|然后|接着')
_ACTOR = re.compile(r'玩家们?|你们?|您')
_AGENT = re.compile(
    r'(?:其他|另一名|对方|敌方)(?:玩家|角色|队伍)?|'
    r'敌人|敌军|对手|怪物|他们|她们|它们|我们|他|她|村民|商人|队友|盟友|士兵|守卫|居民|'
    r'系统|角色|主人公|主角|游戏|电脑|程序|故事|剧情|作者|开发者|NPC|AI\b', re.I)
# Both paths check the entire prefix before a candidate, including any
# fronted argument. Preserve 不得不, 不断 and common non-negative compounds.
_NEG = re.compile(r'禁止|切勿|无法|无需|未能|没有|从不|并非|尚未|绝不|从未|仍未|严禁|请勿|已取消|已移除|已删除|'
                  r'(?<!不得)不(?!得不|断|同|锈钢|远)|(?<![分特区识级])别(?!人|的|处)')
_META = re.compile(r'愿望单|开发团队|加入我们|交流群|关注我们|抢先体验|欢迎来到|游戏介绍|游戏特色|'
                   r'订阅|请注意|支持[简繁]体|更新日志|操作教程|游戏中没有|[“”「」]')
_GOAL = re.compile(r'为了|以便|旨在|目的是|要想|若想|借此|从而|为的是|^想要')
_STOP = re.compile(
    r'喜欢|觉得|希望|期待|享受|体验|感受|知道|看到|看见|感到|发现自己|拥有|成为|获得|赢得|得到|'
    r'能够|可以|可能|有机会|是否|什么|如果|也许|或许|各种|属于|扮演|需要|是|有|没有|会|让|使(?!用)|'
    r'无法|被|能|你|我|他|她|它|自己|不|未(?!来)|没|别|正是|只要|只有|似乎|似的|为|例如|'
    r'全部|每|也|或|很|更|仍|无|都|的|中|这|那|对(?!抗|付)|和|之|还|多|新|一些|所|一种|一款|一[个只]|'
    r'准备好|存在|允许|支持|游戏|方式|动作|能力|技能|机会|任务|内容|目标|挑战性|时机|乐趣')
_PREFIX = re.compile(
    r'每(?!个|一|次|当)|只要|若(?!想)|一(?=[打洗踩拉敲放碰抓摸用触冲转按推拧开扔扯])|连续|连夜|原本|在游戏中|在这里|在此|这次|于是|现在|接下来|每次|一旦|如果|当|只需|首先|最后|接着|'
    r'将可以|将能够|还可以|就可以|可以|必须|需要|能够|不得不|自由地?|'
    r'有机会|试着|尝试|记得|亲手|亲自|主动|独自|一起|共同|手动|及时|准备|努力|选择性地|'
    r'重新|尽快|尽情|不断|立刻|马上|直接|成功|仔细|巧妙|逐渐|慢慢|迅速|快速|悄悄|灵活|轻轻|'
    r'小心|用力|[一-龥]{1,3}地(?!(?:图|面|方|区|下|球|牢|带))|'
    r'然后|并且|通过|透过|开始|并|但|还|再|请|可(?!爱)|能(?!力|量)|要|得|需|就|先|也|将会|会|去|来')
_PREP = re.compile(r'借助|凭借|依靠|沿着|朝着|向着|利用(?=.{1,9}把)|拿着|用(?!来|于)|在|从|往|向|朝|沿|与|和|给')
_ADV = re.compile(r'重新|小心|迅速|轻轻|慢慢|直接|突然|一起|才能|亲手|不断|可以|必须|需要|就能|进行')
# Productive directional / resultative compounds. Restrict both characters:
# an arbitrary noun followed by a direction is not necessarily a predicate.
_ROOTS = frozenset(
    '拔抓扯抛砍挤擦拍撬扭捏震戳掀偷剥剪碾磨扫踩拧打劈踢扔卸拆凿撕推摇拉吹敲击压掷攀换赶晃遮撞掰转缝'
    '夹掺填钉埋点拼堵折拽刺锯砸切调插射引驱轰烧摘割穿丢斩甩翻围掘旋挪放挂挖扛绑捆举扳扣捡避躲投滑爬'
    '跳追潜钻逃冲飞抬搬送搭捞倒拿拎藏关抱取采摆抹抖捉灌捐按退拦救贴锁跨跑拖吸砌摔移封浇摸接叠拨收交'
    '装捣碰驶杀拯挑蹲架开解洗喝吃煮造铺骑绕炸拾越'
)
_SUFFIX = re.compile(r'出去|出来|上去|上来|下去|下来|回去|回来|进去|进来|起来|过去|过来|'
                     r'[出入进开闭正薄高低紧松倒掉断破散碎走飞牢亮动响翻落住灭起平下直上穿回坏死光满过好远近清除退离转到中停击毁败醒活拢空]')
_PARTICLE = re.compile(r'了|着|[一两三四五六七八九十几\d]+[支把个名只座颗枚块根件条本张扇口次下桶瓶盘份发棵种]|'
                       r'这[些个只]|那[些个只]|[在向往给到]|$')
_NOMINAL = re.compile(r'的|性|者|式|系统|过程|能力|功能|方式|玩法|模式|机制|技能|按钮|次数|操作|教程|效果|技巧|任务')
_PLACE_END = re.compile(r'深处|周围|之间|之中|前方|附近|里面|外面|[中里上下内外旁边处前后间]')
_HAN = re.compile(r'[一-龥]+')


def _form(text, i, end, open_slot):
    """Return just the contiguous lexical verb, without the aspect particle."""
    word = DICTIONARY.match(text, i, end)
    best = word.end() if word else i
    if text[i] in _ROOTS:
        suffix = _SUFFIX.match(text, i+1, end)
        if suffix and suffix.end() > best:
            best = suffix.end()
    if best > i:
        return best, 'lexicon' if word and best == word.end() else 'compound'
    if not open_slot or _STOP.match(text, i, end):
        return None
    if not _HAN.match(text, i, end):
        return None
    if _PARTICLE.match(text, i+1, end):
        return i+1, 'single'
    if i+2 <= end and _HAN.fullmatch(text, i, i+2) and text[i+1] not in '的或和与':
        if (text[i] in _ROOTS and text[i+1] in '门地树灯马水草火车牌卡枪弓'
                and text[i:i+2] not in ('洗牌', '开枪', '开火', '点火', '骑马')):
            return i+1, 'single'
        return i+2, 'slot'
    return None


def _after_argument(text, start, end, role):
    """Resolve a fronted object / tool / location, preferring a local boundary."""
    if role == 'place':
        match = _PLACE_END.search(text, start+1, end)
        if match and match.end() < end:
            return match.end()
    for j in range(start+1, end):
        if text[j] == '把' or _ADV.match(text, j, end):
            return j
        if text[j-1] in '的和与或':
            continue
        found = _form(text, j, end, False)
        if found and not _NOMINAL.match(text, found[0], end):
            return j
        if text[j] in _ROOTS and _PARTICLE.match(text, j+1, end):
            return j
    if role == 'object':
        # For a terminal 把 clause the action often follows the full patient.
        tail = re.search(r'了|来|以便|之后|就会|就能|给|在|到|[。！？]', text[start:end])
        stop = start+tail.start() if tail else end
        if stop >= start+4:
            return stop-2
    return None


def _parts(text):
    start = 0
    for mark in _BREAK.finditer(text):
        yield start, mark.start()
        start = mark.end()
    yield start, len(text)


def _context(text, start, end):
    """Find the predicate slot without consuming the player inside a possessive."""
    i = start
    while i < end and (text[i].isspace() or text[i] in '☆•★-*◆【】—'):
        i += 1
    # Emoji also introduce feature titles. Only skip an unrecognized icon
    # when followed by an explicit player, not an assumed imperative.
    if i < end and unicodedata.category(text[i]) == 'So':
        match = re.match(r'.[\ufe0f\s]*(?=你|您|玩家)', text[i:end])
        if match:
            i += match.end()
    if i == end:
        return None
    if _META.search(text, i, end) or _GOAL.match(text, i, end):
        return None
    actor = None
    direct = False
    fronted = False
    while i < end:
        player = _ACTOR.match(text, i, end)
        if player:
            if text[player.end():player.end()+1] == '的':
                return None
            actor = list(player.span())
            i = player.end()
            continue
        if (_AGENT.match(text, i, end) and not (actor and text.startswith('守卫', i))) or _NEG.match(text, i, end):
            return None
        prefix = _PREFIX.match(text, i, end)
        if prefix:
            direct |= bool(re.fullmatch('可以|必须|需要|请|亲手|试着|尝试|只需|能够', prefix[0]))
            i = prefix.end()
            continue
        if text[i] == '将' and (DICTIONARY.match(text, i+1, end)
                               or not re.search(r'把|到|进|入|在|给|上|下|出|了|放|移|送|起来|回来|过去|过来', text[i+1:end])):
            i += 1
            continue
        if text[i] in '把将' and not text.startswith('把握', i):
            role, p = 'object', i+1
        else:
            prep = _PREP.match(text, i, end)
            if not prep:
                break
            p = prep.end()
            role = 'place' if prep[0] in ('在', '沿着', '朝着', '沿', '从', '往', '朝', '向') else 'instrument'
        i = _after_argument(text, p, end, role)
        if i is None:
            return None
        fronted = True
    if i >= end or _NEG.match(text, i, end) or _STOP.match(text, i, end):
        return None
    return i, actor, direct or fronted


def _negative(prefix, pattern=_NEG):
    """Don't treat a modifier of a fronted object/tool as negation of the verb."""
    for mark in pattern.finditer(prefix):
        if (mark[0] == '不' and re.search(r'(?:把|将|用|拿|借助|通过)(?:这|那|一)?(?:个|块|把|种)?$', prefix[:mark.start()])
                and re.match(r'(?:稳定|明|同颜色|规则|完整|寻常|可见|确定)(?:的)?[一-龥]', prefix[mark.end():])):
            continue
        return True
    return False


def _candidate(text, start, end, i, j, origin, actor):
    if not start <= i < j <= end or not 1 <= j-i <= 12:
        return None
    if (_NEG.match(text, i, end)
            or re.match(r'(?:已经|早已|既|仍然|现在|目前|暂时|将)(?:不|无法|未|没)', text[i:end])):
        return None
    # A continuation without a new subject can still describe a non-player.
    if not actor and text[:start].endswith(('然后', '随后', '接着')):
        prior = re.split('[。！？!?;；，,]', text[:start-2].rstrip('，, '))[-1].strip()
        if _AGENT.match(prior):
            return None
    word = text[i:j]
    if re.match(r'[，,。](?:但是?|然而)?(?:这个|此|该)?(?:功能|玩法|操作|机制|效果)?已(?:移除|取消|删除|禁用)', text[end:]):
        return None
    if (not _HAN.fullmatch(word) or _STOP.match(word) or _NOMINAL.match(text, j, end)
            or _negative(text[start:i]) or re.search('已移除|已取消|已删除|已禁用', text[j:end])):
        return None
    return dict(span=[i, j], actor=actor, origin=origin, listed=bool(DICTIONARY.fullmatch(word)))


def rules(text):
    proposals = []
    for start, end in _parts(text):
        ctx = _context(text, start, end)
        if not ctx:
            continue
        i, actor, instruction = ctx
        found = _form(text, i, end, actor is not None or instruction)
        if found:
            j, source = found
            item = _candidate(text, start, end, i, j, source, actor)
            if item:
                proposals.append(item)
    return proposals


def _segmented(text, spans):
    proposals = []
    for start, end in _parts(text):
        if _META.search(text, start, end):
            continue
        ctx = _context(text, start, end)
        if ctx:
            i, actor, instruction = ctx
        else:
            # A second chance for an unresolved prepositional phrase. Retain
            # actor and negation checks, even if the tagger suggests a verb.
            player = _ACTOR.match(text, start, end)
            if not player or _GOAL.match(text, player.end(), end):
                continue
            i, actor, instruction = player.end(), list(player.span()), False
        for a, b in spans:
            if a < i or b > end or (a != i and not actor and not instruction):
                continue
            prefix = text[i:a]
            if (_AGENT.search(prefix) or _negative(prefix) or _META.search(prefix)
                    or re.search('的|被|会让|喜欢|可以让|让|想要|没有', prefix)):
                continue
            item = _candidate(text, start, end, a, b, 'pos', actor)
            if item:
                proposals.append(item)
                break
    return proposals


def combine(structure, segmented):
    """Prefer a strong structural boundary. A POS tag can repair a guessed slot."""
    by_start = {r['span'][0]: r for r in segmented}
    for r in structure:
        a = r['span'][0]
        if r['origin'] == 'slot' and any(a <= i <= a+4 for i in by_start):
            continue
        if a not in by_start or r['origin'] in ('lexicon', 'compound'):
            by_start[a] = r
    return [by_start[i] for i in sorted(by_start)]


def jieba_tagger():
    """Use a fresh tokenizer, without changing the application's global dictionary."""
    import jieba
    import jieba.posseg as posseg
    if jieba.__version__ != '0.42.1':
        raise ValueError('Expected jieba 0.42.1')
    tagger = posseg.POSTokenizer(jieba.Tokenizer())
    # Initialize in a fresh directory so the run cannot reuse a stale global cache.
    from tempfile import TemporaryDirectory
    with TemporaryDirectory() as temp:
        tagger.tokenizer.tmp_dir = temp
        tagger.tokenizer.initialize()

    def tag(text):
        spans, a = [], 0
        for word, flag in tagger.cut(text):
            b = a+len(word)
            if text[a:b] != word:
                raise ValueError('Misaligned segmentation')
            if flag.startswith('v') and not dependency_probe._IGNORE.fullmatch(word):
                spans.append([a, b])
            a = b
        if a != len(text):
            raise ValueError('Incomplete segmentation')
        return spans
    return tag


def ud_tagger(directory):
    model = dependency_probe.load(directory, ('zh',))['zh']

    def tag(text):
        return [[w.lo, w.hi] for sentence in dependency_probe.sentences(model, text)
                for w in dependency_probe._heads(text, sentence, 0, len(text))]
    return tag


def inspect(snippets, taggers=None):
    deck = evidence_review.deck(snippets)
    rows = []
    for index, row in enumerate(deck['rows']):
        if row['lang'] != 'zh':
            raise ValueError('Expected Chinese snippets')
        text = row['text']
        first = DICTIONARY.search(text)
        proposals = rules(text)
        methods = dict(dictionary=list(first.span()) if first else ['N'],
                       rules=proposals[0]['span'] if proposals else ['N'])
        comparisons = {}
        for name, tag in (taggers or {}).items():
            tagged = _segmented(text, tag(text))
            combined = combine(proposals, tagged)
            methods[name] = tagged[0]['span'] if tagged else ['N']
            methods['with_'+name] = combined[0]['span'] if combined else ['N']
            comparisons[name] = tagged
        rows.append(dict(index=index, proposals=proposals, comparisons=comparisons, picks=methods))
    return dict(digest=deck['digest'], rows=rows, production_enabled=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--jieba', action='store_true')
    parser.add_argument('--models', type=Path, help='Optional directory containing the pinned zh UDPipe model')
    args = parser.parse_args()
    try:
        taggers = {}
        if args.jieba:
            taggers['jieba'] = jieba_tagger()
        if args.models:
            taggers['ud'] = ud_tagger(args.models)
        report = inspect(evidence_review.read(args.input), taggers)
        print(json.dumps(report, indent=2, allow_nan=False))
    except (ValueError, OSError, RecursionError, ImportError):
        parser.error('Check Chinese input and optional local models')


if __name__ == '__main__':
    main()
