"""Comparable predictions for full-sentence independent relation annotation."""
if __package__:
    from . import event_graph as graph, edge_metrics as metrics, edge_models as models
else:
    import event_graph as graph
    import edge_metrics as metrics
    import edge_models as models


METHODS = ('basic', 'syntax', 'graph')


def _syntax(text, syntax):
    row = graph.base.extract(text, syntax=syntax)
    edges = []
    for link in row['links']:
        x, y = (row['events'][link[k]]['span'] for k in ('left', 'right'))
        edges.append([*x, graph.KINDS[link['kind']], *y])
    return dict(pick=row['selected'], edges=edges)


def predict(text):
    result = graph.extract(text)
    votes = dict(basic=_syntax(text, False), syntax=_syntax(text, True),
                 graph=dict(pick=result['pick'], edges=result['edges']))
    return {k: metrics.validate_vote(v, len(text), prediction=True) for k, v in votes.items()}


def filtered(predictions, labels):
    """Conservative agreement check. The model cannot create or move an endpoint."""
    if set(labels) != set(models.MODELS) or any(v not in models.PROMPTS for v in labels.values()):
        raise ValueError('Missing or invalid relation probe')
    items = predictions['graph']
    return {**predictions, **{k: dict(pick=items['pick'], edges=[e for e in items['edges'] if e[2] == v])
                              for k, v in labels.items()}}


def compare(snippets, a=None, b=None, *, draws=5000):
    if __package__:
        from . import edge_review as review
    else:
        import edge_review as review
    panel = review.compare(snippets, a, b)
    deck = graph.base.evidence_review.deck(snippets)
    rows = [dict(game=i, size=len(s['text']), votes=votes, predictions=predict(s['text']))
            for i, (s, votes) in enumerate(zip(deck['rows'], panel['rows'], strict=True), 1)]
    # No game identifier is collected with a private sentence. Never silently
    # claim that each sentence is a different game.
    result = metrics.summarize(rows, METHODS, draws=draws)
    for report in result.values():
        report.pop('paired')
    return dict(digest=deck['digest'], scores=result, independence_verified=False,
                unit='sentence', production_enabled=False)
