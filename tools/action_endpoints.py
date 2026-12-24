"""Propose directed predicate spans in short English/Chinese gameplay descriptions.

Start from a relation marker, then locate the predicate on each side. Unknown
verbs need a syntactic slot, never a match on a game name or a noun alone.
The output is evidence for review. Character positions are relative to the
entire original masked snippet, even when the goal precedes the action.
"""
import re

if __package__:
    from . import gameplay_frames as frames, local_scope
else:
    import gameplay_frames as frames
    import local_scope


def known(word, lang):
    return bool(frames._ACTION[lang].fullmatch(word))


def _match(rx, s, a, b):
    m = rx.search(s, a, b)
    return m.span() if m else None


def _first_at(rx, s, a, b):
    m = rx.match(s, a, b)
    return m.end() if m else a


def _start(s, a, b):
    while a < b and s[a] in ' \t,，、:：·•–—-':
        a += 1
    return a


def _last_break(s, a, b):
    return max(a, s.rfind(',', a, b)+1, s.rfind('，', a, b)+1,
               s.rfind('：', a, b)+1, s.rfind(':', a, b)+1)


_SPLIT = re.compile(r'[,，:：]')


def _split(s, a, b):
    m = _SPLIT.search(s, a, b)
    return m.start() if m else b


_EN_PLAYER = re.compile(r"\b(?:you|players?)\b(?!['’]s)", re.I)
_EN_PREFIX = re.compile(
    r"(?:(?:['’]ll|['’]ve|will|must|can|should|need to|have to|has to|are able to|"
    r"are free to|have the ability to|also|first|just|even|now|then|only|not only|"
    r"must first|to|successfully|(?:careful|quick|slow|gradual|constant|direct|free|automatic(?:al)?|final|immediate|permanent|strategical|deliberate|quiet|stealthi|gent|manual)ly)\s+){0,6}", re.I)
_EN_WORD = re.compile(r"[a-z]+(?:-[a-z]+)*\b", re.I)
_EN_STOP = re.compile(
    r'(?:a|an|the|your|our|my|its|their|his|her|us|you|yourself|any|all|more|many|one|two|'
    r'it|we|they|he|she|this|that|these|those|which|who|what|how|why|where|each|every|some|another|'
    r'there|from|at|on|under|in|by|to|for|into|with|without|out|up|of|as|well|through|over|about|'
    r'and|or|so|then|while|if|when|after|before|once|until|only|also|not|no|never|'
    r'can|might|may|could|would|will|should|must|cannot|mustn|are|is|am|be|was|were|have|has|'
    r'had|being|want|need|try|tries|attempt|like|wish|hope|seem|enjoy|decide|allow|enable|'
    r'lets?|allows?|enables?|means?|free|able|possible|available|game|player|players|enemies|'
    r'friends|world|battle|adventure|mode|opportunity|other|new|end|way|ways|help|ready|designed)', re.I)
_EN_GOAL = re.compile(r"\b(?:in order to|so as to|to|so (?:that )?(?:you|players?) can)\s+", re.I)
_EN_BY = re.compile(r'\bby\s+(?=[a-z-]+ing\b)', re.I)
_EN_IF = re.compile(r'\b(?:each time|every time|whenever|when|if|once|after|upon)\s+', re.I)
_EN_EFFECT = re.compile(
    r"\b(?:(?:which (?:in turn )?)?(?:allows?|enables?|allowing|enabling|lets?|letting) "
    r"(?:you|players?) (?:to )?|thereby |thus |as a result,? )", re.I)
_EN_COMPLEMENT = re.compile(
    r"\b(?:able|ability|way|ways|need|want|must|have|has|free|try|trying|chance|opportunity|"
    r"designed|available|ready|option|options|access|up|next|according|how|similar|used|"
    r"easy|hard|possible|adapt|decide|choose|like|learn|allow(?:s|ing)? (?:you|players?)|"
    r"enable(?:s|ing)? (?:you|players?)|from \w+)\s*$", re.I)
_EN_SUFFIX = re.compile(r'\b(?:and|or|that|which|where|when|before|after|because|who)\b', re.I)


def _en_head(s, a, b, *, action=False, gerund=False, result=False, licensed=False):
    """Resolve an explicit player before considering an imperative or a changed object."""
    a = _start(s, a, b)
    subject = _EN_PLAYER.match(s, a, b)
    if not subject and (action or result):
        # A subject inside a relative clause, a condition, or an embedded player
        # instruction is closer to the marker than a narrator at sentence start.
        subjects = list(_EN_PLAYER.finditer(s, a, b))
        if subjects:
            possible = subjects[-1]
            if re.search(r"(?:^|[,：:]|\b(?:that|where|when|as|and|while|which|then|if))\s*$",
                         s[a:possible.start()], re.I):
                subject = possible
    if subject:
        a = _start(s, subject.end(), b)
    if result and not subject and not licensed:
        # Prefer a finite verb after the full subject over an ambiguous
        # word such as "power" or a plural noun ("the castle gates will open").
        end = min(_split(s, a, b), a+68)
        clause = s[a:end]
        marker = re.search(r'\b(?:will|can|is|are|has)\s+', clause, re.I)
        subject_end = _first_at(frames._WORLD['en'], s, a, end)
        if marker and marker.start() > 0:
            a += marker.end()
        elif subject_end != a:
            a = _start(s, subject_end, end)
        else:
            words = list(_EN_WORD.finditer(s, a, end))
            for i, token in enumerate(words[1:6], 1):
                left = s[a:token.start()]
                if _EN_SUFFIX.search(left):
                    return None
                if _EN_STOP.fullmatch(token[0]) or token[0].lower().endswith('ly'):
                    continue
                if frames._CHANGE['en'].fullmatch(token[0]) or (
                        token[0].lower().endswith('s') and i >= 2 and
                        (i == len(words)-1 or words[i+1][0].lower() in ('a', 'an', 'the', 'your', 'into'))):
                    return token.span()
            return None
    pos = _first_at(_EN_PREFIX, s, a, b)
    word = _EN_WORD.match(s, pos, b)
    if not word or _EN_STOP.fullmatch(word[0]) or (
            word[0].lower().endswith('ly') and not known(word[0], 'en')):
        return None
    token = word[0].lower()
    if gerund and not token.endswith('ing'):
        return None
    if not gerund and not result and not known(token, 'en') and (
            token.endswith(('ed', 'ing')) or token.endswith('s') and not token.endswith('ss')):
        return None
    if not action and not result and not known(token, 'en') and (
            word[0][0].isupper() and a != 0 or not s[word.end():b].strip() and
            re.search(r'\b(?:go|walk|run|fly|travel|return|move|sail|head|back|get|drive)\b[^,]*\bto\s+$',
                      s[max(0, pos-45):pos], re.I)):
        return None
    if action and not subject and not gerund and not known(token, 'en'):
        # An imperative such as "Siphon the mist" has an object, unlike a
        # bare title or a third-person statement about an enemy.
        if not re.match(r'\s+(?:a|an|the|your|each|all|this|these|those|some|into|through|from|'
                        r'with|both|every|[a-z-]{2,}s)\b', s[word.end():b], re.I):
            return None
    if result and subject and not licensed and not (
            re.search(r'\b(?:will|can|now|then)\b', s[a:pos], re.I) or
            frames._CHANGE['en'].fullmatch(token)):
        return None
    multi = frames._ACTION['en'].match(s, pos, b)
    return multi.span() if multi else word.span()


def _english(s, a, b):
    for m in _EN_GOAL.finditer(s, a, b):
        if _EN_COMPLEMENT.search(s[a:m.start()]):
            continue
        if not s[_last_break(s, a, m.start()):m.start()].strip():
            mid = _split(s, m.end(), b)
            if mid < b:
                yield 'purpose', _en_head(s, mid+1, b, action=True), _en_head(s, m.end(), mid)
            elif s[a:m.start()].strip(' ,'):
                yield 'purpose', _en_head(s, a, m.start(), action=True), _en_head(s, m.end(), b)
            continue
        lo = _last_break(s, a, m.start())
        if not _EN_PLAYER.search(s, lo, m.start()) and lo > a:
            # Commas can separate enumerated objects, not just commands.
            if not _en_head(s, lo, m.start(), action=True):
                lo = a
        before = s[lo:m.start()]
        if not before.strip() or re.search(r'\b(?:for|with|of|from|than)\s*$', before, re.I):
            continue
        yield 'purpose', _en_head(s, lo, m.start(), action=True), _en_head(s, m.end(), b)
    for m in _EN_BY.finditer(s, a, b):
        if not s[a:m.start()].strip():
            mid = _split(s, m.end(), b)
            yield 'means', _en_head(s, m.end(), mid, gerund=True), _en_head(s, mid+1, b, action=True)
        else:
            end = m.start()
            while end > a and s[end-1] in ', ':
                end -= 1
            yield 'means', _en_head(s, m.end(), b, gerund=True), _en_head(
                s, _last_break(s, a, end), end, action=True)
    for m in _EN_IF.finditer(s, a, b):
        lo = _last_break(s, a, m.start())
        if not s[lo:m.start()].strip():
            mid = _split(s, m.end(), b)
            left, right = (m.end(), mid), (mid+1, b)
        else:
            left, right = (m.end(), b), (lo, m.start())
        gerund = bool(re.match(r'[a-z-]+ing\b', s[left[0]:left[1]], re.I))
        if gerund or _EN_PLAYER.match(s, *left):
            yield 'condition', _en_head(s, *left, action=True, gerund=gerund), _en_head(s, *right, result=True)
    for m in _EN_EFFECT.finditer(s, a, b):
        end = m.start()
        while end > a and s[end-1] in ', ':
            end -= 1
        yield 'effect', _en_head(s, _last_break(s, a, end), end, action=True), _en_head(
            s, m.end(), b, result=True, licensed=True)
    # Gerund subject and a finite verb. Avoid intervening infinitives and lists.
    first = _en_head(s, a, b, gerund=True)
    if first:
        for verb in _EN_WORD.finditer(s, first[1], min(b, first[1]+60)):
            between = s[first[1]:verb.start()]
            if _EN_SUFFIX.search(between) or re.search(r'\b(?:to|in|for|by)\b|,', between, re.I):
                break
            if not between.strip() or _EN_STOP.fullmatch(verb[0]):
                continue
            if verb[0].lower().endswith('s') and (frames._CHANGE['en'].fullmatch(verb[0]) or (
                    re.match(r'\s+(?:a|an|the|your|each|all|every)\b', s[verb.end():b], re.I))):
                yield 'effect', first, verb.span()
                break


_ZH_PLAYER = re.compile(r'(?:你们?|您|玩家们?)(?!的)')
_ZH_MOD = re.compile(
    r'(?:(?:还|也|则|只|并|再)?(?:将会|即可|就可以|就会|可以|可能|能够|就能|便能|得以|需要|'
    r'必须|必须要|便可|可以选择|将|会|可|需|能)|逐步|逐渐|不断|成功|直接|立即|马上|立刻|'
    r'一同|共同|重新|亲自|自由地?|同时|自动|一直|随时|尽快|灵活|巧妙地?|亲手|快速|'
    r'并且|并|首先|开始|简单地|尝试|进行|还要|只要|只需|不断地|每次|每当|先|还|则|就|再){0,7}')
_ZH_STOP = re.compile(
    r'并且|把|被|的|不|没有|无法|被|没|未|无需|别|玩家|我们|敌人|对手|怪物|系统|敌军|队友|他们|'
    r'喜欢|希望|尝试|喜爱|每个|一个|一项|所有|那些|已经|角色|于是|就算|否则|那么|那就|游戏|世界|故事|其中|一个|各种|这些|所有|自己|不同|更多|大量|全新|丰富|能力|这个|这是|'
    r'任何|甚至|如同|如何|非常|具有|例如|包括|为了|通过|通過|一旦|只有|与|和|或|是|让|从|向|以|在|当')
_ZH_SLOT = re.compile(r'[\u3400-\u9fff]{2}')
_ZH_GOAL = re.compile(
    r'为了|為了|以便|以此|用来|用來|用以|旨在|从而|(?<![传带归原未本将下起回进迎越])来(?!到|自|临|袭|的|了|看|回|说|得|不及)|'
    r'(?<![可足得是难所加])以(?!及|前|后|往|来|上|下|外|内|为|至|免于|此)')
_ZH_BY = re.compile(r'通过|通過|借由|藉由')
_ZH_IF = re.compile(r'当你|当玩家|一旦|若你|如果|每当|只要|每次')
_ZH_THEN = re.compile(r'(?:之后|以后|过后|后|时)(?=[，,]|你|您|玩家|即可|将|就|会|便|则)')
_ZH_EFFECT = re.compile(
    r'(?:(?:你们?|玩家们?|您)?(?:将会|即可|便可|就会|就能|就可以|便能|才能|则会|将能|可以让)|'
    r'并使|使得|导致|带来|从而|让你|令你|使你|(?<![不无机有社协都学])会(?!议|员|社|了))')
_ZH_WORLD = re.compile(
    r'(?:你[的们]?|玩家的)?[^，,。；、：!?！？#\s]{1,10}?(?:将会|就会|也会|便会|会|将|就能|便可|可以|即可|则会|才能|自动)')


def _zh_head(s, a, b, *, slot=False, result=False):
    """Use explicit actor / capability / connector slots for unlisted predicates.

    Never extend a span with a noun to improve an overlap. Two Han characters
    are a hypothesis for an unlisted head; single characters need lexical support.
    """
    a = _start(s, a, b)
    if a >= b:
        return None
    player = _ZH_PLAYER.match(s, a, b)
    if player:
        slot = True
        a = player.end()
    pos = _first_at(_ZH_MOD, s, a, b)
    if result and not player and pos == a:
        world = _ZH_WORLD.match(s, pos, b)
        if world:
            pos = _first_at(_ZH_MOD, s, world.end(), b)
            slot = True
        else:
            change = frames._CHANGE['zh'].search(s, a, min(b, a+10))
            if change and not re.search(r'[,，、]', s[a:change.start()]):
                return change.span()
    if pos >= b:
        return None
    # Skip preposed instrument / location phrases only when a later predicate is anchored.
    if s[pos] in '在与和把将从向對对':
        head = _match(frames._ACTION['zh'], s, pos+1, min(b, pos+18))
        if head and not re.search(r'[，,、]', s[pos:head[0]]):
            return head
    if _ZH_STOP.match(s, pos, b):
        return None
    known_head = frames._ACTION['zh'].match(s, pos, b)
    if known_head:
        return known_head.span()
    # Frequent single-character transitives before an object. Do not
    # silently include the first character of the object in the action.
    if s[pos] in '买卖捡砍撬踢拔喝吃扔扛挖爬推拉摇敲按踩' and pos+1 < b and (
            s[pos+1] in '下一二三四五六七八九十这那你的石木铁水酒药花树矿草金道肉粮武' or
            s[pos+1].isdigit()):
        return pos, pos+1
    if slot or pos > a:
        verb = _ZH_SLOT.match(s, pos, b)
        if verb and verb[0][-1] not in '了的地得和或且与而' and not s.startswith('的', verb.end()):
            return verb.span()
    return None


def _zh_source(s, a, b, *, slot=False):
    a = _start(s, a, b)
    if a >= b:
        return None
    person = _ZH_PLAYER.search(s, a, b)
    if person and not s[a:person.start()].endswith(('使', '令', '让', '为', '给')):
        a = person.start()
    return _zh_head(s, a, b, slot=slot)


def _chinese(s, a, b):
    for m in _ZH_GOAL.finditer(s, a, b):
        lo = _last_break(s, a, m.start())
        if m[0] in ('为了', '為了') and not s[lo:m.start()].strip():
            mid = _split(s, m.end(), b)
            yield 'purpose', _zh_source(s, mid+1, b, slot=True), _zh_head(s, m.end(), mid, slot=True)
            continue
        if m[0] == '从而':
            continue
        pos = m.start()
        while pos > a and s[pos-1] in '，, ':
            pos -= 1
        lo = _last_break(s, a, pos)
        by = _ZH_BY.search(s, lo, pos)
        if by:
            lo = by.end()
        src = _zh_source(s, lo, pos, slot=bool(by) or len(s[lo:pos]) >= 4)
        yield 'purpose', src, _zh_head(s, m.end(), b, slot=True)
    for m in _ZH_BY.finditer(s, a, b):
        mid = _split(s, m.end(), b)
        end = mid
        right = min(b, _split(s, mid+1, b)) if mid < b else b
        link = _ZH_GOAL.search(s, m.end(), right) or _ZH_EFFECT.search(s, m.end(), right)
        if link:
            end, dest = min(mid, link.start()), link.end()
        else:
            target = _match(frames._CHANGE['zh'], s, m.end()+3, mid)
            if target:
                end = dest = target[0]
            elif mid < b:
                dest = mid+1
            else:
                continue
        yield 'means', _zh_source(s, m.end(), end, slot=True), _zh_head(s, dest, right, slot=True)
    # Instrument constructions can have an implicit purpose without a linking word.
    for m in re.compile(r'使用|利用|运用|借助').finditer(s, a, b):
        lo = _last_break(s, a, m.start())
        if re.search('敌人|怪物|对手|系统|无法|不|没有|被', s[lo:m.start()]):
            continue
        mid = _split(s, m.end(), b)
        target = _match(frames._ACTION['zh'], s, m.end()+2, mid)
        if target and (target[1] < mid and s[target[1]] == '的' or s[target[0]-1] in '的和或与'):
            continue
        if target:
            yield 'means', m.span(), target
    for m in _ZH_IF.finditer(s, a, b):
        mid = _split(s, m.end(), b)
        link = _ZH_EFFECT.search(s, m.end(), mid)
        if link:
            mid, dest = link.start(), link.end()
        elif mid < b:
            dest = mid+1
        else:
            continue
        yield 'condition', _zh_source(s, m.end(), mid, slot=True), _zh_head(s, dest, b, result=True, slot=True)
    for m in _ZH_THEN.finditer(s, a, b):
        lo = _last_break(s, a, m.start())
        link = _ZH_IF.search(s, lo, m.start())
        src = _zh_source(s, link.end() if link else lo, m.start(), slot=True)
        yield 'condition', src, _zh_head(s, m.end(), b, result=True, slot=True)
    for m in _ZH_EFFECT.finditer(s, a, b):
        end = m.start()
        while end > a and s[end-1] in '，, ':
            end -= 1
        lo = _last_break(s, a, end)
        if end-lo < 3:
            continue
        src = _zh_source(s, lo, end)
        dst = _zh_head(s, m.end(), b, slot=True)
        if dst and m[0] == '会' and not frames._CHANGE['zh'].fullmatch(s[slice(*dst)]):
            continue
        yield 'effect', src, dst


def _weak(text, lang, pattern, claim, scope, source_known, target_known):
    a, b = scope
    _, src, dst = claim
    segment = text[a:b]
    prefix = text[a:src[0]]
    gap = text[min(src[1], dst[1]):max(src[0], dst[0])]
    # A plausible token pair alone does not establish who acted or what changed.
    if lang == 'en':
        return bool(re.search(r"\b(?:guests?|characters?|npcs?|they|foes?|enemies|he|she|story|game) "
                              r"(?:can |will |must |to )?\w+.*$", prefix, re.I)
                    and not _EN_PLAYER.search(prefix) or
                    re.search(r'\b(?:if (?:I|he|she|it|they)|find that|story of)\b', segment, re.I)
                    or re.search(r'\b(?:so (?!you\b|that\b)|because|where|that|who)\b', gap, re.I))
    person = bool(_ZH_PLAYER.search(prefix))
    if re.search('他们|它们|她们|主角|企图|试图|喜欢|想要|如果您喜欢|愿望单|开发者|不够', segment):
        return True
    if not source_known and (re.match(r'(?:一|每|各|多|某|任)[个名种项位次只座]', text[src[0]:]) or
                             text[src[0]:src[1]] in ('敌方', '剧情', '关卡', '任务')):
        return True
    if pattern == 'condition':
        if not person and not source_known:
            return True
        if not re.search('将|会|就|即可|可以|自动|逐渐|能够|便能|便可|才能|触发|变得', gap) and not (
                target_known and frames._CHANGE['zh'].fullmatch(text[slice(*dst)])):
            return True
    if pattern == 'means':
        if not source_known and not re.search('来|以便|才能|得以|通过|通過', gap):
            return True
        if not target_known and not re.search('为了|来|以便|以此|用来', gap):
            return True
        if re.search('[，,。]', gap) and not re.search('来|以便', gap):
            return True
    if pattern == 'purpose':
        if not person and not source_known and not re.search('通过|通過|借由', prefix):
            return True
        if re.search('过来|下来|上来|进来|出来|带来|用来|的方式来', gap) and not source_known:
            return True
    if pattern == 'effect' and not person and (not source_known or text[a:src[0]].endswith('的')):
        return True
    if pattern == 'purpose' and re.search('并(?!且)|然后', gap):
        return True
    return bool(re.search(r'[一二三四五六七八九十\d]+(?:天|年|月|周|小时)后', segment))


def candidates(text, lang):
    """Return all proposed pairs, including local counterevidence, deduplicated by exact edge."""
    local_scope._check(text, lang)
    masked = frames.lex.facts.MASK(text)
    extract = _english if lang == 'en' else _chinese
    seen = set()
    result = []
    for start, clause in frames.lex._clause(masked):
        for pattern, source, target in extract(masked, start, start+len(clause)):
            if not source or not target or not (source[1] <= target[0] or target[1] <= source[0]):
                continue
            kind = 'G' if pattern in ('purpose', 'means') else 'R'
            key = kind, source, target
            if key in seen:
                continue
            seen.add(key)
            claim = [kind, list(source), list(target)]
            state = local_scope.judge(masked, lang, claim)
            source_known, target_known = (known(masked[slice(*pair)], lang) for pair in (source, target))
            if state['status'] == 'allow' and _weak(masked, lang, pattern, claim, state['scope'],
                                                    source_known, target_known):
                state.update(status='uncertain', reasons=['weak_context'])
            result.append(dict(claim=claim, pattern=pattern, source_known=source_known,
                               target_known=target_known, **state))
    return result
