"""Optional, local UDPipe comparison. No downloads, service, account or automatic corrections."""
import argparse
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re

if __package__:
    from . import inspect_endpoints as basic, evidence_review, local_scope, evidence_metrics
else:
    import inspect_endpoints as basic
    import evidence_review
    import local_scope
    import evidence_metrics


# The weights are not distributed. Only the specific evaluated model files are accepted.
MODELS = {
    'zh': ('chinese-gsdsimp-ud-2.5-191206.udpipe', '2138c2efe2426f8a48c767ad3a35629a565e0f0fd37d13c3a007903236c6736d'),
    'en': ('english-ewt-ud-2.5-191206.udpipe', '784bd0fa85e3d831fd02a55290d0acfd05c953159dc38cc33d52e1b28add9957'),
}


@dataclass(frozen=True)
class Word:
    index: int
    lo: int
    hi: int
    pos: str
    head: int
    rel: str


def load(directory, languages):
    from ufal import udpipe

    result = {}
    for lang in sorted(languages):
        name, expected = MODELS[lang]
        path = directory / name
        with path.open('rb') as handle:
            if hashlib.file_digest(handle, 'sha256').hexdigest() != expected:
                raise ValueError('Unexpected model')
        result[lang] = udpipe.Model.load(str(path))
        if not result[lang]:
            raise ValueError('Unreadable model')
    return result


def sentences(model, text):
    """Use native token offsets, with exact surface checks. Skip unaligned tokens."""
    from ufal import udpipe

    stream = model.newTokenizer('ranges')
    if not stream:
        raise ValueError('Tokenizer unavailable')
    stream.setText(text)
    sentence, error = udpipe.Sentence(), udpipe.ProcessingError()
    while stream.nextSentence(sentence, error):
        if not model.tag(sentence, '') or not model.parse(sentence, ''):
            raise ValueError('Parser failed')
        words = []
        for token in sentence.words[1:]:
            m = re.search(r'(?:^|\|)TokenRange=(\d+):(\d+)(?:\||$)', token.misc)
            if not m:
                continue
            a, b = map(int, m.groups())
            if 0 <= a < b <= len(text) and text[a:b] == token.form:
                words.append(Word(token.id, a, b, token.upostag, token.head, token.deprel))
        yield words
    if error.occurred():
        raise ValueError('Tokenizer failed')


_MARKERS = {
    'en': re.compile(r'\b(?:(?P<goal>in order to|so as to|to|so that|so you can)|'
                     r'(?P<means>by)(?=\s+\w+ing\b)|(?P<condition>if|when|after|once|whenever|upon)|'
                     r'(?P<effect>thereby|enabl(?:es?|ing)|allow(?:s|ing)?|let(?:s|ting)?))\b', re.I),
    'zh': re.compile(r'(?P<goal>为了|为的是|为的就是|以便|以此|从而|旨在|用以|用来|借此|好让|'
                     r'若想|(?<![可得足所难])以(?!及|后|前|来|下|上|为|内|外)|(?<![带未原用回起])来(?!自|到|临|袭|的|了))|'
                     r'(?P<means>通过|通過|借由|藉由)|(?P<condition>当你|每当|只要|一旦|如果|每次|'
                     r'(?<=后)[，,]|因为|全靠|自从)|(?P<effect>使得|导致|就能|就会|便能|即可|让你|迫使|便可)'),
}
_IGNORE = re.compile(
    r"(?i:be|have|do|need|want|allow|allows|lets?|can|must|"
    r"为了|只有|通过|通過|可以|能够|需要|可能|喜欢|就能|可以|开始|让|使|得|有|会|能|要|是|就|"
    r"使得|你得|你能|你可以|尝试|想要|进行|可以让|打算|或许)")
_NONPLAYER = re.compile(
    r'\b(?:he|she|they|developer|npcs?|other players?|enemies|the game|the story)\b|'
    r'敌人|敌军|怪物|对手|他们|它们|主角|系统|其他玩家|喜欢', re.I)
_WEAK_TO = re.compile(r'\b(?:access|next|up|have|has|allow(?:s|ing)? you|able|need|ability|'
                      r'decide|want|wish|like|ways?|easy|possible|available|designed|how|choose|'
                      r'learn|chance|ready|option|try|trying|aim|used|yourself)\s*$', re.I)


def _heads(text, words, lo, hi):
    return [w for w in words if lo <= w.lo and w.hi <= hi and w.pos == 'VERB'
            and not _IGNORE.fullmatch(text[w.lo:w.hi])]


def _pick(words):
    """Prefer the predicate whose governor is outside this phrase."""
    ids = {w.index for w in words}
    return next((w for w in words if w.head not in ids), words[0] if words else None)


def _pairs(text, words, lang):
    if not words:
        return
    lo, hi = words[0].lo, words[-1].hi
    for marker in _MARKERS[lang].finditer(text, lo, hi):
        a, b = marker.span()
        if marker[0].lower() == 'to':
            token = next((w for w in words if w.lo == a), None)
            if not token or token.pos != 'PART' or _WEAK_TO.search(text[lo:a]):
                continue
        # Never cut a marker out of an unrelated word such as "未来".
        if lang == 'zh' and len(marker[0]) == 1 and any(
                w.lo < a < w.hi or w.lo < b < w.hi for w in words):
            continue
        left = _heads(text, words, lo, a)
        right = _heads(text, words, b, hi)
        mid = re.compile(r'[，,:：]').search(text, b, hi)
        first = not left or marker[0] in ('为了', '若想', '自从', '如果', '只要', '当你', '一旦')
        if first and mid and marker.lastgroup != 'effect':
            main = _pick(_heads(text, words, mid.end(), hi))
            sub = _pick(_heads(text, words, b, mid.start()))
        elif lang == 'zh' and marker.lastgroup == 'means' and len(right) >= 2:
            sub, main = right[0], _pick(right[1:])
        else:
            main = _pick(left)
            sub = right[0] if right else None
        if not main or not sub:
            continue
        if marker.lastgroup in ('condition', 'means') and marker[0] not in ('，', ','):
            main, sub = sub, main
        kind = 'G' if marker.lastgroup in ('goal', 'means') else 'R'
        if lang == 'en' and kind == 'R' and marker.lastgroup == 'condition':
            if not (re.search(r'\b(?:you|players?)\b', text[b:main.lo], re.I) or
                    text[main.lo:main.hi].lower().endswith('ing')):
                continue
        if any(w.head == main.index and w.rel.startswith('nsubj') and (
                _NONPLAYER.search(text[w.lo:w.hi]) or ':pass' in w.rel) for w in words):
            continue
        if _NONPLAYER.search(text[max(lo, main.lo-12):main.lo]):
            continue
        source, target = [main.lo, main.hi], [sub.lo, sub.hi]
        if not evidence_metrics.overlap(source, target):
            yield [kind, source, target]


def supports_endpoints(selected, verbs):
    """Require a pair of disjoint verb spans, one overlapping each endpoint."""
    if selected == ['N']:
        return False
    sources = [v for v in verbs if evidence_metrics.overlap(selected[1], v)]
    targets = [v for v in verbs if evidence_metrics.overlap(selected[2], v)]
    return any(not evidence_metrics.overlap(a, b) for a in sources for b in targets)


def probe(text, lang, previous, selected, parsed):
    """Preserve 3.26. Accept a new pair backed by two verbs or a unique parsed alternative."""
    pairs, verbs = [], []
    for words in parsed:
        verbs.extend([w.lo, w.hi] for w in _heads(text, words, 0, len(text)))
        for edge in _pairs(text, words, lang):
            if edge not in pairs and local_scope.judge(text, lang, edge)['status'] == 'allow':
                pairs.append(edge)
    supported = supports_endpoints(selected, verbs)
    if previous != ['N']:
        chosen = previous
    elif supported:
        chosen = selected
    else:
        chosen = basic.choose(['N'], [dict(claim=edge, status='allow') for edge in pairs])
    return dict(parsed_pairs=pairs, verbs=verbs, supported=supported, syntax=chosen)


def inspect(snippets, models):
    data = evidence_review.deck(snippets)
    result = basic.inspect(snippets)
    for item, row in zip(data['rows'], result['rows'], strict=True):
        lang = item['lang']
        text = basic.action_endpoints.frames.lex.facts.MASK(item['text'])
        row.update(probe(text, lang, row['previous'], row['selected'], sentences(models[lang], text)))
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--models', type=Path, required=True)
    args = parser.parse_args()
    try:
        batch = evidence_review.read(args.input)
        languages = {s['lang'] for s in evidence_review.deck(batch)['rows']}
        print(json.dumps(inspect(batch, load(args.models, languages)), indent=2, allow_nan=False))
    except (OSError, ImportError, ValueError, RecursionError):
        parser.error('Check input, optional ufal.udpipe installation and local model files')
