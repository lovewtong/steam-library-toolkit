"""Two-candidate offline trial. Positive scores favor the activity over RPG."""
from math import fsum, isfinite

from steam_library_toolkit.classification.tag_preview import match_tags

if __package__:
    from . import priority_evidence as text, review_consensus as review
else:
    import priority_evidence as text
    import review_consensus as review


TEXT = ('activity', 'other_activity', 'choice', 'build_hint', 'growth', 'gear',
        'strategy', 'puzzle', 'story', 'explore', 'survive', 'brief_activity', 'brief_build')
TAG = ('order', 'gap', 'shooter')
RANK = ('lex', 'fp')
TRIALS = {'text': TEXT, 'profile': TEXT + TAG, 'models': RANK, 'combined': TEXT + TAG + RANK}
ALPHA = 10.0


def pair(tags):
    """The broad RPG tag is an experimental retrieval condition only."""
    if (not isinstance(tags, list) or len(tags) != 5
            or not all(type(i) is int and 0 < i < 2**32 for i in tags) or len(set(tags)) != 5):
        raise ValueError('Expected five distinct tag IDs')
    anchor = 4231 if 4231 in tags else 122
    hits = match_tags(tags)
    categories = {x['category'] for x in hits}
    rpg = {'RPG'} if anchor == 4231 else set()
    for k in ('A', 'S'):
        if anchor in tags and categories == rpg | {review.CATEGORIES[k]}:
            first = min(x['rank'] - 1 for x in hits if x['category'] == review.CATEGORIES[k])
            return k, tags.index(anchor) - first
    raise ValueError('Expected an action/RPG or shooter/RPG research pair')


def observations(record):
    result = text.profile(record)
    brief = {e['signal'] for e in result['evidence'] if e['part'] == 'short' and e['state'] == 'observed'}
    return {'observed': result['observed'], 'mixed': result['mixed'],
            'brief': [k for k in text.SIGNALS if k in brief]}


def features(tags, signals, ranks=None):
    partner, gap = pair(tags)
    if not isinstance(signals, dict) or set(signals) != {'observed', 'mixed', 'brief'}:
        raise ValueError('Expected text evidence only')
    for values in signals.values():
        if not isinstance(values, list) or values != [k for k in text.SIGNALS if k in values]:
            raise ValueError('Invalid or duplicate evidence')
    present = set(signals['observed'])
    if not (set(signals['mixed']) | set(signals['brief'])) <= present:
        raise ValueError('Inconsistent evidence')
    active = present - set(signals['mixed'])
    brief = set(signals['brief']) & active
    focus, other = ('action', 'shoot') if partner == 'A' else ('shoot', 'action')
    x = {key: int(key in active) for key in TEXT}
    x.update(activity=int(focus in active), other_activity=int(other in active),
             brief_activity=int(focus in brief), brief_build=int(bool({'choice', 'build_hint'} & brief)),
             order=1 if gap > 0 else -1, gap=gap / 4, shooter=int(partner == 'S'))
    if ranks is not None:
        if not isinstance(ranks, dict) or set(ranks) != set(RANK):
            raise ValueError('Expected two model rankings')
        for name, order in ranks.items():
            if not review.decode(order):
                raise ValueError('Model ranking unavailable')
            x[name] = (order.index('R') - order.index(partner)) / 7
    return partner, x


def ridge(rows, columns):
    """Fit the small positive definite normal equations, without penalizing the intercept."""
    if not rows or not columns or len(set(columns)) != len(columns) or 'bias' in columns:
        raise ValueError('Invalid training design')
    if any(type(y) is not int or y not in (-1, 1) for _, y in rows):
        raise ValueError('Expected binary preference labels')
    X = [[1.0, *(x[name] for name in columns)] for x, _ in rows]
    if not all(isfinite(v) for row in X for v in row):
        raise ValueError('Non-finite training value')
    y = [v for _, v in rows]
    vectors = list(zip(*X, strict=True))
    matrix = []
    for j, left in enumerate(vectors):
        row = [fsum(a * b for a, b in zip(left, right, strict=True)) for right in [*vectors, y]]
        if j:
            row[j] += ALPHA
        matrix.append(row)
    for i, row in enumerate(matrix):
        pivot = row[i]
        if not isfinite(pivot) or pivot <= 0:
            raise ValueError('Invalid ridge system')
        matrix[i] = [v / pivot for v in row]
        for j, target in enumerate(matrix):
            if j != i:
                multiplier = target[i]
                matrix[j] = [a - multiplier * b for a, b in zip(target, matrix[i], strict=True)]
    return dict(zip(('bias', *columns), (r[-1] for r in matrix), strict=True))


def score(x, weights):
    parts = {key: v if key == 'bias' else v * x[key] for key, v in weights.items()}
    total = fsum(parts.values())
    if not isfinite(total):
        raise ValueError('Non-finite score')
    return total, parts


def inspect(tags, signals, models, ranks=None, *, protected=False):
    """Keep a review explanation strictly separate from any change to the library."""
    if type(protected) is not bool:
        raise ValueError('Expected explicit protection state')
    partner, x = features(tags, signals, ranks)
    prior = partner if x['order'] > 0 else 'R'
    trials, scores, parts = {'order': prior}, {}, {}
    for key, columns in TRIALS.items():
        if ranks is None and key in ('models', 'combined'):
            continue
        if set(models[key]) != {'bias', *columns}:
            raise ValueError('Unexpected model coefficients')
        value, parts[key] = score(x, models[key])
        scores[key] = round(value, 10)
        trials[key] = prior if not scores[key] else (partner if scores[key] > 0 else 'R')
    if ranks is not None:
        trials.update({name: order[0] for name, order in ranks.items()})
    key = 'profile' if ranks is None else 'combined'
    priorities = {'profile': -scores['profile'] * x['order']}
    if ranks is not None:
        priorities.update(combined=-scores[key] * x['order'], uncertainty=-abs(scores[key]),
                          disagreement=sum(x[name] * x['order'] < 0 for name in RANK))
    if protected:
        priorities = {}
    return {
        'pair': [partner, 'R'], 'trials': trials, 'priority': priorities, 'scores': scores,
        'contributions': parts, 'protected': protected, 'suggestion': None,
    }
