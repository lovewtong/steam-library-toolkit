"""One round of conditional secondary RPG learning with historical AI reviews only."""
import hashlib
import json

if __package__:
    from . import fit_role_model as training, role_metrics
else:
    import fit_role_model as training
    import role_metrics


BUDGET = 20
SEED = 315


def _labels(rows):
    return {i: y for i, row in rows.items()
            if (y := training.conditional_label(row['marks'])) is not None}


def _examples(rows, labels):
    return [(x['secondary'], y) for i, y in labels.items() for x in training.variants(rows[i])]


def _natural(row):
    # Four training views per game, one natural observation at query and test time.
    return next(training.variants(row))['secondary']


def _queries(scores):
    """Freeze all three queues before a single requested rating is revealed."""
    return {
        'uncertain': sorted(scores, key=lambda i: (abs(scores[i] - .5), i))[:BUDGET],
        'highest': sorted(scores, key=lambda i: (-scores[i], i))[:BUDGET],
        'hash': sorted(scores, key=lambda i: hashlib.sha256(f'{SEED}:{i}'.encode()).digest())[:BUDGET],
    }


def _trial(folds, review):
    if len(folds) != 6 or len(set().union(*folds)) != sum(map(len, folds)):
        raise ValueError('Expected six disjoint historical folds')
    initial = folds[0] | folds[1] | folds[2]
    pool = {i: r for fold in folds[3:5] for i, r in fold.items()
            if not r['protected'] and r['current'] != '-'}
    labels = _labels(initial)
    examples = _examples(initial, labels)
    baseline = training.fit_binary(examples)
    probability = training.model.side_probability
    queues = _queries({i: probability(_natural(r), baseline) for i, r in pool.items()})

    weights = {'baseline': baseline}
    results = {'baseline': dict(reviewed=0, added=0, added_positives=0)}
    for name, ids in queues.items():
        # A reviewer may abstain. Primary RPGs and unresolved readings still cost a slot.
        selected = {i: pool[i] for i in ids}
        added = review(selected)
        weights[name] = training.fit_binary(examples + _examples(selected, added))
        results[name] = dict(reviewed=len(ids), added=len(added), added_positives=sum(added.values()))

    # All weights are fixed before fold 5 is opened for evaluation.
    test = _labels(folds[5])
    pairs = [(_natural(folds[5][i]), y) for i, y in test.items()]
    for name, params in weights.items():
        stats = role_metrics.binary([(probability(x, params), y) for x, y in pairs])
        results[name].update(average_precision=stats['average_precision'], brier=stats['brier'])
    return dict(task='conditional_secondary', budget=BUDGET, seed=SEED,
                initial_n=len(labels), initial_positives=sum(labels.values()), pool_n=len(pool),
                test_n=len(test), test_positives=sum(test.values()), strategies=results)


def report():
    return dict(source='historical_ai', **_trial(training.role_history.historical(), _labels))


if __name__ == '__main__':
    print(json.dumps(report(), allow_nan=False, indent=2))
