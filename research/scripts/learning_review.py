"""Read-only gameplay classification and review reasons. No assessment file is opened."""
import hashlib
import io
import math

if __package__:
    from . import gameplay_learning as learning
else:
    import gameplay_learning as learning


PIN = '1e4446f6d18c59651d139be57e3757f9133fe2e3f4a5ca3a214ec98852253660'
MIN_GAP = 0.5
CLASSES = learning.CLASSES


def rank(logits):
    if (not isinstance(logits, list) or len(logits) != len(CLASSES) or
            any(type(v) not in (float, int) or not -1000 <= v <= 1000 or not math.isfinite(v)
                for v in logits)):
        raise ValueError('Invalid class logits')
    first, second = sorted(range(len(logits)), key=logits.__getitem__, reverse=True)[:2]
    gap = round(logits[first] - logits[second], 6)
    return dict(top=CLASSES[first] if gap else '?', runner_up=CLASSES[second], gap=gap)


def reconcile(result, ranking):
    """Keep 3.11 on disagreement. Require affirmative support for a new RPG call."""
    old = result['labels']['selective']
    if not result['eligible']:
        return result['current'], 'protected_or_unknown'
    hard = ranking['hard']
    candidate = hard['top']
    if candidate == old:
        return old, 'agreement'
    if candidate == '?' or any(ranking[k]['top'] != candidate for k in ('expanded', 'random')):
        return old, 'split_heads'
    if hard['gap'] < MIN_GAP:
        return old, 'small_gap'
    if old == 'R':
        return old, 'protect_role'
    if candidate == result['current']:
        return candidate, 'restore_table'
    votes = result['votes'].get(candidate, 0)
    if candidate == 'R' and (votes < 2 or 'R' not in result['actions']):
        return old, 'weak_role'
    if not votes:
        return old, 'no_view'
    return candidate, 'supported'


def decide(current, protected, evidence, logits):
    result = learning.previous.play_review.decide(current, protected, evidence)
    if not isinstance(logits, dict) or logits.keys() != set(learning.HEADS):
        raise ValueError('Expected all four training conditions')
    ranking = {k: rank(logits[k]) for k in learning.HEADS}
    selected, reason = reconcile(result, ranking)
    for key, row in ranking.items():
        result['labels'][key] = row['top'] if result['eligible'] and row['top'] != '?' else current
    result['labels']['screened'] = selected
    result.update(ranking=ranking, reason=reason)
    return result


def evaluate(texts, models, heads):
    """Use checked local numeric weights only. No model fetches."""
    raw = heads.read_bytes()
    if hashlib.sha256(raw).hexdigest() != PIN:
        raise ValueError('Unexpected gameplay weights')
    import numpy as np

    weights = np.load(io.BytesIO(raw), allow_pickle=False)
    x, evidence = learning.encode(texts, models, with_evidence=True)
    logits = learning.scores(x, weights)
    return {i: (evidence[i], item) for i, item in zip(texts, logits, strict=True)}


def inspect_local(entry, models, heads):
    texts = learning.previous.local.parse(entry)
    evidence, logits = evaluate({0: texts}, models, heads)[0]
    return decide(entry['current'], entry['protected'], evidence, logits)
