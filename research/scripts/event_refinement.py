"""Contextual argument binding for the optional second pass over Chinese events."""
import re

if __package__:
    from . import event_structure as core
else:
    import event_structure as core

# Predicate positions with a local complement, independent of a game's title or ID.
_SLOT = re.compile(
    r'(?:^|[，,、])\s*(?:你们?|玩家们?|您)?(?:只有|每次|都要|要先|先得|先要|先|依次|(?:每天的)?第[一二三四五](?:步|件事|项任务)是|接着|随后|再|'
    r'然后|之后|最后|紧接着|还得|才(?:能|可以)|为了|为的是|以便|以此|目的(?:在于|就?是))'
    r'(?:(?:亲自|亲手|还得|还要|自己|继续|立即|去|再|要|才能|就能|可以))*')
_GOAL = re.compile(r'目的(?:仅仅|仅|只|就)?(?:在于|是|为)|为了|以便|以此|为的是|从而|旨在')
_WORKER = re.compile(r'队友|同伴|伙伴|村民|工人|士兵|骑兵|守卫|工兵|工匠|助手|随从|卫兵|军队|侦察兵|'
                     r'斥候|水手|铁匠|商人|部队|伤员|手下|员工|部下|队员|船员|机器人|无人机|宠物|他们')
_COMMAND = re.compile(r'指挥|命令|调遣|派遣|委托|吩咐|要求|雇用|派出|指派|派往|安排|下令|召唤|委派')
_FIRST = re.compile(r'^(?:玩家们?|你们?|您)(?:亲自|可以|能够|能|来|先|每次?|要先|要|依次|都要|之所以|一|只有)*$')
_COUNT = re.compile(r'^(?:这|那|该)?(?:些|批|份|个|件|张|块|座|枚|种|把|瓶|组|袋|包|根|颗|只|套|支|条|箱|本|'
                    r'[一二三四五六七八九十百千万两\d]+(?:点|个|块|枚|张|份|颗|条|瓶|根|只|件|朵|斤|张|箱|袋|把))')
_USE = re.compile(r'(?:使用|利用|消耗|花费|凭借|拿|凭|用|以|将|把)(?P<material>[一-龥\d]{1,14}?)'
                  r'(?:为原料|当作原料|作为材料|为材料)?(?:亲手|亲自|来|去)?$')
_HEDGE = re.compile(r'不能|无法|不要|禁止|不许|没有|并非|不得(?!不)|切勿|别再|无需|不会')
_META = re.compile(r'豪华版|抢先体验|更新公告|游戏原声|愿望单|开发团队|制作组|开发者|宣传片|仅供展示')
_SHIFT = re.compile(r'先后|依次|第一件事|第二件事|才能|紧接着|再去|然后|之后|接下来|最后|随后')
_FILLER = re.compile(r'依次|之所|每天|只有|先得|要先|先要|每次|都要|随后|接着|之后|只能|还得|最后|亲自|'
                     r'亲手|一下|一个|所有|根据|各种|可以|敢于|立即|通过|的目|第一|第二|同时|前往')
_EFFECT = re.compile(r'会自动|就会|便会|自行|自动|应声|随之|随即|的瞬间')
_DIVIDER = re.compile(r'[，,、。！？!?；;\n.]')
_FOREIGN = re.compile(r'^(?:只有|仅有|仅限)?(?:敌人|敌方|其他玩家|对手|怪物|系统|电脑|村民|守卫|他们|他|她)|'
                      r'只有[^，,]{1,9}(?:可以|能)|(?:自行|自动|会在|由[^，,]{1,8}负责)')
_NEVER = {'negation', 'withdrawn', 'meta', 'passive', 'narrative', 'modal'}


_EXTRA = re.compile(r'修筑|建造|维修|看守|支援|护送|撤离|阻挡|防御|侦查|搜集|监视|运送|开门|关门|'
                    r'清点|整理|检查|巡视|攀登|搜索|拜访|苏醒|坍塌|落下|浮现|爆炸|开始|启动|响起|'
                    r'购买|赚取|雕刻|调配|兑换|提取|熔铸|磨制|制造|合成|获得|提交|踏上|接触|奔跑|潜行|'
                    r'避免|逃离|躲开|治疗|守护|营救|抵挡|阻止|扔掉|使用|升级|带回|照亮|修缮|种下|经营')
_NONPLAYER = re.compile(r'故事里|故事中|剧情中|过场|只有(?:他|她|它)|(?:的|由)(?:守卫|村民|商人|怪物|敌人|角色|队友|对手)')


def propose(text, mentions, verbs):
    """Recover short open-vocabulary predicates only in signalled positions."""
    extra = {}
    mentions = list(mentions)
    for hit in _EXTRA.finditer(text):
        i, j = hit.span()
        if core._NOMINAL.match(text, i):
            continue
        found = [m for m in mentions if m[0] < j and i < m[1]]
        if any(m[2] is None or m[2]['source'] != 'slot' or m[0] == i for m in found):
            continue
        for m in found:
            mentions.remove(m)
        mentions.append((i, j, None))
    starts = [m.end() for m in _SLOT.finditer(text)]
    starts += [m.end() for m in _GOAL.finditer(text)]
    starts += [m.start() for m in _COMMAND.finditer(text)]
    for start in sorted(set(starts)):
        if start+2 > len(text):
            continue
        part = text[start:start+2]
        if (not verbs._HAN.fullmatch(part) or core.agency._PERSON.match(part) or _FILLER.fullmatch(part) or verbs._STOP.match(part)
                or _HEDGE.match(text, start) or part[0] in '由被的在向于从每将一用把对上下其两以拿凭借再'):
            continue
        if start-1 not in extra and not any(start < end and start+2 > i for i, end, _ in mentions):
            extra[start] = (start, start+2, None)
    return sorted([*mentions, *extra.values()], key=lambda x: x[:2])


def _noun(text):
    # Ignore determiners, counts and descriptive prefixes, but keep the
    # entire nominal head. Similar suffixes alone are not evidence of reuse.
    return _COUNT.sub('', text.split('的')[-1])


def _consume(material, gap):
    if not material:
        return None
    tool = _USE.search(gap)
    if not tool or tool.start() < len(material):
        return None
    name = _noun(material)
    value = _noun(tool['material'])
    if len(name) >= 2 and (name == value or tool['material'] in ('它', '它们', '其')):
        return tool.span('material')
    return None


def _set(event, control, status, reason, actor=None, span=None):
    if actor:
        event.update(actor=actor, actor_span=span)
    event.update(control=control, status=status)
    event['reasons'] = list(dict.fromkeys([reason, *[r for r in event['reasons']
        if r in ('embedded', 'explicit', 'action_slot', 'conditional', 'resource', 'tool')]]))


def bind(text, events):
    """Return links over event indices. Context expires at hard boundaries."""
    def word(event):
        return core._slice(text, event['span'])

    anchor = command = None
    previous = 0
    foreign = False
    forced = []
    for n, e in enumerate(events):
        a, b = e['span']
        if core.agency._HARD.search(text, previous, a):
            anchor = command = None
            foreign = False
        previous = b
        raw = _DIVIDER.split(text[:a])[-1]
        prefix = raw.strip()
        prefix_start = a - len(raw.lstrip())
        token = word(e)
        head = core.agency._HARD.split(text[:a])[-1]
        if (_FOREIGN.search(prefix) or _NONPLAYER.search(head)) and not core.agency._EMBED.search(prefix):
            foreign = True
        if _FIRST.fullmatch(prefix):
            foreign = False
        if _NEVER.intersection(e['reasons']) or _HEDGE.search(prefix):
            anchor = command = None
            continue
        if _META.search(core.agency._HARD.split(text[:a])[-1]) or (_FILLER.fullmatch(token) and token != '前往'):
            _set(e, 'excluded', 'block', 'modifier')
            continue
        if e['control'] == 'automatic':
            anchor = command = None
            continue
        if foreign and e['actor'] in ('player', 'unknown') and 'embedded' not in e['reasons']:
            _set(e, 'uncertain', 'review', 'reported', 'unknown')
            anchor = command = None
            continue
        if token.startswith(('以这', '拿这', '凭这', '用这', '将这', '把这')):
            _set(e, 'excluded', 'block', 'modifier')
            continue
        if ((re.fullmatch(r'(?:还得|还要|继续|随后|之后|才|才能|最后|第[二三四五](?:步|件事|项任务)是)(?:亲自|亲手|再)?', prefix)
                or re.search(r'第一(?:件事|项任务|步)是$', prefix)) and not foreign
                and e['actor'] not in ('other', 'world') and e['status'] == 'review'):
            _set(e, 'direct', 'play', 'implied', 'player')
        if (_FIRST.fullmatch(prefix) and e['actor'] not in ('other', 'world')
                and (_COMMAND.fullmatch(token) or token == '踏上' and _EFFECT.search(core.agency._HARD.split(text[b:], 1)[0])
                     or prefix.endswith('只有') or token == '提交' and text[b:].startswith('任务'))):
            role = [prefix_start+p for p in core.agency._PERSON.match(prefix).span()]
            _set(e, 'direct', 'play', 'explicit', 'player', role)
        if command is not None:
            src = events[command]
            left_end = src['span'][1]
            gap = text[left_end:a]
            worker = _WORKER.search(gap)
            handoff = re.search(r'(?:然后|随后|后|再|由|而|[，,])(?:由)?(玩家们?|你们?|您)(?!的)', gap)
            if handoff:
                person = [left_end+p for p in handoff.span(1)]
                _set(e, 'direct', 'play', 'explicit', 'player', person)
                command = None
            if (not handoff and worker and len(gap) <= 24 and not _GOAL.search(gap)
                    and not re.search(r'然后你|随后你|[，,](?!让他|请他|由他|派他|命其)|就会|自动', gap)):
                role = [left_end+p for p in worker.span()]
                src['object_span'] = role
                _set(e, 'delegated', 'block', 'delegate', 'other', role)
                forced.append((command, n, 'delegate', src['span']))
                anchor = None
                continue
            command = None
        if anchor is not None:
            src = events[anchor]
            end = src['span'][1]
            gap = text[end:a]
            goal = _GOAL.search(gap)
            use = _consume(core._slice(text, src['object_span']), gap)
            if _EFFECT.search(gap) and '的瞬间' in gap and '会' in gap and not core.agency._PERSON.search(gap):
                mark = _EFFECT.search(gap)
                _set(e, 'automatic', 'block', 'automatic', 'unknown')
                forced.append((anchor, n, 'trigger', [end+mark.start(), end+mark.end()]))
            elif use and e['actor'] not in ('other', 'world') and not core._TOOL_VERBS.fullmatch(token):
                e['tool_span'] = [end+p for p in use]
                _set(e, 'direct', 'play', 'resource', 'player', src['actor_span'])
                forced.append((anchor, n, 'resource', e['tool_span']))
            elif goal and e['actor'] not in ('other', 'world') and not _FILLER.fullmatch(token):
                _set(e, 'objective', 'review', 'objective')
                forced.append((anchor, n, 'purpose', [end+p for p in goal.span()]))
                anchor = None
            elif e['status'] == 'play' and _SHIFT.search(text[max(0, src['span'][0]-3):a]):
                context = max(0, src['span'][0]-3)
                order = _SHIFT.search(text[context:a])
                if order and (order.start()+context >= end or order[0] == '依次'):
                    forced.append((anchor, n, 'sequence', [context+p for p in order.span()]))
        if e['status'] == 'play':
            anchor = n
            if _COMMAND.fullmatch(token):
                command = n
        elif e['control'] == 'automatic':
            anchor = None

    links = core._relate(text, events)
    for left, right, kind, cue in forced:
        links = [l for l in links if l['right'] != right]
        if events[left]['status'] == 'play':
            links.append(dict(left=left, right=right, kind=kind, cue=cue))
    return sorted(links, key=lambda link: (link['left'], link['right']))


# The final experiment tests surface word order and participation separately.
# Only promote predicates after a locally licensed player/voice marker.
_VOICE = re.compile(r'(?P<voice>由|经|被|是|当|直到|随着|只有)?(?<!其他)(?P<person>玩家们?|你们?|您)'
                    r'(?P<focus>本人|自己|亲自|亲手|独自|手动)(?:先|再|才|将|来|开始|完成了|已经|随后)?')
_ABSENT = re.compile(r'(?:玩家们?|你们?|您)(?:本人)?(?:不在(?:场|这里|现场|附近|[一-龥]{1,5}(?=[，,。！？!?；;]|$))|'
                     r'缺席|没有参与|并?未(?:参与|介入|出手|登场|到场|操作)|并未在场|不参与)')
_LATER = re.compile(r'(?:会自动|便自动|将自动|自动|随即|随之|应声|便会|才会|继而|才能|为的是|以便|为了|目的是)'
                    r'(?:稍后|之后|亲自|亲手|立即|再|重新|随后)?')
_SKIP = re.compile(r'在|将|用|把|被|会|能|能否|是|如何|可以|尚未|不|既|没有|的|也|无|向|从|为|有|已|才|去|来|让')
_CONSEQUENCE = re.compile(r'自动|便会|就会|随之|随即|之后便|应声|才会|自行')
_ANAPHORA = re.compile(r'(?:所用|用的|用到|需要|材料|原料|素材|耗材|原材料)')


def positions(text, mentions):
    for pattern in (_VOICE, _LATER):
        for match in pattern.finditer(text):
            a, b = match.end(), match.end()+2
            if (b > len(text) or not core.agency.verbs._HAN.fullmatch(text, a, b)
                    or _SKIP.match(text, a) or _FILLER.match(text, a)
                    or any(a < j and i < b for i, j, _ in mentions)):
                continue
            mentions.append((a, b, None))
    return sorted(mentions, key=lambda m: m[0])


def _sentence(text, a, b):
    start = max((m.end() for m in core.agency._HARD.finditer(text, 0, a)), default=0)
    end = core.agency._HARD.search(text, b)
    return start, end.start() if end else len(text)


def resolve(text, events, links):
    """Bind explicit voice and argument references. Never carry an absence across sentences."""
    rejected = set()
    for n, e in enumerate(events):
        a, b = e['span']
        lo, hi = _sentence(text, a, b)
        absent = _ABSENT.search(text, lo, hi)
        start = max((m.end() for m in _DIVIDER.finditer(text, lo, a)), default=lo)
        if absent:
            # An absent player cannot be assumed from an imperative elsewhere
            # in the sentence. Preserve an independently explicit new clause.
            own = core.agency._PERSON.search(text, start, a)
            if not own or own.start() == absent.start():
                rejected.add(n)
                _set(e, 'excluded', 'block', 'reported', 'unknown')
                continue
        if _HEDGE.search(text, start, a) or re.search(r'未曾|既未|从未|不曾', text[start:a]):
            rejected.add(n)
            _set(e, 'excluded', 'block', 'negation')
            continue
        voice = next((m for m in _VOICE.finditer(text, start, a) if m.end() == a), None)
        if (voice and not _SKIP.match(text, a) and not _META.search(text, lo, hi)
                and not {'meta', 'withdrawn', 'negation', 'narrative'}.intersection(e['reasons'])
                and e['control'] not in ('delegated', 'automatic', 'objective')
                and not core.agency._AUTO.search(text, start, a)
                and not core.agency._NOT_ACTION.fullmatch(text[a:b])
                and not re.search(r'其他|别的|敌方|让|命令|指派|不是', text[start:voice.start()])):
            _set(e, 'direct', 'play', 'explicit', 'player', list(voice.span('person')))
            if (voice['voice'] in ('由', '经', '被', '是') and voice.start() > start
                    and not _SHIFT.fullmatch(text[start:voice.start()].strip())
                    and text[start:voice.start()].strip() not in ('正', '就', '全', '只', '原来', '也', '这', '那')):
                e['object_span'] = core._phrase(text, start, voice.start())
            elif text[b:b+1] == '的':
                end = _DIVIDER.search(text, b, hi)
                e['object_span'] = core._phrase(text, b+1, end.start() if end else hi)

    kept = [l for l in links if not rejected.intersection((l['left'], l['right']))]
    for i, (left, right) in enumerate(zip(events, events[1:])):
        a, b = left['span']
        c, d = right['span']
        if (left['status'] != 'play' or i+1 in rejected or core.agency._HARD.search(text, b, c)
                or right['control'] in ('delegated', 'excluded')):
            continue
        gap = text[b:c]
        _, end = _sentence(text, c, d)
        tail = text[d:end]
        rel = None
        resource = _ANAPHORA.search(tail)
        mat = _noun(core._slice(text, left['object_span']))
        if (resource and mat and core._MATERIAL.fullmatch(text[a:b]) and right['status'] == 'play'
                and (mat in tail or re.search(r'正是|就是|正好是', gap))):
            rel = ('resource', [d+v for v in resource.span()])
        elif _CONSEQUENCE.search(gap) and right['control'] == 'automatic':
            rel = ('trigger', [b+v for v in _CONSEQUENCE.search(gap).span()])
        elif _GOAL.search(gap) and right['actor'] not in ('world', 'other'):
            _set(right, 'objective', 'review', 'objective')
            rel = ('purpose', [b+v for v in _GOAL.search(gap).span()])
        elif right['status'] == 'play' and re.search('之后|随后|才能|然后|再|才|接着', gap):
            rel = ('sequence', [b+v for v in re.search('之后|随后|才能|然后|再|才|接着', gap).span()])
        if rel:
            prior = [l for l in kept if l['left'] == i and l['right'] == i+1]
            if prior and any(l['kind'] not in ('parallel', 'sequence') for l in prior):
                continue
            kept = [l for l in kept if l not in prior]
            kept.append(dict(left=i, right=i+1, kind=rel[0], cue=rel[1]))
    return sorted(kept, key=lambda link: (link['left'], link['right']))
