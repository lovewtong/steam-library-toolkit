"""Compare a saved anonymous review with frozen simulations, without reading the AI assessments."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

if __package__:
    from . import benchmark_role_evidence as bench, bilingual_inference
else:
    import benchmark_role_evidence as bench
    import bilingual_inference


def _study(study):
    if study == '319':
        if __package__:
            from . import benchmark_role_priority as priority
        else:
            import benchmark_role_priority as priority
        return priority
    if study == '315':
        return bench
    if study == '318':
        if __package__:
            from . import benchmark_role_recovery as recovery
        else:
            import benchmark_role_recovery as recovery
        return recovery
    if study == '317':
        if __package__:
            from . import benchmark_source_role as source
        else:
            import benchmark_source_role as source
        return source
    if study != '316':
        raise ValueError('Unexpected review batch')
    if __package__:
        from . import benchmark_core_gameplay as core
    else:
        import benchmark_core_gameplay as core
    return core


def panel(rows, *, study='315'):
    # Pin both the panel and order. G numbers carry no class or sampling information.
    source = _study(study)
    seed = f'id2-{study}-review-v1:' + source.DIGESTS['holdout']
    ids = sorted((i for i, r in rows.items() if not r['related'] and (study == '315' or source.eligible(r))),
                 key=lambda i: hashlib.sha256(f'{seed}:{i}'.encode()).digest())
    key = hashlib.sha256((seed + ':' + ','.join(map(str, ids))).encode()).hexdigest()
    return key, {f'G{n:03}': i for n, i in enumerate(ids, 1)}


def _recovery_feedback(rows, mapping, answers, study):
    # Each binary task has its own denominator. Do not turn an abstention into a negative.
    flags = []
    counts = {t: dict(answered=0, hits=0) for t in _study(study).model.TASKS}
    fields = {name: dict(blank=0, undecided=0, marked=0) for name in ('main', 'rpg')}
    for code, i in mapping.items():
        primary, role = answers[code]
        for name, value in (('main', primary), ('rpg', role)):
            kind = {'': 'blank', '?': 'undecided'}.get(value, 'marked')
            fields[name][kind] += 1
        marks = (primary or '?') * 2 + (role or '?') * 2
        reasons = []
        if primary == 'R' and role == 'N':
            reasons.append('inconsistent_answers')
        else:
            scores = (rows[i]['scores']['projected'] if study == '319'
                      else rows[i]['views']['natural']['scores']['paired'])
            for key, value in bench.role_metrics.targets(marks).items():
                if value is None:
                    continue
                counts[key]['answered'] += 1
                if (scores[key] >= .5) == value:
                    counts[key]['hits'] += 1
                else:
                    reasons.append(key)
        if reasons:
            flags.append(dict(id=code, reasons=reasons, suggestion=None))
    return dict(n=len(answers), fields=fields, tasks=counts, disagreements=flags)


def compare(rows, response, *, study='315'):
    key, mapping = panel(rows, study=study)
    if (not isinstance(response, dict) or response.keys() != {'version', 'rows', 'key'}
            or type(response['version']) is not int or response['version'] != 1
            or response['key'] != key or not isinstance(response['rows'], list)):
        raise ValueError('Incorrect feedback panel')
    answers = {}
    for entry in response['rows']:
        if not isinstance(entry, dict) or entry.keys() != {'id', 'main', 'rpg'}:
            raise ValueError('Invalid response')
        code, primary, role = entry['id'], entry['main'], entry['rpg']
        if (not isinstance(code, str) or code not in mapping or code in answers
                or primary not in (*bench.model.cal.CLASSES, '', '?') or role not in ('Y', 'N', '?', '')):
            raise ValueError('Unexpected feedback entry')
        answers[code] = primary, role
    if answers.keys() != mapping.keys():
        raise ValueError('Incomplete feedback file')
    if study in ('318', '319'):
        return _recovery_feedback(rows, mapping, answers, study)
    hits = Counter()
    known, flags = 0, []
    for code, i in mapping.items():
        primary, role = answers[code]
        r = bench.BASE.checked(rows[i])
        reasons = []
        if primary in bench.model.cal.CLASSES:
            known += 1
            for k in bench.model.POLICIES:
                hits[k] += r['labels'][k] == primary
            if primary != r['labels']['robust' if study == '315' else 'dropout']:
                reasons.append('primary')
        scores = rows[i]['strict']['scores'] if study == '316' else r['role']
        presence = rows[i]['estimates']['presence'] if study == '317' else scores['any_role']
        if role in ('Y', 'N') and (presence >= 0.5) != (role == 'Y'):
            reasons.append('role_presence')
        if study == '317' and primary in bench.model.cal.CLASSES and role in ('Y', 'N'):
            secondary = rows[i]['estimates']['secondary']['reverse']
            if (secondary >= .5) != (primary != 'R' and role == 'Y'):
                reasons.append('secondary')
        if primary == 'R' and role == 'N':
            reasons.append('inconsistent_answers')
        if reasons:
            flags.append(dict(id=code, reasons=reasons, suggestion=None))
    return dict(n=len(answers), primary_answered=known, hits=dict(hits), disagreements=flags)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--answers', required=True, type=Path)
    p.add_argument('--study', choices=('315', '316', '317', '318', '319'), default='315')
    args = p.parse_args(argv)
    try:
        value = compare(_study(args.study).predict(), bilingual_inference.read_entry(args.answers),
                        study=args.study)
    except (OSError, ValueError):
        p.error('Check feedback file and panel version')
    print(json.dumps(value, indent=2))


if __name__ == '__main__':
    main()
