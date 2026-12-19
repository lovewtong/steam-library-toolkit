"""Replay uncertainty, activity evidence and selective decisions on unseen games."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys

if __package__:
    from . import benchmark_learning as prior, confidence_metrics as metrics, selective_gameplay as policy
else:
    import benchmark_learning as prior
    import confidence_metrics as metrics
    import selective_gameplay as policy


BASE = prior.BASE
GROUPS = ('reverse', 'sport', 'combat', 'role', 'general')
FORECASTS = ('raw', 'temperature', 'joint')
DIGESTS = {
    'sampling': 'e29a1d6cdecc097ae644077db92c614cb360e54bd8ed25efc9d7dbe46b4c88f7',
    'holdout': '3c4ace6bc8fe5125093363459ead987bdd492099c758bca17f12031983c0c6d7',
    'assessment': '398e96eabaa3381c66f344ac22fe8f305ab11d89c6e25384376877d2e4f657e7',
    'entailment': '4006e7a4a183bc0df8e62be2d114c44f82e490c3317ef44a763ec988cbbd1857',
    'challenge': '11db61a401429ac8186f0018dcb7c6ec226301060b67f67d5629c6613e73597f',
}


def _read(part):
    path = policy.cal.PARAMS.with_name(f'classification-confidence-{part}.json')
    body = path.read_bytes().replace(b'\r\n', b'\n')
    if hashlib.sha256(body).hexdigest() != DIGESTS[part]:
        raise ValueError('Unexpected confidence experiment data')
    obj = json.loads(body)
    if part in ('assessment', 'entailment') and obj.get('source') != DIGESTS['holdout']:
        raise ValueError('Assessment belongs to another panel')
    return obj['rows']


def sampling(rows):
    counts = {k: Counter() for k in GROUPS}
    seen = prior.history() | {r[0] for r in prior._read('sampling')}
    paired = set()
    for i, group, date, source, status in _read('sampling'):
        if (type(i) is not int or i <= 0 or i in seen or group not in counts
                or not isinstance(source, str) or source.partition('-')[0] != group):
            raise ValueError('Invalid or reused game')
        seen.add(i)
        if status in ('included', 'related'):
            row = rows.get(i)
            if (not row or group != row['group'] or int(date[:4]) != row['year']
                    or row['related'] != (status == 'related')):
                raise ValueError('Invalid paired record')
            paired.add(i)
        elif not status.startswith(('zh_', 'en_')):
            raise ValueError('Unknown exclusion')
        counts[group]['sampled'] += 1
        counts[group][status] += 1
    if paired != rows.keys():
        raise ValueError('Unaccounted pair')
    return counts


def predict(*, hide_role=False):
    """Use the original table or explicitly simulate unavailable RPG genre metadata."""
    rows, entries = {}, []
    for i, group, year, genres, known, related, evidence, signs in _read('holdout'):
        if (type(i) is not int or i in rows or type(related) is not bool or type(known) is not bool
                or type(year) is not int or not 1990 <= year <= 2024):
            raise ValueError('Invalid public game')
        rows[i] = dict(group=group, year=year, related=related, evidence=evidence, signs=signs)
        entries.append((i, [g for g in genres if g != 'RPG'] if hide_role else genres, known))
    sampling(rows)
    current, locked = BASE.priority_table.baseline(rows, entries, BASE.REVIEW.CATEGORIES)
    params = policy.cal.parameters()
    for i, row in rows.items():
        row['result'] = policy.decide(current[i], i in locked, row['evidence'], row['signs'], params)
        BASE.checked(row)
    return rows


def assess(rows):
    result = {}
    for i, marks in _read('assessment'):
        if (type(i) is not int or i in result or not isinstance(marks, str) or len(marks) != 4
                or any(c not in (*policy.cal.CLASSES, '?') for c in marks[:2])
                or any(c not in 'YN?' for c in marks[2:])):
            raise ValueError('Invalid assessment')
        result[i] = marks
    if rows.keys() != result.keys():
        raise ValueError('Mismatched assessment')
    return result


def queue(rows, view='all'):
    result = []
    for i, row in rows.items():
        r = BASE.checked(row)
        flags = policy.review_flags(r)
        if row['related'] or not flags or (view != 'all' and view not in flags):
            continue
        result.append(dict(appid=i, flags=flags, current=r['current'], candidate=r['candidate'],
                           previous=r['labels']['selective'], simulation=r['labels']['supported'],
                           region=r['region'], joint=r['forecasts']['joint'], reason=r['reason'],
                           support=r['support'], signals=r['signals'], suggestion=None))
    return sorted(result, key=lambda x: ('change' not in x['flags'], not {'role', 'role_loss'}.intersection(x['flags']), x['appid']))


def role_ranking(rows, budget):
    """Exploratory manual review only. The rank uses no reader marks or sampling tags."""
    if type(budget) is not int or budget <= 0:
        raise ValueError('Expected a positive review budget')
    candidates = []
    for i, row in rows.items():
        r = BASE.checked(row)
        if row['related'] or not r['eligible'] or r['current'] == 'R':
            continue
        candidates.append(dict(appid=i, current=r['current'], score=r['forecasts']['joint']['R'],
                               flags=policy.review_flags(r), region=r['region'], suggestion=None))
    return sorted(candidates, key=lambda r: (-r['score'], r['appid']))[:budget]


def _set_stats(batch, refs):
    known = [i for i in batch if refs[i] != '?']
    sizes = Counter(len(batch[i]['region']) for i in known)
    covered = sum(refs[i] in batch[i]['region'] for i in known)
    return dict(n=len(known), covered=covered, coverage=covered / len(known) if known else None,
                average_size=sum(n * k for k, n in sizes.items()) / len(known) if known else None,
                sizes={str(n): k for n, k in sorted(sizes.items())})


def change_risk(batch, refs, labels):
    """A wrong switch also includes wrong-to-wrong. Damage only counts displaced correct labels."""
    eligible = [i for i, r in batch.items() if r['eligible'] and refs[i] != '?']
    accepted = [i for i in eligible if labels[i] != batch[i]['current']]
    gains = sum(labels[i] == refs[i] for i in accepted)
    harm = sum(batch[i]['current'] == refs[i] for i in accepted)
    errors = len(accepted) - gains
    return dict(eligible=len(eligible), changed=len(accepted), gains=gains, losses=harm,
                wrong_to_wrong=errors - harm,
                unknown=sum(y == '?' and labels[i] != batch[i]['current'] for i, y in refs.items()),
                coverage=len(accepted) / len(eligible) if eligible else None,
                risk=errors / len(accepted) if accepted else None,
                risk_interval=metrics.wilson(errors, len(accepted)))


def measure(batch, refs, summary=False):
    if batch.keys() != refs.keys() or any(y not in (*policy.cal.CLASSES, '?') for y in refs.values()):
        raise ValueError('Unaligned rows or unknown references')
    policies = {}
    for key in policy.POLICIES:
        labels = {i: r['labels'][key] for i, r in batch.items()}
        stats = BASE.compare(batch, refs, key)
        stats['vs_previous'] = prior.differences(batch, refs, key)
        stats['switches'] = change_risk(batch, refs, labels)
        policies[key] = stats['hits'] if summary else stats
    result = dict(total=len(refs), known=sum(y != '?' for y in refs.values()), policies=policies,
                  actions=dict(Counter(r['action'] for r in batch.values())), sets=_set_stats(batch, refs))
    if summary:
        return result
    result['calibration'] = {key: metrics.calibration([(r['forecasts'][key], refs[i])
                                                       for i, r in batch.items() if refs[i] != '?'])
                             for key in FORECASTS}
    result['costs'] = {}
    for k in policy.RATIOS:
        labels = {i: r['candidate'] if r['reasons_by_cost'][str(k)] == 'accepted' else r['current']
                  for i, r in batch.items()}
        result['costs'][str(k)] = change_risk(batch, refs, labels)
    return result


def role_diagnostic(rows, refs):
    """Do not pool synthetic omissions with natural misses. Restrict to comparable table states."""
    masked = predict(hide_role=True)
    affected = {i: masked[i]['result'] for i, row in rows.items() if row['result']['eligible']
                and row['result']['current'] == 'R' and masked[i]['result']['eligible']
                and masked[i]['result']['current'] != 'R'}
    selected = {i: refs[i] for i in affected}
    return dict(affected=len(selected), unknown=sum(y == '?' for y in selected.values()),
                positive=sum(y == 'R' for y in selected.values()),
                policies={k: BASE.compare(affected, selected, k)['reverse'] for k in policy.POLICIES})


def report(summary=False):
    rows = predict()
    marks = assess(rows)
    clean = {i: r for i, r in rows.items() if not r['related']}
    batch = {i: BASE.checked(r) for i, r in clean.items()}
    refs = {i: BASE.consensus(marks[i][:2]) for i in clean}
    subsets = {k: [i for i, row in clean.items() if row['group'] == k] for k in GROUPS}
    subsets['panel'] = list(clean)
    subsets['voted'] = [i for i, r in batch.items() if r['winner'] != '?']
    subsets['split'] = [i for i, r in batch.items() if r['winner'] == '?']
    groups = {k: measure({i: batch[i] for i in ids}, {i: refs[i] for i in ids}, summary)
              for k, ids in subsets.items()}
    result = dict(sampling=sampling(rows), groups=groups,
                  review={k: len(queue(rows, k)) for k in ('all', 'abstain', 'change', 'role', 'role_loss', 'evidence')})
    if not summary:
        result['masked_role'] = role_diagnostic(clean, refs)
        result['readers'] = {lang: measure(batch, {i: marks[i][j] for i in batch}, True)
                             for j, lang in enumerate(('en', 'zh'))}
        result['reasons'] = dict(Counter(r['reason'] for r in batch.values()))
        result['conflicts'] = dict(Counter(c for r in batch.values() if r['current'] != r['candidate']
                                           for c in r['support']['conflicts']))
        role_queue = {r['appid'] for r in queue(rows, 'role')}
        result['exploratory_role'] = {}
        for budget in (5, 10, 20, 30, 50):
            ids = [v['appid'] for v in role_ranking(rows, budget)]
            result['exploratory_role'][str(budget)] = dict(
                count=len(ids), true=sum(refs[i] == 'R' for i in ids),
                unknown=sum(refs[i] == '?' for i in ids), other=sum(refs[i] not in ('R', '?') for i in ids))
        result['role_review'] = dict(unknown=sum(refs[i] == '?' for i in role_queue),
                                     true=sum(refs[i] == 'R' for i in role_queue),
                                     other=sum(refs[i] not in ('?', 'R') for i in role_queue))
    return result


def challenge():
    """Paired synthetic examples have no starting class. Test forecasts without a table bonus."""
    params = policy.cal.parameters()
    by_axis = {}
    for pair in _read('challenge'):
        targets = [label for label, _, _ in pair]
        key = next((axis for axis in ('DM', 'AS', 'RA', 'RT', 'RS') if set(targets) == set(axis)), None)
        if len(pair) != 2 or not key:
            raise ValueError('Invalid contrast pair')
        decisions = [policy.decide('-', False, ev, signs, params) for _, ev, signs in pair]
        for group in (key, 'all'):
            counts = by_axis.setdefault(group, Counter(items=0, votes=0, voted=0, top=0, both=0,
                                                       covered=0, direct=0, direct_conflict=0))
            counts['both'] += targets == [r['candidate'] for r in decisions]
            for y, r in zip(targets, decisions, strict=True):
                counts['items'] += 1
                counts['votes'] += r['winner'] == y
                counts['voted'] += r['winner'] != '?'
                counts['top'] += r['candidate'] == y
                counts['covered'] += y in r['region']
                direct = r['support']['direct']
                counts['direct'] += y in direct
                counts['direct_conflict'] += any(c in key and c != y for c in direct)
    return by_axis


def entailment_report():
    """Supplementary English evidence, evaluated against the same frozen decisions."""
    if __package__:
        from . import gameplay_entailment as nli
    else:
        import gameplay_entailment as nli

    rows = predict()
    pairs = _read('entailment')
    if [i for i, _ in pairs] != list(rows):
        raise ValueError('Unexpected entailment order')
    batch = {}
    for i, scores in pairs:
        r = BASE.checked(rows[i])
        extra = nli.check(r, scores)
        if not rows[i]['related']:
            batch[i] = dict(r, labels=dict(r['labels'], veto=extra['veto'], confirm=extra['confirm']))
    marks = assess(rows)
    refs = {i: BASE.consensus(marks[i][:2]) for i in batch}
    out = {}
    for key in ('supported', 'veto', 'confirm'):
        out[key] = dict(**BASE.compare(batch, refs, key), vs_supported=prior.differences(batch, refs, key, 'supported'))
    return out


def inspect(entry, models, nli_path=None):
    texts = prior.old.local.parse(entry)
    evidence, signs = policy.evaluate({0: texts}, models)[0]
    result = policy.decide(entry['current'], entry['protected'], evidence, signs, policy.cal.parameters())
    response = dict(result=result, flags=policy.review_flags(result))
    if nli_path:
        if __package__:
            from . import gameplay_entailment as nli
        else:
            import gameplay_entailment as nli
        scores = nli.load(nli_path)(texts['en'])
        response.update(entailment=nli.check(result, scores), scores=scores)
    return response


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--summary', action='store_true')
    group.add_argument('--review', choices=('all', 'abstain', 'change', 'role', 'role_loss', 'evidence'))
    group.add_argument('--role-budget', type=int, metavar='N', help='Exploratory ranked manual RPG review')
    group.add_argument('--explain', type=int, metavar='APPID')
    group.add_argument('--challenge', action='store_true')
    group.add_argument('--entailment', action='store_true', help='Replay the English evidence comparison')
    group.add_argument('--refit', action='store_true', help='Reproduce frozen parameters from past studies')
    group.add_argument('--input', type=Path, help='Anonymous paired JSON')
    parser.add_argument('--models', type=Path)
    parser.add_argument('--nli', type=Path, help='Local entailment directory for --input')
    args = parser.parse_args(argv)
    if args.nli and not args.input:
        parser.error('--nli requires --input and --models')
    if bool(args.input) != bool(args.models):
        parser.error('Pass --input and --models together')
    try:
        if args.input:
            result = inspect(prior.old.local.read_entry(args.input), args.models, args.nli)
        elif args.entailment:
            result = entailment_report()
        elif args.refit:
            result = policy.cal.reproduce()
        elif args.challenge:
            result = challenge()
        elif args.review:
            result = queue(predict(), args.review)
        elif args.role_budget is not None:
            result = role_ranking(predict(), args.role_budget)
        elif args.explain is not None:
            result = predict().get(args.explain)
            if result is None:
                parser.error('Unknown AppID')
        else:
            result = report(args.summary)
    except (OSError, ImportError, ValueError):
        parser.error('Missing or invalid sample, models, input or optional dependencies')
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
