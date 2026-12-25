"""Review bilingual RPG declarations in context, separately from the frozen scores."""
import re

if __package__:
    from . import core_gameplay, role_evidence as evidence
else:
    import core_gameplay
    import role_evidence as evidence


FLAGS = ('award', 'blend', 'reference', 'tool')
# Require award language near the category. "Play the best RPG" is still a claim.
_BEST = re.compile(r'\bbest(?: (?:new|indie|action|mobile|fantasy)){0,2}$|最佳(?:年度|独立|动作)?$')
_AWARD = re.compile(
    r'\b(?:awards?|awarded|won|winner|nominat(?:ed|ion)|nominee|prize)\b(?: (?:of|for|as|the|in|\d{4})){0,4}$'
    r'|(?:荣获|赢得|获得|斩获|获奖|提名|入围)(?:\d{4}年?|年度)?$'
)
_PRIZE = re.compile(
    r'^(?:(?:awards?(?!-winning)|winner|nomination|nominee|prize(?! money)|of the year)\b|奖项|大奖|提名|奖|称号)'
)
_TOOL = re.compile(
    r'^[ -]*(?:maker|engine|editor|builder|creation (?:tool|kit|software)|toolkit)\b'
    r'|^ *的?(?:(?:制作|製作)(?!人|团队)|引擎|编辑器|创作工具|开发工具|开发套件)'
)
_REFERENCE = re.compile(
    r'\b(?:(?:developers?|creators?|makers?|authors?|studio|team) (?:of|behind)'
    r'|previous|prior|earlier|(?:our|their|his|her|my) last|compared (?:with|to)|inspiration from|tribute to)\b'
    r'(?: [\w-]+){0,4} $'
    r'|(?:前作|上一?(?:部|款|作)|曾经?(?:开发|打造|制作)|灵感源[于自]|对比|相比|比起)[^,]{0,14}$'
)
_ATTRIBUTION = re.compile(
    r'^ *(?:的)?(?:制作团队|开发团队|创作团队|原班人马|开发商|制作人|相比|相似|不同|为灵感)'
)
# Recognise either order. The other half can contain modifiers, as in
# "a blend of racing and classic fantasy RPG" or "combines RPG with racing".
_MIX = re.compile(
    r'\b(?:(?:blend|mix|mixture|combination|fusion|hybrid) of|blend(?:s|ing)?'
    r'|mix(?:es|ing)?|combin(?:es?|ing)|fuses?) '
    r'(?:[^,]{1,48}\b(?:and|with) (?:[\w-]+ ){0,3}rpg\b|(?:[\w-]+ ){0,3}rpg (?:and|with)\b)'
    r'|\brpg (?:mixed|blended|combined|fused) with\b'
    r'|(?:结合|融合|混合)了?(?:[^,]{1,30}(?:与|和|及|、)[^,]{0,15}rpg\b|[^,]{0,8}rpg *(?:与|和|及|、))'
    r'|(?:rpg *(?:与|和|及|、)[^,]{1,20}|(?:与|和|及|、) *rpg *)(?:相?结合|相?融合|混合)'
)
_NEW_SUBJECT = re.compile(
    r'\b(?:comes?|brings?|presents?|introduces?|this game is|it is|our new)\b|本作|新作|推出|带来|呈现'
)
_PUNCT = ' :“”"‘’\x27-「」『』《》'


def _mention(left, right):
    """Resolve one canonical mention without borrowing a neighbouring mention's context."""
    left = _NEW_SUBJECT.split(left)[-1]
    before, after = left.rstrip(_PUNCT), right.lstrip(_PUNCT)
    best = _BEST.search(before)
    if _PRIZE.search(after) or (best and (
            _AWARD.search(before[:best.start()].rstrip(_PUNCT))
            or re.match(r"(?:at|in|of|for) (?:[\w'-]+ ){0,4}(?:awards?|prize)\b(?!-winning| money)", after))):
        return None, 'award'
    if _TOOL.search(right):
        return None, 'tool'
    if (evidence._REFERENCE.search(left) or evidence._NOT_GENRE.search(right)
            or _REFERENCE.search(left) or _ATTRIBUTION.search(right)):
        return None, 'reference'
    local = left + 'rpg' + right.partition(' for fans of ')[0]
    if _MIX.search(local):
        return 'hybrid', 'blend'
    if evidence._WEAK.search(right) or evidence._MIX.search(local):
        return 'hybrid', None
    return 'explicit', None


# A comma may continue a list of inspirations or intended audiences.
# Keep the reference until a fresh subject takes over in that sentence.
_LIST = re.compile(r'\b(?:fans? of|inspired by|similar to|compared (?:with|to))\b|灵感来自|灵感源[于自]|致敬')
_RESET = re.compile(r'\b(?:this|we|you|our|it|play|try|discover|explore|an? new)\b|本作|我们|这款|你将|新作')
_BOUNDARY = re.compile("|".join(p.pattern for p in (_LIST, _RESET, _NEW_SUBJECT)))


def inspect_text(text, lang):
    """Return source codes only. Never retain text, identifiers or scores."""
    if not isinstance(text, str):
        raise ValueError('Expected plain text')
    text = core_gameplay.strip_urls(text)
    before = set(evidence.cues(text, lang)) & {'explicit', 'hybrid'}
    value = evidence._MENTION.sub(' rpg ', text.translate(evidence._WIDTH)).casefold()
    flags, after = set(), set()
    for part in evidence._BREAK.split(value):
        clause = evidence._NEGATIVE.split(' '.join(part.split()), maxsplit=1)[0]
        reference_list = False
        for segment in clause.split(','):
            # The canonical name has surrounding spaces except at the text boundaries.
            pieces = re.split(r'\brpg\b', segment)
            # Advance the reference scope before each mention, including the
            # trailing words that govern the next comma-separated segment.
            for index, left in enumerate(pieces):
                for boundary in _BOUNDARY.finditer(left):
                    reference_list = bool(_LIST.fullmatch(boundary[0]))
                if index + 1 == len(pieces):
                    break
                right = pieces[index + 1]
                cue, flag = _mention(left[-80:], right[:80])
                if reference_list and cue:
                    cue, flag = None, 'reference'
                if cue:
                    after.add(cue)
                if flag:
                    flags.add(flag)
    return dict(original=sorted(before), contextual=sorted(after), flags=sorted(flags))
