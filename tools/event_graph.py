"""A local, experimental view of Chinese predicate pairs. No title, genre or ID input."""
import argparse
import json
from pathlib import Path
import re

if __package__:
    from . import event_structure as base, event_refinement as context
else:
    import event_structure as base
    import event_refinement as context


# Families constrain the role a predicate can play. The actual verb span
# remains the identity of the node. Two actions of one family never coalesce.
FAMILIES = {
    'direct': '指挥 命令 指派 派遣 委派 委托 吩咐 指示 派出 调遣 安排 下令 雇用 雇佣 差遣 调派 让',
    'gather': '收集 搜集 采集 拾取 捡起 收取 获得 获取 取得 采摘 采掘 伐木 砍伐 收割 收获 开采 挖掘 打捞 提取 拆解 回收 搜刮',
    'trade': '买入 卖出 购买 买下 购入 出售 交易 赚取 换取 兑换',
    'make': '建造 修建 修筑 建设 搭建 制作 制造 合成 铸造 锻造 打造 加工 编织 烹饪 调制 调配 冶炼 酿造 缝制 雕刻 拼装 组装 建立',
    'repair': '修复 修理 修补 修缮 维修 维护 改造 升级 强化',
    'inspect': '检查 观察 侦察 侦查 侦测 侦听 扫描 搜索 调查 探查 探索 搜寻 寻找 研读 查找 翻阅 研究 清点',
    'move': '潜入 接近 靠近 进入 登上 攀登 攀爬 穿过 穿越 到达 抵达 跳过 躲避 避开 绕过 逃离 撤离 前往 潜行 混入',
    'actuate': '按下 点击 按动 踩下 踩中 踏上 转动 旋转 插入 拉动 拨动 触摸 触碰 接触 拉下 推动 点燃 提交 激活 启动',
    'carry': '搬运 运送 运输 放置 摆放 放入 取出 举起 拿起',
    'combat': '攻击 进攻 射击 击败 战斗 击退 抵御 抵挡 阻止 摧毁 消灭 打倒 击杀 掩护 救援 营救 封锁 支援',
    'effect': '升起 落下 降下 熄灭 关闭 开启 打开 响起 出现 苏醒 发放 下沉 弹出 展开 触发 解锁',
}
_FAMILY = {word: k for k, words in FAMILIES.items() for word in words.split()}
_WORD = re.compile('|'.join(sorted(_FAMILY, key=lambda w: (-len(w), w))))
_PERSON = re.compile(r'(?<!其他)(?<!别的)(?<!敌方)(?:玩家们?|你们?|您)(?!的)')
_NONPLAY = re.compile(r'过场|宣传|演示视频|故事中|剧情中|旁白|仅供|愿望单|开发团队|原声带|预告片')
_NO = re.compile(r'不能|无法|不许|不会|不能够|不再|不得(?!不)|无须|无需|没有|不必|禁止|切勿|并非|未曾|从未|并未|不可(?!思议)|无权')
_OTHER = re.compile(r'^(?:只有|仅有|仅限|由)?(?:其他玩家|敌方|对手|敌人|敌军|系统|怪物|他们|她|他|电脑|商人|村民|守卫|同伴|队友|工人|士兵|机器人)')
_INFLECT = re.compile(r'(?:当|如果|只有|一旦|只要|随着|在|每当|正是|由|也|还|并|则|既|又|可|能|会|需要|应该|必须|想要|希望|就|即可|'
                      r'可以|能够|手动|自己|亲自|亲手|本人|先|再|后|才|才能|随后|接着|然后|下一步|最后|首先|要|将|去|来|从而|通过|自由|反复|\s)+')
_GOAL = re.compile(r'目的(?:是|在于)|为的是|旨在|为了|以便|从而|以求|只为|借以|用来|用以|借此|(?<![起下上回出进带原未向])来$|(?<![可所足得])以$')
_THEN = re.compile(r'接下来|然后|紧接着|随后|接着|下一步|之后|才能|再(?!次)|后(?:你|玩家|[，,]|$)|最后')
_ALSO = re.compile(r'同时|并且|而且|或者|以及|也可|也能|还能|还可|、|并(?!不|非|没|未)|或是|和$|与$|或$')
_EFFECT = re.compile(r'自动|自行|应声|随即|随之|就会|便会|才会|立刻|瞬间')
_RESULT = re.compile(r'时候|之后|以后|时|后|一旦|只要|如果|每当')
_USE = re.compile(r'使用|利用|消耗|用|花费|凭借|通过|借助|作为|制成|把|将|拿|以')
_PRONOUN = re.compile(r'它们?|它俩|这些(?:资源|材料|原料)|所得(?:材料|资源)|其作为|该材料')
_AGENT = re.compile(context._WORKER.pattern + '|' + base._STAFF.pattern + r'|[一-龥]{1,3}(?:队|员|兵|军|师|团)')
_WEAK = re.compile(r'使用|通过|进行|利用|应对|面对|参与|尝试|选择|开始|借助|让')
_INVALID = re.compile(r'每次|自己|亲手|随后|才能|自动|目的|你的|先要|由你|当你|只为|是否|之后|同时|接着|然后|并且|以便|可以|为了|本人|能够')
_GENERIC = {'使用', '应对', '面对', '开始', '进行', '通过', '利用', '借助'}
KINDS = dict(delegate='D', trigger='T', resource='R', purpose='P', sequence='S', parallel='A')


def _nodes(text, row):
    """Supplement licensed predicates without splitting an existing longer verb."""
    words = {tuple(e['span']): e for e in row['events']}
    for hit in _WORD.finditer(text):
        if (base._NOMINAL.match(text, hit.start()) or
                hit[0] == '让' and not _AGENT.match(text, hit.end())):
            continue
        conflicts = [span for span in words if hit.start() < span[1] and span[0] < hit.end()]
        if any(span == hit.span() or span[1]-span[0] >= len(hit[0]) for span in conflicts):
            continue
        for key in conflicts:
            del words[key]
        words[hit.span()] = None
    nodes = []
    for (a, b), event in sorted(words.items()):
        word = text[a:b]
        if _INVALID.fullmatch(word) or base._NOMINAL.match(text, a):
            continue
        prefix = re.split('[，,、]', text[:a])[-1].strip()
        player = list(_PERSON.finditer(prefix))
        tail = prefix[player[-1].end():] if player else prefix
        excluded = bool(_NO.search(prefix) or _NONPLAY.search(text) or context._ABSENT.search(text))
        if event and set(event['reasons']).intersection({'negation', 'withdrawn', 'meta', 'narrative', 'passive', 'modal'}):
            excluded = True
        explicit = bool(player and (not tail or _INFLECT.fullmatch(tail)))
        direct = (event['status'] == 'play' if event else explicit)
        if explicit and event and event['control'] == 'uncertain' and word in _FAMILY:
            direct = True
        if (_OTHER.match(prefix) and not explicit or event and event['actor'] in ('other', 'world')
                or _EFFECT.search(tail) or excluded):
            direct = False
        family = _FAMILY.get(word, 'open')
        nodes.append(dict(span=[a, b], family=family, player=direct, excluded=excluded))
    return nodes


def _resource(noun, gap):
    """An acquired item must be mentioned again or explicitly referred to."""
    noun = context._noun(noun.strip('了，, 后'))
    for use in _USE.finditer(gap):
        remainder = gap[use.end():]
        material = re.sub(r'(?:为原料|作为材料|当作原料|为材料)?(?:亲自|来|去)?$', '', remainder)
        if (len(noun) >= 2 and context._noun(material) == noun) or _PRONOUN.match(remainder):
            return use
    return None


def _pair(text, left, right):
    a, b = left['span']
    c, d = right['span']
    before = text[:a]
    gap = text[b:c]
    if left['excluded'] or right['excluded'] or _NO.search(gap) or len(gap) > 32:
        return None
    def result(kind, match, origin=b, reverse=False):
        x, y = (right, left) if reverse else (left, right)
        return dict(edge=[*x['span'], kind, *y['span']],
                    cue=[origin+v for v in match.span()], source='frame')

    front = _GOAL.search(before)
    if front and right['player'] and re.search('[，,]', gap):
        return result('P', front, 0, True)
    if not left['player']:
        return None
    if left['family'] == 'direct':
        agent = _AGENT.search(gap)
        if agent and not _PERSON.search(gap) and not _EFFECT.search(gap):
            return result('D', agent)
        return None
    if left['family'] in ('gather', 'trade', 'make'):
        noun = re.split(r'[，,、]|然后|之后|再用|并用', gap)[0]
        use = _resource(noun, gap)
        if use and not _OTHER.match(re.split('[，,]', gap)[-1]):
            return result('R', use)
    effect = _EFFECT.search(gap)
    if effect and not right['player'] and (_RESULT.search(text[:c]) or right['family'] == 'effect'):
        return result('T', effect)
    aim = _GOAL.search(gap)
    if aim and not _OTHER.match(re.split('[，,]', gap)[-1]):
        return result('P', aim)
    if not right['player']:
        return None
    step = _THEN.search(gap)
    if step:
        return result('S', step)
    also = _ALSO.search(gap)
    if also:
        return result('A', also)
    return None


def _clause(text, row):
    nodes = _nodes(text, row)
    index = {tuple(n['span']): n for n in nodes}
    edges = {}
    # Keep previously grounded non-adjacent links, including fronted purposes.
    for link in row['links']:
        x, y = (row['events'][link[k]]['span'] for k in ('left', 'right'))
        if any(tuple(span) not in index or index[tuple(span)]['excluded'] for span in (x, y)):
            continue
        if not index[tuple(x)]['player']:
            continue
        kind = KINDS[link['kind']]
        if kind == 'A' and x > y:
            x, y = y, x
        edges[tuple(sorted((x[0], y[0])))] = dict(edge=[*x, kind, *y], cue=link['cue'], source='syntax')
    meaningful = [n for n in nodes if not _WEAK.fullmatch(base._slice(text, n['span']))]
    for left, right in zip(meaningful, meaningful[1:]):
        pair = _pair(text, left, right)
        if pair:
            edges[left['span'][0], right['span'][0]] = pair
    selected = row['selected']
    if selected != ['N'] and tuple(selected) not in index:
        selected = ['N']
    if selected != ['N'] and not index[tuple(selected)]['player']:
        selected = ['N']
    if selected == ['N']:
        selected = next((n['span'] for n in nodes if n['player'] and n['family'] != 'open'), ['N'])
    # Generic scaffolding may precede the specific action chosen by the
    # older ranker. Only restore a second, independently playable predicate.
    old = row['previous']
    if (selected != ['N'] and old != ['N'] and old > selected and base._slice(text, selected) in _GENERIC
            and tuple(old) in index and index[tuple(old)]['player']
            and not _WEAK.fullmatch(base._slice(text, old))
            and not any(selected < n['span'] < old for n in meaningful
                        if n['player'] or n['family'] != 'open')):
        selected = old
    return nodes, list(edges.values()), selected


def extract(text):
    """Inspect each sentence independently. All exported coordinates refer to the input."""
    nodes, links, pick = [], [], ['N']
    for match in re.finditer(r'[^。！？!?；;\n.]+[。！？!?；;\n.]?', text):
        t, offset = match[0], match.start()
        if not t.strip():
            continue
        local, pairs, choice = _clause(t, base.extract(t, syntax=True))
        for node in local:
            node['span'] = [p+offset for p in node['span']]
            nodes.append(node)
        for pair in pairs:
            pair['cue'] = [p+offset for p in pair['cue']]
            pair['edge'] = [p+offset if i != 2 else p for i, p in enumerate(pair['edge'])]
            links.append(pair)
        if pick == ['N'] and choice != ['N']:
            pick = [p+offset for p in choice]
    return dict(nodes=nodes, links=links, pick=pick, edges=sorted(l['edge'] for l in links))


def inspect(snippets):
    deck = base.evidence_review.deck(snippets)
    if any(r['lang'] != 'zh' for r in deck['rows']):
        raise ValueError('Expected Chinese snippets')
    return dict(digest=deck['digest'], rows=[extract(r['text']) for r in deck['rows']],
                production_enabled=False)


def main():
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument('--input', type=Path, required=True)
    try:
        print(json.dumps(inspect(base.evidence_review.read(p.parse_args().input)), indent=2))
    except (ValueError, RecursionError, OSError):
        p.error('Check Chinese snippets')


if __name__ == '__main__':
    main()
