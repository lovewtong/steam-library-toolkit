"""Replay the ID2-3.12 gameplay heads and compare gains and regressions offline."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys

if __package__:
    from . import learning_review as review
else:
    import learning_review as review


learn = review.learning
old = learn.previous
BASE = old.BASE
POLICIES = ('retain', 'vote', 'selective', *learn.HEADS, 'screened')
DIGESTS = {
    'sampling': '0eb3b3059654a23ef734ce7d215c07774daa841a533d4402d707cc2c0e7f0a71',
    'holdout': 'd35c665052d519ecfc2c31d3d26a80b9bec2cd356801a9f393e7f89b6770066d',
    'assessment': '9ad64246f517a06eb458d1529db65924c369359f040ae49f89e029fff6a57f5a',
    'challenge': '9e0f76ab4df690e199ad592b21580c531170a18c6564f8fe4b57a46bb117471d',
}


def _read(part):
    path = old.local.MANIFEST.with_name(f'classification-learning-{part}.json')
    body = path.read_bytes().replace(b'\r\n', b'\n')
    if hashlib.sha256(body).hexdigest() != DIGESTS[part]:
        raise ValueError('Unexpected gameplay experiment data')
    obj = json.loads(body)
    if part == 'assessment' and obj.get('source') != DIGESTS['holdout']:
        raise ValueError('Assessment belongs to another panel')
    return obj['rows']


def history():
    """Exclusion includes failed draws. No judgments or fits needed at prediction time."""
    tables = (BASE._read('development'), BASE._read('calibration'), BASE._read('holdout'),
              old.prior._read('sampling'), old._read('sampling'), old._read('validation-sampling'))
    return {r[0] for table in tables for r in table}


def sampling(rows):
    counts = {g: Counter() for g in old.GROUPS}
    seen = history()
    paired = set()
    for i, group, date, source, status in _read('sampling'):
        if (type(i) is not int or i <= 0 or i in seen or group not in counts
                or not isinstance(source, str) or source.partition('-')[0] != group):
            raise ValueError('Invalid or reused sample')
        seen.add(i)
        if status in ('included', 'related'):
            row = rows.get(i)
            if (not row or group != row['group'] or int(date[:4]) != row['year']
                    or row['related'] != (status == 'related')):
                raise ValueError('Inconsistent sample membership')
            paired.add(i)
        elif not status.startswith(('zh_', 'en_')):
            raise ValueError('Unexplained missing pair')
        counts[group]['sampled'] += 1
        counts[group][status] += 1
    if paired != rows.keys():
        raise ValueError('Unexpected pair')
    return counts


def predict():
    rows = {}
    entries = []
    for i, group, year, genres, known, related, evidence, logits in _read('holdout'):
        if (type(i) is not int or i in rows or type(related) is not bool or type(known) is not bool
                or type(year) is not int or not 1990 <= year <= 2024):
            raise ValueError('Invalid holdout entry')
        rows[i] = dict(group=group, year=year, related=related, evidence=evidence, logits=logits)
        entries.append((i, genres, known))
    sampling(rows)
    current, locked = BASE.priority_table.baseline(rows, entries, BASE.REVIEW.CATEGORIES)
    for i, row in rows.items():
        row['result'] = review.decide(current[i], i in locked, row['evidence'], row['logits'])
        BASE.checked(row)
    return rows


def assess(rows):
    result = {}
    for i, marks in _read('assessment'):
        if (type(i) is not int or i in result or not isinstance(marks, str) or len(marks) != 4
                or any(c not in (*learn.CLASSES, '?') for c in marks[:2])
                or any(c not in 'YN?' for c in marks[2:])):
            raise ValueError('Invalid assessment')
        result[i] = marks
    if rows.keys() != result.keys():
        raise ValueError('Mismatched assessment')
    return result


def queue(rows):
    out = []
    for i, row in rows.items():
        r = BASE.checked(row)
        if not r['eligible'] or row['related']:
            continue
        labels = r['labels']
        flags = []
        if labels['hard'] != labels['selective']:
            flags.append('disagree')
        if labels['hard'] != labels['random']:
            flags.append('opponent')
        if labels['screened'] != labels['selective']:
            flags.append('change')
        if 'R' in (r['current'], labels['selective'], labels['hard']) and len(set(labels.values())) > 1:
            flags.append('role')
        if flags:
            out.append(dict(appid=i, flags=flags, labels=labels, reason=r['reason'], votes=r['votes'],
                            actions=r['actions'], hard=r['ranking']['hard'], suggestion=None))
    return sorted(out, key=lambda r: ('change' not in r['flags'], 'role' not in r['flags'], r['appid']))


def differences(batch, refs, policy, baseline='selective'):
    counts = Counter()
    for i, r in batch.items():
        was, now, target = r['labels'][baseline], r['labels'][policy], refs[i]
        if was != now:
            counts['unknown' if target == '?' else 'gains' if target == now else
                   'losses' if target == was else 'wrong_to_wrong'] += 1
            if was == target == 'R':
                counts['lost_rpg'] += 1
    return {k: counts[k] for k in ('gains', 'losses', 'wrong_to_wrong', 'unknown', 'lost_rpg')}


def measure(rows, refs, summary=False):
    if refs.keys() != rows.keys() or any(row['related'] for row in rows.values()):
        raise ValueError('Expected independent aligned rows')
    batch = {i: BASE.checked(row) for i, row in rows.items()}
    policies = {}
    for k in POLICIES:
        result = BASE.compare(batch, refs, k)
        result['vs_selective'] = differences(batch, refs, k)
        policies[k] = result['hits'] if summary else result
    return dict(total=len(batch), eligible=sum(r['eligible'] for r in batch.values()),
                known=sum(y != '?' for y in refs.values()), policies=policies,
                hard_vs_random=differences(batch, refs, 'hard', 'random'))


def coverage(clean, marks):
    """Compare on identical games, including the ones the previous vote abstained on."""
    result = {}
    for key, abstain in (('voted', False), ('abstained', True)):
        part = {i: r for i, r in clean.items() if (r['result']['winner'] == '?') == abstain}
        refs = {i: BASE.consensus(marks[i][:2]) for i in part}
        result[key] = measure(part, refs, True)
        result[key]['raw'] = {}
        for name in ('vote', *learn.HEADS):
            counts = Counter(hits=0, misses=0, abstained=0)
            for i, row in part.items():
                if refs[i] == '?':
                    continue
                r = row['result']
                y = r['winner'] if name == 'vote' else r['ranking'][name]['top']
                counts['abstained' if y == '?' else 'hits' if y == refs[i] else 'misses'] += 1
            result[key]['raw'][name] = counts
    return result


def report(summary=False):
    rows = predict()
    marks = assess(rows)
    clean = {i: r for i, r in rows.items() if not r['related']}
    groups = {}
    for g in (*old.GROUPS, 'panel'):
        part = {i: r for i, r in clean.items() if g == 'panel' or r['group'] == g}
        refs = {i: BASE.consensus(marks[i][:2]) for i in part}
        groups[g] = measure(part, refs, summary)
    result = dict(sampling=sampling(rows), groups=groups, review=len(queue(rows)))
    if not summary:
        result['coverage'] = coverage(clean, marks)
        result['readers'] = {lang: measure(clean, {i: marks[i][j] for i in clean}, True)
                             for j, lang in enumerate(('en', 'zh'))}
        result['raw'] = {k: BASE.accuracy([(BASE.consensus(marks[i][:2]), row['result']['winner']
                                          if k == 'vote' else row['result']['ranking'][k]['top'])
                                         for i, row in clean.items() if BASE.consensus(marks[i][:2]) != '?'])
                         for k in ('vote', *learn.HEADS)}
    return result


def challenge():
    """Evaluate eight-way choices and known-pair comparisons separately."""
    counts = {}
    for pair in _read('challenge'):
        targets = [y for y, _, _ in pair]
        key = next((k for k in learn.PAIRS if set(k) == set(targets)), None)
        if len(pair) != 2 or not key:
            raise ValueError('Unexpected contrast pair')
        answers = [review.decide('-', False, ev, logits) for _, ev, logits in pair]
        predictions = {'vote': [r['winner'] for r in answers], 'axis': [r['axes'][key] for r in answers]}
        for head in learn.HEADS:
            predictions[head] = [r['ranking'][head]['top'] for r in answers]
            restricted = []
            for _, _, logits in pair:
                a, b = (logits[head][learn.CLASSES.index(c)] for c in key)
                restricted.append(key[0] if a > b else key[1] if b > a else '?')
            predictions['pair_' + head] = restricted
        for group in (key, 'all'):
            tally = counts.setdefault(group, {})
            for method, guesses in predictions.items():
                stats = tally.setdefault(method, Counter(items=0, hits=0, both=0, abstained=0))
                stats.update(items=2, hits=sum(y == z for y, z in zip(targets, guesses, strict=True)),
                             both=int(targets == guesses), abstained=guesses.count('?'))
    return counts


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--summary', action='store_true')
    group.add_argument('--review', action='store_true')
    group.add_argument('--explain', type=int, metavar='APPID')
    group.add_argument('--challenge', action='store_true')
    group.add_argument('--input', type=Path)
    parser.add_argument('--models', type=Path)
    parser.add_argument('--heads', type=Path)
    args = parser.parse_args(argv)
    if not (bool(args.input) == bool(args.models) == bool(args.heads)):
        parser.error('Pass --input, --models and --heads together')
    try:
        if args.input:
            result = review.inspect_local(old.local.read_entry(args.input), args.models, args.heads)
        elif args.challenge:
            result = challenge()
        elif args.review:
            result = queue(predict())
        elif args.explain is not None:
            result = predict().get(args.explain)
            if result is None:
                parser.error('Unknown AppID')
        else:
            result = report(args.summary)
    except (OSError, ImportError, ValueError):
        parser.error('Invalid or missing evidence, models, input or optional dependencies')
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
