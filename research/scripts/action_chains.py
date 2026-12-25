"""Recover adjacent Chinese action predicates in coordinated clauses."""
import re

if __package__:
    from . import event_graph as graph
else:
    import event_graph as graph


verbs = graph.base.agency.verbs
_CUT = re.compile(r'[，,、]|以及|同时|还可以|也可以|并且|或者|并(?!不|未|非)|或(?!许)')
_HEAD = re.compile(r'(?:(?:你们?|玩家们?|您|请|再|还可|也能|可以|能够|需要|必须|不得不|都能|将|要|可|能|亲自|'
                   r'亲手|自由|经常|不断|直接|继续|主动|仔细|先|随后|最后|一起|也|还|在这里|\s))+')
_STOP = re.compile(r'唯一|独特|各种|不同|试图|只要|就会|包括|自动|故事|拥有|命中率|战斗力|攻击力|游戏|所有|'
                   r'失败|成功|获胜|得到|变得|带来|提升(?:工作|效率)|从而|最终|使得|目的|宣传|通过|玩法|体验')
_SCAFFOLD = re.compile(r'运用|通过|利用|使用|借助|选择|进行')
_MORE = re.compile(r'储备|储存|建造|繁殖|培育|驯服|驯养|饲养|照顾|种植|栽培|播种|收割|捕捉|饲育|烹调|'
                   r'狩猎|打猎|锻炼|招募|训练|配置|设置|设定|记录|打卡|管理|开发|组建|招揽|经营|'
                   r'装备|升级|强化|提升|定制|交易|布置|保卫|防守|跨越|穿越|移动|搬运|转移|探索|战斗|'
                   r'调查|发现|观察|研究|开拓|装饰|规划|建成|搭配|打败|制作|收集|抚摸|改装|解开|解谜')
_EFFECT = re.compile(r'自动|应声|被动|会在|随之|自行|将会')
_TAIL = re.compile(r'(?:和|与|同)[^，、,]{1,16}(战斗|作战|交易|交谈|互动|对话)$')


def _head(text, start, stop, nodes, tags):
    """A list may inherit its subject, never an unanchored object or a result."""
    part = text[start:stop]
    m = _HEAD.match(part)
    lead = m.end() if m else 0
    fragment = part[lead:]
    i = start+lead
    if not fragment or _STOP.match(fragment) or verbs._AGENT.match(fragment) or _EFFECT.match(fragment):
        return None
    candidates = [n['span'] for n in nodes if n['player'] and n['span'][0] == i]
    tail = _TAIL.fullmatch(fragment)
    if tail and not re.search(r'试图|想要|企图|所|的', fragment[:tail.start(1)]):
        candidates.append([i+tail.start(1), i+tail.end(1)])
    if not verbs._STOP.match(fragment):
        for pattern in (graph._WORD, _MORE, verbs.DICTIONARY):
            word = pattern.match(fragment)
            if word and len(word[0]) >= 2:
                candidates.append([i, i+word.end()])
        candidates.extend([a, b] for a, b in tags if a == i and 1 < b-a <= 4 and b <= stop)
    if not candidates:
        anchored = [n['span'] for n in nodes if n['player'] and i < n['span'][0] < stop
                    and re.search(r'(?:可以|还能|能够|必须|需要)$', text[i:n['span'][0]])]
        return anchored[0] if anchored else None
    span = max(candidates, key=lambda v: v[1]-v[0])
    a, b = span
    if (graph.base._NOMINAL.match(text, a) or text[b:stop].startswith(('力', '率', '者', '性', '系统', '模式', '的'))
            or any(n['excluded'] and n['span'][0] < b and a < n['span'][1] for n in nodes)):
        return None
    return span


def _valid(tags, text):
    for span in tags:
        if (not isinstance(span, (list, tuple)) or len(span) != 2 or any(type(i) is not int for i in span)
                or not 0 <= span[0] < span[1] <= len(text)):
            raise ValueError('Invalid local tagger offset')
    return tags


def extract(text, tags=()):
    """Augment an existing graph. Repeated coordination alone does not prove control."""
    row = graph.extract(text)
    tags = _valid(list(tags), text)
    result = []
    nodes = row['nodes']
    for sentence in re.finditer(r'[^。！？!?；;\n.]+', text):
        lo, hi = sentence.span()
        if graph._NONPLAY.search(sentence[0]) or graph.context._ABSENT.search(sentence[0]):
            continue
        cuts = list(_CUT.finditer(text, lo, hi))
        spans = [(lo if j == 0 else cuts[j-1].end(), cut.start() if cut else hi)
                 for j, cut in enumerate([*cuts, None])]
        # A capability, an explicit player, or an inherited playable
        # predicate must anchor the run before any missing head can join.
        runs = []
        current = []
        for j, (a, b) in enumerate(spans):
            phrase = text[a:b].strip()
            head = _head(text, a, b, nodes, tags)
            if head is None or graph._NO.search(phrase) or graph._OTHER.match(phrase):
                if current:
                    runs.append(current)
                current = []
                continue
            current.append((head, j))
        if current:
            runs.append(current)
        for run in runs:
            if len(run) < 2:
                continue
            x = run[0][0]
            if not any(n['player'] and n['span'] == x for n in nodes):
                continue
            for (left, _), (right, j) in zip(run, run[1:]):
                gap = text[left[1]:right[0]]
                first = text[slice(*left)]
                if (_SCAFFOLD.fullmatch(first) or graph._THEN.search(gap) or graph._GOAL.search(gap)
                        or graph._EFFECT.search(gap) or graph._NO.search(gap)
                        or graph._FAMILY.get(first) == 'direct'):
                    break
                result.append(dict(edge=[*left, 'A', *right], cue=list(cuts[j-1].span()), source='coordination'))
    # Do not retain a shortcut over a recovered intermediate predicate.
    links = []
    for item in row['links']:
        x, y = item['edge'][:2], item['edge'][3:]
        a, b = sorted([x, y])
        if item['edge'][2] == 'A':
            if (re.search(r'(?:和|与|同)(?:正|正在|试图|企图|想要)', text[a[1]:b[0]])
                    or any(a < part < b for new in result for part in [new['edge'][:2], new['edge'][3:]])
                    or _STOP.fullmatch(text[slice(*a)]) or _STOP.fullmatch(text[slice(*b)])):
                continue
        links.append(item)
    pairs = {frozenset((v['edge'][0], v['edge'][3])) for v in links}
    for item in result:
        edge = item['edge']
        key = frozenset((edge[0], edge[3]))
        if key in pairs:
            continue
        missing = [s for s in (edge[:2], edge[3:]) if not any(n['span'] == s for n in nodes)]
        if any(n['span'][0] < s[1] and s[0] < n['span'][1] for s in missing for n in nodes):
            continue
        if any(n['excluded'] or not n['player'] and n['family'] == 'direct'
               for n in nodes if n['span'] in (edge[:2], edge[3:])):
            continue
        for n in nodes:
            if n['span'] in (edge[:2], edge[3:]) and not n['player']:
                n.update(player=True, inferred=True)
        for span in missing:
            nodes.append(dict(span=span, family=graph._FAMILY.get(text[slice(*span)], 'open'),
                              player=True, inferred=True, excluded=False))
        links.append(item)
        pairs.add(key)
    return dict(pick=row['pick'], nodes=sorted(nodes, key=lambda n: n['span']), links=links,
                edges=sorted(l['edge'] for l in links))
