"""Open vocabulary comparison. Use independent verb spans before matching relation cues."""
import re

if __package__:
    from . import action_chains as chains
else:
    import action_chains as chains


graph = chains.graph
_SKIP = re.compile(r'是|有|在|来|去|请|被|与|为|想|让|要|会|能|可|像|令|对|包括|带来|拥有|迎来|来自|'
                   r'支持|采用|开发|设计|制作组|打造出|呈现|推出|无需|应该|将会|需要|能够|可以|进行|提供|'
                   r'变得|存在|具有|成为|充满|属于|处于|喜欢|看到|看见|获得了|发生了|看起来|令人|令人感到|'
                   r'拥有着|享受|体验|感受|扮演|通过|试图|例如|难度|操作|游戏|玩法|类型|内容|系统|模式')
_PLAYER = re.compile(r'你们?|玩家们?|您')
_RELATIVE = re.compile(r'(?<!你)(?:的|所|试图|企图|能够让)$')
_FIRST = re.compile(r'^[•＋+—*\-]*(?:先|首先|还要|继续|也可|再|不断地|不断|在这里|要|请|亲自|亲手|'
                    r'玩家们?|你们?|您|必须|需要|可以|还能|能够|只有|或是|或者|并且|并|一起|尽情|自由|'
                    r'就能|就可以|就|也|通过|利用|从而|还可以|还有|任你|以便|为了|为|而|来|\s)*$')
_NON_ACTION = re.compile(r'游戏中没有|不包含|不参与|其他玩家|这款游戏|本作|介绍|由.+开发|玩家评价|'
                         r'不能|无需|没有|禁止|无法|不可|不许|不会|并非|从未|并未|过场|动画中|剧情中|故事里')
_BOUNDARY = re.compile(r'[,，、]|并且|以及|或是|并(?!非|没|不)|同时|或者|和|与|或')
_ORDER = re.compile(r'随后|然后|接着|之后|而后|下一步|最后|后(?:[，,]|再|才|便|就|$)|再(?!次)')
_TO = re.compile(r'用来|为了|只为|从而|用以|以便|借此|目的是|(?<![起下上回出进带原未向])来(?:继续|进一步)?$|(?<![所足得可])以$')
_INSTRUMENT = re.compile(r'使用|利用|借助|运用|消耗|用')
_FOREIGN = re.compile(r'敌人|队友|敌方|敌军|他们|怪物|对手|系统|村民|对方|士兵|守卫|自动|自行|他人|其他玩家')
_CONSEQUENCE = re.compile(r'获得|解锁|抵达|找到|完成|提升|击败|营救|阻止|加强|修复|提高|保护|推进|拯救|寻找|消灭')
_SENTENCE = re.compile(r'[^。！？!?；;\n.]+')
_PREFIX = re.compile(r'[,，、]|并且|以及|并(?!非|没|不)|同时|或者')


def _chain(text, spans, lo, hi):
    kept = []
    for a, b in spans:
        if a < lo or b > hi:
            continue
        word = text[a:b]
        if (len(word) > 6 or _SKIP.fullmatch(word) or not chains.verbs._HAN.fullmatch(word)
                or text[b:hi].startswith(('系统', '模式', '机制', '风格', '能力', '游戏', '性的', '力', '者', '类'))):
            continue
        prefix = _PREFIX.split(text[lo:a])[-1]
        if graph._NO.search(prefix) or _RELATIVE.search(prefix):
            continue
        kept.append((a, b))
    return kept


def _propose(text, lo, hi, spans, direct):
    if _NON_ACTION.search(text[lo:hi]) or graph._NONPLAY.search(text[lo:hi]):
        return
    verbs = _chain(text, spans, lo, hi)
    active = False
    for (a, b), (c, d) in zip(verbs, verbs[1:]):
        prefix = _PREFIX.split(text[lo:a])[-1]
        gap = text[b:c]
        first = text[a:b]
        if (len(gap) > 30 or _FOREIGN.search(prefix) or _FOREIGN.search(_PREFIX.split(gap)[-1])
                or graph._NO.search(gap) or '但' in gap or graph._FAMILY.get(first) == 'direct'):
            active = False
            continue
        root = active or (a, b) in direct or _FIRST.fullmatch(prefix) or _PLAYER.search(prefix)
        active = False
        front = re.search(r'(?:为了|^为|以便)\s*$', prefix)
        if front and re.search('[，,]', gap) and _FIRST.fullmatch(_PREFIX.split(gap)[-1]):
            yield [c, d, 'P', a, b], [a-len(prefix)+i for i in front.span()]
            continue
        if not root:
            continue
        aim = _TO.search(gap)
        step = _ORDER.search(gap)
        side = list(_BOUNDARY.finditer(gap))
        if aim:
            kind, cue = 'P', aim
        elif step:
            kind, cue = 'S', step
        elif _INSTRUMENT.fullmatch(first) and not re.search(r'[,，]', gap):
            yield [a, b, 'P', c, d], [a, b]
            continue
        elif side and _FIRST.fullmatch(gap[side[-1].end():]):
            kind, cue = 'A', side[-1]
        elif gap and not side and _CONSEQUENCE.fullmatch(text[c:d]) and len(gap) <= 12:
            yield [a, b, 'P', c, d], [c, d]
            continue
        else:
            continue
        active = kind in ('A', 'S')
        yield [a, b, kind, c, d], [b+i for i in cue.span()]


def extract(text, tags):
    """Propose edges over local POS spans even when neither event was selected."""
    spans = chains._valid(list(tags), text)
    if any(x[1] > y[0] for x, y in zip(spans, spans[1:])):
        raise ValueError('Expected ordered, disjoint verb spans')
    row = chains.extract(text, spans)
    links = list(row['links'])
    direct = {tuple(n['span']) for n in row['nodes'] if n['player']}
    for sentence in _SENTENCE.finditer(text):
        for edge, cue in _propose(text, *sentence.span(), spans, direct):
            key = {tuple(edge[:2]), tuple(edge[3:])}
            if any({tuple(link['edge'][:2]), tuple(link['edge'][3:])} == key for link in links):
                continue
            if any(n['excluded'] and tuple(n['span']) in key for n in row['nodes']):
                continue
            links.append(dict(edge=edge, cue=cue, source='tag_pair'))
    return dict(pick=row['pick'], links=links, edges=sorted(l['edge'] for l in links))
