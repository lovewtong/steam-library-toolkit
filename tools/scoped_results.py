"""Post-hoc diagnostics only. Preserve the frozen result experiment and its abstentions."""
import re

if __package__:
    from . import result_frames as detector
else:
    import result_frames as detector


# A negative adjective in an outcome noun phrase need not negate the predicate.
# Keep all other uncertainty guards, including a later contradiction or exception.
_ATTRIBUTE = re.compile(r'不(?:愉快|稳定|寻常|公平|良|利|幸|必要|合理)的(?=[一-鿿])')
_CONTRAST = re.compile(r'但是|可是|然而|实际上|除非|否则|除外|例外|而非|只有|前提|仅限|其实|相反|'
                       r'\b(?:except|but|although|however|only|provided|unless|actually)\b', re.I)


def _local(part, lang):
    if _CONTRAST.search(part):
        return
    uncertain = list(detector._AMBIGUOUS.finditer(part))
    if any(m[0] != '不' or not _ATTRIBUTE.match(part, m.start()) for m in uncertain):
        return
    pauses = list(re.finditer('[，,]', part))
    # Retain both sides of a leading condition. Do not drop a qualifier, an
    # exception, a fragment of an enumeration, or the only proposed result.
    end = len(part)
    if len(pauses) == 2:
        tail = part[pauses[1].end():].strip()
        if not re.match(r'(?:你|您|玩家|游戏|系统|场景|世界|故事|比赛|剧情)|'
                        r'(?:you|players?|the game|the world|the story)\b', tail, re.I):
            return
        end = pauses[1].start()
    elif not uncertain:
        return
    frame = detector._extract(part[:end], lang)
    if not frame:
        return
    for m in uncertain:
        span = frame['target_object']
        if not span or not span[0] <= m.start() < span[1]:
            return
    return dict(frame, reason='attribute' if uncertain else 'trailing_clause')


def inspect(text, lang):
    """Return review-only hints for two narrowly scoped vetoes, never automatic votes."""
    if detector.frames(text, lang):
        return []
    hints = []
    masked = detector.lex.facts.MASK(text)
    for base_index, raw in detector.lex._clause(masked):
        if masked[base_index+len(raw):base_index+len(raw)+1] in ('?', '？'):
            continue
        if any(r.search(raw) for r in (detector.base._DENY, detector.lex._NONPLAY,
                                       detector.lex.facts._NEGATED, detector.lex.facts._CITATION)):
            continue
        offset = base_index + len(raw) - len(raw.lstrip())
        frame = _local(raw.strip(), lang)
        if frame:
            hints.append({k: [offset + x for x in v] if isinstance(v, list) else v
                          for k, v in frame.items()})
    return hints
