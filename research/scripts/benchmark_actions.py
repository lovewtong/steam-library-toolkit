"""Replay bilingual action coverage on development cases and two separate held-out strata."""
import argparse
from collections import Counter
import hashlib
import json
import sys

if __package__:
    from . import benchmark_roles as prior, action_evidence
else:
    import benchmark_roles as prior
    import action_evidence


core = prior.core
FIXTURE = core.fusion.holdout.FIXTURES / 'classification-bilingual-actions.json'
PRIMARY = 'bilingual'
BASELINES = ('roles', 'english')
STRATA = {'narrative': (1000, 1100, 1200, 2000, 2100, 2200), 'combat': (3000, 3100, 3200, 4000, 4100, 5000)}
WINDOWS = {start: group for group, starts in STRATA.items() for start in starts}
MISSING = ('no_english', 'network', 'identity', 'missing_genres', 'no_tag_block', 'other_product',
           'age_screen', 'too_few_tags', 'order_mismatch')
_valid_id = core.fusion.holdout._valid_id


def _check(condition):
    if not condition:
        raise ValueError('Invalid bilingual actions sample')


def draw(windows, excluded):
    """Rank each stratum independently. First occurrence wins, including ineligible rows."""
    _check(isinstance(windows, dict) and set(windows) == set(map(str, WINDOWS)))
    seen, selected = set(excluded), []
    for group, starts in STRATA.items():
        required = prior.STRATA[group][1]
        candidates = []
        for start in starts:
            entries = windows[str(start)]
            _check(isinstance(entries, list) and len(entries) <= 100)
            for entry in entries:
                _check(isinstance(entry, list) and len(entry) == 2)
                aid, tags = entry
                _check(_valid_id(aid) and isinstance(tags, list) and len(tags) <= 5
                       and all(map(_valid_id, tags)) and len(tags) == len(set(tags)))
                if aid in seen:
                    continue
                seen.add(aid)
                if required <= {hit['category'] for hit in core.tag_preview.match_tags(tags)}:
                    candidates.append((group, start, aid))
        candidates.sort(key=lambda entry: hashlib.sha256(f'slt-p3-8.8-v1:{entry[2]}'.encode()).digest())
        selected.extend(candidates[:36])
    return selected


def _verify_row(row, *, development=False):
    try:
        windows = prior.WINDOWS if development else WINDOWS
        _check(isinstance(row, dict) and type(row['window']) is int and row['window'] in windows
               and row['group'] == windows[row['window']] and _valid_id(row['appid']))
        if row['state'] != 'available':
            _check(not development and row['state'] in MISSING and set(row) == {'group', 'window', 'appid', 'state'})
            return
        core._verify_row({k: v for k, v in row.items() if k not in ('roles', 'evidence')})
        prior.gameplay_roles.validate(row['roles'])
        action_evidence.validate(row['evidence'])
    except (KeyError, TypeError) as exc:
        raise ValueError('Malformed bilingual actions row') from exc


def _join(rows, development):
    """The extension may supply evidence only. Never replace ratings or re-order old cases."""
    _check(isinstance(development, list) and len(rows) == len(development))
    joined = []
    for old, extra in zip(rows, development, strict=True):
        _check(isinstance(extra, dict) and set(extra) == {'appid', 'evidence'}
               and _valid_id(extra['appid']) and extra['appid'] == old['appid'])
        item = dict(old, evidence=extra['evidence'])
        _verify_row(item, development=True)
        joined.append(item)
    return joined


def _prepare():
    _check(core.descriptions.RULE_VERSION == 'description-v3' and core.tag_preview.RULE_VERSION == 'tag-preview-v2'
           and core.tag_preview.TOP == 5)
    raw = FIXTURE.read_bytes().replace(b'\r\n', b'\n')
    data = json.loads(raw, object_pairs_hook=core.calibration.unique_object)
    _check(isinstance(data, dict) and set(data) == {'windows', 'rows', 'development'})
    past, source = core.calibration._read(prior.FIXTURE)
    _check(source == '52fdf751d738c172fc1a7b5afce11259a91ec631f393ac8f8b4d5075a0380a25')
    excluded = prior._excluded()
    excluded.update(i for entries in past['windows'].values() for i, _ in entries)
    dev = _join(past['rows'], data['development'])
    rows = data['rows']
    _check(isinstance(rows, list))
    for row in rows:
        _verify_row(row)
    _check([(r['group'], r['window'], r['appid']) for r in rows] == draw(data['windows'], excluded))
    return dev, rows, {'fixture_sha256': hashlib.sha256(raw).hexdigest(), 'source_sha256': source,
                       'excluded_ids': len(excluded), 'primary': PRIMARY}


def _coverage(counts, evidence):
    """All counts are per game. A locale with no usable field is not a negative observation."""
    counts['zh_available'] += bool(evidence['zh_fields'])
    en, zh = ({hit['category'] for hit in evidence[lang]} for lang in ('en', 'zh'))
    for lang in ('en', 'zh'):
        counts[lang] += bool(evidence[lang])
        for kind in ('action', 'phrase'):
            counts[f'{lang}_{kind}'] += any(hit['kind'] == kind for hit in evidence[lang])
    counts['either'] += bool(en or zh)
    counts['both'] += bool(en and zh)
    counts['zh_only'] += bool(zh and not en)
    counts['conflict'] += bool(en and zh and en != zh)
    counts['multiple_categories'] += len(en | zh) > 1


def _explain(row, case=None):
    if row['state'] != 'available':
        return {'appid': row['appid'], 'state': row['state']}
    if case is None:
        case = core.calibration._case(row)
    return {'appid': row['appid'], 'eligible': case.eligible,
            'choices': action_evidence.decide(case, row['roles'], row['evidence']),
            'tags': core.tag_preview.match_tags(row['tags']), 'hits': row['hits'], 'roles': row['roles'],
            'previous_actions': row['actions'], 'evidence': row['evidence']}


def evaluate(rows, *, development=False):
    _check(rows)
    truth, secondary, table = {}, {}, {}
    policies = {name: {} for name in ('v2', *BASELINES, PRIMARY)}
    reasons, seen, examples = Counter(), set(), []
    low = disagree = eligible = 0
    counts = Counter(dict.fromkeys(('previous_actions', 'no_type_or_roles', 'zh_available', 'en', 'zh',
                                    'en_action', 'en_phrase', 'zh_action', 'zh_phrase', 'either', 'both',
                                    'zh_only', 'conflict', 'multiple_categories'), 0))
    for row in rows:
        _verify_row(row, development=development)
        aid = row['appid']
        _check(aid not in seen and (development or row['group'] == rows[0]['group']))
        seen.add(aid)
        case = core.calibration._case(row) if row['state'] == 'available' else None
        item = _explain(row, case)
        examples.append(item)
        if case is None:
            continue
        choice = item['choices']
        reasons[choice['reason']] += 1
        table[aid] = case.table
        eligible += case.eligible
        counts['previous_actions'] += bool(row['actions'])
        counts['no_type_or_roles'] += case.eligible and case.description['decision'] == 'no_signal' and not row['roles']
        _coverage(counts, row['evidence'])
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
        item.update(reference=truth.get(aid), secondary=secondary.get(aid))
    results = {}
    for name, values in policies.items():
        result = core.calibration._policy(truth, table, values)
        result['secondary_only'] = sum(values[i] == label for i, label in secondary.items())
        for base in BASELINES:
            delta = core._paired(truth, policies[base], values)
            delta['unscored'] = delta['assigned'] - delta['changed']
            result[f'vs_{base}'] = delta
        results[name] = result
    return {'selected': len(rows), 'available': len(table), 'insufficient': low, 'disagree': disagree,
            'scored': len(truth), 'agreed_secondary': len(secondary), 'eligible': eligible,
            'coverage': dict(counts), 'reasons': dict(reasons), 'policies': results, 'examples': examples}


def benchmark(*, explain=None):
    dev, rows, metadata = _prepare()
    if explain is not None:
        for row in dev + rows:
            if row['appid'] == explain:
                return _explain(row)
        raise ValueError('AppID is outside the frozen bilingual sample')
    # Identify historical misses using the old decision and ratings only.
    gaps = {miss['appid'] for group in prior.benchmark()['groups'].values() for miss in group['misses']
            if miss['bucket'] == 'eligible_without_cues' and miss['description'] == 'no_signal'}
    subset = [row for row in dev if row['appid'] in gaps]
    _check(len(subset) == 29 and not any(row['actions'] for row in subset))
    groups = {'development_gaps': evaluate(subset, development=True), 'development': evaluate(dev, development=True)}
    for group in STRATA:
        groups[group] = evaluate([row for row in rows if row['group'] == group])
    return {**metadata, 'groups': groups}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    view = parser.add_mutually_exclusive_group()
    view.add_argument('--explain', type=int, metavar='APPID', help='Show evidence without review labels')
    view.add_argument('--summary', action='store_true', help='Omit examples and confusion matrices')
    args = parser.parse_args(argv)
    try:
        result = benchmark(explain=args.explain)
    except ValueError as exc:
        parser.error(str(exc))
    if args.summary:
        for group in result['groups'].values():
            group.pop('examples')
            for policy in group['policies'].values():
                for key in ('per_class', 'confusion', 'changes', 'assigned', 'scored'):
                    policy.pop(key)
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
