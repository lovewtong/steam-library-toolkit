"""Compare simple, chained and POS-driven proposals with identical offset scoring."""
if __package__:
    from . import edge_experiment as experiment, predicate_pairs as pairs
else:
    import edge_experiment as experiment
    import predicate_pairs as pairs


RULES = (*experiment.METHODS, 'chains')
TAGGERS = ('jieba', 'ud')
PAIRS = ('pairs_jieba', 'pairs_ud')
STRUCTURE = (*RULES, *TAGGERS, *PAIRS, 'consensus')
METHODS = (*STRUCTURE, *experiment.models.MODELS)


def predict(text, tags=None):
    def vote(row):
        return experiment.metrics.validate_vote(dict(pick=row['pick'], edges=row['edges']),
                                                len(text), prediction=True)

    result = experiment.predict(text)
    result['chains'] = vote(pairs.chains.extract(text))
    if tags is None:
        return result
    if set(tags) != set(TAGGERS):
        raise ValueError('Expected both local segmentation methods')
    for name in TAGGERS:
        result[name] = vote(pairs.chains.extract(text, tags[name]))
        result['pairs_'+name] = vote(pairs.extract(text, tags[name]))
    # Agreement is a sensitivity check. Both proposals have a common
    # rule component and are not independent confirmations.
    a, b = (result[k] for k in PAIRS)
    result['consensus'] = dict(pick=a['pick'], edges=[e for e in a['edges'] if e in b['edges']])
    return result
