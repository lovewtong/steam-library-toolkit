"""Reproduce RPG departure safeguards on public, separately assessed samples."""
import argparse
import json
from pathlib import Path
import sys

if __package__:
    from . import rpg_control, rpg_guard_model as model
else:
    import rpg_control
    import rpg_guard_model as model


prior = model.prior
POLICIES = (*model.POLICIES, 'control')
DIGESTS = {
    'probe': '933723d8d9e36929eb26ea20887c6c7e28f3175ea08f8107b335ec9abb4ac52d',
    'ratings': '14d7c4b73acf1bd180e79a2b181f84ede2a057fdb5d89def6c078b40a6705396',
    'replay': '3bc78e2087c4986d0d55715e091315ea9ec247ca1234d83b61b157af289ba538',
    'second': 'ce37cb961fb496a9f1cc3324127080183378921b7edf39f097999180b33b2c60',
    'second-ratings': '2f498cf670f1f357dcc7665a6a18a4a1ff683d544728eea54416495408e893a0',
    'control': '7c9ec05a958947c63acc5f8e125dc53d13cc8fe600c70ba803eaeb12c3c9f50f',
}


def _read(name):
    path = prior.previous.BASE.PROBE.with_name(f'classification-rpg-guard-{name}.json')
    obj, digest = prior.previous.BASE.sample._read(path)
    if digest != DIGESTS[name]:
        raise ValueError('Unexpected RPG guard fixture digest')
    if name in ('ratings', 'second-ratings'):
        batch = 'probe' if name == 'ratings' else 'second'
        if obj['probe_sha256'] != DIGESTS[batch]:
            raise ValueError('Assessment batch mismatch')
    return obj['rows']


def aligned(rows, entries):
    result = {}
    for key, (i, value) in zip(rows, entries, strict=True):
        if type(i) is not int or i != key:
            raise ValueError('Mismatched or reordered identity')
        result[i] = value
    return result


def _decisions(trial, cues, current, controls, cutoffs, protected):
    results = {}
    for mode, cutoff in cutoffs.items():
        result = model.decide(trial, cues, current, mode, cutoff, protected=protected)
        if controls is not None:
            label, reason = rpg_control.compare(result, trial['pair'][0], cues, controls)
            result['labels']['control'] = label
            result['control_reason'] = reason
        results[mode] = result
    return results


def _new(entries, seen, models):
    rows, genres = {}, []
    for i, tags, year, signals, ranks, cues, types, known, related in entries:
        if (type(i) is not int or i <= 0 or i in seen or i in rows or type(related) is not bool
                or type(year) is not int or not 1970 <= year <= 2026):
            raise ValueError('Unexpected, repeated or previously used sample')
        trial = prior.model.inspect(tags, signals, models, ranks)
        rows[i] = {'trial': trial, 'cues': cues, 'related': related, 'year': year,
                   'anchor': 4231 if 4231 in tags else 122}
        genres.append((i, types, known))
    current, protected = prior.priority_table.baseline(rows, genres, prior.model.review.CATEGORIES)
    for i, item in rows.items():
        item.update(current=current[i], protected=i in protected)
    return rows


def predict():
    """Predict all panels without loading any of their assessment files."""
    models, train = prior.fit()
    cutoffs = model.fit_cutoffs()
    history = prior.records(models, train)
    replay = aligned(history, _read('replay'))
    original, protected = prior.priority_table.baseline(history, prior._read('genres'),
                                                        prior.model.review.CATEGORIES)
    old = {i: dict(trial=r, cues=replay[i], current=original[i], protected=i in protected)
           for i, r in history.items()}
    seen = train | history.keys()
    first = _new(_read('probe'), seen, models)
    second = _new(_read('second'), seen | first.keys(), models)
    controls = aligned(first | second, _read('control'))
    for i, r in (old | first | second).items():
        r['control'] = controls.get(i)
        r['results'] = _decisions(r['trial'], r['cues'], r['current'], r['control'], cutoffs, r['protected'])
    return old, first, second


def review_queue(rows, mode='combined'):
    """Keep all unprotected disagreements. The two screens are not independent votes."""
    if mode not in model.MODES:
        raise ValueError('Unknown review mode')
    entries = []
    for i, row in rows.items():
        if row['related'] or row['protected'] or row['trial']['protected']:
            continue
        result = row['results'][mode]
        labels, old = result['labels'], row['current']
        if old not in row['trial']['pair'] or labels['baseline'] == old:
            continue
        if old == 'R':
            checks = [key for key in ('threshold', 'control') if labels[key] != old]
            group = {2: 'both', 1: 'one', 0: 'neither'}[len(checks)]
        else:
            checks, group = [], 'toward_rpg_unchecked'
        entries.append({
            'appid': i, 'current': old, 'candidate': labels['baseline'], 'group': group, 'checks': checks,
            'reason': result['control_reason'], 'margin': result['margin'], 'suggestion': None,
        })
    return sorted(entries, key=lambda x: (-len(x['checks']), -abs(x['margin']), prior.tie(x['appid'])))


def measure(rows, refs, mode):
    """Count changes from the table. Skipping a case never counts as a correction."""
    if not rows or rows.keys() != refs.keys() or mode not in model.MODES:
        raise ValueError('Expected aligned nonempty inputs')
    if any(not isinstance(v, str) or len(v) != 2 or v[0] not in (*prior.model.review.CATEGORIES, '?')
           or v[1] not in 'YN?' for v in refs.values()):
        raise ValueError('Invalid assessment')
    known = {i: code[0] for i, code in refs.items() if code[0] != '?'}
    table = {i: r['current'] for i, r in rows.items()}
    original = {i for i, y in known.items() if table[i] == y}
    original_rpg = {i for i in original if table[i] == 'R'}
    eligible = {i for i, r in rows.items() if not r['protected'] and table[i] in r['trial']['pair']}
    labels = {i: r['results'][mode]['labels'] for i, r in rows.items()}
    policies = set(next(iter(labels.values())))
    if policies not in (set(model.POLICIES), set(POLICIES)) or any(set(v) != policies for v in labels.values()):
        raise ValueError('Inconsistent comparison methods')
    methods = {}
    for name in POLICIES:
        if name not in policies:
            continue
        changed = {i for i in rows if labels[i][name] != table[i]}
        if not changed <= eligible:
            raise ValueError('Ineligible entry was modified')
        gained = {i for i in changed if known.get(i) == labels[i][name]}
        lost = changed & original
        methods[name] = {
            'changed': len(changed), 'changed_unknown': len(changed - known.keys()),
            'gained': len(gained), 'lost': len(lost), 'lost_rpg': len(lost & original_rpg),
            'wrong_to_other_wrong': len((changed & known.keys()) - gained - lost),
            'matched': len(original) + len(gained) - len(lost),
            'uncorrected': len(known) - len(original) - len(gained),
        }
    return {
        'available': len(rows), 'scored': len(known), 'unknown': len(rows) - len(known),
        'rpg': sum(y == 'R' for y in known.values()), 'original_correct_rpg': len(original_rpg),
        'protected': sum(r['protected'] for r in rows.values()), 'eligible': len(eligible),
        'in_pair': sum(y in rows[i]['trial']['pair'] for i, y in known.items()),
        'methods': methods,
    }


def review_outcomes(rows, refs, mode):
    """Audit the frozen disagreements after ranking. Never use these counts to order games."""
    result = {name: dict(total=0, gained=0, lost=0, wrong_to_other_wrong=0, unknown=0)
              for name in ('both', 'threshold_only', 'control_only', 'neither', 'toward_rpg_unchecked')}
    for item in review_queue(rows, mode):
        key = item['group']
        if key == 'one':
            key = item['checks'][0] + '_only'
        reference = refs[item['appid']][0]
        if reference == '?':
            outcome = 'unknown'
        elif reference == item['candidate']:
            outcome = 'gained'
        elif reference == item['current']:
            outcome = 'lost'
        else:
            outcome = 'wrong_to_other_wrong'
        result[key]['total'] += 1
        result[key][outcome] += 1
    return result


def _groups(rows):
    valid = {i: r for i, r in rows.items() if not r['related']}
    yield 'all', valid
    for anchor in (122, 4231):
        for partner in ('A', 'S'):
            subset = {i: r for i, r in valid.items()
                      if r['anchor'] == anchor and r['trial']['pair'][0] == partner}
            yield f'{anchor}_{partner}', subset
    for recent, name in ((False, 'before_2025'), (True, 'since_2025')):
        yield name, {i: r for i, r in valid.items() if (r['year'] >= 2025) == recent}


def report(appid=None):
    old, first, second = predict()
    if appid is not None:
        for source, data in (('history', old), ('first', first), ('second', second)):
            if type(appid) is int and appid in data:
                record = data[appid]
                return dict(panel=source, **record)
        raise ValueError('Unknown public sample')
    history = prior.panels({i: r['trial'] for i, r in old.items()})
    answers = prior.ratings(old)
    old_refs = {i: code[0] + code[3] for i, code in answers.items()}
    result = {'cutoffs': model.fit_cutoffs(), 'history': {}}
    for group in ('generic', 'strict'):
        keys = history[group]
        result['history'][group] = {
            m: measure({i: old[i] for i in keys}, {i: old_refs[i] for i in keys}, m) for m in model.MODES}
    for name, rows, filename in (('first', first, 'ratings'), ('second', second, 'second-ratings')):
        refs = aligned(rows, _read(filename))
        parts = {}
        for group, data in _groups(rows):
            parts[group] = {mode: measure(data, {i: refs[i] for i in data}, mode)
                            for mode in model.MODES} if data else None
        result[name] = {'sampled': len(rows), 'related': sum(r['related'] for r in rows.values()),
                        'groups': parts,
                        'review_audit': {m: review_outcomes(rows, refs, m) for m in model.MODES}}
    return result


def inspect_local(entry):
    result = model.inspect_local(entry)
    body = {k: entry[k] for k in ('short_description', 'about_the_game') if k in entry}
    controls = rpg_control.detect(body)
    signals = {k: result['cues'][k] for k in ('active', 'mixed')}
    partner, _ = prior.model.pair(entry['tags'])
    label, reason = rpg_control.compare(result, partner, signals, controls['observed'])
    result['labels']['control'] = label
    return dict(result, control_reason=reason, control=controls)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--input', type=Path, help='Anonymous English example with current class and tags')
    group.add_argument('--explain', type=int, metavar='APPID', help='One public example without its assessment')
    group.add_argument('--review', choices=('first', 'second'), help='All eligible disagreements, no answers')
    group.add_argument('--summary', action='store_true', help='Aggregate policy comparisons on both new panels')
    args = parser.parse_args(argv)
    try:
        if args.review:
            _, first, second = predict()
            result = review_queue(first if args.review == 'first' else second)
        elif args.input:
            result = inspect_local(prior.previous.BASE.sample._read(args.input)[0])
        else:
            result = report(args.explain)
            if args.summary:
                result = {name: result[name]['groups']['all'] for name in ('first', 'second')}
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
