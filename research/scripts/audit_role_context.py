"""Audit two misleading RPG declaration contexts without changing frozen study inputs."""
import argparse
import json
from pathlib import Path
import re

if __package__:
    from . import role_evidence as evidence, role_recovery as recovery
else:
    import role_evidence as evidence
    import role_recovery as recovery


# Bind the category to the award, not to an adjacent award-winning studio.
_AWARD_BEFORE = re.compile(
    r'(?:\b(?:awards?|won|winner|nominat(?:ed|ion)|prize)\b(?: (?:of|for|as|the|in|\d{4})){0,4}'
    r'|荣获|赢得|获得|提名)[\s:"“”\x27-]*$'
)
_AWARD_AFTER = re.compile(
    r'^[\s:"“”\x27-]*(?:(?:awards?|winner|nomination|prize|of the year)\b|奖项|大奖|提名|奖)'
)
_BEST = re.compile(r'(?:\bbest(?: (?:new|indie|action|mobile|fantasy)){0,2}|最佳(?:年度|独立|动作)?)\s*$')
_BLEND = re.compile(
    r'\b(?:blend|mix|mixture|combination) of [^.!?;]{1,45}\b(?:and|with) '
    r'(?:(?:an?|fantasy|action|classic|traditional|turn-based) ){0,3}$'
    r'|(?:结合|融合|混合)了?[^。！？；]{1,30}(?:和|与|及|、)[^。！？；]{1,15}的\s*$'
)


def inspect_text(text, lang):
    """Return only codes. An award in one clause must not erase another declaration."""
    text = recovery.core.strip_urls(text)
    before = set(evidence.cues(text, lang)) & {'explicit', 'hybrid'}
    value = evidence._MENTION.sub(' rpg ', text.translate(evidence._WIDTH)).casefold()
    flags, after = set(), set()
    for part in evidence._BREAK.split(value):
        clause = evidence._NEGATIVE.split(' '.join(part.split()), maxsplit=1)[0]
        for m in reversed(list(re.finditer(r'\brpg\b', clause))):
            best = _BEST.search(clause[:m.start()])
            if best and (_AWARD_BEFORE.search(clause[:best.start()]) or _AWARD_AFTER.search(clause[m.end():])):
                flags.add('award')
                clause = clause[:m.start()] + ' ' + clause[m.end():]
        cue = evidence._genre(clause)
        if cue == 'explicit':
            mentions = [m for m in re.finditer(r'\brpg\b', clause)
                        if not evidence._REFERENCE.search(clause[max(0, m.start() - 64):m.start()])
                        and not evidence._NOT_GENRE.search(clause[m.end():m.end() + 64])]
            if mentions and all(_BLEND.search(clause[:m.start()]) for m in mentions):
                flags.add('blend')
                cue = 'hybrid'
        if cue:
            after.add(cue)
    return dict(original=sorted(before), contextual=sorted(after), flags=sorted(flags))


def audit(entry, item, params, older):
    """Compare a frozen score and its alternative with identical masked vectors."""
    texts = recovery.core.role_inference.text.prepare(entry)[1]
    if texts.keys() != {'en', 'zh'}:
        raise ValueError('Expected both language channels')
    readings = {lang: inspect_text(text, lang) for lang, text in texts.items()}

    def declarations(key):
        return [int(any(c in r[key] for r in readings.values())) for c in ('explicit', 'hybrid')]

    if item[:5] != [entry[k] for k in ('current', 'protected', 'genres', 'tags')] + [declarations('original')]:
        raise ValueError('Inputs do not match the encoded sources')
    alternative = [*item[:4], declarations('contextual'), *item[5:]]
    result = {}
    for key, observation in (('original', item), ('contextual', alternative)):
        natural = recovery.predict(recovery.unpack(observation), params, older)['views']['natural']
        result[key] = natural['scores']['paired']
    eligible = natural['eligible'] and natural['current'] != 'R'
    return dict(channels=readings, eligible=eligible, changed=item[4] != alternative[4],
                scores=result, suggestion=None)


def replay(entries, models):
    encoded = recovery.encode(entries, models)
    params, older = recovery.parameters(), recovery.previous.parameters()
    return [audit(entry, item, params, older) for entry, item in zip(entries, encoded, strict=True)]


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--models', type=Path, required=True)
    args = parser.parse_args()
    try:
        rows = replay(recovery.core.runtime.read_entry(args.input), args.models)
        print(json.dumps(rows, indent=2, allow_nan=False))
    except (OSError, ImportError, ValueError):
        parser.error('Check local models and anonymous bilingual records')
