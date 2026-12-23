"""Offline player action -> stated result probes in anonymous en/zh clauses.

Split on independent connective evidence before resolving either predicate.
Unknown words are possible in constrained grammatical slots. In less explicit
contexts require lexical evidence. Spans always refer to the unmodified text.
"""
import re

if __package__:
    from . import gameplay_frames as base
else:
    import gameplay_frames as base

lex = base.lex
# One unambiguous pair per clause. Avoid goals, co-occurrence, alternatives,
# uncertain changes and action sequences (including ones with a modal).
_AMBIGUOUS = re.compile(
    r"\b(?:or|and|while|before|then|next up|later|meanwhile|subsequently|instead|unless|"
    r"may|could|probably|likely|sometimes|rarely|hardly|so that|in order|so as|by \w+ing|"
    r"attempt|try|hope|want|wish|plan|decide|aim|intend|love|enjoy|like|prefer|think|"
    r"fail(?:s|ed|ing)?|lack(?:s|ing)?|avoid|stop|rather|either|whether|forget|refuse)\b|"
    r"并|以及|或者|或是|、|接着|然后|随后|同时|再去|接下来|之后再|后再|后便去|期间|之前|以前|"
    r"从不|不(?!同|断)|没|未(?!来)|无(?!限)|别再|禁止|失败|防止|避免|阻止|有时|偶尔|"
    r"以便|用以|目的|为了|旨在|试图|打算|想要|喜欢|希望|尝试|用来|以此|以(?=获|提|解|赢|完|达|增)|"
    r"(?<![带未起下回过])来(?!自|到|临|袭|回|说|了)", re.I)

_EN_IF = re.compile(r'\b(?:each time|every time|whenever|when|if|once|after|upon|as)\b', re.I)
_EN_CAUSE = re.compile(
    r'\b(?:(?:which\s+)?(?:allows?|enables?|lets?|allowing|enabling|letting|causes?|causing)'
    r'(?=\s+(?:you|players?|the|your)\b)|which(?: in turn)?|thereby|thus|as a result,?)\b'
    r'|,(?=\s+(?!(?:allow|enabl|lett|caus)ing\b)[a-z]+ing\b)', re.I)
_EN_ACTOR = re.compile(
    r"(?P<event>(?:your|each|every|the player's|players[’'])\s+(?:\w+\s+)?"
    r"(?:actions?|choices?|decisions?|moves?|attacks?|victor(?:y|ies)))\b|"
    r"(?P<agent>you|(?:each |a |the )?players?|your (?:hero|character|avatar))\b(?!['’]s)", re.I)
_EN_MOD = re.compile(
    r"(?:['’]ll|['’]ve|\b(?:can|will|have|has|be|are|is|able to|get to|manage to|"
    r"also|just|even|ever|already|now|first|still|fully|once again|[a-z]{2,}ly))\s+", re.I)
_EN_WORD = re.compile(r"[a-z]+(?:-[a-z]+)*\b", re.I)
_EN_BAD = re.compile(
    r"an?|the|your|our|its|their|you|players?|it|we|they|there|of|for|in|with|at|on|"
    r"from|by|to|that|which|as|this|these|those|every|each|some|all|more|one|such|very|"
    r"can|do|does|have|has|had|is|are|were|was|be|being|been|will|must|need|should|"
    r"see|feel|believe|know|remember|watch|wait|look|seem|keep|remain|continue|start|"
    r"begin|follow|go|walk|run|read|visit|exist|still|usually|only|something", re.I)
_EN_CHANGE = base._words(
    {form for word in ('alter award influence determine shape affect impact modify reward '
     'advance emerge vanish collapse return drain decay fall weaken extend shrink multiply '
     'widen brighten darken intensify accelerate slow spread end turn grant attract ascend '
     'awaken revive progress cost destroy break split freeze melt erupt flood recede evolve '
     'expire refill rise respawn clear deal inflict apply cause create lead').split()
     for form in lex._forms(word)} | {'fell', 'grew', 'broke', 'risen', 'paid', 'lit', 'frozen'}, 'en')


def _trim(text, lo, hi):
    while lo < hi and text[lo] in ' \t,，':
        lo += 1
    while hi > lo and text[hi-1] in ' \t,，':
        hi -= 1
    return lo, hi


def _english(text, lo, hi, result, enabled):
    actor = _EN_ACTOR.match(text, lo, hi)
    if result and actor and actor['event']:
        actor = None
    if actor and actor['event']:
        if actor.end() != hi:
            return
        owner = re.match(r"your|the player's|players[’']", actor[0], re.I)
        noun = text.rfind(' ', lo, hi) + 1
        return ('player' if owner else 'implied_player',
                [lo, lo + owner.end()] if owner else None, [noun, hi], None)
    subject = list(actor.span()) if actor else None
    pos = actor.end() if actor else lo
    # A world noun phrase can have any head. Locate its right edge via
    # an auxiliary or a change verb, not a list of world actors.
    world = False
    if result and not actor and not (base._CHANGE['en'].match(text, lo, hi)
                                    or _EN_MOD.match(text, lo, hi)):
        boundary = re.search(
            r"\s+(?=(?:can|will|is|are|has|have|to)\b)", text[lo:hi], re.I)
        if boundary:
            pos = lo + boundary.start()
        else:
            for word in re.finditer(r'\s+\S+', text[lo:hi]):
                at = lo + word.start() + 1
                if text[lo:at].strip().lower() in ('a', 'an', 'the', 'your', 'its'):
                    continue
                if base._CHANGE['en'].match(text, at, hi) or _EN_CHANGE.match(text, at, hi):
                    pos = at - 1
                    break
        if pos > lo:
            prefix = text[lo:pos]
            if len(prefix.split()) > 7 or re.search(r'\b(?:you|players?|to|can|will)\b', prefix, re.I):
                return
            while re.search(r'\s+\w+ly$', prefix, re.I):
                prefix = prefix.rsplit(None, 1)[0]
            pos = lo + len(prefix)
            world, subject = True, [lo, pos]
    head = pos
    while pos < hi and text[pos].isspace():
        pos += 1
    if enabled and text[pos:pos+3].lower() == 'to ':
        pos += 3
    while mod := _EN_MOD.match(text, pos, hi):
        pos = mod.end()
    mods = text[head:pos].lower()
    word = _EN_WORD.match(text, pos, hi)
    if not word:
        return
    token = word[0].lower()
    known = base._ACTION['en'].match(text, pos, hi)
    change = base._CHANGE['en'].match(text, pos, hi) or _EN_CHANGE.match(text, pos, hi)
    passive = re.search(r'\b(?:are|is|be)\b', mods)
    if _EN_BAD.fullmatch(token) and (result or not known):
        return
    if result:
        accessible = enabled or re.search(r'\b(?:can|able to|get to)\b', mods)
        changed = passive and re.fullmatch(r'.+(?:ed|en)|available|accessible|visible|active', token)
        if not (change or accessible or changed or
                (world and re.search(r"\bwill\b", mods) and not passive)):
            return
        if passive and not (changed or re.fullmatch(r'given|lost|won|made|lit|paid', token)):
            return
    else:
        if passive or re.search(r'\b(?:can|will)\b', mods):
            return
        if not actor and not (known or token.endswith('ing')):
            return
        if not actor and known and token not in base._VERBS_EN and not token.endswith('ing'):
            return
    verb = known or word
    if text[verb.end():hi].lower().startswith(' to ') and token not in ('lead', 'turn'):
        return
    role = 'world' if world else 'player' if actor or result else 'implied_player'
    return role, subject, list(verb.span()), lex._noun(text, verb.end(), hi, 0)


_ZH_IF = re.compile(r'每当|每次|当(?!前|然|作|成)|一旦|如果|若是?|只要|只有|随着|凡是')
_ZH_AFTER = re.compile(r'之后|以后|后(?!面|方|续|来|期|果|退|排|勤)|时(?!间|空|代|长|候|刻|限|机)')
_ZH_CAUSE = re.compile(
    r'从而|因此|进而|导致|使得|(?<![行大天])使(?!用|者|命)|让(?!步|出)|'
    r'就可以|便可以|就能够|才能|就能|便能|就会|便会|都会|即可|便可|将会|'
    r'可以(?=获得|得到|增加|解锁|提升|开启)|会(?=获得|得到|增加|改变|影响|解锁|带来|触发|决定)')
_ZH_ACTOR = re.compile(r'(?:你们?|您|玩家们?)(?:的角色)?(?!的|所)')
_ZH_EVENT = re.compile(
    r'(?P<owner>(?:你们?|您|玩家们?)(?:所做出?的|的))?(?:每一次|每一个|每次|每个|每一项)?'
    r'(?P<noun>行动|操作|决定|决策|选择|表现|行为|胜利|攻击|举动)')
_ZH_MOD = re.compile(
    r'将会|就会|便会|就能|便能|可以|能够|便可|即可|也能|也会|才能|得以|将|会|就|便|即|则|都|也|还|能(?!量|力|源)|可(?!用|见)|被|'
    r'已经|成功|亲自|不断|持续|主动|首次|再次|额外|逐渐|自动|立刻|马上|立即|快速|永久|暂时|直接|大幅度?|显著|'
    r'进一步|每次|缓慢|瞬间|随之|相应|随即|迅速|更多地|[\u4e00-\u9fff]{2}地(?!图|下|面|带|牢)')
_ZH_CHANGE = base._words(set((
    '影响 改变 发生 决定 塑造 引起 带来 造成 推动 提供 赋予 授予 发放 奖励 收获 新增 恢复 增加 提升 增多 减少 '
    '削弱 加强 加快 减慢 下降 上升 下跌 上涨 降下 扩展 收缩 延长 缩短 扩张 缩小 重生 复活 减半 加倍 '
    '消耗 损失 扣除 耗尽 流失 消散 破裂 破碎 坍塌 融化 冻结 熄灭 亮起 展开 闭合 关闭 显现 浮现 '
    '苏醒 觉醒 进阶 成长 演变 变幻 转变 转为 变大 变小 变强 变弱 变快 变慢 充满'
).split()), 'zh')
_ZH_BAD = re.compile(r'的|在|于|对|向|把|被|给|为|从|为|是|有|要|想|该|到|仅|又|着|还|更|再|去|等|继续|接着|开始|'
                     r'可能|也许|能够|立刻|立即|将会|然后|可以|需要|看到|发现自己|感到|注意|保持|选择是否|等待|看看')
_ZH_OTHER = re.compile(r'敌|怪物|对手|伙伴|盟友|友军|系统|电脑|游戏|角色|其他|对方|他们|它|部队|队友|首领|你的|玩家的|他人|NPC|BOSS', re.I)


def _zh_change(text, pos, end):
    return base._CHANGE['zh'].match(text, pos, end) or _ZH_CHANGE.match(text, pos, end)


def _chinese(text, lo, hi, result, enabled):
    if not result:
        event = _ZH_EVENT.fullmatch(text, lo, hi)
        if event:
            owner = re.match(r'你们?|您|玩家们?', event['owner'] or '')
            return ('player' if event['owner'] else 'implied_player',
                    [lo, lo + owner.end()] if owner else None, list(event.span('noun')), None)
    actor = _ZH_ACTOR.match(text, lo, hi)
    pos = actor.end() if actor else lo
    subject = list(actor.span()) if actor else None
    world = False
    if result and not actor and not (_ZH_MOD.match(text, pos, hi) or _zh_change(text, pos, hi)):
        for point in range(lo+1, min(hi-1, lo+19)):
            if _ZH_MOD.match(text, point, hi) or _zh_change(text, point, hi):
                if _ZH_BAD.match(text, lo, hi) or text[lo:point].endswith(('的', '了')):
                    return
                world, subject, pos = True, [lo, point], point
                break
    head = pos
    if not result:
        location = re.match(r'在[^，,]{1,9}?(?:之中|中|内|上|里|处)', text[pos:hi])
        if location:
            pos += location.end()
    while mod := _ZH_MOD.match(text, pos, hi):
        pos = mod.end()
    mods = text[head:pos]
    change = _zh_change(text, pos, hi)
    known = base._ACTION['zh'].match(text, pos, hi)
    if not known and not change and _ZH_BAD.match(text, pos, hi):
        return
    if result:
        access = enabled or re.search(r'能|可|得以', mods)
        if not (change or access or (world and re.search('会|将|被', mods))):
            return
    elif ('被' in text[lo:hi] or '会' in mods or _ZH_OTHER.match(text, pos, hi)
          or (not actor and not known and not re.match(
              r'[\u4e00-\u9fff](?:下|入|出|住|动|起|掉|开|上|穿|完|满|碎|倒|断|齐|死|至|到)', text[pos:hi]))):
        return
    # Unknown Chinese predicates are accepted only in a constrained slot;
    # don't take two characters from an adverb, pronoun or attribute.
    verb = change or known or re.compile(r'[\u4e00-\u9fff]{2}(?!地|的)').match(text, pos, hi)
    if not verb or (not known and not change and re.search(r'[的了会能可]', verb[0])):
        return
    obj = verb.end() + int(text[verb.end():hi].startswith('了'))
    role = 'world' if world else 'player' if actor or result else 'implied_player'
    return role, subject, list(verb.span()), lex._noun(text, obj, hi, 0)


def _english_pairs(text):
    end = len(text)
    cause = _EN_CAUSE.search(text)
    condition = _EN_IF.search(text)
    if condition and not text[condition.start():].lower().startswith('as a result'):
        if condition.start():
            yield (condition.end(), end), (0, condition.start()), condition, 'condition_last'
        else:
            comma = text.find(',', condition.end())
            if comma >= 0:
                yield (condition.end(), comma), (comma+1, end), condition, 'condition_first'
            else:
                splits = list(re.finditer(r'\s+(?=you\b|players?\b|your\b|the\b)', text, re.I))
                for split in reversed(splits):
                    if split.start() > condition.end():
                        yield (condition.end(), split.start()), (split.end(), end), condition, 'condition_first'
        return
    if cause:
        yield (0, cause.start()), (cause.end(), end), cause, 'consequence'
    elif re.match(r'\w+ing\b|(?:your|each|every|the player)', text, re.I):
        for modal in re.finditer(r'\b(?:will|can)\b', text, re.I):
            yield (0, modal.start()), (modal.end(), end), modal, 'consequence'


def _chinese_pairs(text):
    end = len(text)
    marker = _ZH_IF.match(text)
    comma = re.search('[,，]', text)
    lo = marker.end() if marker else 0
    until = comma.start() if comma else end
    after = _ZH_AFTER.search(text, lo, until)
    if marker or after:
        # 当…时 and 在…之后 are one condition, not two edges.
        if not marker and text.startswith('在'):
            lo = 1
        if after and (not comma or after.end() == until):
            yield (lo, after.start()), (after.end(), end), marker or after, 'condition_first'
            return
        if marker and comma:
            yield (lo, until), (comma.end(), end), marker, 'condition_first'
            return
    reverse = re.search(r'取决于|依赖于', text)
    if reverse:
        yield (reverse.end(), end), (0, reverse.start()), reverse, 'condition_last'
        return
    if text.startswith('通过') and not text.startswith('通过关'):
        lo = 2
    for cue in _ZH_CAUSE.finditer(text, lo+2):
        if comma and cue.start() > comma.end() and text[comma.end():cue.start()] not in ('你', '您', '玩家'):
            continue
        source_end = comma.start() if comma and cue.start() >= comma.end() else cue.start()
        if text[cue.start():cue.end()] in ('使', '让', '使得'):
            source_end -= len(re.search(r'(?:将会|会|将)?$', text[:source_end])[0])
        yield (lo, source_end), (cue.end(), end), cue, 'consequence'


def _extract(text, lang):
    en = lang == 'en'
    endpoint = _english if en else _chinese
    pairs = _english_pairs if en else _chinese_pairs
    for left, right, cue, pattern in pairs(text):
        a, b = _trim(text, *left)
        c, d = _trim(text, *right)
        if a >= b or c >= d or re.search('[，,]', text[a:b] + text[c:d]):
            continue
        if en and re.search(r'\bto\s+\w+', text[a:b], re.I) and not re.search(r'\bmanage to\b', text[a:b], re.I):
            continue
        enabled = re.search(r'allow|enable|enabling|lett?ing|lets?|caus|[能可让使]', cue[0], re.I)
        source = endpoint(text, a, b, False, False)
        target = endpoint(text, c, d, True, bool(enabled))
        if not source or not target:
            continue
        actor, owner, action, obj = source
        recipient, recipient_span, effect, complement = target
        return dict(kind='R', actor=actor, actor_span=owner, source=action, object=obj,
                    target_actor=recipient, target_actor_span=recipient_span, target=effect,
                    target_object=complement, connector=list(cue.span()), pattern=pattern)


def frames(text, lang):
    """Return at most one explicit result per clause, using half-open Unicode offsets."""
    if not isinstance(text, str) or not text.strip() or len(text) > lex.LIMIT or lang not in ('en', 'zh'):
        raise ValueError('Expected one anonymous en or zh snippet')
    masked = lex.facts.MASK(text)
    results = []
    for start, part in lex._clause(masked):
        if masked[start+len(part):start+len(part)+1] in ('?', '？'):
            continue
        if any(rule.search(part) for rule in (base._DENY, lex._NONPLAY, lex.facts._NEGATED,
                                              lex.facts._CITATION, _AMBIGUOUS)):
            continue
        offset = start + len(part) - len(part.lstrip())
        row = _extract(part.strip(), lang)
        if row:
            results.append({k: [offset + x for x in v] if isinstance(v, list) else v
                            for k, v in row.items()})
    return results
