"""Rebuild the six ID2-3.10 through 3.14 folds from the frozen 983-game heads."""
import hashlib
import json

if __package__:
    from . import benchmark_reliability as previous, fit_reliability as training
else:
    import benchmark_reliability as previous
    import fit_reliability as training


HISTORY = '52def1eb629f612fda9b0864d97d7b056fc38146ebbd4d5bb78f6f70101fe786'
BASE = previous.BASE
confidence = previous.old
learning = confidence.prior
gameplay = learning.old
bilingual = gameplay.prior
# The two 3.10 draws shared an evaluation. The 3.11 validation draw was separate.
SOURCES = (
    (bilingual, ('holdout', 'targeted'), ()),
    (gameplay, ('holdout',), (False,)),
    (gameplay, ('validation-holdout',), (True,)),
    (learning, ('holdout',), ()),
    (confidence, ('holdout',), ()),
    (previous, ('holdout',), ()),
)
SIZES = [111, 85, 37, 69, 169, 187]


def _draws():
    seen = set()
    panels = []
    for part in ('development', 'calibration', 'holdout'):
        for i, *_ in BASE._read(part):
            if type(i) is not int or i <= 0 or i in seen:
                raise ValueError('Invalid or repeated training game')
            seen.add(i)
    for source, parts, _ in SOURCES:
        related = {}
        for i, _, _, _, status in source._read(parts[0].replace('holdout', 'sampling')):
            if type(i) is not int or i <= 0 or i in seen:
                raise ValueError('Invalid or reused historical game')
            seen.add(i)
            if status in ('included', 'related'):
                related[i] = status == 'related'
            elif not isinstance(status, str) or not status.startswith(('en_', 'zh_')):
                raise ValueError('Unknown historical exclusion')
        panels.append(related)
    return seen, panels


def all_ids():
    """Reserve training games and every draw through 3.14, including failed and related games."""
    return _draws()[0]


def _history(name, digest):
    path = previous.model.PARAMS.with_name(f'classification-{name}-history.json')
    body = path.read_bytes().replace(b'\r\n', b'\n')
    if hashlib.sha256(body).hexdigest() != digest:
        raise ValueError(f'Unexpected {name} history')
    rows = {}
    for i, value in json.loads(body)['rows']:
        if type(i) is not int or i <= 0 or i in rows:
            raise ValueError(f'Invalid or repeated {name} history ID')
        rows[i] = value
    return rows


def _scores(evidence, first):
    # 3.10 also contains smaller and monolingual heads. Later panels add margins and cues.
    out = {'en': {}, 'zh': {}}
    for lang, model in previous.model.cal.VIEW_KEYS:
        view = evidence[lang]
        scores = view['scores'][model + '_983'] if first else view[model]['scores']
        out[lang][model] = {'scores': scores}
    return out


def historical():
    """Keep unresolved readings in their original fold. Never run a later fitted classifier."""
    if __package__:
        from . import role_model
    else:
        import role_model

    tags = _history('reliability', training.HISTORY)
    cues = _history('role', HISTORY)
    _, panels = _draws()
    folds = []
    for (source, parts, args), related in zip(SOURCES, panels, strict=True):
        rows, entries = {}, []
        for part in parts:
            for i, _, _, genres, *tail in source._read(part):
                if type(i) is not int or i in rows or i not in related or i not in cues:
                    raise ValueError('Repeated or unaligned historical game')
                observed = tail.pop(0) if source is previous else tags.pop(i, None)
                known, linked, evidence, *_ = tail
                if linked is not related[i]:
                    raise ValueError('Mismatched historical exclusion')
                previous.model.observe(genres, observed)
                role_model.channels(cues[i])
                entries.append((i, genres, known))
                rows[i] = dict(genres=genres, tags=observed, cues=cues.pop(i),
                               evidence=_scores(evidence, source is bilingual))
        if rows.keys() != related.keys():
            raise ValueError('Incomplete historical panel')
        current, protected = BASE.priority_table.baseline(rows, entries, BASE.REVIEW.CATEGORIES)
        marks = source.assess(rows, *args)
        fold = {}
        for i, row in rows.items():
            previous.model.views(row['evidence'], current[i])
            if not related[i]:
                fold[i] = dict(row, current=current[i], protected=i in protected, marks=marks[i])
        folds.append(fold)
    if tags or cues or list(map(len, folds)) != SIZES:
        raise ValueError('Unexpected historical coverage')
    return folds
