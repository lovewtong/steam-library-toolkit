"""Replay frozen gameplay role decisions without fitting, networking or loading a personal library."""
import argparse
from collections import Counter
import hashlib
import json
import sys

if __package__:
    from . import benchmark_core as core, gameplay_roles
else:
    import benchmark_core as core
    import gameplay_roles


FIXTURE = core.fusion.holdout.FIXTURES / 'classification-gameplay-roles.json'
PRIMARY = 'roles'
BASELINES = ('v2', 'corroborated')
# Window IDs encode first search tag * 1000 + starting offset. Query order breaks duplicates.
STRATA = {
    'narrative': ((3799000, 3799100, 3799200, 11014000, 11014100, 11014200), {'独立/其他', '休闲/益智'}, 64),
    'combat': ((1774000, 1774100, 1774200, 1663000), {'射击', '动作/冒险'}, 48),
}
WINDOWS = {start: group for group, (starts, _, _) in STRATA.items() for start in starts}


def _check(condition):
    if not condition:
        raise ValueError('Invalid gameplay roles sample')


def _excluded():
    """Exclude entire prior search frames. Only membership matters, independent of old ratings."""
    _, first, prior = core.fusion.holdout.load_fixture()
    ids = prior.union(*first['windows'].values())
    for path in core.fusion.FIXTURE, core.calibration.FIXTURE, core.FIXTURE:
        past, _ = core.calibration._read(path)
        ids.update(aid for entries in past['windows'].values() for aid, _ in entries)
    digest = hashlib.sha256(','.join(map(str, sorted(ids))).encode()).hexdigest()
    _check(digest == '72961491138bd25a4a25f6d538f4178737c12f7173f6666d2466772f927317e5')
    return ids


def draw(windows, excluded):
    """Apply the two tag-category requirements to search results before inspecting detail pages."""
    _check(isinstance(windows, dict) and set(windows) == set(map(str, WINDOWS)))
    valid_id = core.fusion.holdout._valid_id
    seen, selected = set(excluded), []
    for group, (starts, required, limit) in STRATA.items():
        candidates = []
        for start in starts:
            entries = windows[str(start)]
            _check(isinstance(entries, list) and len(entries) <= 100)
            for entry in entries:
                _check(isinstance(entry, list) and len(entry) == 2)
                aid, tags = entry
                _check(valid_id(aid) and isinstance(tags, list) and len(tags) <= 5
                       and all(map(valid_id, tags)) and len(tags) == len(set(tags)))
                if aid in seen:
                    continue
                seen.add(aid)
                if required <= {hit['category'] for hit in core.tag_preview.match_tags(tags)}:
                    candidates.append((group, start, aid))
        candidates.sort(key=lambda entry: hashlib.sha256(f'slt-p3-8.7-v1:{entry[2]}'.encode()).digest())
        selected.extend(candidates[:limit])
    return selected


def _verify_row(row):
    try:
        _check(isinstance(row, dict) and row['window'] in WINDOWS and row['group'] == WINDOWS[row['window']])
        if row['state'] == 'available':
            core._verify_row({k: v for k, v in row.items() if k != 'roles'})
            gameplay_roles.validate(row['roles'])
        else:
            core._verify_row(row)
    except (KeyError, TypeError) as exc:
        raise ValueError('Malformed gameplay roles row') from exc


def _diagnostics(rows, truth, predicted):
    """Post-score breakdown only. A matching tag is not proof of primary gameplay."""
    counts = dict.fromkeys(('total', 'outside_scope', 'eligible_without_cues', 'eligible_with_cues',
                            'retained_table', 'reference_in_top_five', 'no_description_or_cues'), 0)
    misses = []
    for row in rows:
        aid = row['appid']
        if aid not in truth or predicted[aid] == truth[aid]:
            continue
        case = core.calibration._case(row)
        tags = {m['category'] for m in core.tag_preview.match_tags(row['tags'])}
        bucket = 'outside_scope'
        if case.eligible:
            bucket = 'eligible_with_cues' if row['roles'] else 'eligible_without_cues'
        counts['total'] += 1
        counts[bucket] += 1
        counts['retained_table'] += predicted[aid] == case.table
        counts['reference_in_top_five'] += truth[aid] in tags
        counts['no_description_or_cues'] += (case.eligible and not row['roles']
                                             and case.description['decision'] == 'no_signal')
        misses.append({'appid': aid, 'reference': truth[aid], 'predicted': predicted[aid],
                       'bucket': bucket, 'description': case.description['decision'],
                       'reference_in_top_five': truth[aid] in tags})
    return counts, misses


def evaluate(rows):
    """Keep all available decisions. Only score agreed, non-low primary references."""
    _check(rows)
    truth, secondary, table = {}, {}, {}
    policies = {name: {} for name in (*BASELINES, 'guard', PRIMARY)}
    examples, reasons, seen = [], Counter(), set()
    low = disagree = eligible = with_evidence = eligible_with_evidence = 0
    for row in rows:
        _verify_row(row)
        aid = row['appid']
        _check(aid not in seen and row['group'] == rows[0]['group'])
        seen.add(aid)
        if row['state'] != 'available':
            continue
        case = core.calibration._case(row)
        choice = gameplay_roles.decide(case, row['roles'])
        reasons[choice['reason']] += 1
        table[aid] = case.table
        eligible += case.eligible
        with_evidence += bool(row['roles'])
        eligible_with_evidence += case.eligible and bool(row['roles'])
        for name in policies:
            policies[name][aid] = choice[name]
        if None in row['labels']:
            low += 1
        elif not (label := core.calibration._reference(row)):
            disagree += 1
        else:
            truth[aid] = label
            a, b = row['secondary']
            if a and a == b:
                secondary[aid] = a
        if len({choice[name] for name in policies}) > 1:
            changes = {f'vs_{base}': [name for name in policies if choice[name] != choice[base]]
                       for base in BASELINES}
            examples.append({'appid': aid, 'reference': truth.get(aid), 'secondary': secondary.get(aid),
                             'choices': choice, **changes})

    results = {}
    for name, values in policies.items():
        result = core.calibration._policy(truth, table, values)
        result['secondary_only'] = sum(values[i] == label for i, label in secondary.items())
        for base in BASELINES:
            before = policies[base]
            delta = core._paired(truth, before, values)
            delta['new_secondary_misses'] = sum(values[i] == label != before[i] for i, label in secondary.items())
            result[f'vs_{base}'] = delta
        results[name] = result
    counts, misses = _diagnostics(rows, truth, policies[PRIMARY])
    relevant = STRATA[rows[0]['group']][1]
    on_topic = sum(any(hit['category'] in relevant for hit in row.get('roles', ())) for row in rows)
    return {'selected': len(rows), 'available': len(table), 'insufficient': low, 'disagree': disagree,
            'scored': len(truth), 'agreed_secondary': len(secondary), 'eligible': eligible,
            'with_evidence': with_evidence, 'eligible_with_evidence': eligible_with_evidence,
            'with_in_group_cue': on_topic, 'error_counts': counts, 'misses': misses,
            'reasons': dict(reasons), 'policies': results, 'examples': examples}


def benchmark(*, explain=None):
    _check(core.descriptions.RULE_VERSION == 'description-v3' and core.tag_preview.RULE_VERSION == 'tag-preview-v2'
           and core.tag_preview.TOP == 5)
    excluded = _excluded()
    data, digest = core.calibration._read(FIXTURE)
    rows = data['rows']
    _check(isinstance(rows, list))
    for row in rows:
        _verify_row(row)
    _check([(r['group'], r['window'], r['appid']) for r in rows] == draw(data['windows'], excluded))
    if explain is not None:
        for row in rows:
            if row['appid'] == explain:
                if row['state'] != 'available':
                    return {'appid': explain, 'state': row['state']}
                case = core.calibration._case(row)
                return {'appid': explain, 'choices': gameplay_roles.decide(case, row['roles']),
                        'eligible': case.eligible, 'roles': row['roles'], 'hits': row['hits'],
                        'tags': core.tag_preview.match_tags(row['tags'])}
        raise ValueError('AppID is outside the frozen public sample')
    groups = {name: evaluate([row for row in rows if row['group'] == name]) for name in STRATA}
    return {'fixture_sha256': digest, 'excluded_ids': len(excluded), 'primary': PRIMARY, 'groups': groups}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    view = parser.add_mutually_exclusive_group()
    view.add_argument('--explain', type=int, metavar='APPID', help='Show decisions without reference labels')
    view.add_argument('--summary', action='store_true', help='Omit confusion matrices and individual cases')
    args = parser.parse_args(argv)
    try:
        result = benchmark(explain=args.explain)
    except ValueError as exc:
        parser.error(str(exc))
    if args.summary:
        for group in result['groups'].values():
            group.pop('examples')
            group.pop('misses')
            for policy in group['policies'].values():
                for key in ('per_class', 'confusion', 'changes', 'assigned', 'scored'):
                    policy.pop(key)
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
