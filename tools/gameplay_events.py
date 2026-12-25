"""Offline Chinese event graphs. Nodes are occurrences, not verb strings."""
import argparse
import json
import re
from pathlib import Path

if __package__:
    from . import evidence_review, gameplay_frames as frames, inspect_endpoints, local_scope
else:
    import evidence_review
    import gameplay_frames as frames
    import inspect_endpoints
    import local_scope


_PLAYER = re.compile(r'你们?|您|玩家们?')
_OTHER = re.compile(r'(?:敌人|敌军|敌方|对手|怪物|系统|队友|村民|商人|守卫|主角|他|她|NPC|电脑|游戏)们?', re.I)
_PREFIX = re.compile(
    r'还可以|可以|能够|才能|就会|便会|都会|就能|便能|即可|便可|将会|将能|就可以|就能够|'
    r'需要|必须|决定|记得|试着|尝试|亲手|亲自|成功|小心|选择性地|重新|不断|逐渐|'
    r'碰巧|仔细|尽快|迅速|全力|透过|同时|立即|立刻|原地|自动|突然|开始|现在|每次|通过|只需|请|先|再|能|可|'
    r'得|要|也|还|就|便|又|才|刚|会|将(?![^，,]{1,12}[入至到])|一(?![个座只名支种条件枚次])|(?:猛|悄悄|自由|仔细|小心|快速|缓慢|明智|轻轻|用力)地')
_LOCATION = re.compile(r'在|往|朝|向|从')
_TOOL = re.compile(r'借助|凭借|用(?!来)')
_VERB = frames._ACTION['zh']
_CHANGE = frames._CHANGE['zh']
# Productive result/direction complements. Only considered *after* a syntactic boundary.
_COMPOUND = re.compile(
    r'[拔抓扯抛砍挤擦拍撬扭捏震戳掀偷剥剪碾磨扫踩拧打劈踢扔卸拆'
    r'插射引驱助撬轰烧扯摘吹震割劈砍穿丢斩甩翻围推掘旋挪凿撕推摇拉吹敲拍压掷攀换赶晃遮撞掰转缝夹掺填钉埋点拼堵折拽刺锯砸切调]'
    r'[出入进开闭正薄高低紧松倒掉断破散碎走过飞牢亮到动响翻落住灭起碎平下直上穿回坏死光]|'
    r'[一-龥][开出入碎倒断亮住响紧松低高](?=了|着|过|在|到|$)')
_STOP = re.compile(r'有|是|被|的|不|无|没|别|与|和|或|并|就|但|只|所|着|则|为|让|若|如果|'
                   r'当|将|会|于|去|来|很|更|这|那|各种|不同|每个|所有|一种|其中|'
                   r'自己的|你的|我们的|游戏|世界|故事|内容|方式|能力|技能|冒险|任务|系统|敌人|'
                   r'新的|时间|模式|一款|如何|更多|除此|还有|所以|之|使用的|可能|想要')
_SPLIT = re.compile('[，,：:]')
_FRONT = re.compile(r'(?P<purpose>为了|若想|想要|要想|想|要(?!是)|为(?!此))|'
                    r'(?P<condition>自从|只要|只有|一旦|每当|如果|只需|若|当|在(?=.{2,}后[，,]))')
_LINK = re.compile(
    r'(?P<reverse>(?:都|正)?是因为|原来是|全靠|都靠|这正是|是由于)|'
    r'(?P<goal>为的就是|为的是|以便于?|以此|借此|从而|好让(?:自己)?|打算|用来|'
    r'(?<![前未原将带得本从起回出上下进过到后再迎近向历一])来(?!自|到|袭|临|说|看|进行)|'
    r'(?<![可所得足加难予用是])以(?!(?:及|后|下|来|前|上|为|往|至|此|便))|(?<=[，,])好(?!像))|'
    r'(?P<effect>便可以|便可|就可以|就能够|便能够|即可|就能|便能|才能|就会|便会|将会|从此|'
    r'迫使|导致|使得|(?:将|都)?会让|让你|使你|让玩家|使玩家|因而|因此|结果)|'
    r'(?P<after>之后|以后|(?<![最背身幕])后(?=[，,]|即可|可以|可|会|就|便|能|获得|解锁))')
_CAUSATIVE = re.compile(r'迫使|导致|使得|会让')
_MEANS = re.compile('使用|利用|运用|通过|通過')


def _trim(s, a, b):
    left = re.match(r'[\s，,：:、·•-]*', s[a:b]).end()
    a += left
    return a, a + len(s[a:b].rstrip(' ，,：:、·•'))


def _head(s):
    known = _VERB.match(s) or _COMPOUND.match(s)
    if known:
        return known.end()
    if _STOP.match(s) or not re.match('[一-龥]', s):
        return 0
    # A bare single verb or an aspect / determiner directly after the verb.
    if len(s) == 1 or re.match(r'.(?:了|着|住的|一[把个条支根本]|这[个只]|那[个只])', s):
        return 1
    return 2 if re.match('[一-龥]{2}', s) and s[1] not in '的和或' else 0


def _boundary(fragment, role):
    """Split a preposed phrase from the predicate. Never treat a noun alone as a tool action."""
    if role == 'place':
        loc = re.match(r'.{1,14}?(?:内部|附近|外面|里面|之中|之间|[边处上下里中间旁内外])', fragment)
        if loc and loc.end() < len(fragment):
            return loc.end()
    # A relative verb *before* 的 is commonly a modifier, not the action.
    for i in range(1, len(fragment)):
        tail = fragment[i:]
        if tail.startswith(('重新', '亲手', '自动', '迅速地', '原地', '突然', '同时', '把')):
            return i
        m = _VERB.match(tail) or _COMPOUND.match(tail)
        if m and fragment[i-1] not in '的与和或' and tail[m.end():m.end()+1] != '的':
            return i
    if role == 'actor':
        change = re.search(r'[变提增降减升切消显改移停倒转][化高加低少换失形道动止退向]', fragment)
        if change:
            return change.start()
    if role in ('object', 'actor'):
        stem = re.split(r'了|着|给|在|到|至|得|一[次遍周年]', fragment, maxsplit=1)[0]
        if len(stem) >= 4:
            return len(stem)-2
    return None


def _event(text, a, b, *, result=False, affected=False):
    a, b = _trim(text, a, b)
    node = dict(actor=None, verb=None, object=None, tool=None, place=None)
    if result:
        # A changed world object can precede the modal ("城门就会打开").
        marker = re.search(r'之所以|每次|突然|开始|自动|将会|就会|便会|就能|将|会', text[a:b])
        if marker and marker.start() and not _PLAYER.match(text, a, b) and not _VERB.match(text, a, b):
            node['actor'] = [a, a+marker.start()]
            a += marker.end()
        elif affected and not _PLAYER.match(text, a, b) and not _CHANGE.match(text, a, b):
            pos = _boundary(text[a:b], 'actor')
            if pos:
                node['actor'] = [a, a+pos]
                a += pos
    while a < b:
        actor = _PLAYER.match(text, a, b) or _OTHER.match(text, a, b)
        if actor and text[actor.end():actor.end()+1] != '的':
            node['actor'] = list(actor.span())
            a = actor.end()
            continue
        prefix = _PREFIX.match(text, a, b)
        if prefix:
            a = prefix.end()
            continue
        m = _TOOL.match(text, a, b) or _LOCATION.match(text, a, b)
        if m:
            role = 'tool' if m.re == _TOOL else 'place'
            start = m.end()
        elif text[a] in '把将' and not text.startswith('把握', a):
            role, start = 'object', a+1
        else:
            break
        pos = _boundary(text[start:b], role)
        if not pos:
            return None
        a = start+pos
        node[role] = [start, a]
    n = _head(text[a:b])
    if not n:
        return None
    node['verb'] = [a, a+n]
    start = a+n
    if start < b and text[start] in '了着':
        start += 1
    end = re.search(r'并且|并|然后|接着|和|或|、|之后|后[将会]|才能|而且|越多|的话|的每', text[start:b])
    stop = start+end.start() if end else b
    if not node['object'] and start < stop and text[start] not in '得在到给的':
        node['object'] = [start, stop]
    for key in ('actor', 'object', 'tool', 'place'):
        if node[key] and not evidence_review._visible(text[slice(*node[key])]):
            node[key] = None
    return node


def _leading_actor(s, a, b):
    """Only skip leading modifiers. An opponent after an action may be its object."""
    a, b = _trim(s, a, b)
    while a < b:
        # In “你的敌人” the player is the possessor. Match only a noun
        # immediately following the determiner, never a later verb's object.
        player = _PLAYER.match(s, a, b)
        noun = player.end()+1 if player and s.startswith('的', player.end(), b) else a
        if s.startswith('所有', noun, b):
            noun += 2
        actor = _OTHER.match(s, noun, b) or player
        if actor:
            return actor
        prefix = _PREFIX.match(s, a, b) or _FRONT.match(s, a, b)
        if not prefix:
            break
        a = prefix.end()
    return None


def _pairs(s, lo, hi):
    """Emit typed pairs of local phrase intervals and the exact connective."""
    cuts = list(_SPLIT.finditer(s, lo, hi))
    person = _PLAYER.match(s, lo, hi)
    front = _FRONT.match(s, person.end() if person else lo, hi)
    if front and cuts and cuts[0].start() > front.end():
        mid = cuts[0].start()
        end = cuts[1].start() if len(cuts) > 1 else hi
        left = (front.end(), mid - int(s[mid-1] == '时'))
        right = (mid+1, end)
        if front.lastgroup == 'purpose':
            yield 'G', right, left, front, False
        elif re.search(r'就|可|便|能|将|会|才|自动|获得|解锁|触发', s[mid+1:end]):
            yield 'R', left, right, front, False
    links = list(_LINK.finditer(s, lo, hi))
    # A means followed by another predicate inside the same clause.
    # Keep 使用 as an action. In 通过 A ... B the action is A.
    for m in _MEANS.finditer(s, lo, hi):
        stop = _SPLIT.search(s, m.end(), hi)
        end = stop.start() if stop else hi
        if _LINK.search(s, m.end(), end):
            continue
        start = max(lo, s.rfind('，', lo, m.start())+1, s.rfind(',', lo, m.start())+1)
        actor = _leading_actor(s, start, m.start())
        if actor:
            start = actor.start()
        else:
            if '被' in s[start:m.start()]:
                continue
            if start > lo and not _LINK.search(s, start, m.start()):
                prior = _leading_actor(s, lo, start)
                if prior and prior.re is _OTHER:
                    continue
            start = m.start()
        for target in _VERB.finditer(s, m.end()+2, end):
            if (re.search(r'会|导致|才能|就能|与|以及|和', s[m.end():target.start()]) or
                    target.end() < end and s[target.end()] in '的和或与' or
                    s[target.start()-1] in '和或与的、及'):
                continue
            yield 'G', (start, target.start()), (target.start(), end), m, False
            break
    # Adjacent conditions where a comma, rather than a connective, separates the clauses.
    for split in cuts:
        start, end = split.end(), hi
        following = _SPLIT.search(s, start, hi)
        if following:
            end = following.start()
        a = max(lo, s.rfind('，', lo, split.start())+1, s.rfind(',', lo, split.start())+1)
        if _LINK.search(s, a, end) or front and a == lo:
            continue
        lead = re.match(r'(?:你们?|玩家|您)?(?:可以|能够|会|将|可|能)', s[start:end])
        if lead and re.search('通过|使用|只需|完成|达到|收集|每次|只要|当|达成', s[a:split.start()]):
            yield 'R', (a, split.start()), (start, end), split, False
    for j, m in enumerate(links):
        p, q = m.span()
        a, end = _trim(s, lo, p)
        start, b = _trim(s, q, hi)
        a = max(a, s.rfind('，', a, end)+1, s.rfind(',', a, end)+1)
        following = _SPLIT.search(s, start, b)
        if following:
            b = following.start()
        if j and a < links[j-1].end() < end:
            # Keep a subject before the modal, but not an object of a prior
            # action ("敌人就会…" vs "你击败敌人就会…").
            previous = links[j-1]
            actor = _leading_actor(s, a, previous.start())
            if previous.lastgroup == 'effect' and actor and not s[actor.end():previous.start()].strip():
                a = actor.start()
            else:
                a = previous.end()
        if (j+1 < len(links) and start < links[j+1].start() < b
                and not (m.lastgroup == 'after' and links[j+1].lastgroup == 'effect')):
            b = links[j+1].start()
        if front and a <= front.start():
            a = front.end()
        # Do not turn the subject of a result into a second, fictitious action.
        if (m.lastgroup == 'effect' and a > lo and
                (front and cuts and a == cuts[0].end() or
                 j and links[j-1].lastgroup == 'after' and
                 not s[links[j-1].end():a].strip(' ，,'))):
            continue
        if a >= end or start >= b:
            continue
        if m.lastgroup == 'reverse':
            yield 'R', (start, b), (a, end), m, False
        elif m.lastgroup == 'goal':
            yield 'G', (a, end), (start, b), m, False
        elif m.lastgroup == 'after' and not re.search(
                r'可|便|就|会|能|将|才|获得|解锁|触发|得到|自动', s[start:b]):
            continue
        else:
            if m[0] in ('让你', '使你', '让玩家', '使玩家'):
                start = p+1
            yield 'R', (a, end), (start, b), m, bool(_CAUSATIVE.search(m[0]))


def _gate(text, claim, src, left, right, cue):
    state = local_scope.judge(text, 'zh', claim)
    if state['status'] != 'allow':
        return state['status'], state['reasons']
    a, b = left
    prefix = text[a:claim[1][0]]
    phrase = text[a:b]
    head = text[slice(*claim[1])]
    if (_OTHER.match(phrase.lstrip()) or _OTHER.match(head)
            or re.search('被|由.{1,6}负责', prefix)):
        return 'block', ['other_actor']
    if (re.search(r'并非|并不|从不|禁止|不要|无需|不能|没有|不会|未能|未必|并未|无意|并无|而非', prefix)
            or any(re.match(r'(?:(?:依然|仍然|始终|绝对|仍|绝|尚|从|并|还|再|也)?(?:不|未(?!来)|没))',
                            text[span[0]:]) for span in claim[1:])):
        return 'block', ['negated']
    if (re.search(r'或者|还是|接着|然后|并(?!非)|、|以及', phrase)
            or (cue[0] in ('以', '为') and (not _VERB.match(text, claim[2][0])
                                             or re.search('的形式|的方式', text[slice(*right)])))
            or re.search('讨论区|愿望单|加入我们|请关注|订阅', text)):
        return 'uncertain', ['coordination']
    if (not src['actor'] and not src['tool'] and not _VERB.fullmatch(head)
            and not re.search(r'把|请|试着|通过|记得|必须|需要|照着|只需', prefix)
            and cue[0] not in ('只要', '只有', '若想', '想要', '一旦', '如果')
            and not _COMPOUND.fullmatch(head)):
        return 'uncertain', ['weak_context']
    if (text.startswith(('的', '性'), claim[1][1]) or
            re.search(r'方法|用来|功能|玩法|方式|的能力|能够让|为了|希望|喜欢|扮演|何时|游戏平衡', phrase)
            or text[slice(*claim[2])] in ('进行', '拥有', '体验', '感受', '享受')
            or cue[0] in ('来', '以') and text[slice(*right)].startswith(('及', '自', '说', '看'))):
        return 'uncertain', ['ambiguous_head']
    return 'allow', ['clear']


def graph(text):
    """Keep denied readings inspectable. Link events only at identical offsets."""
    local_scope._check(text, 'zh')
    text = frames.lex.facts.MASK(text)
    nodes, edges, index, seen = [], [], {}, set()

    def intern(node):
        key = tuple(node['verb'])
        if key not in index:
            index[key] = len(nodes)
            nodes.append(node)
        elif not nodes[index[key]]['actor']:
            nodes[index[key]]['actor'] = node['actor']
        return index[key]

    for start, part in frames.lex._clause(text):
        lo, hi = _trim(text, start, start+len(part))
        for kind, left, right, cue, affected in _pairs(text, lo, hi):
            src = _event(text, *left)
            dst = _event(text, *right, result=kind == 'R', affected=affected)
            if not src or not dst:
                continue
            # Recover an explicit player before a fronted purpose / condition.
            player = _PLAYER.match(text, lo, hi)
            if not src['actor'] and player and player.end() == cue.start():
                src['actor'] = list(player.span())
            x, y = src['verb'], dst['verb']
            key = kind, tuple(x), tuple(y)
            if key in seen or not (x[1] <= y[0] or y[1] <= x[0]):
                continue
            seen.add(key)
            status, reasons = _gate(text, [kind, x, y], src, left, right, cue)
            edges.append(dict(kind=kind, source=intern(src), target=intern(dst),
                              cue=list(cue.span()), status=status, reasons=reasons))
    edges.sort(key=lambda e: e['cue'])
    # A downstream action must not inherit player agency from a rejected
    # premise. Generation order differs from dependency order for preposed goals.
    incoming = {}
    for edge in edges:
        incoming.setdefault(edge['target'], []).append(edge)
        # A result can be caused by the player but performed by someone else.
        # Resolve after interning, since a means edge can precede its parent.
        actor = nodes[edge['source']]['actor']
        if edge['status'] == 'allow' and actor and _OTHER.fullmatch(text[slice(*actor)]):
            edge.update(status='block', reasons=['other_actor'])
    changed = True
    while changed:
        changed = False
        for edge in edges:
            parents = incoming.get(edge['source'], ())
            if edge['status'] == 'allow' and parents and all(p['status'] != 'allow' for p in parents):
                edge.update(status='uncertain', reasons=['weak_context'])
                changed = True
    claims = [[e['kind'], nodes[e['source']]['verb'], nodes[e['target']]['verb']]
              for e in edges if e['status'] == 'allow']
    return dict(nodes=nodes, edges=edges, selected=claims[0] if claims else ['N'])


def inspect(snippets):
    deck = evidence_review.deck(snippets)
    if any(r['lang'] != 'zh' for r in deck['rows']):
        raise ValueError('Expected Chinese snippets')
    baseline = inspect_endpoints.inspect(snippets)['rows']
    rows = [dict(index=i, lang='zh', previous=prior['selected'], **graph(r['text']))
            for i, (r, prior) in enumerate(zip(deck['rows'], baseline, strict=True))]
    return dict(digest=deck['digest'], rows=rows, production_enabled=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--html', type=Path)
    args = parser.parse_args()
    try:
        snippets = evidence_review.read(args.input)
        data = inspect(snippets)
        if args.html:
            if __package__:
                from . import event_report
            else:
                import event_report
            if args.html.suffix.lower() != '.html':
                parser.error('Expected a new .html file')
            page = event_report.render(snippets, data)
            with args.html.open('x', encoding='utf8', newline='\n') as f:
                f.write(page)
        print(json.dumps(data, indent=2, allow_nan=False))
    except FileExistsError:
        parser.error('Use a new report path')
    except (ValueError, OSError, RecursionError):
        parser.error('Check the Chinese input or report path')


if __name__ == '__main__':
    main()
