"""Primary RPG and secondary mechanics from two anonymous, genre-masked texts."""
import hashlib
import json
import re

if __package__:
    from . import core_actions, play_contrasts, role_inference, role_model
else:
    import core_actions
    import play_contrasts
    import role_inference
    import role_model


cal = role_model.cal
runtime = role_inference.text.runtime
PARAMS = role_model.PARAMS.with_name('classification-core-model.json')
DIGEST = 'f4ab822d9c2d0a939da344698dc1a7d234af50b4a7f99c7679f8434d1ffae3c0'
AXES = ('RA', 'RS', 'RT')
ROLE = role_model.ROLE
METHODS = ('semantic', 'actions')
ACTION_KEYS = ('quest', 'party', 'build', 'growth', 'choice', *core_actions.CODES)


def parameters():
    data = PARAMS.read_bytes().replace(b'\r\n', b'\n')
    if hashlib.sha256(data).hexdigest() != DIGEST:
        raise ValueError('Unexpected core weights')
    return json.loads(data)


_URL = re.compile(r'(?:https?://|www\.)[^\s<>"“”。，、；！？（）【】]+', re.I)
_COMPOUND = re.compile(
    r'(?<![a-z])[a-z]*(?:r[._-]*p[._-]*g|role[._-]*playing)'
    r'(?:s|[._-]*(?:games?|gameplay|mechanics?|elements?|features?|systems?|inspired|maker|like|lite|style))?(?![a-z])', re.I,
)


def strip_urls(value):
    """Preserve offsets and the genre declarations outside links."""
    return _URL.sub(lambda match: ' ' * len(match[0]), value)


def _mask(value):
    # Preserve offsets, including when a URL or compound straddles the cutoff.
    value = role_model.role_evidence.strip_mentions(strip_urls(value))
    chars = list(value)
    for match in _COMPOUND.finditer(value.translate(role_model.role_evidence._WIDTH)):
        chars[match.start():match.end()] = ' ' * len(match[0])
    return ''.join(chars)


def scrub(value):
    return ' '.join(_mask(value).split())


def clean_pair(pair):
    if not isinstance(pair, dict) or pair.keys() != {'en', 'zh'}:
        raise ValueError('Anonymous English and Chinese text only')
    entry = dict(pair, current='-', protected=True, genres=[], tags=[])
    _, texts, _ = role_inference.text.prepare(entry)
    if texts.keys() != pair.keys():
        raise ValueError('Missing or short description')
    # Reuse prepare's duplicate checks on *both* full masked prose and the
    # original 900-character window. Collapse whitespace only after slicing.
    full = {k: _mask(v.replace('[title]', ' ').replace('[link]', ' ')) for k, v in pair.items()}
    _, windows, _ = role_inference.text.prepare(dict(entry, **full))
    masked = {k: ' '.join(v.split()) for k, v in windows.items()}
    if masked.keys() != pair.keys() or any(scrub(v) != v for v in masked.values()):
        raise ValueError('Insufficient distinct text after masking')
    return masked


def actions(texts):
    result = {}
    for lang in ('en', 'zh'):
        t = texts[lang]
        codes = core_actions.actions(t, lang)
        for clause in core_actions.player_clauses(t, lang):
            codes.extend(role_model.role_evidence.cues(clause, lang))
        if set(codes) - set(ACTION_KEYS):
            raise ValueError('Unexpected evidence or RPG term left in masked text')
        result[lang] = sorted(set(codes))
    return result


def encode(pairs, models):
    """Encode both real channels again. No natural scores or metadata are accepted."""
    if not isinstance(pairs, list) or not pairs:
        raise ValueError('Expected a nonempty list of anonymous pairs')
    clean = [clean_pair(pair) for pair in pairs]
    out = [dict(actions=actions(texts), views={}) for texts in clean]
    for name in ('mini', 'e5'):
        embed, project = runtime.load_components(models, name)
        axes = play_contrasts.directions(embed)
        for texts, item in zip(clean, out, strict=True):
            for lang in ('en', 'zh'):
                vector = embed(texts[lang])
                scores = project(vector)[name + '_983']
                margins = play_contrasts.project(vector, axes)
                item['views'][lang, name] = [scores, [margins[k] for k in AXES]]
        del embed, project
    return [[[item['views'][k] for k in cal.VIEW_KEYS], item['actions']] for item in out]


def unpack(features):
    views, signs = features
    if not isinstance(signs, dict) or signs.keys() != {'en', 'zh'}:
        raise ValueError('Both action channels required')
    found = set()
    for items in signs.values():
        if (not isinstance(items, list) or any(c not in ACTION_KEYS for c in items)
                or sorted(set(items)) != items):
            raise ValueError('Unexpected action evidence')
        found.update(items)
    evidence = {'en': {}, 'zh': {}}
    means = [0.] * len(AXES)
    for (lang, name), (scores, margins) in zip(cal.VIEW_KEYS, views, strict=True):
        evidence[lang][name] = dict(scores=scores)
        for j, value in zip(range(len(AXES)), margins, strict=True):
            if type(value) not in (int, float) or not -2 <= value <= 2:
                raise ValueError('Invalid cosine contrast')
            means[j] += value / len(cal.VIEW_KEYS)
    rows = role_model.base.views(evidence, '-')
    margin = rows[ROLE][0] - max(v[0] for j, v in enumerate(rows) if j != ROLE)
    basic = (1, 10 * margin, rows[ROLE][1])
    # Contrast with action, shooter and strategy controls. Collapse repeated translations.
    full = basic + tuple(10 * v for v in means) + tuple(int(c in found) for c in ACTION_KEYS)
    return evidence, found, dict(semantic=basic, actions=full)


def predict(features, weights, previous):
    evidence, found, design = unpack(features)
    signs = {lang: [c for c in items if c in role_model.SIGNS]
             for lang, items in features[1].items()}
    # Unknown original would lock the change gate. Measure the raw eight-way winner here.
    x = role_model.design('-', evidence, signs, role_model.base.observe([], []))
    baseline = cal.probabilities(x['robust'], previous['robust'])
    scores = {k: role_model.side_probability(design[k], weights[k]) for k in METHODS}
    side = role_model.side_probability(design['actions'], weights['conditional'])
    role = role_model.partition(scores['actions'], side)
    return dict(winner=role_model.base.previous._winner(baseline),
                scores=dict(baseline=baseline['R'], **scores, secondary=role['secondary'],
                            any_role=role['any_role']), actions=sorted(found), suggestion=None)


def replay(pairs, models):
    weights, previous = parameters(), role_model.parameters()
    return [predict(f, weights, previous) for f in encode(pairs, models)]


if __name__ == '__main__':
    import argparse
    from pathlib import Path

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--models', type=Path, required=True)
    parser.add_argument('--input', type=Path, required=True)
    args = parser.parse_args()
    try:
        print(json.dumps(replay(runtime.read_entry(args.input), args.models), indent=2, allow_nan=False))
    except (ImportError, ValueError, OSError):
        parser.error('Check the local models, optional runtime and anonymous input')
