"""Offline evidence removals and rank safeguards on fixed, paired Steam examples."""
import argparse
from collections import Counter
import json
import sys

if __package__:
    from . import ablation_sample as sample, compare_action_locales
else:
    import ablation_sample as sample
    import compare_action_locales


core = sample.core
actions = sample.previous.action_evidence
PRIMARY = 'guarded'
LOCALES = sample.FIXTURE.with_name('classification-ablation-locales.json')
REMOVALS = ('action', 'phrase', 'en', 'zh')
POLICIES = ('roles', 'full', *(f'without_{k}' for k in REMOVALS),
            'first', 'majority', 'guard_only', 'fallback_only', PRIMARY)


def _remove(evidence, component):
    # Remove one record type or language *only* from the P3-8.8 input.
    # Keep field availability and the pre-existing English baseline fixed.
    return {'zh_fields': evidence['zh_fields'],
            **{lang: [hit for hit in evidence[lang] if lang != component and hit['kind'] != component]
               for lang in ('en', 'zh')}}


def decide(genres, tags, hits, roles, evidence):
    """One pass per policy, without game identity, reference labels or review history."""
    if len(tags) != 5 or len(set(tags)) != 5 or not all(map(sample.previous._valid_id, tags)):
        raise ValueError('Expected five distinct tag IDs')
    case = core.calibration.model.extract(genres, tags, hits)
    before = actions.decide(case, roles, evidence)
    base, full = before['roles'], before['bilingual']
    choices = dict.fromkeys(POLICIES, full)
    choices['roles'] = base
    for key in REMOVALS:
        choices[f'without_{key}'] = actions.decide(case, roles, _remove(evidence, key))['bilingual']

    matches = core.tag_preview.match_tags(tags)
    counts = Counter(m['category'] for m in matches)
    first = matches[0] if matches else None
    majority = next((k for k, n in counts.items() if 2 * n > len(matches)), None)
    reason = before['reason']
    if reason == 'no_evidence':
        # Only experiment with a tag-only fallback on empty evidence. An
        # explicit contradiction or an unsupported category stays unresolved.
        leader = first['category']
        choices.update(first=leader, majority=majority or base)
        if base == 'RPG':
            reason = 'protect_rpg'
        elif len(counts) != 2:
            reason = 'too_many_categories'
        elif first['rank'] > 2 or leader != majority or counts[leader] < 2:
            reason = 'no_leading_majority'
        else:
            choices.update(guarded=leader, fallback_only=leader)
            reason = 'leading_majority'
    elif full != base:
        backed = any(x['kind'] == 'action' for lang in ('en', 'zh') for x in evidence[lang])
        if backed:
            reason = 'has_action'
        elif base == 'RPG' or len(counts) != 2 or first['category'] != full:
            choices.update(guarded=base, guard_only=base)
            reason = 'protect_rpg' if base == 'RPG' else 'weak_phrase'
        else:
            reason = 'leading_phrase'
    return {'choices': choices, 'reason': reason, 'baseline_reason': before['reason'],
            'matches': matches, 'counts': dict(counts), 'majority': majority}


def explain(row):
    if row['state'] != 'available':
        return {'appid': row['appid'], 'state': row['state']}
    decision = decide(row['genres'], row['tags'], row['hits'], row['roles'], row['evidence'])
    return {'appid': row['appid'], **decision, 'evidence': row['evidence'],
            'hits': row['hits'], 'roles': row['roles']}


def evaluate(rows):
    """All rows have passed sample validation. Only agreed non-low primary labels are scored."""
    predictions = {k: {} for k in POLICIES}
    truth, secondary = {}, {}
    changes, reasons = [], Counter()
    low = disagreement = 0
    if not rows or len({row['appid'] for row in rows}) != len(rows):
        raise ValueError('Expected a nonempty sample of distinct IDs')
    for row in rows:
        if row['state'] != 'available':
            continue
        result = explain(row)
        values = result['choices']
        aid = row['appid']
        reasons[result['reason']] += 1
        for k, label in values.items():
            predictions[k][aid] = label
        if None in row['labels']:
            low += 1
        elif not (reference := core.calibration._reference(row)):
            disagreement += 1
        else:
            truth[aid] = reference
            a, b = row['secondary']
            if a and a == b:
                secondary[aid] = a
        if len(set(values.values())) > 1:
            changes.append({'appid': aid, 'reference': truth.get(aid), 'secondary': secondary.get(aid),
                            'reason': result['reason'], 'choices': values})
    policies = {}
    for name, labels in predictions.items():
        delta = core._paired(truth, predictions['full'], labels)
        delta['unscored'] = delta['assigned'] - delta['changed']
        scores = core.calibration._policy(truth, predictions['full'], labels)
        policies[name] = {'correct': scores['correct'], 'accuracy': scores['accuracy'],
                          'macro_f1': scores['macro_f1'], 'vs_full': delta,
                          'secondary_only': sum(labels[i] == label for i, label in secondary.items())}
    return {'selected': len(rows), 'available': len(predictions['full']), 'insufficient': low,
            'disagree': disagreement, 'scored': len(truth), 'agreed_secondary': len(secondary),
            'reasons': dict(reasons), 'policies': policies, 'changes': changes}


def _locales(rows, meta):
    # Compute both policies before introducing either reference. The two
    # evaluations must share the same games and the same predictions.
    candidates = [r for r in rows if r.get('evidence', {}).get('zh_fields')]
    choices = {r['appid']: explain(r)['choices'] for r in candidates}
    ratings, digest = compare_action_locales.read_ratings(LOCALES, meta['fixture_sha256'], set(choices))
    groups = {}
    for name in sample.STRATA:
        paired = []
        group = [r for r in candidates if r['group'] == name]
        for r in group:
            aid = r['appid']
            en = core.calibration._reference(r)
            left, right = ratings[aid]
            if en and left and left == right:
                paired.append((aid, en, left))
        groups[name] = {
            'with_chinese': len(group), 'paired': len(paired),
            'different_references': [i for i, en, zh in paired if en != zh],
            'correct': {k: {'en': sum(choices[i][k] == en for i, en, zh in paired),
                            'zh': sum(choices[i][k] == zh for i, en, zh in paired)} for k in POLICIES}}
    return {**meta, 'ratings_sha256': digest, 'groups': groups}


def benchmark(*, appid=None, locales=False):
    dev87, dev88, fresh, meta = sample.prepare()
    if appid is not None:
        for row in dev87 + dev88 + fresh:
            if row['appid'] == appid:
                return explain(row)
        raise ValueError('AppID is outside the frozen samples')
    if locales:
        return _locales(fresh, meta)
    # Keep old experiments and current holdout strata distinct even in summary mode.
    development = {'p387': evaluate(dev87), 'p388': evaluate(dev88)}
    groups = {name: evaluate([row for row in fresh if row['group'] == name]) for name in sample.STRATA}
    return {**meta, 'primary': PRIMARY, 'development': development, 'groups': groups}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    view = parser.add_mutually_exclusive_group()
    view.add_argument('--explain', type=int, metavar='APPID', help='Trace a prediction without reference labels')
    view.add_argument('--summary', action='store_true', help='Omit decision lists and per-policy detail')
    view.add_argument('--locales', action='store_true', help='Compare references on the same held-out titles')
    args = parser.parse_args(argv)
    try:
        result = benchmark(appid=args.explain, locales=args.locales)
    except ValueError as error:
        parser.error(str(error))
    if args.summary:
        for group in (*result['development'].values(), *result['groups'].values()):
            group.pop('changes')
            group['policies'] = {
                k: {'correct': v['correct'], **{m: v['vs_full'][m] for m in
                    ('improved', 'regressed', 'different_miss', 'unscored')}}
                for k, v in group['policies'].items()}
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
