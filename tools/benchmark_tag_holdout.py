"""Paired replay on a fixed public Steam sample. No network, user library or title rules."""
import argparse
import hashlib
import json
from math import comb
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / 'tests' / 'fixtures'
FIXTURE = FIXTURES / 'classification-tag-holdout.json'
# Only store genres observed in the frozen fixtures. Keep free text out of the public data.
GENRES = {'Action', 'Adventure', 'Casual', 'Design & Illustration', 'Early Access', 'Free To Play', 'Indie',
          'Massively Multiplayer', 'RPG', 'Racing', 'Simulation', 'Software Training', 'Sports', 'Strategy'}
if not __package__:
    sys.path.insert(0, str(ROOT / 'src'))

from steam_library_toolkit.classification import descriptions, tag_preview
from steam_library_toolkit.classification.overrides import MAIN_TO_PRIMARY, unique_object
from steam_library_toolkit.classification.rules import genre_category

if __package__:
    from .classification_metrics import build_metrics, preview_prediction
    from .evaluate_description_preview import _changes
else:
    from classification_metrics import build_metrics, preview_prediction
    from evaluate_description_preview import _changes


def _check(condition):
    if not condition:
        raise ValueError('Invalid public holdout fixture')


def _valid_id(i):
    return type(i) is int and 0 < i <= 0xffffffff


def draw(windows, excluded):
    """Reproduce selection from the captured IDs, before filtering unavailable pages."""
    seen = set(excluded)
    selected = []
    for start in (0, 1500, 6500, 18500):
        ids = windows[str(start)]
        _check(isinstance(ids, list) and len(ids) <= 100 and all(map(_valid_id, ids)))
        ordered = sorted(set(ids) - seen, key=lambda i: hashlib.sha256(f'slt-p3-8.3-v1:{i}'.encode()).digest())
        _check(len(ordered) >= 24)
        selected.extend((start, i) for i in ordered[:24])
        seen.update(ids)
    return selected


def _verify_row(row):
    _check(_valid_id(row['appid']) and type(row['window']) is int)
    if row['state'] == 'too_few_tags':
        _check(set(row) == {'appid', 'window', 'state'})
        return
    _check(row['state'] == 'available' and set(row) == {
        'appid', 'window', 'state', 'genres', 'tags', 'hits', 'labels'})
    genres, tags, hits, labels = (row[k] for k in ('genres', 'tags', 'hits', 'labels'))
    _check(isinstance(genres, list) and genres and all(isinstance(g, str) and g in GENRES for g in genres))
    _check(isinstance(tags, list) and len(tags) == 5 and all(map(_valid_id, tags)) and len(set(tags)) == 5)
    _check(isinstance(labels, list) and len(labels) == 2 and all(
        label is None or (label in MAIN_TO_PRIMARY and label != '其他') for label in labels))
    _check(isinstance(hits, list))
    seen = set()
    for hit in hits:
        key, term = hit['field'], hit['term']
        _check(key in ('short_description', 'about_the_game') and isinstance(term, str) and len(term) <= 64)
        _check(hit in descriptions.extract_hits(**{key: term}))
        pair = key, hit['category']
        _check(pair not in seen)
        seen.add(pair)


def _predictions(genres, tags, hits, *, version=tag_preview.LEGACY_VERSION):
    """Call the real rule functions without passing identity, reviewer labels or review history."""
    current, proof = genre_category(genres)
    item = {'table': {'main_category': current, 'primary_evidence': proof},
            'picker': {'evidence': {'fields': {}}}, 'applied_override': None}
    desc = descriptions.decide(current, hits, genres=genres)
    if desc['candidate']:
        desc['picker_primary'] = MAIN_TO_PRIMARY[desc['candidate']]
    result = {'description': desc}
    for group, observation in (('tags', {'decision': 'unavailable', 'hits': []}), ('combined', desc)):
        item['description_preview'] = observation
        for width in (3, 5):
            # Truncate before matching. An unknown first tag still occupies a position.
            evidence = {'state': 'present', 'matches': tag_preview.match_tags(tags[:width])}
            result[f'{group}{width}'] = tag_preview.combine(item, evidence, version=version)
    return current, result


def exact_paired_p(improved, regressed):
    """Two-sided exact McNemar test on discordant correct/incorrect pairs."""
    total = improved + regressed
    if not total:
        return None
    tail = sum(comb(total, i) for i in range(min(improved, regressed) + 1))
    return min(1.0, (2 * tail) / 2**total)


def evaluate(rows):
    """Keep every available game in coverage, scoring only agreed, non-low labels."""
    _check(rows and tag_preview.TOP == 5)
    table, predictions, truth, seen = {}, {}, {}, set()
    low = disagree = 0
    for row in rows:
        _verify_row(row)
        aid = row['appid']
        _check(aid not in seen)
        seen.add(aid)
        if row['state'] != 'available':
            continue
        table[aid], predictions[aid] = _predictions(row['genres'], row['tags'], row['hits'])
        first, second = row['labels']
        if first is None or second is None:
            low += 1
        elif first != second:
            disagree += 1
        else:
            truth[aid] = first

    policies, outcomes = {}, {'table': table}
    for key in ('description', 'tags3', 'tags5', 'combined3', 'combined5'):
        previews = {i: result[key] for i, result in predictions.items()}
        metrics = build_metrics(truth, table, candidate=previews)['policies']
        policies['table'] = metrics['table']
        policies[key] = metrics['candidate']
        outcomes[key] = {i: preview_prediction(table[i], prediction) for i, prediction in previews.items()}

    def paired(old, new):
        return _changes((outcomes[old][i], outcomes[new][i], label) for i, label in truth.items())

    primary = paired('tags3', 'tags5')
    primary['exact_p'] = exact_paired_p(primary['improved'], primary['regressed'])
    return {'selected': len(rows), 'unavailable': len(rows) - len(table), 'available': len(table),
            'insufficient': low, 'disagree': disagree, 'scored': len(truth),
            'tags5_vs_tags3': primary, 'combined5_vs_combined3': paired('combined3', 'combined5'),
            'combined5_vs_description': paired('description', 'combined5'), 'policies': policies}


def load_fixture():
    raw = FIXTURE.read_bytes().replace(b'\r\n', b'\n')
    fixture = json.loads(raw, object_pairs_hook=unique_object)
    _check(set(fixture) == {'windows', 'rows'} and set(fixture['windows']) == {'0', '1500', '6500', '18500'})
    prior = json.loads((FIXTURES / 'classification-store-tags.json').read_bytes())
    prior_ids = {row['appid'] for row in prior}
    expected = draw(fixture['windows'], prior_ids)
    rows = fixture['rows']
    _check([(row['window'], row['appid']) for row in rows] == expected)
    return raw, fixture, prior_ids


def benchmark():
    raw, fixture, _ = load_fixture()
    return {'fixture_sha256': hashlib.sha256(raw).hexdigest(),
            'versions': [descriptions.RULE_VERSION, tag_preview.LEGACY_VERSION], **evaluate(fixture['rows'])}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--summary', action='store_true', help='Omit confusion matrices and per-class details')
    args = parser.parse_args()
    result = benchmark()
    if args.summary:
        for policy in result['policies'].values():
            for key in ('confusion', 'per_class', 'by_confidence', 'decisions'):
                policy.pop(key, None)
    print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
