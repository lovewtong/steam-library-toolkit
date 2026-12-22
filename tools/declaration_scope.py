"""Inspect whether the genre names the game itself or modifies a subsystem."""
import re

if __package__:
    from . import character_choices as choices, role_context as context
else:
    import character_choices as choices
    import role_context as context


# A competing genre elsewhere in the clause is not enough to make RPG secondary.
_HEAD = re.compile(
    r"\b(?:an?|this|our|your|the|in|is|are|as|new|first|only|play|enjoy|experience|original)"
    r"(?: +[\w’'-]+){0,9} *$|^ *(?:[\w’'-]+ +){0,6}$"
    r"|(?:是一[款部个]|是一种|这[款部个]|作为一[款部个]|一[款部]|本作是|打造|体验)[^，,。；;！!？?]{0,36}$")
_CO_HEAD = re.compile(
    r"\b(?:mix(?:es)?|combines?|blends?|fusion|hybrid|combination)\b[^.,;!?]{0,42}\band +(?:[\w'-]+ +){0,3}$"
    r"|(?:融合|结合|混合)[^，,。；;！!？?]{1,24}(?:与|和|及)[^，,。；;！!？?]{0,10}$")
_REFERENCE = re.compile(
    r"\b(?:world|universe|style|spirit|tradition|vein|creators?|studio|developers?|makers?) of\b"
    r"|\b(?:not|no|never|isn['’]t|aren['’]t|don['’]t|unlike|without|reminiscent|inspired|lovers?|fans?|previous|earlier|tribute|compared|award)\b"
    r"|\b(?:build|create|make) (?:your |an? )?(?:own )?$|\b(?:weapons?|launcher|rockets?|ammo)\b"
    r"|并非|不是|绝非|不属于|不含|没有|(?:受|来自).{0,10}(?:经典|前作)|基于经典|习惯了|前作|灵感|借鉴|致敬|相比|获奖|最[佳好]|曾经")
_SUBSYSTEM = re.compile(
    r"^(?: *(?:games?|adventures?)? *(?:elements?|mechanics?|systems?|of the year)\b"
    r"|[ -]*(?:elements?|mechanics?|aspects?|systems?|features?|components?|style|inspired|"
    r"mode|combat|battles?|skills?|stats?|influences?|progression|twist|flavou?r|touch|fans?|maker|"
    r"tools?|editor|engine|feel|experience points|games? of the year|awards?)\b"
    r"| *(?:类|式)?(?:游戏)?的?(?:为灵感|为原型|为蓝本|元素|要素|养成|系统|职业|机制|成分|特点|特色|玩法|战斗|风格|粉丝|爱好者|启发|灵感|制作|工具|引擎|编辑器|模式|技能))")
_TAIL = re.compile(
    r"^(?:$|[.,!:;?，。！？：；、（(]| +(game|adventure|that|with|set|where|in|and|which|featuring|"
    r"combining|about|for|roguelike|roguelite|genres?)\b"
    r"| *(?:游戏|类游戏|角色扮演|之旅|中|解谜游戏|冒险游戏))")


_CONTRAST = re.compile(r'\b(?:but|however|whereas|yet)\b|但是?|然而|而是|却', re.I)
_WITH_ITEM = re.compile(r'\b(?:with|using|carrying|holding) +(?:an?|the|your) *$')


def local_context(left):
    return _CONTRAST.split(left)[-1]


def anchors(text):
    """Return only located direct frames. Preserve negation, reference and quote vetoes."""
    masked = choices.prior.spans.mask_quoted(text[:choices.prior.WINDOW]).translate(
        str.maketrans('ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'))
    result = []
    for start, clause, _ in choices.clauses(masked, choices.prior.WINDOW):
        for m in context.evidence._MENTION.finditer(clause):
            left, right = local_context(clause[:m.start()]), clause[m.end():]
            if context.evidence._NEGATIVE.search(left.casefold() + 'rpg') or _WITH_ITEM.search(left):
                continue
            # A hyphenated adjective such as rogue-like is not a comparison.
            before = re.sub(r'(?<=\w)-like +$', ' ', left[-80:])
            cue, flag = context._mention(before, right[:80])
            if (flag in ('reference', 'award', 'tool') or _REFERENCE.search(left)
                    or re.search(r"\b(?:fire|shoot|wield|launch|equip|grab|reload)\b|火箭筒|发射", left)
                    or _SUBSYSTEM.match(right) or context.evidence._WEAK.match(right)):
                continue
            if cue is None:
                continue
            if not _TAIL.match(right.rstrip()):
                continue
            head = _CO_HEAD.search(left) or _HEAD.search(left)
            if head:
                offset = start + m.start() - len(left) + head.start()
                result.append([offset, start + m.end()])
    return result


def scoped(label, frames):
    return 'C' if frames else label
