"""Replay puzzle objectives and the unchanged majority control on public examples."""
import argparse
from collections import Counter
import hashlib
import json
import sys

if __package__:
    from . import puzzle_objectives as model, puzzle_sample as sample
else:
    import puzzle_objectives as model
    import puzzle_sample as sample


core = sample.core
POLICIES = ('full', 'objective', 'majority', 'combined')
PRIMARY = {'narrative': 'objective', 'majority': 'majority'}
LOCALES = sample.FIXTURE.with_name('classification-puzzle-locales.json')
DEVELOPMENT = sample.FIXTURE.with_name('classification-puzzle-development.json')


def development():
    """Only add objective records to P3-8.9. Never expose a way to replace its ratings."""
    _, _, old, source = sample.previous.sample.prepare()
    raw = DEVELOPMENT.read_bytes().replace(b'\r\n', b'\n')
    extra = json.loads(raw, object_pairs_hook=core.calibration.unique_object)
    if (not isinstance(extra, dict) or set(extra) != {'source_sha256', 'records'}
            or extra['source_sha256'] != source['fixture_sha256'] or not isinstance(extra['records'], list)):
        raise ValueError('Invalid development supplement')
    rows = []
    for row, record in zip((r for r in old if r['state'] == 'available'), extra['records'], strict=True):
        if (not isinstance(record, list) or len(record) != 2
                or not sample.actions._valid_id(record[0]) or record[0] != row['appid']):
            raise ValueError('Invalid development order')
        model.validate(record[1], row['evidence'])
        rows.append(dict(row, puzzle=record[1]))
    enriched = iter(rows)
    return [next(enriched) if r['state'] == 'available' else r for r in old], hashlib.sha256(raw).hexdigest()


def explain(row):
    if row['state'] != 'available':
        return {'appid': row['appid'], 'state': row['state']}
    d = model.decide(row['genres'], row['tags'], row['hits'], row['roles'], row['evidence'], row['puzzle'])
    return {'appid': row['appid'], **d, **{k: row[k] for k in ('puzzle', 'evidence', 'roles', 'hits')}}


def scores(predictions, refs):
    by_policy = {}
    for key in POLICIES:
        labels = predictions[key]
        delta = core._paired(refs, predictions['full'], labels)
        delta['unscored'] = delta['assigned'] - delta['changed']
        correct = sum(labels[i] == value for i, value in refs.items())
        by_policy[key] = {'correct': correct, 'vs_full': delta}
    return by_policy


def evaluate(rows, *, ratings=None):
    """Freeze predictions once. Optionally compare both references on one shared set."""
    predictions = {key: {} for key in POLICIES}
    english, chinese = {}, {}
    low = disagree = 0
    examples, reasons = [], Counter()
    if not rows or len({row['appid'] for row in rows}) != len(rows):
        raise ValueError('Expected distinct examples')
    for row in rows:
        if row['state'] != 'available':
            continue
        aid = row['appid']
        d = explain(row)
        reasons[d['reason']] += 1
        for key, value in d['choices'].items():
            predictions[key][aid] = value
        ref = core.calibration._reference(row)
        if None in row['labels']:
            low += 1
        elif not ref:
            disagree += 1
        if ref:
            if ratings is None:
                english[aid] = ref
            elif aid in ratings:
                left, right = ratings[aid]
                if left and left == right:
                    english[aid], chinese[aid] = ref, left
        if len(set(d['choices'].values())) > 1 or d['reason'] == 'conflicting_objectives':
            examples.append({'appid': aid, 'reference': ref, 'choices': d['choices'], 'reason': d['reason']})
    if ratings is not None:
        # Limit assignment counts as well as scores to the shared games.
        common = {k: {i: v[i] for i in english} for k, v in predictions.items()}
        return {'with_chinese': sum(row['appid'] in ratings for row in rows),
                'paired': len(english), 'different_references': [i for i in english if english[i] != chinese[i]],
                'en': scores(common, english), 'zh': scores(common, chinese)}
    return {'selected': len(rows), 'available': len(predictions['full']), 'low': low, 'disagree': disagree,
            'scored': len(english), 'reasons': dict(reasons), 'policies': scores(predictions, english),
            'examples': examples}


def benchmark(*, appid=None, locales=False, summary=False):
    rows, meta = sample.read()
    groups = {k: [r for r in rows if r['group'] == k] for k in sample.STRATA}
    if locales:
        ids = {r['appid'] for r in rows if r.get('evidence', {}).get('zh_fields')}
        ratings, digest = sample.previous.compare_action_locales.read_ratings(LOCALES, meta['fixture_sha256'], ids)
        return {**meta, 'ratings_sha256': digest,
                'groups': {k: evaluate(g, ratings=ratings) for k, g in groups.items()}}
    old, digest = development()
    if appid is not None:
        for row in rows + old:
            if row['appid'] == appid:
                return explain(row)
        raise ValueError('AppID outside the replay sample')
    result = {**meta, 'development_sha256': digest, 'primary': PRIMARY, 'development': evaluate(old),
              'groups': {k: evaluate(g) for k, g in groups.items()}}
    if summary:
        for group in (result['development'], *result['groups'].values()):
            del group['examples']
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    view = parser.add_mutually_exclusive_group()
    view.add_argument('--explain', dest='appid', type=int, metavar='APPID', help='Show the evidence without ratings')
    view.add_argument('--locales', action='store_true', help='Score common English and Chinese references')
    view.add_argument('--summary', action='store_true', help='Omit per-game changes')
    try:
        print(json.dumps(benchmark(**vars(parser.parse_args(argv))), ensure_ascii=False, indent=2, allow_nan=False))
    except ValueError as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
