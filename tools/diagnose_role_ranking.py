"""Exploratory leave-one-panel-out diagnostic for historical RPG omissions."""
import json

if __package__:
    from . import fit_reliability as training
else:
    import fit_reliability as training


def evaluate(fold, params, key):
    """Rank within the fold. Comparing probabilities from different fits would mix scales."""
    model = training.model
    candidates = []
    for i, (features, y, current, eligible) in fold.items():
        if current == 'R' or not eligible:
            continue
        probs = model.cal.probabilities(features[key], params[key])
        choice, _ = model.gate(probs, current, eligible)
        candidates.append((probs['R'], i, y == 'R', choice == 'R'))
    ranked = sorted(candidates, key=lambda x: (-x[0], x[1]))
    ranks = [n for n, (_, _, positive, _) in enumerate(ranked, 1) if positive]
    found = sum(positive and changed for _, _, positive, changed in ranked)
    false = sum(not positive and changed for _, _, positive, changed in ranked)
    return dict(n=len(ranked), positives=len(ranks), ranks=ranks, recovered=found, false_positives=false,
                recall=found / len(ranks) if ranks else None)


def report():
    # Historical folds contain agreements only. The original queue also had unresolved records.
    folds = training.historical()
    panels = []
    for j, fold in enumerate(folds):
        params = training.fit(folds[:j] + folds[j + 1:])
        panels.append({k: evaluate(fold, params, k) for k in ('refit', 'tags', 'adaptive')})
    return panels


if __name__ == '__main__':
    print(json.dumps(report(), indent=2))
