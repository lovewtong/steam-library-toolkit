"""Compare observable gameplay, two-way preferences and fixed review budgets offline."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys

if __package__:
    from . import benchmark_facets as previous, build_choices, priority_model as model, priority_table
else:
    import benchmark_facets as previous
    import build_choices
    import priority_model as model
    import priority_table


DIGESTS = {
    'train': 'c5b72d40ec8b6527f558d39963da05615488517f1e72b626f9835dce3e958c53',
    'genres': '779de1cf9e177e21d939e7bb3357e9cd4d41187774f121c88343254f151b2f83',
    'probe': '4f654bf9ef8628eab4b4c9ee2000f5227654f23b41dc6e486c322ef579674e6e',
    'ratings': '9b66fd06df9d0c638dfdca624dadeca9add1193d636d7979b1430fc54686526f',
}
DIGITS = 'YN?'
QUEUES = ('shuffle', 'disagreement', 'uncertainty', 'profile', 'combined')
BUILD_STATES = ('unobserved', 'hint', 'explicit', 'mixed')


def _read(name):
    path = previous.BASE.PROBE.with_name(f'classification-priority-{name}.json')
    data, digest = previous.BASE.sample._read(path)
    if digest != DIGESTS[name]:
        raise ValueError(f'Unexpected {name} digest')
    if name == 'ratings' and data['probe_sha256'] != DIGESTS['probe']:
        raise ValueError('Wrong assessment batch')
    return data['rows']


def fit():
    """Fit only on older, in-pair, nonduplicated development examples."""
    train, seen = [], set()
    for aid, tags, signals, ranks, label in _read('train'):
        if type(aid) is not int or aid <= 0 or aid in seen or 4231 not in tags:
            raise ValueError('Invalid training identity or group')
        seen.add(aid)
        _, x = model.features(tags, signals, ranks)
        train.append((x, label))
    return {name: model.ridge(train, keys) for name, keys in model.TRIALS.items()}, seen


def records(models, train_ids):
    result = {}
    for stage, aid, group, tags, signals, ranks, source, related, extra, second in _read('probe'):
        partner, _ = model.pair(tags)
        expected = ('action' if partner == 'A' else 'shooter') + ('_rpg' if 4231 in tags else '_generic')
        if (type(aid) is not int or aid <= 0 or aid in train_ids or aid in result
                or group != expected or source not in (122, 4231) or stage not in ('first', 'second')
                or type(related) is not bool or type(extra) is not bool or second not in BUILD_STATES):
            raise ValueError('Invalid probe identity, group or phase')
        prediction = model.inspect(tags, signals, models, ranks)
        result[aid] = dict(prediction, group=group, stage=stage, source=source, related=related,
                           extra=extra, signals=signals, build_check=second)
    return result


def ratings(rows):
    labels = {}
    for aid, (i, code) in zip(rows, _read('ratings'), strict=True):
        if (type(i) is not int or i != aid or not isinstance(code, str) or len(code) != 4
                or code[0] not in (*model.review.CATEGORIES, '?') or any(v not in DIGITS for v in code[1:])):
            raise ValueError('Invalid or misaligned review')
        labels[aid] = code
    return labels


def tie(aid):
    return hashlib.sha256(f'id2-priority-tie:{aid}'.encode('ascii')).digest()


def queue(rows, method):
    """Rank without access to any reference. The hash is solely a tie breaker."""
    if method not in QUEUES:
        raise ValueError('Invalid queue method')
    values = {i: 0 if method == 'shuffle' else r['priority'][method]
              for i, r in rows.items() if not r['protected']}
    return sorted(values, key=lambda i: (-values[i], tie(i))), values


def audit_queue(rows, refs, method, budget):
    if rows.keys() != refs.keys() or type(budget) is not int or budget <= 0:
        raise ValueError('Expected aligned reviews and a positive integer budget')
    ids, scores = queue(rows, method)
    if not ids:
        raise ValueError('No eligible rows')
    size = min(len(ids), budget)
    selected = ids[:size]
    boundary = scores[selected[-1]]
    higher = [i for i in ids if scores[i] > boundary]
    tied = [i for i in ids if scores[i] == boundary]
    errors = {i for i in ids if refs[i][0] not in ('?', rows[i]['trials']['order'])}
    found = errors.intersection(selected)
    unknown = sum(refs[i][0] == '?' for i in selected)
    expected = len(errors.intersection(higher)) + (
        (size - len(higher)) * len(errors.intersection(tied)) / len(tied))
    return {
        'reviewed': size, 'mismatches': len(found), 'unknown': unknown, 'matched': size - len(found) - unknown,
        'missed': len(errors) - len(found), 'tie_count': len(tied), 'expected_with_uniform_ties': round(expected, 4),
        'random_expectation': round(size * len(errors) / len(ids), 4),
        'corrected_by_combined': sum(rows[i]['trials']['combined'] == refs[i][0] for i in found),
    }


def measure(rows, refs):
    if not rows or rows.keys() != refs.keys():
        raise ValueError('Expected a non-empty, aligned group')
    known = {i: code[0] for i, code in refs.items() if code[0] != '?'}
    outputs = {}
    for name in (*next(iter(rows.values()))['trials'], 'partner'):
        counts = Counter(matched=0, gained=0, lost=0, rpg=0, changed_unknown=0)
        for i, row in rows.items():
            old = row['trials']['order']
            new = row['pair'][0] if name == 'partner' else row['trials'][name]
            if i not in known:
                counts['changed_unknown'] += old != new
                continue
            label = known[i]
            counts['matched'] += new == label
            counts['gained'] += old != label == new
            counts['lost'] += old == label != new
            counts['rpg'] += label == 'R' == new
        outputs[name] = dict(counts)
    detection = {}
    for index, name in enumerate(('shoot', 'action', 'choice', 'explicit', 'with_hints'), 1):
        counts = Counter(tp=0, fp=0, fn=0, tn=0, unknown=0)
        for i, r in rows.items():
            label = refs[i][min(index, 3)]
            if name in ('explicit', 'with_hints'):
                fired = r['build_check'] == 'explicit' or (name == 'with_hints' and r['build_check'] == 'hint')
            else:
                fired = name in r['signals']['observed'] and name not in r['signals']['mixed']
            if label == '?':
                counts['unknown'] += 1
            elif label == 'Y':
                counts['tp' if fired else 'fn'] += 1
            else:
                counts['fp' if fired else 'tn'] += 1
        detection[name] = dict(counts)
    return {
        'available': len(rows), 'scored': len(known), 'rpg': list(known.values()).count('R'),
        'in_pair': sum(label in rows[i]['pair'] for i, label in known.items()),
        'trials': outputs, 'evidence': detection,
        'budgets': {str(n): {key: audit_queue(rows, refs, key, n) for key in QUEUES} for n in (5, 10)},
    }


def panels(rows):
    first = {i: r for i, r in rows.items() if r['stage'] == 'first' and not r['related']}
    generic = {i: r for i, r in first.items() if r['group'].endswith('_generic')}
    second = {i: r for i, r in rows.items() if r['stage'] == 'second' and not r['related']}
    return {
        'original': {i: r for i, r in first.items() if i not in generic},
        'generic': generic,
        'action': {i: r for i, r in generic.items() if r['group'] == 'action_generic'},
        'shooting': {i: r for i, r in generic.items() if r['group'] == 'shooter_generic'},
        'same_query': {i: r for i, r in generic.items() if r['source'] == 122},
        'followup': second,
        'strict': {i: r for i, r in second.items() if not r['extra']},
    }


def inspect_local(entry):
    if not isinstance(entry, dict) or 'tags' not in entry:
        raise ValueError('Supply tags and optional English text')
    body = {k: v for k, v in entry.items() if k != 'tags'}
    signals = model.observations(body)
    models, _ = fit()
    trial = model.inspect(entry['tags'], signals, models)
    return dict(trial, evidence=model.text.profile(body), build_check=build_choices.detect(body))


def benchmark(appid=None, *, review=None, table_review=None):
    models, train_ids = fit()
    rows = records(models, train_ids)
    current, protected = priority_table.baseline(rows, _read('genres'), model.review.CATEGORIES)
    if appid is not None:
        if appid not in rows:
            raise ValueError('AppID outside this evaluation')
        row = rows[appid]
        enabled = appid not in protected and current[appid] in row['pair']
        return dict(row, table=current[appid], table_eligible=enabled)
    groups = panels(rows)
    if table_review is not None:
        if table_review not in groups:
            raise ValueError('Unknown table review group')
        return priority_table.eligible(groups[table_review], current, protected, 'combined', tie)
    if review is not None:
        if review not in groups:
            raise ValueError('Unknown review group')
        return queue(groups[review], 'combined')[0]
    refs = ratings(rows)
    return {
        'trained': len(train_ids), 'sampled': len(rows),
        'panels': {key: measure(group, {i: refs[i] for i in group}) for key, group in groups.items()},
        'table': {key: priority_table.measure(group, refs, current, protected, tie)
                  for key, group in groups.items()},
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--explain', type=int, metavar='APPID', help='Inspect one frozen prediction without ratings')
    action.add_argument('--review', metavar='PANEL', help='Prioritized AppIDs without ratings, e.g. strict')
    action.add_argument('--table-review', metavar='PANEL', help='Check built-in table labels instead of tag order')
    action.add_argument('--input', type=Path, help='Five tags and English descriptions, no identity or model ranks')
    args = parser.parse_args(argv)
    try:
        if args.input is not None:
            record, _ = previous.BASE.sample._read(args.input)
            result = inspect_local(record)
        else:
            result = benchmark(args.explain, review=args.review, table_review=args.table_review)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
