
"""Trace explicit links between actions. Explanations only, never inputs to decisions."""
import re

if __package__:
    from . import play_relations as facts
else:
    import play_relations as facts


# Accept only a connector immediately after the governed object. A second
# verb can be the purpose of a different action, even in the same sentence.
_CONNECTOR = re.compile(
    r'^[ \t]*[,，]?[ \t]*(?:(?P<result>allowing you to |letting you |which (?:lets|allows) you (?:to )?|'
    r'granting |unlocking |从而|让你|使你|进而|就能|即可|便能)|'
    r'(?P<goal>in order to |to |so (?:that )?you can |以便|用以|以此|来(?=解|完|打|战|通|击|增|提|抵|收|建)))', re.I)
_STOP = re.compile(r'[,，:：#]|(?:\b(?:and|then|or|when|while)\b|随后|然后|再去|并且|同时|以及)', re.I)


def trace(text, lang, events):
    """Return local links, with indices into events and half-open text spans."""
    masked = facts.MASK(text[:facts.WINDOW])
    links = []
    for start, part in facts.clauses(masked):
        local = [(i, e) for i, e in enumerate(events) if start <= e['action'][0] < start + len(part)]
        for i, row in local:
            end = row['object'][1]
            tail = part[end - start:]
            marker = _CONNECTOR.match(tail)
            if not marker:
                continue
            rest = tail[marker.end():]
            phrase = _STOP.split(rest, 1)[0].strip()
            if not phrase or len(phrase) > 96 or facts._NEGATED.search(phrase):
                continue
            if lang == 'en' and ' ' not in phrase and _STOP.search(rest):
                continue
            left = end + marker.end() + len(rest) - len(rest.lstrip())
            right = left + len(phrase)
            # Don't attach an object owned by another actor to the player.
            if facts.prior.choices._scope(phrase, lang)[0] == 'other' and not any(
                    e['action'][0] == left for _, e in local):
                continue
            targets = [j for j, e in local if e['action'][0] == left and e['object'][1] <= right]
            links.append(dict(source=i, kind=marker.lastgroup, connector=[end, end + marker.end()],
                              phrase=[left, right], targets=targets))
    return links
