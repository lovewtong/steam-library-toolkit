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


def panel(rows):
    # Pin both the panel and order. G numbers carry no class or sampling information.
    seed = 'id2-315-review-v1:' + bench.DIGESTS['holdout']
    ids = sorted((i for i, r in rows.items() if not r['related']),
                 key=lambda i: hashlib.sha256(f'{seed}:{i}'.encode()).digest())
    key = hashlib.sha256((seed + ':' + ','.join(map(str, ids))).encode()).hexdigest()
    return key, {f'G{n:03}': i for n, i in enumerate(ids, 1)}


def compare(rows, response):
    key, mapping = panel(rows)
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
            if primary != r['labels']['robust']:
                reasons.append('primary')
        if role in ('Y', 'N') and (r['role']['any_role'] >= 0.5) != (role == 'Y'):
            reasons.append('role_presence')
        if primary == 'R' and role == 'N':
            reasons.append('inconsistent_answers')
        if reasons:
            flags.append(dict(id=code, reasons=reasons, suggestion=None))
    return dict(n=len(answers), primary_answered=known, hits=dict(hits), disagreements=flags)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--answers', required=True, type=Path)
    args = p.parse_args(argv)
    try:
        value = compare(bench.predict(), bilingual_inference.read_entry(args.answers))
    except (OSError, ValueError):
        p.error('Check feedback file and panel version')
    print(json.dumps(value, indent=2))


if __name__ == '__main__':
    main()
