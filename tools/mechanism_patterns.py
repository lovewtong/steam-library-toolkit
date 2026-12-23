"""Experimental open-vocabulary relation cues. Kept separate from the frozen verb lexicon."""
import re

if __package__:
    from . import mechanism_evidence as lexical
else:
    import mechanism_evidence as lexical

# Only hypothesize unknown predicates in a grammatical slot, never from a
# bag of words. Offsets are into the original sentence, including punctuation.
_EN_SUBJECT = re.compile(
    r"(?:^|[,;] *|\b(?:and|then|or|while) +)(?:(?:you|players?) +)?"
    r"(?:(?:can|may|must|will|can then|also|simply|even|only|just|need to|have to|try to) +)*"
    r"(?P<v>[a-z][a-z'-]+)\b", re.I)
_NOT_VERB = re.compile(
    r"^(?:the|in|a|an|of|or|and|you|he|she|they|i|we|your|its|each|every|one|our|their|this|these|that|"
    r"those|there|here|on|at|as|with|for|if|when|once|by|it|no|not|without|to|from|is|are|were|was|be|have|"
    r"has|can|may|must|more|like|up|down|will|while|other|new|never|different|unlike|all|only|after|before|"
    r"many|various|any|now|some|such|which|do|don't|cannot|can't|both|out|during|whether|how|then|than)$", re.I)
_ZH_SUBJECT = re.compile(r'(?:^|[,，、]|并且|随后|然后|接着|还可以|并|再|同时|以及)(?:玩家|你们?|您)?'
                         r'(?:必须|需要|能够|可以|可|能|请|要|将|来|选择去|继续|不断|先|去|在这里)*'
                         r'(?P<v>[\u4e00-\u9fff]{2})')
_ZH_BAD = re.compile(r'^(?:在|的|这|那|从|一|也|各种|每|只|当|所有|其|有|游戏|我们|使用者|如|他|它|对手|敌|怪物|'
                     r'对方|双方|友军|盟友|队友|由|与|和|不|没有|但是|或者|无法|可[以能]|通过|随着|为了|需要|你|玩家|会|可将)')
_GUARD = re.compile(r'\b(?:would|might|wish|love|trying|want|able|ability|opportunity|possible|designed|meant|'
                    r'access|chance|way|return|ready|how|easy|difficult|enough|seems?|similar|next|back|allows?) +$'
                    r'|[回起下过本前将原从得带以]$|用作$|用来$|从未|不能|无须|不需|不再|未能|并没有|并不|不让|不会', re.I)
_EDGE = {
    'en': re.compile(
        r'(?P<R>\b(?:which +|thus +|thereby +|(?:allow(?:s|ing)?|enabl(?:e|es|ing)|let(?:s|ting)?) '
        r'(?:you|players?) (?:to )?)|, *(?=[a-z]+ing\b))'
        r'|(?P<G>\b(?:in order to|so as to|so (?:that )?(?:you|players?) can|to) +)'
        r'|(?P<B>\bby +(?=[a-z]+ing\b))', re.I),
    'zh': re.compile(r'(?P<R>从而|因此|于是|使得|使(?!用)|导致|带来|让|进而|即可|便可|就能|就可以|便能|就会|才能)'
                     r'|(?P<G>以便|以此|用以|用来|是为了|为了|来(?!自|到|临|袭|说|回|了|的)|以(?=[获提保防攻抵击战达完通换赢解收建避打生对扩拯恢]))'),
}
_AFTER = {
    'en': re.compile(r" *(?:(?:you|players?) +)?(?:(?:can|will|may|then|also|even|to|better|further|quickly) +)*"
                     r"(?P<v>[a-z][a-z'-]+)\b", re.I),
    'zh': re.compile(r' *(?:玩家|你们?|您)?(?:也|还|更好地|能够|可以|能|将|可|去|继续|快速|不断|更快地)*'
                     r'(?P<v>[\u4e00-\u9fff]{2})'),
}
_SPLIT = re.compile(r'[,，:：]|\b(?:then|while|and|or)\b|然后|再去|并|随后|接着|同时|或者|以及', re.I)


def _slot(value, lang):
    return not (_NOT_VERB.fullmatch(value) if lang == 'en' else _ZH_BAD.match(value))


def _left(prefix, lang):
    rule = _EN_SUBJECT if lang == 'en' else _ZH_SUBJECT
    candidates = [m for m in rule.finditer(prefix) if _slot(m['v'], lang)]
    if not candidates:
        return None
    m = candidates[-1]
    tail = prefix[m.end('v'):]
    if len(tail) > (68 if lang == 'en' else 28) or _SPLIT.search(tail):
        return None
    if not tail.strip() and lang == 'en' and not lexical._PLAYER.search(prefix):
        return None
    return m.span('v')


def _edge(part, start, lang, marker):
    kind = marker.lastgroup
    a, b = marker.span()
    prefix = part[:a].rstrip(' ,，')
    if not prefix or _GUARD.search(prefix) or (lang == 'en' and _GUARD.search(prefix + ' ')) or lexical.facts._NEGATED.search(prefix):
        return None
    if lang == 'en' and marker.group().strip().lower() == 'which':
        if not re.match(r'(?:allows?|lets?|enables?|grants?|opens?|boosts?|increases?|unlocks?|reduces?)\b',
                        part[b:], re.I):
            return None
    source = _left(prefix, lang)
    target = _AFTER[lang].match(part, b)
    if not source or not target or not _slot(target['v'], lang):
        return None
    if lexical._OTHER.search(part[b:target.end('v')]) or lexical.facts._NEGATED.search(part[b:target.end('v')]):
        return None
    actor = lexical._actor(part, source[0])
    if not actor or lexical._OTHER.search(part[source[0]:source[1]]):
        return None
    target = target.span('v')
    direct = kind != 'B'
    edge = dict(kind='G' if not direct else kind, pattern='slot', actor=actor,
                connector=[start+a, start+b], source=[start+x for x in source],
                target=[start+x for x in target],
                object=lexical._noun(part, source[1], len(prefix), start),
                target_object=lexical._noun(part, target[1], len(part), start))
    if not direct:
        edge['source'], edge['target'] = edge['target'], edge['source']
        edge['object'], edge['target_object'] = edge['target_object'], edge['object']
    return edge


def evidence(text, lang):
    """Use the expanded sentence patterns only when the lexical pass abstains."""
    known = lexical.evidence(text, lang)
    if known:
        return known
    links = []
    for base, part in lexical._clause(lexical.facts.MASK(text)):
        if not part or lexical._NONPLAY.search(part):
            continue
        for m in _EDGE[lang].finditer(part):
            edge = _edge(part, base, lang, m)
            if edge:
                links.append(edge)
    return links
