"""Local evidence guards for bilingual gameplay relations, independent of extraction.

Windows propose places to look. Always judge a relocated edge on the entire
masked snippet, so clipping a window cannot erase a question or exception.
All offsets are half-open Python string indices, including initial whitespace.
"""
import re


_END = re.compile(r'(?:[。!?！？;；#\n]|(?<!\d)\.|\.(?!\d))+')
_CONTRAST = re.compile(r'\b(?:but|yet|however|whereas)\b|(?<!不)但是?|然而|而是|不过|却', re.I)
_PART = re.compile(
    r'[,，:：]|\b(?:but|yet|however|whereas)\b|(?<!不)但是?|然而|而是|不过|却|'
    r'\b(?:and|while)\b(?=\s+(?:you|players?|if|when|after|once)\b)|'
    r'(?:并且|并|同时|然后)(?=你|您|玩家|如果|当你|只要)', re.I)
_CONDITION = re.compile(
    r'^(?:if|when(?:ever)?|after|once|upon|unless|provided|each time|every time)\b|'
    r'^(?:如果|若|当|每当|每次|只要|只有|一旦|除非)|(?:之后|以后|时|后|前)$', re.I)
_LINK = re.compile(
    r'\b(?:by|to|with|which|thereby|thus|so|will|can|when|if|after|allow\w*|unlock\w*|gain\w*)\b|'
    r'通过|为了|以便|使|让|来|会|将|可以|就能|从而|即可|解锁|获得|得到', re.I)
_SEQUENCE = re.compile(
    r'\b(?:then|next|later|while|meanwhile|or|instead|before|subsequently)\b|'
    r'然后|接着|随后|之后再|后再|并且|另外|同时|以及|或者|而非|接下来|再去', re.I)
_NEG = re.compile(
    r"\b(?:not(?!\s+(?:only|just)\b)|no(?!\s+matter\b)|never|cannot|without|neither|nor|"
    r"unable to|instead of|rather than|fail(?:s|ed)? to|prevent(?:s|ed)? from)\b|n['’]t\b|"
    r"无法|未能|没有|并非|并不|并未|不能|不会|不可(?!思议)|不用|不必|无需|不再|不是|"
    r"不允许|从未|没能|未曾|禁止|不要|不让|不曾|(?:不|没|未|别|勿)\s*$", re.I)
_MODAL = re.compile(
    r"\b(?:may|might|could|would|perhaps|possibly|potentially|sometimes|occasionally|maybe|"
    r"probably|chance|probability|randomly|unlikely|imagine|suppose|hypothetically)\b|"
    r"或许|可能|也许|偶尔|有时|有机会|说不定|有望|概率|几率|机率|未必|不一定|假设|假如|"
    r"(?:\d+(?:\.\d+)?\s*[%％])\s*(?:chance|概率|几率|机率)", re.I)
_EXCEPTION = re.compile(
    r'\b(?:unless|except|only if|provided (?:that|you)|on condition|as long as|in theory)\b|'
    r'除非|仅当|前提|例外|除外|仅限|条件是|只有|须先|理论上|但要|但需', re.I)
_WITHDRAWN = re.compile(
    r'\b(?:removed|disabled|cancelled|canceled|scrapped|deprecated|no longer|never implemented|'
    r'not (?:true|available|implemented|anymore)|doesn[’\x27]t (?:work|happen))\b|'
    r'(?:已|被|现|并|后|经|遭|将)(?:被)?(?:取消|删除|移除|废弃|禁用|撤销)|'
    r'不再(?:生效|有效|可用|适用|支持|触发)|并非如此|已失效|未实装', re.I)
_INTRO = re.compile(
    r'^(?:(?:unfortunately|sadly|regrettably|in fact|in practice|as of now|currently)\b|'
    r'很遗憾|遗憾的是|可惜的是|很可惜|目前|事实上)[,，\s]+', re.I)
_ANAPHORA = re.compile(
    r'^(?:this|that|it|these|such|the (?:mechanic|feature|rule|effect))\b|'
    r'^(?:此|这|该|上述|其)|(?:此|这|该)(?:机制|效果|功能|规则)', re.I)
_OTHER = re.compile(
    r'\b(?:npc[s]?|enemies|enemy|opponents?|bots?|boss(?:es)?|foes?|monsters?|rivals?|'
    r'companions?|the ai|teammates?)\b(?:\s+(?:will|can|also|automatically|must|has|have|to))*\s*$|'
    r'(?:敌人|敌方|敌军|对手|怪物|首领|队友|对方|电脑|友军|非玩家角色|系统|NPC|BOSS)'
    r'(?:们|也|能|可以|自动|会|将|正在|已经|先|成功|尝试|必须|直接|主动|的角色)*\s*$', re.I)
_NOT_VERB = re.compile(
    r'the|a|an|you|your|players?|by|with|and|or|to|will|can|may|must|should|be|is|are|'
    r'automatically|immediately|directly|then|if|as|when|after|before|thus|thereby|'
    r'你|您|玩家|自动|立即|直接|就能|即可|可以|能够|将会|可能|就会|通过|因此|然后|从而|为了', re.I)
_META = re.compile(
    r'\b(?:trailer|wishlist|review(?:er)?s?|inspired by|similar to|patch notes|developer)\b|'
    r'宣传片|预告片|评测|愿望单|更新日志|开发者|灵感来自|类似于|前作中', re.I)


def _check(text, lang):
    if not isinstance(text, str) or not text.strip() or len(text) > 360 or lang not in ('en', 'zh'):
        raise ValueError('Expected a non-empty masked en or zh snippet of at most 360 code points')


def _segments(text, lo, hi, rule):
    for mark in rule.finditer(text, lo, hi):
        yield lo, mark.start()
        lo = mark.end()
    yield lo, hi


def _parts(text, lo, hi):
    for a, b in _segments(text, lo, hi, _PART):
        while a < b and text[a].isspace():
            a += 1
        while a < b and text[b-1].isspace():
            b -= 1
        if a < b:
            yield a, b


def windows(text, lang):
    """Return a linear number of full sentences, local units and adjacent linked pairs."""
    _check(text, lang)
    found = set()
    for lo, hi in _segments(text, 0, len(text), _END):
        parts = list(_parts(text, lo, hi))
        if not parts:
            continue
        found.add((parts[0][0], parts[-1][1]))
        for i, (a, b) in enumerate(parts):
            if _LINK.search(text[a:b]):
                found.add((a, b))
            if i:
                x, y = parts[i-1]
                if (not _CONTRAST.search(text[y:a])
                        and (_CONDITION.search(text[x:y]) or _LINK.search(text[x:b]))):
                    found.add((x, b))
    return [[a, b] for a, b in sorted(found)]


def _tail(text, end, hi):
    # A local follow-up may retract a claim. Do not let a denial elsewhere
    # in the paragraph poison the whole snippet.
    tail = text[end:hi]
    following = _END.match(text, hi)
    if following and following.end() < len(text):
        start = following.end()
        stop = _END.search(text, start)
        next_sentence = text[start:stop.start() if stop else len(text)].strip()
        intro = _CONTRAST.match(next_sentence)
        if intro:
            next_sentence = next_sentence[intro.end():].lstrip(' ,，')
        # Only skip a short discourse marker. An arbitrary prefix could be
        # a new subject or an unrelated denial in a different clause.
        next_sentence = _INTRO.sub('', next_sentence, count=1)
        if _ANAPHORA.search(next_sentence) or _EXCEPTION.match(next_sentence):
            tail += ' ' + next_sentence
    return tail


def _decision(scope, status, *reasons):
    return dict(status=status, reasons=list(reasons), scope=list(scope))


def judge(text, lang, claim):
    """Gate one G/R proposal in its original context. 'allow' is not a truth label."""
    _check(text, lang)
    if not isinstance(claim, list) or len(claim) != 3 or claim[0] not in ('G', 'R'):
        raise ValueError('Expected one G or R relation')
    for span in claim[1:]:
        if (not isinstance(span, list) or len(span) != 2 or any(type(v) is not int for v in span)
                or not 0 <= span[0] < span[1] <= len(text) or not text[slice(*span)].strip()):
            raise ValueError('Invalid predicate position')
    left, right = sorted(claim[1:])
    if left[1] > right[0]:
        raise ValueError('Overlapping predicates')
    for lo, hi in _segments(text, 0, len(text), _END):
        if lo <= left[0] and right[1] <= hi:
            break
    else:
        return _decision([left[0], right[1]], 'block', 'cross_sentence')
    parts = list(_parts(text, lo, hi))
    # Keep the original separators between anchors. A pair that cuts through
    # a connective or punctuation token is not a coherent predicate pair.
    indices = [i for i, (a, b) in enumerate(parts) for x, y in (left, right) if a <= x and y <= b]
    if len(indices) != 2:
        return _decision([lo, hi], 'uncertain', 'coordination')
    first, last = indices
    start, end = parts[first][0], parts[last][1]
    scope = [start, end]
    local = text[start:end]
    between = text[left[1]:right[0]]
    preceding = text[parts[first-1][0]:start] if first else ''
    following = _tail(text, end, hi)
    # An unrelated retirement in the following clause does not retract this
    # edge. Require a reference back or repetition of the effect predicate.
    suffix = _CONTRAST.sub(' ', following, count=1).strip(' ,，')
    refers_back = (_ANAPHORA.search(suffix)
                   or text[slice(*claim[2])].casefold() in suffix.casefold()
                   or re.search(r'机制|规则|功能|效果|玩法|\b(?:mechanic|feature|rule|effect)\b', suffix, re.I))
    withdrawal = _WITHDRAWN.search(suffix) if refers_back else None
    if withdrawal and (_MODAL.search(suffix) or _NEG.search(suffix[:withdrawal.start()])):
        return _decision(scope, 'uncertain', 'withdrawal_uncertain')
    if _WITHDRAWN.search(local) or withdrawal:
        return _decision(scope, 'block', 'retracted')
    if any(_NOT_VERB.fullmatch(text[a:b].strip()) for a, b in claim[1:]):
        return _decision(scope, 'block', 'non_predicate')
    source_start = parts[first if claim[1] == left else last][0]
    source_prefix = text[source_start:claim[1][0]]
    passive = (re.search(r'\b(?:you|players?)\s+(?:are|were|get|got)\s+$', source_prefix, re.I)
               and text[slice(*claim[1])].lower().endswith('ed'))
    if _OTHER.search(source_prefix) or source_prefix.endswith('被') or passive:
        return _decision(scope, 'block', 'non_player')
    if (_NEG.search(text[start:left[0]]) or _NEG.search(between)
            or any(_NEG.match(text[slice(*span)]) for span in claim[1:])):
        return _decision(scope, 'block', 'negated')
    flags = []
    marks = _END.match(text, hi)
    if marks and re.search(r'[?？]', marks[0]):
        flags.append('question')
    if (_MODAL.search(local) or re.match(r'^[,， ]*(?:也许|或许|可能|perhaps|possibly|maybe)[,， ]*$',
                                        preceding, re.I)):
        flags.append('modal')
    if (_EXCEPTION.search(local) or _EXCEPTION.search(following)
            or _EXCEPTION.search(preceding)
            or (_CONDITION.search(preceding.rstrip(' ,，')) and _NEG.search(preceding))):
        flags.append('exception')
    if _META.search(local) or (not _CONTRAST.search(preceding) and _META.search(preceding)):
        flags.append('attribution')
    if (last > first + 1 or _CONTRAST.search(between) or _SEQUENCE.search(between)
            or re.search(r'\band\s+(?:you|players?)\b', between, re.I)
            or (re.search(r'\band\b|并|和', between, re.I)
                and not _LINK.search(between) and not _CONDITION.search(local))):
        flags.append('coordination')
    return _decision(scope, 'uncertain', *flags) if flags else _decision(scope, 'allow', 'clear')
