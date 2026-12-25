"""Extract Chinese gameplay events and explicit links, without modifying the library."""
import argparse
import json
from pathlib import Path
import re

if __package__:
    from . import action_agency as agency, evidence_review
else:
    import action_agency as agency
    import evidence_review


# Some predicates denote something the game does in response to an input.
# Keep them as events even though they should never be promoted by proximity.
_COMMAND = re.compile(r'让(?=工人|队友|士兵|村民|农民|部队|同伴|助手)|命令|指挥|指示|指派|派遣|安排|派出|委派|要求|吩咐|委托|雇佣|雇用|调派|下令|召唤')
_STAFF = re.compile(r'工人|工匠|农民|农夫|村民|士兵|队员|队友|部下|随从|助手|侦察兵|守卫|同伴|手下|伙伴|'
                    r'矿工|船员|水手|信使|猎犬|无人机|机器人|敌人|怪物|盟友|对手|军队|部队|敌军|护卫|商人|军团')
_SYSTEM = re.compile(r'系统|机关|城门|大门|石门|吊桥|木门|闸门|机器|装置|墙壁|陷阱|环境|宝箱|警报|桥梁|'
                     r'服务器|世界|游戏|地板|平台|地图|电梯|灯光|技能|天气|计时器|奖励|剧情')
_ADDITIONAL = re.compile(
    _COMMAND.pattern + r'|靠近|接近|进入|到达|触碰|拨动|按动|点击|拉动|踩下|转动|推开|敲击|放入|取出|'
    r'暂停|招募|探查|扭转|驾驭|抓捕|探访|访问|躲避|捕获|清理|窃取|签署|练习|设置|分析|走位|突袭|掠夺|'
    r'包抄|压制|击溃|搜寻|瞄准|追踪|建造|组装|修建|修复|酿造|砍伐|冶炼|熔炼|'
    r'开采|种植|收获|制作|合成|加工|锻造|采摘|收割|编织|搭建|运输|运送|铸造|缝制|烹饪|'
    r'点燃|拉下|解救|修理|启动|关闭|激活|开启|升起|降下|合上|熄灭|响起|亮起|弹出|发放|恢复|'
    r'出现|触发|打开|解锁|刷新|掉落|获得|生成|切换|撤退|前进|查看|寻找|侦察|移动|修补|收集|阻止')
_BOUNDARY = re.compile(r'[,，、：:。！？!?；;\n.]|(?:然后|而后|接着|随后|并且|同时|以便|从而|为了|之后|再用|并(?!非|不|没|未))')
_PURPOSE = re.compile(r'为了|以便|用来|用以|借以|旨在|以求|为的是|希望|目的是|(?<![起下上回出进带原未向])来$|(?<![可所足得])以$')
_TRIGGER = re.compile(r'一旦|只要|就会|便会|自动|从而|随即|立刻|导致|使得|随后|之后|(?:后|时)(?=[，,]|$)|当你')
_SEQUENCE = re.compile(r'接着|然后|随后|而后|接下来|之后|再(?!次)|后[，,]|紧接着|最后')
_PARALLEL = re.compile(r'并且|并(?!不|非|未)|、|同时|以及|或是|或者|和$|与$')
_TOOL = re.compile(r'使用|运用|利用|借助|通过|凭借|消耗|花费|拿起|用|拿')
_MATERIAL = re.compile(r'收集|采集|获得|开采|搜集|猎取|挖掘|砍伐|采摘|收割|制造|收获|获取|提取|拾取|捡起|'
                       r'熔炼|冶炼|制作|合成|加工|捕获|购买|打捞|收取|采矿')
_TOOL_VERBS = re.compile(r'使用|利用|运用|消耗|花费|拿起|借助|通过')
_WEAK = re.compile(r'一手|随意|能够|只能|根据|模式|体验|沉浸|放松|越来越|有着|保持|感觉|激动|无论|拥有|'
                   r'变成|带给|见到|玩游|专属|作出|踏上|作为|内容|注意|多种|形成|营造|用来|目标|包括|可以')
_GENERIC = re.compile(r'发挥|创造|面对|帮助|进行|获得|尝试|达到|超越|赢得|享受|感受|开始|体验|挑战|成为')
_AUTOMATIC = re.compile(r'自动|自行|就会|便会|被动|随即|将会|应声|随之|立即|随时间|会在')
_MODIFIER = re.compile(r'(?:(?:你们?|您|玩家们?|每次|当|首先|先|再|随后|接着|之后|然后|通过|在这里|'
                       r'还|可以|必须|要|需要|请|亲自|仔细|迅速|谨慎|直接|自由|立刻|马上|尽快|手动|'
                       r'准备好|完成后|一手|也|就|将|去|来|只能|能够|试着|不断|重新|务必|都|[•*=–—-])\s*)+')
_HOLD = {'negation', 'withdrawn', 'passive', 'meta', 'narrative', 'modifier', 'modal'}
_NOMINAL = re.compile(r'防御塔|(?:攻击|防御|战斗|操作|角色|行动|建造|移动)(?:力|类|速度|模式|机制|系统|游戏|玩法|能力|风格|技能)')
_CUT = re.compile(r'之后|然后|并且|并|从而|于是|而后|用来|以便|是?为了|借此|接着|随后|就会|便会|来$|'
                  r'[后时](?=[，,]|(?:就|才|便|会|则|自动|将|立即|立刻|随即|开始|再|应声)*$)|进行$|即可$|就能$|自动$|吧$|以$|再$|去$|就$|而$|和$|会$|的同时|[，,、：:。！？!?；;\n.]')


def _slice(text, span):
    return text[slice(*span)] if span else ''


def _phrase(text, a, b):
    while a < b and (text[a].isspace() or text[a] in '了着过'):
        a += 1
    while a < b and text[b-1].isspace():
        b -= 1
    if not a < b <= a+16 or not re.fullmatch(r'[\w·的\- ]+', text[a:b]):
        return None
    return [a, b]


def _mentions(text, old):
    """Prefer known predicates to overlapping unverified two-character slots."""
    items = {}
    for c in old:
        key = tuple(c['span'])
        items[key] = c
    for m in _ADDITIONAL.finditer(text):
        a, b = m.span()
        if (a, b) in items:
            continue
        overlaps = [(u, v) for u, v in items if a < v and b > u]
        if any(items[k]['source'] != 'slot' or k[1]-k[0] > b-a for k in overlaps):
            continue
        for k in overlaps:
            del items[k]
        items[a, b] = None
    for (i, j), item in sorted(items.items()):
        if _NOMINAL.match(text, i) or text[i:j] == '开关' and text[:i].endswith(('按下', '拨动', '触碰', '点击')):
            continue
        yield i, j, item


def _decision(text, start, i, j, item):
    prefix = text[start:i]
    word = text[i:j]
    if item:
        actor, span = item['actor'], item['actor_span']
        status, reasons = item['status'], item['reasons'][:]
    else:
        actor, span = agency._subject(text, start, i)
        reasons, status = ['action_slot'], 'review'
    embedded = list(agency._EMBED.finditer(text, start, i))
    explicit = agency._PERSON.match(text, start, i)
    if embedded and agency._inside_player_clause(text, embedded[-1], i, span):
        actor, span = 'player', list(embedded[-1].span('actor'))
        reasons.append('embedded')
    elif explicit and text[explicit.end():explicit.end()+1] != '的' and actor == 'unknown':
        actor, span = 'player', list(explicit.span())
    elif actor != 'player' or not span or span[0] < start:
        person = _STAFF.match(text, start, i)
        system = _SYSTEM.match(text, start, i)
        if (person or system) and not agency._POSSESSIVE.match(prefix):
            actor = 'other' if person else 'world'
            span = list((person or system).span())
            reasons.append('main_clause')
    instruction = not prefix.strip() or bool(_MODIFIER.fullmatch(prefix.strip()))
    if actor == 'unknown' and instruction:
        actor, span = 'player', None
        reasons.append('implied')
    if actor == 'player' and span and 'actor_player' not in reasons:
        reasons.append('explicit')

    def event(state, control, why):
        return dict(span=[i, j], actor=actor, actor_span=span, object_span=None, tool_span=None,
                    status=state, control=control, reasons=list(dict.fromkeys([*reasons, why])),
                    prior_status=item['status'] if item else None)

    if (agency.verbs._negative(prefix, agency._BLOCK) or 'negation' in reasons
            or word.startswith(('不', '没', '未'))):
        return event('block', 'excluded', 'negation')
    if _HOLD.intersection(reasons) or '被' in prefix or agency._AD.search(prefix):
        return event('block', 'excluded', 'context')
    if (actor == 'world' or _AUTOMATIC.search(prefix) and not ('embedded' in reasons or instruction)
            and not (actor == 'player' and not agency._AUTO.search(prefix))):
        return event('block', 'automatic', 'automatic')
    if actor == 'other':
        return event('block', 'excluded', 'actor_other')
    if (_NOMINAL.match(text, i) or text[j:].startswith(('结果', '要素', '题材', '机制', '系统', '类型'))
            or word == '造出' and prefix.endswith('营') or _WEAK.fullmatch(word)):
        return event('block', 'excluded', 'nominal')
    if word == '挑战' and instruction and text[j:j+1] not in ('的', '性'):
        return event('play', 'direct', 'concrete')
    if ('objective' in reasons or _PURPOSE.search(prefix)
            or _PURPOSE.fullmatch(text[max(0, start-2):start])):
        return event('review', 'objective', 'objective')
    if (word == '通过' or _GENERIC.fullmatch(word) or 'outcome' in reasons
            or word in ('见', '玩', '有', '了解', '发现自己')):
        return event('review', 'uncertain', 'generic')
    if ('nominal' in reasons and not (word == '暂停' and text[j:].startswith('游戏'))
            and not (_COMMAND.fullmatch(word) and actor == 'player')):
        return event('block', 'excluded', 'nominal')
    if status == 'block' and 'nominal' not in reasons:
        return event('block', 'excluded', 'context')
    if actor == 'player' and (status == 'play' or instruction or 'embedded' in reasons):
        if not item and (agency._STORY.search(prefix) or agency._WEAK.search(prefix)):
            return event('review', 'uncertain', 'reported')
        return event('play', 'direct', 'concrete')
    return event('review', 'uncertain', 'uncertain')


def _roles(text, event, start, stop):
    i, j = event['span']
    before = text[start:i]
    obj = re.search(r'(?:把|将)(?!要|会|在|由|当|随着)([\w·]{1,14})$', before)
    if obj and ('embedded' in event['reasons'] or event['control'] == 'automatic'):
        obj = None
    if obj:
        event['object_span'] = [start+obj.start(1), i]
    else:
        end = _CUT.search(text[j:stop])
        limit = j+end.start() if end else stop
        while limit > j and text[limit-1] in '就再将便':
            limit -= 1
        if text[j:j+1] not in '的得在到给向从着' and not text[j:limit].startswith(('是为了', '以后')):
            event['object_span'] = _phrase(text, j, limit)
    tool = _TOOL.search(before)
    if tool and not re.search(r'[，,、。]|并|然后|自动|之后|便会|时|后', before[tool.end():]):
        tool_end = start+obj.start() if obj and obj.start() > tool.end() else i
        event['tool_span'] = _phrase(text, start+tool.end(), tool_end)
    if event['tool_span']:
        event['reasons'].append('tool')


def _mark(event, control, status, reason):
    event.update(control=control, status=status)
    event['reasons'] = [r for r in event['reasons']
                        if r not in ('actor_player', 'implied', 'concrete', 'choice', 'instruction')
                        or event['actor'] == 'player']
    if reason not in event['reasons']:
        event['reasons'].append(reason)


def _relate(text, events):
    links = []
    active = None
    delegate = None
    product = None
    for right, event in enumerate(events):
        i, j = event['span']
        if delegate is not None:
            command, worker, end = delegate
            if (re.fullmatch(r'[一-龥]{0,10}[，,]?(?:并且|并|以及|、|接着|然后|随后|再|继续|和)(?:去)?', text[end:i])
                    and not agency._PERSON.search(text[end:i]) and not _HOLD.intersection(event['reasons'])
                    and event['control'] not in ('automatic', 'objective')):
                event.update(actor='other', actor_span=worker)
                _mark(event, 'delegated', 'block', 'delegate')
                links.append(dict(left=command, right=right, kind='delegate', cue=events[command]['span']))
                delegate = (command, worker, j)
            else:
                delegate = None
        if product is not None:
            prior = events[product]
            gap = text[prior['span'][1]:i]
            mat = _slice(text, prior['object_span'])
            used = re.search(r'(?:使用|利用|拿|再用|用|消耗|花费|将|把)(?:这些|那些|该|所得的?|收集的?|刚才的?)?('
                             + re.escape(mat) + r'|它们?|其)(?:来|去)?$', gap)
            if (used and not agency._HARD.search(gap) and event['status'] == 'play'
                    and used.start(1) >= len(mat) and not _TOOL_VERBS.fullmatch(text[i:j])):
                cue = [prior['span'][1]+p for p in used.span(1)]
                event['tool_span'] = cue
                event['reasons'].append('resource')
                links.append(dict(left=product, right=right, kind='resource', cue=cue))
                if active is not None and _TOOL_VERBS.fullmatch(_slice(text, events[active]['span'])):
                    _mark(events[active], 'uncertain', 'review', 'tool')
                    links = [link for link in links if link['right'] != active]
                active = None
            if not _TOOL_VERBS.fullmatch(text[i:j]):
                product = None
        if active is not None:
            prev = events[active]
            a, b = prev['span']
            if agency._HARD.search(text, b, i):
                active = None
        if active is not None:
            word = text[a:b]
            gap = text[b:i]
            rule = None
            if _COMMAND.fullmatch(word) or word == '让':
                agent = _STAFF.search(text, b, i)
                if agent and not re.search(r'[，,、]|(?:你|您|玩家)', gap):
                    event.update(actor='other', actor_span=list(agent.span()))
                    prev['object_span'] = list(agent.span())
                    if not agency.verbs._negative(gap, agency._BLOCK) and 'withdrawn' not in event['reasons']:
                        _mark(event, 'delegated', 'block', 'delegate')
                        rule = ('delegate', [a, b])
                        delegate = (active, list(agent.span()), j)
            if not rule and _TOOL_VERBS.fullmatch(word) and not re.search(r'[，,、]|然后|接着|并|再', gap):
                tool = _phrase(text, b, i)
                if tool and event['status'] == 'play':
                    event['tool_span'] = tool
                    _mark(prev, 'uncertain', 'review', 'tool')
            if not rule and prev['control'] == 'direct' and event['control'] != 'excluded':
                intent = _PURPOSE.search(gap)
                time = _TRIGGER.search(gap)
                order = _SEQUENCE.search(gap)
                parallel = _PARALLEL.search(gap)
                if not rule and intent and event['actor'] in ('player', 'unknown'):
                    _mark(event, 'objective', 'review', 'objective')
                    rule = ('purpose', [b+intent.start(), b+intent.end()])
                if not rule and time and (event['control'] == 'automatic' or 'outcome' in event['reasons']):
                    rule = ('trigger', [b+time.start(), b+time.end()])
                if not rule and order and event['status'] == 'play':
                    rule = ('sequence', [b+order.start(), b+order.end()])
                if not rule and parallel and event['status'] == 'play':
                    rule = ('parallel', [b+parallel.start(), b+parallel.end()])
            if rule:
                kind, cue = rule
                links.append(dict(left=active, right=right, kind=kind, cue=cue))
                active = None
        if event['control'] in ('direct', 'delegated') and _MATERIAL.fullmatch(text[i:j]) and event['object_span']:
            product = right
        if event['status'] == 'play':
            active = right
        elif event['control'] in ('delegated', 'automatic', 'objective') or 'negation' in event['reasons']:
            active = None
    # Fronted goals reverse the surface order of the two predicates.
    for n, ev in enumerate(events):
        if ev['control'] != 'objective':
            continue
        cue = re.search(r'(?:为了|以便)$', text[:ev['span'][0]])
        if not cue or any(link['right'] == n for link in links):
            continue
        for m in range(n+1, len(events)):
            nxt = events[m]
            between = text[ev['span'][1]:nxt['span'][0]]
            if agency._HARD.search(between):
                break
            if nxt['status'] == 'play' and re.search('[，,]', between):
                links.append(dict(left=m, right=n, kind='purpose', cue=list(cue.span())))
                break
    return links


def extract(text, *, refine=False, syntax=False):
    """Offsets refer to the original, already masked sentence. No source text is emitted."""
    old = agency.analyze(text)
    mentions = list(_mentions(text, old))
    if refine or syntax:
        if __package__:
            from . import event_refinement
        else:
            import event_refinement
        mentions = event_refinement.propose(text, mentions, agency.verbs)
        if syntax:
            mentions = event_refinement.positions(text, mentions)
    cuts = list(_BOUNDARY.finditer(text))
    events = []
    negative = False
    last_start = None
    for n, (i, j, item) in enumerate(mentions):
        start = max((m.end() for m in cuts if m.end() <= i), default=0)
        stop = mentions[n+1][0] if n+1 < len(mentions) else len(text)
        ev = _decision(text, start, i, j, item)
        if start != last_start:
            continuation = re.search(r'(?:、|以及|并且|或者|并)$', text[:start])
            negative = negative and bool(continuation) and not agency._PERSON.match(text, start, i)
            last_start = start
        # Slots added outside the earlier verb inventory must inherit the
        # same coordinated negation, even when they have no old candidate.
        if negative and ev['status'] != 'block':
            _mark(ev, 'excluded', 'block', 'negation')
        negative = negative or 'negation' in ev['reasons']
        _roles(text, ev, start, stop)
        events.append(ev)
    links = event_refinement.bind(text, events) if refine or syntax else _relate(text, events)
    if syntax:
        links = event_refinement.resolve(text, events, links)
    selected = next((e['span'] for e in events if e['status'] == 'play'), ['N'])
    return dict(previous=agency.pick(old), selected=selected, events=events, links=links, accepted=False)


def inspect(snippets, model=None, *, refine=False, syntax=False):
    deck = evidence_review.deck(snippets)
    results = []
    for i, s in enumerate(deck['rows']):
        if s['lang'] != 'zh':
            raise ValueError('Expected Chinese snippets')
        r = extract(s['text'], refine=refine, syntax=syntax)
        if model is not None:
            if __package__:
                from . import agency_calibration
            else:
                import agency_calibration
            for ev in r['events']:
                # The historical estimates only apply to matched 3.30 spans,
                # never to previously unseen predicates or changed gates.
                if ev['prior_status'] and ev['prior_status'] == ev['status']:
                    ev['calibration'] = agency_calibration.apply(model, ev['prior_status'])
                    if ev['span'] == r['selected']:
                        r['accepted'] = ev['calibration']['accepted']
        results.append(dict(index=i, **r))
    return dict(digest=deck['digest'], rows=results, production_enabled=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--input', required=True, type=Path)
    parser.add_argument('--html', type=Path)
    parser.add_argument('--syntax', action='store_true', help='also check participant and voice cues')
    parser.add_argument('--refine', action='store_true', help='compare contextual argument binding')
    parser.add_argument('--calibrate', action='store_true', help='use frozen 3.30 development references')
    args = parser.parse_args()
    try:
        data = evidence_review.read(args.input)
        model = None
        if args.calibrate:
            if __package__:
                from . import agency_calibration
            else:
                import agency_calibration
            model = agency_calibration.build()
        report = inspect(data, model, refine=args.refine, syntax=args.syntax)
        if args.html:
            if __package__:
                from . import structure_report
            else:
                import structure_report
            if args.html.suffix.lower() != '.html':
                parser.error('Use a new .html file')
            page = structure_report.render(data, report)
            with args.html.open('x', encoding='utf8', newline='\n') as stream:
                stream.write(page)
        print(json.dumps(report, indent=2, allow_nan=False))
    except (ValueError, OSError, RecursionError):
        parser.error('Check materials, calibration fixtures and output path')


if __name__ == '__main__':
    main()
