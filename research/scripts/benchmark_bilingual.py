"""Replay paired English and Simplified Chinese predictions without weights or network access."""
import argparse
from collections import Counter
import json
import sys

if __package__:
    from . import benchmark_general as old, bilingual_model as model
else:
    import benchmark_general as old
    import bilingual_model as model


GROUPS = ('general', 'sport', 'reverse', 'targeted')
VIEWS = ('all', 'language', 'sport', 'reverse')
HEADS = model.HEADS + ('blend',)
DIGESTS = {
    'sampling': '7a23ee55613183563857ab72a3d19b3f4b2378c1d9066b3556f981916cc6800b',
    'targeted': 'fa9ad55798a95da9669562c58e5dd1af77747c28c860e7ae479ba74bd90fd8fe',
    'targeted-assessment': 'bac2606d0e85ed6989ef30a07ce0a7c20fcf6e197854d0b9869ba289e58efac6',
    'holdout': '5b33a4bdb4ea36fddef519f15c518ed99bd9a24afe584fef887e5308ce18a9d0',
    'assessment': '30e7fc7cb1d35a44e163ac2bebe677f852e4089220f88e37b9811149b85a72d1',
}


def _read(part):
    base = old.model.risk.previous.prior.previous.BASE
    path = base.PROBE.with_name(f'classification-bilingual-{part}.json')
    obj, digest = base.sample._read(path)
    source = 'targeted' if part == 'targeted-assessment' else 'holdout'
    if digest != DIGESTS[part] or (part.endswith('assessment') and obj.get('source') != DIGESTS[source]):
        raise ValueError('Unexpected paired data or source')
    return obj['rows']


def predict():
    """Keep the readers' assessments out of inference, explanation and review."""
    history = old.fit()[1] | {r[0] for r in old._read('holdout')}
    rows, entries = {}, []
    for sample in ('holdout', 'targeted'):
        for i, group, year, genres, known, related, evidence in _read(sample):
            if (type(i) is not int or i <= 0 or i in history or i in rows or type(related) is not bool
                    or group not in GROUPS or (group == 'targeted') != (sample == 'targeted')
                    or type(year) is not int or not 1970 <= year <= 2026):
                raise ValueError('Repeated, previously seen or invalid sample')
            rows[i] = dict(group=group, year=year, related=related, evidence=evidence)
            entries.append((i, genres, known))
    current, locked = old.priority_table.baseline(rows, entries, old.REVIEW.CATEGORIES)
    for i, row in rows.items():
        row['result'] = model.decide(current[i], i in locked, row['evidence'])
    return rows


def review(rows, view):
    if view not in VIEWS:
        raise ValueError('Unknown review filter')
    queue = []
    for i, row in rows.items():
        r = old.checked(row)
        if row['related'] or not r['eligible']:
            continue
        current = r['current']
        en, zh = (r['choices'][k] for k in model.LANGUAGES)
        choices = set(en.values()) | set(zh.values())
        if not choices - {current, '?'}:
            continue
        flags = []
        if any(en[k] != zh[k] for k in ('mini_983', 'e5_983', 'blend')):
            flags.append('language')
        if 'D' in choices or current == 'D' or r['sport']:
            flags.append('sport')
        if current != 'R' and 'R' in choices:
            flags.append('reverse')
        if view == 'all' or view in flags:
            queue.append(dict(appid=i, group=row['group'], current=current, flags=flags, votes=r['votes'],
                              rpg_votes=r['votes'].get('R', 0),
                              choices=r['choices'], winner=r['winner'], sport=r['sport'], suggestion=None))
    if view == 'reverse':
        return sorted(queue, key=lambda q: (-q['rpg_votes'], q['appid']))
    return sorted(queue, key=lambda q: q['appid'])


def assess(rows):
    refs = old.model.risk.previous.guard.aligned(rows, _read('assessment') + _read('targeted-assessment'))
    if any(not isinstance(v, str) or len(v) != 4 or any(c not in (*model.CLASSES, '?') for c in v[:2])
           or any(c not in 'YN?' for c in v[2:]) for v in refs.values()):
        raise ValueError('Expected two class and two secondary readings')
    return refs


def paired(batch, refs, head):
    """Use identical titles on both sides. Equal abstentions never count as agreement."""
    matrix = Counter()
    metrics = {}
    known = {i: y for i, y in refs.items() if y != '?'}
    for lang in model.LANGUAGES:
        preds = {i: batch[i]['choices'][lang] for i in known}
        hits = old.accuracy([(y, preds[i][head]) for i, y in known.items()])
        for base in ('english_854', 'english_983'):
            hits['vs_' + base] = dict(
                gains=sum(c[head] == known[i] != c[base] for i, c in preds.items()),
                losses=sum(c[base] == known[i] != c[head] for i, c in preds.items()))
        metrics[lang] = hits
    for i, y in known.items():
        a, b = (batch[i]['choices'][lang][head] for lang in model.LANGUAGES)
        if a == b and a != '?':
            matrix['both_correct' if a == y else 'same_wrong'] += 1
        elif a == y or b == y:
            matrix['en_only' if a == y else 'zh_only'] += 1
        else:
            matrix['other_miss'] += 1
        matrix['ties'] += '?' in (a, b)
    return dict(n=len(known), **metrics, same=matrix['both_correct'] + matrix['same_wrong'],
                **{k: matrix[k] for k in ('both_correct', 'same_wrong', 'en_only', 'zh_only', 'other_miss', 'ties')})


def review_load(batch, refs):
    """Exploratory review effort at every vote count. Never turn these into decisions."""
    eligible = {i: r for i, r in batch.items() if r['eligible'] and r['current'] != 'R'}
    result = {}
    for threshold in range(1, 5):
        selected = [refs[i] for i, r in eligible.items() if r['votes'].get('R', 0) >= threshold]
        result[str(threshold)] = dict(queued=len(selected), rpg=selected.count('R'),
                                      other=sum(c not in ('R', '?') for c in selected),
                                      unknown=selected.count('?'))
    return result


def measure(rows, refs):
    if (rows.keys() != refs.keys() or any(y not in (*model.CLASSES, '?') for y in refs.values())
            or any(r['related'] for r in rows.values())):
        raise ValueError('Expected aligned, unrelated readings')
    batch = {i: old.checked(r) for i, r in rows.items()}
    policies = {k: old.compare(batch, refs, k) for k in next(iter(batch.values()))['labels']} if batch else {}
    # Measure only the sport fallback's incremental effect, including unresolved changes.
    extra = Counter()
    for i, r in batch.items():
        a, b = r['labels']['vote'], r['labels']['sport']
        if a != b:
            y = refs[i]
            extra['unknown' if y == '?' else 'gain' if y == b else 'loss' if y == a else 'wrong_to_wrong'] += 1
    return dict(rows=len(batch), known=sum(v != '?' for v in refs.values()),
                eligible=sum(r['eligible'] for r in batch.values()),
                protected=sum(r['protected'] for r in batch.values()),
                heads={k: paired(batch, refs, k) for k in HEADS}, policies=policies,
                reverse_review=review_load(batch, refs),
                sport_extra={k: extra[k] for k in ('gain', 'loss', 'wrong_to_wrong', 'unknown')})


def sampling(rows):
    """Audit attrition separately. Sampling tags must not reach the classification rules."""
    counts = {g: Counter() for g in GROUPS}
    seen = set()
    for i, group, date, source, state in _read('sampling'):
        if (type(i) is not int or i <= 0 or i in seen or group not in counts
                or state not in ('included', 'related', 'zh_short', 'en_no_english')):
            raise ValueError('Invalid sampling record')
        seen.add(i)
        if state in ('included', 'related'):
            r = rows.get(i)
            if (not r or r['group'] != group or r['year'] != int(date[:4])
                    or r['related'] != (state == 'related')):
                raise ValueError('Mismatched paired sample')
        elif i in rows:
            raise ValueError('Missing description in paired sample')
        counts[group]['sampled'] += 1
        counts[group][state] += 1
    if not seen.issuperset(rows):
        raise ValueError('Unaccounted paired sample')
    return counts


def report():
    rows = predict()
    counts = sampling(rows)
    marks = assess(rows)
    panels = {}
    for group in GROUPS:
        panel = {i: r for i, r in rows.items() if r['group'] == group and not r['related']}
        refs = {i: old.consensus(marks[i][:2]) for i in panel}
        panels[group] = dict(
            sampling=dict(counts[group]),
            related=sum(r['related'] and r['group'] == group for r in rows.values()),
            agreement=dict(Counter('unknown' if '?' in marks[i][:2] else
                                   'agree' if y != '?' else 'disagree' for i, y in refs.items())),
            secondary_rpg=dict(Counter(old.consensus(marks[i][2:]) for i in panel)),
            consensus=measure(panel, refs),
            readers={lang: measure(panel, {i: marks[i][j] for i in panel})
                     for j, lang in enumerate(model.LANGUAGES)})
    return dict(panels=panels)


def summary(result):
    for panel in result['panels'].values():
        del panel['readers']
        metrics = panel['consensus']
        for scores in metrics['heads'].values():
            for lang in model.LANGUAGES:
                scores[lang] = {k: scores[lang][k] for k in ('hits', 'macro_f1')}
        policies = metrics['policies']
        for key in list(policies):
            if key in ('retain', 'vote', 'sport'):
                del policies[key]['by_class']
            else:
                del policies[key]
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--summary', action='store_true', help='Show paired comparisons and table policies')
    group.add_argument('--review', choices=VIEWS, help='List unlabeled disagreements')
    group.add_argument('--explain', type=int, metavar='APPID', help='Inspect public scores and evidence')
    args = parser.parse_args(argv)
    try:
        if args.review:
            result = review(predict(), args.review)
        elif args.explain is not None:
            result = predict().get(args.explain)
            if result is None:
                raise ValueError('Unknown holdout AppID')
        else:
            result = summary(report()) if args.summary else report()
    except OSError:
        parser.error('Cannot read local benchmark files')
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
