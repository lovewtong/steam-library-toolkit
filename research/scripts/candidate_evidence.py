"""Offline candidate lists for the two observed RPG tag pairs. No votes or write-back."""
if __package__:
    from . import benchmark_player_tasks as previous, tag_overlap
else:
    import benchmark_player_tasks as previous
    import tag_overlap


def collect(matches, fallback, hits, genres):
    """Keep all evidence, even when only the first three labels are displayed."""
    evidence = {}

    def add(label, item):
        sources = evidence.setdefault(label, [])
        if item not in sources:
            sources.append(item)

    for match in matches:
        add(match['category'], {'source': 'tag', 'id': match['tag_id'], 'rank': match['rank']})
    if len(evidence) != 2:
        raise ValueError('Expected two observed tag categories')
    # The fallback is a prior decision, never an additional independent vote.
    if fallback and fallback != '其他':
        add(fallback, {'source': 'fallback'})
    for hit in hits:
        add(hit['category'], {'source': 'description', 'field': hit['field'], 'term': hit['term']})
    for genre in genres:
        if genre in tag_overlap.GENRES:
            add(tag_overlap.GENRES[genre], {'source': 'genre', 'value': genre})
    ordered = list(evidence)
    return {'visible': ordered[:3], 'remaining': ordered[3:], 'evidence': evidence}


def explain(row):
    """The same allowlist as the player experiment excludes identity and ratings."""
    if row['state'] != 'available':
        return {'state': row['state']}
    prior = previous.model.decide(**{key: row[key] for key in previous.FEATURES})
    choices = collect(prior['matches'], prior['fallback'], prior['description']['hits'], row['genres'])
    return {
        'state': 'available', 'pair': prior['pair'], 'retained': prior['player']['primary'],
        'reason': prior['player']['reason'], 'fallback': prior['fallback'],
        'description_state': prior['description']['decision'], **choices,
    }


def store_features(record):
    """Extract the same identity-free fields for the baseline and review experiments."""
    fields = ('short_description', 'about_the_game', 'zh_short_description', 'zh_about_the_game')
    if not isinstance(record, dict) or set(record) - {'tags', 'genres', *fields}:
        raise ValueError('Expected store evidence fields only')
    tags, genres = record.get('tags'), record.get('genres')
    if not previous.model.prior.pair(tags):
        raise ValueError('Expected five distinct tags mapping to action/RPG or shooter/RPG')
    texts = [record.get(field, '') for field in fields]
    if (not isinstance(genres, list) or not all(isinstance(g, str) for g in genres)
            or not all(isinstance(text, str) for text in texts)):
        raise ValueError('Expected a genre list and plain text descriptions')
    source = previous.sample.prior
    return {
        'state': 'available', 'tags': tags, 'genres': genres,
        'hits': source.prior.core.descriptions.extract_hits(*texts[:2]),
        'roles': source.gameplay_roles.signals(*texts[:2]),
        'evidence': source.action_evidence.signals(*texts),
        'puzzle': source.puzzle_objectives.signals(*texts),
        'activity': source.prior.activity_evidence.signals(*texts),
        'player': previous.sample.player_tasks.signals(*texts),
    }


def from_store(record):
    """Try the experiment on local, already cleaned store fields, without an AppID."""
    return explain(store_features(record))
