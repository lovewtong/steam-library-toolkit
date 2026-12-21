"""Locate bilingual gameplay evidence without moving a label between languages."""
import argparse
import json
from pathlib import Path
import re

if __package__:
    from . import bilingual_inference as runtime, core_gameplay as core, gameplay_spans as spans
    from . import role_context, role_mechanics
else:
    import bilingual_inference as runtime
    import core_gameplay as core
    import gameplay_spans as spans
    import role_context
    import role_mechanics


LANGUAGES = ('en', 'zh')
WINDOW = 900
LIMIT = 3600
TOKENS = 192
MIN_SIMILARITY = .78
MIN_MARGIN = .015
LEGACY = {'character_growth': 'L', 'point_allocation': 'B',
          'quest_progress': 'Q', 'story_choice': 'Q',
          'companion_recruitment': 'P', 'equipment_upgrade': 'E'}
BROAD = dict(build='B', specialize='B', choice='Q', consequence='Q', quest='Q',
             party='P', growth='L')
_BOUNDARY = re.compile(r'[。！？!?；;\r\n]+|(?<!\d)\.(?=\s|$)')
_PLACEHOLDER = re.compile(r'\[(?:title|link)\]|https?://[^\s,;!。，；！）)\]]+', re.I)


def _clean(pair):
    if not isinstance(pair, dict) or pair.keys() != set(LANGUAGES):
        raise ValueError('Use two anonymous descriptions only')
    texts = {}
    actions = {}
    for lang, text in pair.items():
        if not isinstance(text, str) or len(text) > 50000:
            raise ValueError('Invalid text length')
        # Keep offsets relative to the caller, even across masked links and titles.
        actions[lang] = spans.mask_quoted(text)[:LIMIT]
        texts[lang] = _PLACEHOLDER.sub(lambda m: ' ' * len(m[0]), text)[:LIMIT]
    return texts, core.clean_pair(texts), actions


def _segments(text, hits=()):
    """Keep character offsets and split long sentences before embedding."""
    out = []
    start = 0
    ends = [m.end() for m in _BOUNDARY.finditer(text)] + [len(text)]
    for end in ends:
        while start < end:
            right = min(end, start + 240)
            if right < end:
                cut = max(text.rfind(c, start + 120, right) for c in ' ,，')
                if cut != -1:
                    right = cut + 1
            if (sum(c.isalnum() for c in text[start:right]) >= 5
                    or any(start <= a < b <= right for _, a, b in hits)):
                out.append((start, right))
            start = right
    return out


def _best(scores):
    rank = sorted(range(len(scores)), key=scores.__getitem__, reverse=True)
    if not rank or scores[rank[0]] < MIN_SIMILARITY:
        return None
    if len(rank) > 1 and scores[rank[0]] - scores[rank[1]] < MIN_MARGIN:
        return None
    return rank[0]


def mutual_nearest(matrix):
    """Pairs must be unambiguous in both directions. A tie never breaks by language."""
    if matrix and any(len(row) != len(matrix[0]) for row in matrix):
        raise ValueError('Expected a rectangular similarity matrix')
    if any(not -1.00001 <= value <= 1.00001 for row in matrix for value in row):
        raise ValueError('Invalid cosine')
    reverse = [_best(col) for col in zip(*matrix)]
    return [(i, j) for i, row in enumerate(matrix)
            if (j := _best(row)) is not None and reverse[j] == i]


def load_encoder(root):
    """Load the pinned E5 model once. No model files are needed for rules-only mode."""
    from tokenizers import Tokenizer

    raw = runtime.verified(root, runtime.manifest(), 'e5/tokenizer.json')
    tok = Tokenizer.from_str(raw.decode('utf-8'))
    tok.no_padding()
    tok.no_truncation()
    embed, _ = runtime.load_components(root, 'e5')

    def end_offset(text):
        offsets = tok.encode(text, add_special_tokens=False).offsets
        return offsets[TOKENS-1][1] if len(offsets) > TOKENS else len(text)

    return end_offset, embed


def align(texts, evidence, embed):
    """A semantic neighbour is a pointer for review, never a new observation."""
    ranges, vectors = {}, {}
    cache = {}
    for lang, t in texts.items():
        ranges[lang] = _segments(t, evidence[lang])
        vectors[lang] = []
        for a, b in ranges[lang]:
            part = ' '.join(t[a:b].split())
            if part not in cache:
                cache[part] = embed(part)
            vectors[lang].append(cache[part])
    matrix = [[float(u @ v) for v in vectors['zh']] for u in vectors['en']]
    result = []
    for i, j in mutual_nearest(matrix):
        offsets = {'en': ranges['en'][i], 'zh': ranges['zh'][j]}
        codes = {}
        for lang, (start, end) in offsets.items():
            codes[lang] = sorted({c for c, a, b in evidence[lang] if start <= a < b <= end})
        if codes['en'] or codes['zh']:
            result.append(dict(offsets=offsets, cosine=round(matrix[i][j], 6), codes=codes,
                               shared=sorted(set(codes['en']) & set(codes['zh']))))
    return result


def combine(legacy, broad, precise):
    """Keep the provenance of each observation. Old growth can also mean learning a skill."""
    result = {}
    for source, codes in (('legacy', legacy), ('broad', [BROAD[k] for k in broad if k in BROAD]),
                          ('span', precise)):
        for code in sorted(set(codes)):
            key = 'growth_or_equipment' if code in ('L', 'E') else code
            sources = result.setdefault(key, [])
            if source not in sources:
                sources.append(source)
    return result


def analyze(pair, encoder=None):
    texts, masked, actions = _clean(pair)
    # A legacy rule might otherwise revive text from a quoted review or a link.
    clean = {lang: core.scrub(t[:WINDOW]) for lang, t in actions.items()}
    broad = core.actions(clean)
    views = {}
    for lang, text in texts.items():
        legacy = role_mechanics.extract({k: masked[k] if k == lang else '' for k in LANGUAGES})
        prefix = actions[lang][:WINDOW]
        # Masking may hide award or reference context. It may veto a declaration,
        # but must never create one by hiding the original qualifier.
        declared = role_context.inspect_text(text[:WINDOW], lang)['contextual']
        visible = role_context.inspect_text(prefix, lang)['contextual']
        views[lang] = dict(legacy=sorted({LEGACY[c] for c in legacy if c in LEGACY}),
                           declaration=sorted(set(declared).intersection(visible)),
                           prefix=spans.extract(prefix, lang),
                           expanded=spans.extract(actions[lang], lang),
                           characters=len(text), capped=len(pair[lang]) > LIMIT)
        safe = role_mechanics.extract({k: clean[k] if k == lang else '' for k in LANGUAGES})
        views[lang]['combined'] = combine([LEGACY[c] for c in safe if c in LEGACY], broad[lang],
                                         [c for c, _, _ in views[lang]['prefix']])
        if encoder:
            end = encoder[0](text)
            views[lang].update(token_end=end, tokens=spans.extract(actions[lang][:end], lang))
    codes = {lang: {c for c, _, _ in v['expanded']} for lang, v in views.items()}
    links = None
    if encoder:
        links = align(texts, {lang: v['expanded'] for lang, v in views.items()}, encoder[1])
    return dict(channels=views, links=links, shared=sorted(codes['en'] & codes['zh']),
                en_only=sorted(codes['en'] - codes['zh']), zh_only=sorted(codes['zh'] - codes['en']),
                suggestion=None)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input', type=Path, required=True)
    p.add_argument('--models', type=Path, help='Optional pinned E5 directory for sentence pairs')
    args = p.parse_args()
    try:
        rows = runtime.read_entry(args.input)
        if not isinstance(rows, list) or not rows:
            raise ValueError('Expected a non-empty list')
        encoder = load_encoder(args.models) if args.models else None
        print(json.dumps([analyze(r, encoder) for r in rows], indent=2, allow_nan=False))
    except (OSError, ImportError, ValueError):
        p.error('Check bilingual input or verified local model files')


if __name__ == '__main__':
    main()
