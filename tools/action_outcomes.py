
"""Conservative condition -> outcome probes, separate from gameplay category scores."""
import re

if __package__:
    from . import mechanism_evidence as lex
else:
    import mechanism_evidence as lex


# Require an overt condition or consequence, not the order of two verbs.
_EN_CUE = re.compile(
    r"\b(?:when(?:ever)?|each time|every time|once|if|as|after) (?:you|players?) "
    r"(?:successfully |manage to |can |have )?|\b(?:after|by|upon) (?=\w+ing\b)", re.I)
_EN_TAIL = re.compile(
    r"\b(?:which |that )?(?:allows?|lets?|enables?|allowing|letting|enabling) (?:you|players?) (?:to )?"
    r"|,? +(?:which +|thus +|thereby +|and +(?:you|players?)"
    r"(?:['’]ll| (?:will|can)) +)(?=[a-z])", re.I)
_EN_ACTION = re.compile(r"[a-z][a-z'-]+", re.I)
_EN_RESULT = re.compile(
    r"(?:you(?:['’]ll)? |players? )?(?:(?:also|will|then|can|immediately|automatically|be|now|may) +)*"
    r"(?P<v>\w+)", re.I)
_EN_BAD = re.compile(r"(?:are|is|were|would|must|do|will|can|have|has|there|your|a|an|the|not|other|all|"
                     r"to|in|get to|whether|without|for|on|it|this|with|and|or|from|each|then|only|of|you|"
                     r"as|more|at|out|our|their|new|how|able|into|when|while|by|be|don't|if|but|any)$", re.I)
_ZH_CUE = re.compile(r'(?:每当|当|一旦|如果|只要|通过|完成后|每次)(?:玩家|你们?|您)?(?:成功|亲自|已经)?')
_ZH_TAIL = re.compile(r'(?:从而|因此|使得?|让|导致|即可|便能|就可以|才能|便可|就能|将会|就会|后可|后会)'
                      r'(?:你们?|您|玩家)?(?:能够|可以|能|将)?|后[,，] *(?:你们?|您|玩家)?(?:能够|可以|能|将|会|可)?')
_ZH_RESULT = re.compile(r'(?:你们?|玩家|您)?(?:可以|可|将会|将|就会|便会|会|还能|能够|也能|能|就|便|即|有机会|自动|直接|进一步|逐渐|立即)*'
                        r'(?P<v>[\u4e00-\u9fff]{2})')
_ZH_BAD = re.compile(r'^(?:在|的|将|能|还|当|几|一|不|没|你|也|给|对|其他|该|这个|游戏|更多|每|是|可|有|我|让|'
                     r'为|从|他们|它|这|被|而|使|和|到|如|有些|都|更|来|则|后|其中|与|会|不同|无)')
_ZH_VERB = re.compile(r'达成|审问|通关|拾取|击倒|吸收|升级|穿戴|累积|击中|达到|解锁|完成|提升|掌握|建造|'
                      r'升到|经过|探索|清空|赢得|占领|突破|合成|升至|解开|征服|强化|升级|击败|购买|获得|集齐')
_ZH_CHANGE = re.compile(r'解锁|获得|得到|赢得|提高|提升|生成|带来|增加|恢复|减少|降低|变得|出现|成长|升级|'
                        r'学会|打开|触发|产生|开启|拥有|引发|加强|扩大|改变|收获|提供|增强|成为|失去|发现|'
                        r'进入|揭开|掌握|发展|消失|翻倍|获取|暴露|决定|改善|自动|重置|释放|购买')
_EN_CHANGE = re.compile(r'\b(?:gain|receive|obtain|earn|unlock|acquire|release|grow|lose|increase|decrease|'
                        r'change|grant|generate|become|boost|improve|reveal|double|provide|open|restore|'
                        r'trigger|award|reward|enable|appear|activate|reduce|give|learn|create|advance)\w*\b', re.I)
_STOP = re.compile(r"[,，;#]|\b(?:while|or|then|before|as well as|and)\b|或者|然后|随后|再去|并且", re.I)
_NON_GAME = re.compile(r"\b(?:reviews?|wishlist|feedback|friends? list|developer|trailer|soundtrack|early access|"
                       r"like|love|prefer|want|looking|enjoy|fan of)\b|愿望单|开发者|评测|喜欢|热爱|爱好者|社区|抢先体验", re.I)


def _source(text, lo, hi, lang, after_cue):
    region = text[lo:hi]
    if lang == 'en' and after_cue:
        m = _EN_ACTION.match(region)
        if m and not _EN_BAD.fullmatch(m[0]):
            return lo + m.start(), lo + m.end()
    rule = lex._ACTION[lang]
    hits = [m.span() for m in rule.finditer(region)]
    if lang == 'zh':
        hits.extend(m.span() for m in _ZH_VERB.finditer(region))
    if not hits:
        return None
    first, last = min(hits) if after_cue else max(hits)
    return lo + first, lo + last


def _target(part, start, lang, enabled):
    rest = part[start:]
    match = (_EN_RESULT if lang == 'en' else _ZH_RESULT).match(rest)
    if match and enabled and not (_EN_BAD if lang == 'en' else _ZH_BAD).match(match['v']):
        return tuple(start+x for x in match.span('v'))
    hit = (_EN_CHANGE if lang == 'en' else _ZH_CHANGE).search(rest)
    if not hit or hit.start() > (43 if lang == 'en' else 15) or _STOP.search(rest[:hit.start()]):
        return None
    return start + hit.start(), start + hit.end()


def _candidates(part, lang):
    cue, tail = (_EN_CUE, _EN_TAIL) if lang == 'en' else (_ZH_CUE, _ZH_TAIL)
    for m in cue.finditer(part):
        pivot = re.search(r'[,，] *|即可|就能|便可|就会|后可|后会|后将|才能|可以', part[m.end():])
        if pivot:
            yield m.end(), m.end() + pivot.start(), m.end() + pivot.end(), m.span(), True
    for m in tail.finditer(part):
        yield 0, len(part[:m.start()].rstrip(' ,，')), m.end(), m.span(), False


def evidence(text, lang):
    """Do not interpret an unseen outcome as proof that none exists."""
    if not isinstance(text, str) or not text.strip() or len(text) > lex.LIMIT or lang not in ('en', 'zh'):
        raise ValueError('Expected one short anonymous sentence')
    edges = []
    for base, part in lex._clause(lex.facts.MASK(text)):
        if _NON_GAME.search(part) or lex.facts._CITATION.search(part):
            continue
        for lo, hi, start, marker, after_cue in _candidates(part, lang):
            source = _source(part, lo, hi, lang, after_cue)
            enabled = bool(re.search(r"allows?|lets?|enables?|allowing|letting|enabling|即可|就能|便可|才能|使你|让你",
                                     part[marker[0]:marker[1]], re.I))
            target = _target(part, start, lang, enabled)
            if not source or not target or source[1] > target[0]:
                continue
            actor = lex._actor(part, source[0])
            if (not actor or lex.facts._NEGATED.search(part[:target[1]]) or
                    _STOP.search(part[source[1]:hi]) or lex._OTHER.search(part[start:target[0]])):
                continue
            if target[0] - source[1] > (105 if lang == 'en' else 51):
                continue
            edges.append(dict(kind='R', actor=actor, pattern='condition' if after_cue else 'consequence',
                              source=[base+x for x in source], target=[base+x for x in target],
                              connector=[base+x for x in marker]))
    # A single clause may contain both a condition and a consequence marker.
    seen, result = set(), []
    for edge in sorted(edges, key=lambda r: (r['source'][0], r['target'][0])):
        key = (tuple(edge['source']), tuple(edge['target']))
        if key not in seen:
            result.append(edge)
            seen.add(key)
    return result
