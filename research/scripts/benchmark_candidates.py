"""Compare coverage and size of candidate lists without changing a classification."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

if __package__:
    from . import candidate_evidence as model
else:
    import candidate_evidence as model


previous = model.previous
sample = previous.sample
PROBE = sample.PROBE.with_name('classification-candidates.json')
REVIEW = sample.PROBE.with_name('classification-candidates-review.json')
SOURCE = 'f8d7cbcaef939887b358758620f206f6a9a91f14e6e7e90562aca43e6c144bc0'
SEED = 'slt-id2-candidates-v1'
PAIRS = previous.model.prior.PAIRS


def draw():
    # Only reserve rows from the existing search windows. Never refetch or
    # replace unavailable pages. Earlier selected titles cannot reappear.
    data, digest = sample._read(sample.PROBE)
    if digest != SOURCE:
        raise ValueError('Unexpected player source')
    rows, _, _ = sample.probe()
    exclude = sample.excluded() | {r['appid'] for r in rows}
    return sample.prior.draw(data['windows'], exclude, starts=sample.WINDOWS, seed=SEED)


def probe():
    selected, audit = draw()
    data, digest = sample._read(PROBE)
    if (set(data) != {'source_sha256', 'rows'} or data['source_sha256'] != SOURCE
            or not isinstance(data['rows'], list)):
        raise ValueError('Unexpected candidate source')
    for row, expected in zip(data['rows'], selected, strict=True):
        sample.verify(row, expected)
    return data['rows'], digest, audit


def development():
    batches, _ = sample.development()
    rows, _, _ = sample.probe()
    return {**batches, 'p3814': rows}


def _prior_references():
    result = previous.benchmark()
    batches = {**result['development'], 'p3814': result['probe']}
    return {k: {ex['appid']: ex['reference'] for g in groups.values() for ex in g['examples']}
            for k, groups in batches.items()}


def frequent(predictions, refs):
    """Most frequent outside-pair reference per actual pair on earlier batches."""
    counts = {group: Counter() for group in PAIRS}
    for aid, row in predictions.items():
        label = refs[aid]
        if label and label not in row['visible'][:2]:
            counts[row['pair']][label] += 1
    return {g: min(c, key=lambda label: (-c[label], label)) for g, c in counts.items() if c}


def choices(row, control=None):
    visible = row['visible']
    pair = visible[:2]
    fallback = [row['fallback']] if row['fallback'] not in (None, '其他') else []
    genres = [label for label, entries in row['evidence'].items()
              if any(e['source'] == 'genre' for e in entries)]
    lists = {
        'retained': [row['retained']], 'pair': pair, 'pair_fallback': pair + fallback,
        'pair_genres': pair + genres, 'visible': visible, 'all': visible + row['remaining'],
    }
    if control is not None:
        extra = control[row['pair']]
        if extra in pair:
            raise ValueError('Control must be outside the pair')
        lists['matched'] = pair + [extra] if len(visible) > 2 else pair
    return {key: list(dict.fromkeys(values)) for key, values in lists.items()}


def measure(predictions, refs, control=None):
    """Count unknowns and the cost of all lists, including those without a reference."""
    available = {aid: row for aid, row in predictions.items() if row['state'] == 'available'}
    if available.keys() != refs.keys():
        raise ValueError('Unexpected reference coverage')
    options = {aid: choices(row, control) for aid, row in available.items()}
    truth = {aid: ref for aid, ref in refs.items() if ref}
    metrics = {}
    visible = {aid for aid, label in truth.items() if label in options[aid]['visible']}
    for name in next(iter(options.values()), {}):
        sizes = {aid: len(d[name]) for aid, d in options.items()}
        covered = {aid for aid, label in truth.items() if label in options[aid][name]}
        metrics[name] = {
            'covered': len(covered), 'size_all': sum(sizes.values()),
            'size_scored': sum(sizes[i] for i in truth), 'largest': max(sizes.values()),
            'only_visible': len(visible - covered), 'only_this': len(covered - visible),
        }
    return {
        'selected': len(predictions), 'available': len(available), 'scored': len(truth),
        'unknown': len(available) - len(truth), 'states': dict(Counter(r['state'] for r in predictions.values())),
        'lists': metrics,
    }


def predict(rows):
    if len({row['appid'] for row in rows}) != len(rows):
        raise ValueError('Duplicate candidate sample')
    return {row['appid']: model.explain(row) for row in rows}


def benchmark(*, appid=None, review=False):
    rows, digest, audit = probe()
    batches = development()
    old_ids = {r['appid'] for batch in batches.values() for r in batch}
    if old_ids.intersection(row['appid'] for row in rows):
        raise ValueError('Overlapping candidate samples')
    if appid is not None:
        for batch in (*batches.values(), rows):
            for row in batch:
                if row['appid'] == appid:
                    return dict(appid=appid, **model.explain(row))
        raise ValueError('AppID outside the candidate sample')
    fresh = predict(rows)
    if review:
        return [dict(appid=aid, **value) for aid, value in fresh.items()]
    predictions = {k: predict(batch) for k, batch in batches.items()}
    history = _prior_references()
    control = frequent({i: d for batch in predictions.values() for i, d in batch.items()},
                       {i: ref for batch in history.values() for i, ref in batch.items()})
    ratings, review_digest = previous.activity_sample.single_review(rows, digest, path=REVIEW)
    refs = {aid: label for aid, (label, _) in ratings.items()}
    groups = {}
    for group in PAIRS:
        subset = {r['appid']: fresh[r['appid']] for r in rows if r['group'] == group}
        groups[group] = measure(subset, {i: refs[i] for i in subset if i in refs}, control)
    return {
        'probe_sha256': digest, 'review_sha256': review_digest, 'draw': audit,
        'development': {k: measure(d, history[k]) for k, d in predictions.items()},
        'control': control, 'reference': 'single_exploratory',
        'probe': measure(fresh, refs, control), 'groups': groups,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    view = parser.add_mutually_exclusive_group()
    view.add_argument('--review', action='store_true', help='Show fresh candidate evidence without ratings')
    view.add_argument('--explain', dest='appid', type=int, metavar='APPID', help='Show a single unscored trace')
    view.add_argument('--input', type=Path, metavar='JSON', help='Explain one new store record offline')
    args = parser.parse_args(argv)
    try:
        if args.input is not None:
            record, _ = sample._read(args.input)
            result = model.from_store(record)
        else:
            result = benchmark(review=args.review, appid=args.appid)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
