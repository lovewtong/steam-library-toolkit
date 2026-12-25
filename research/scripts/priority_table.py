"""Recheck built-in table classifications on the public probe. No local overrides."""
from steam_library_toolkit.classification.overrides import BUILTIN_RULES_FILE, read_rules
from steam_library_toolkit.classification.tables import classify_library


def baseline(records, entries, categories):
    games, protected = [], set()
    for aid, (i, genres, known) in zip(records, entries, strict=True):
        if (type(i) is not int or i != aid or type(known) is not bool
                or not isinstance(genres, list) or not all(isinstance(g, str) for g in genres)):
            raise ValueError('Invalid store genres or sample order')
        games.append({'appid': i, 'genres': genres, 'app_type': 'game'})
        if known:
            protected.add(i)
    rules = read_rules(BUILTIN_RULES_FILE)
    codes = {name: key for key, name in categories.items()}
    values = {}
    for result in classify_library(games, rules):
        aid = result['appid']
        values[aid] = codes.get(result['main_category'], '-')
        if result['classification_evidence']['source'] == 'appid_override':
            protected.add(aid)
    return values, protected


def eligible(rows, current, protected, method, tie):
    """Compare a score with the current table class, which can differ from tag order."""
    if method not in ('profile', 'combined'):
        raise ValueError('Unknown table review method')
    scores = {}
    for i, row in rows.items():
        if i in protected or row['protected'] or current[i] not in row['pair']:
            continue
        sign = 1 if current[i] == row['pair'][0] else -1
        scores[i] = -sign * row['scores'][method]
    return sorted(scores, key=lambda i: (-scores[i], tie(i)))


def measure(rows, refs, current, protected, tie):
    known = {i: refs[i][0] for i in rows if refs[i][0] != '?'}
    metrics = {
        'scored': len(known), 'matched': sum(y == current[i] for i, y in known.items()),
        'protected': sum(i in protected or r['protected'] for i, r in rows.items()),
        'outside_pair': sum(current[i] not in r['pair'] for i, r in rows.items()),
    }
    for method in ('profile', 'combined'):
        queue = eligible(rows, current, protected, method, tie)
        wrong = {i for i in queue if i in known and known[i] != current[i]}
        gained = {i for i in wrong if rows[i]['trials'][method] == known[i]}
        lost = {i for i in queue if i in known and current[i] == known[i] != rows[i]['trials'][method]}
        metrics[method] = {
            'eligible': len(queue), 'mismatches': len(wrong),
            'matched_if_applied': metrics['matched'] + len(gained) - len(lost),
            'gained': len(gained), 'lost': len(lost),
            'changed_unknown': sum(current[i] != rows[i]['trials'][method] for i in queue if i not in known),
        }
        for k in (5, 10):
            top = set(queue[:k])
            metrics[method][str(k)] = {
                'reviewed': len(top), 'mismatches': len(top & wrong), 'unknown': len(top - known.keys()),
                'gained': len(top & gained), 'lost': len(top & lost),
                'random_expectation': round(len(top) * len(wrong) / len(queue), 4) if queue else None,
            }
    return metrics
