"""Training cohort and class-balanced linear heads for the offline gameplay experiment.

Input order is the frozen historical order. Only sentence vectors enter the heads.
NumPy and the encoders are optional, replay uses saved logits and existing project dependencies.
"""
from collections import Counter
import random

if __package__:
    from . import benchmark_gameplay as previous
else:
    import benchmark_gameplay as previous


CLASSES = previous.BASE.CODES
PAIRS = ('DM', 'AS', 'RA', 'RS', 'RT')
HEADS = ('original', 'expanded', 'random', 'hard')


def cohort():
    """Reconstruct train labels from earlier experiments only. Calibration is always excluded."""
    base = previous.BASE
    calibration = {i for i, _, _ in base._read('calibration')}
    members = {}
    for i, label, _ in base._read('development'):
        if i in members or label not in CLASSES:
            raise ValueError('Invalid development record')
        members[i] = (label, False)
    for source, args in ((base, ()), (previous.prior, ()), (previous, (False,)), (previous, (True,))):
        rows = source.predict(*args)
        marks = source.assess(rows, *args)
        for i, row in rows.items():
            ref = marks[i]
            if row['related'] or ref[0] != ref[1] or ref[0] == '?':
                continue
            if i in members or ref[0] not in CLASSES:
                raise ValueError('Invalid historical record')
            # A non-RPG main class alone is not a safe negative for the role-playing contrasts.
            members[i] = (ref[0], ref[2:] == 'NN' and ref[0] != 'R')
    if len(members) != 1185 or members.keys() & calibration:
        raise ValueError('Unexpected training population or calibration overlap')
    return members


def encode(texts, models, *, with_evidence=False):
    """Average translations within each game. Reuse the exact same embeddings for 3.11."""
    import numpy as np

    play = previous.model
    features = {i: [] for i in texts}
    evidence = {}
    for i, item in texts.items():
        if set(item) not in ({'en'}, {'en', 'zh'}) or (with_evidence and 'zh' not in item):
            raise ValueError('Expected English or paired descriptions')
        if with_evidence:
            evidence[i] = {lang: dict(cues=play.annotate(t, lang)) for lang, t in item.items()}
    for name in play.ENCODERS:
        embed, project = previous.local.load_components(models, name)
        if with_evidence:
            axes = play.contrasts.directions(embed)
        for i, item in texts.items():
            vectors = []
            for lang, text in item.items():
                vector = embed(text)
                vectors.append(vector)
                if with_evidence:
                    evidence[i][lang][name] = dict(scores=project(vector)[name + '_983'],
                                                   margins=play.contrasts.project(vector, axes))
            features[i].extend(np.mean(vectors, axis=0, dtype=np.float64))
        del embed, project
    return np.array(list(features.values())), evidence


def normalized(x, mean):
    import numpy as np

    centered = x - mean
    lengths = np.linalg.norm(centered, axis=1, keepdims=True)
    if not np.isfinite(centered).all() or np.any(lengths <= 0):
        raise ValueError('Invalid or degenerate embedding')
    return centered / lengths


def contrasts(x, labels, clean, mode):
    """One opponent per anchor and axis. Mine only within the supplied training matrix."""
    import numpy as np

    if mode not in ('random', 'hard'):
        raise ValueError('Unknown contrast sampling mode')
    rng = random.Random(312)
    for axis in PAIRS:
        a, b = axis
        left = np.flatnonzero(labels == a)
        right = np.flatnonzero((labels == b) & (clean if a == 'R' else True))
        if not len(left) or not len(right):
            raise ValueError('Missing side of a contrast')
        for src, dst, first, second in ((left, right, a, b), (right, left, b, a)):
            if mode == 'random':
                other = dst[[rng.randrange(len(dst)) for _ in src]]
            else:
                other = dst[(x[src] @ x[dst].T).argmax(axis=1)]
            yield CLASSES.index(first), CLASSES.index(second), src, other


def fit(x, targets, mode=None):
    """Class-balanced cross-entropy plus optional opposite-class ranking loss."""
    import numpy as np

    x = np.asarray(x, dtype=np.float64)
    if (x.ndim != 2 or len(x) != len(targets) or {c for c, _ in targets} != set(CLASSES)
            or any(type(flag) is not bool or (c == 'R' and flag) for c, flag in targets)):
        raise ValueError('Invalid training data')
    mean = x.mean(axis=0)
    x = normalized(x, mean)
    labels = np.array([c for c, _ in targets])
    clean = np.array([flag for _, flag in targets])
    pairs = list(contrasts(x, labels, clean, mode)) if mode else []
    counts = Counter(labels)
    weights = np.array([1 / (len(CLASSES) * counts[c]) for c in labels])[:, None]
    truth = np.eye(len(CLASSES))[[CLASSES.index(c) for c in labels]]
    coef = np.zeros((x.shape[1], len(CLASSES)))
    for _ in range(240):
        logits = x @ coef
        exp = np.exp(logits - logits.max(axis=1, keepdims=True))
        gradient = weights * (exp / exp.sum(axis=1, keepdims=True) - truth)
        for a, b, src, dst in pairs:
            # softplus(-gap), gap = (s_a - s_b)(anchor) - (s_a - s_b)(opponent)
            delta = logits[:, a] - logits[:, b]
            gap = delta[src] - delta[dst]
            scale = 0.4 / (len(pairs) * len(src))
            deriv = -scale * np.exp(-np.logaddexp(0, gap))
            # A frequent opponent may receive several contributions in the same batch.
            update = np.bincount(src, deriv, len(x)) - np.bincount(dst, deriv, len(x))
            gradient[:, a] += update
            gradient[:, b] -= update
        coef -= 12 * (x.T @ gradient + 0.0005 * coef)
    return np.column_stack((mean, coef))


def train(features):
    """Input is keyed by training AppID. IDs are used for alignment only."""
    import numpy as np

    members = cohort()
    if features.keys() != members.keys():
        raise ValueError('Missing or unexpected training IDs')
    x = np.array([features[i] for i in members])
    y = list(members.values())
    return np.stack([fit(x[:983], y[:983]), fit(x, y), fit(x, y, 'random'), fit(x, y, 'hard')])


def scores(features, heads):
    import numpy as np

    if (features.ndim != 2 or features.shape[1] != 768 or heads.shape != (len(HEADS), 768, 9)
            or not np.isfinite(heads).all()):
        raise ValueError('Invalid vectors or heads')
    result = [{} for _ in features]
    for name, head in zip(HEADS, heads, strict=True):
        values = normalized(features, head[:, 0]) @ head[:, 1:]
        for item, row in zip(result, values, strict=True):
            item[name] = [round(float(s), 6) for s in row]
    return result
