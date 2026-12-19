"""Read-only comparison of player actions, contrast prompts and four multilingual votes."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

if __package__:
    from . import benchmark_bilingual as prior, bilingual_inference as local, play_review, play_semantics as model
else:
    import benchmark_bilingual as prior
    import bilingual_inference as local
    import play_review
    import play_semantics as model


GROUPS = ('sport', 'combat', 'role', 'general')
BASE = prior.old
POLICIES = (*model.POLICIES, 'selective')
DIGESTS = {
    'validation-sampling': 'f2a057077effe9145bf7c5836080090459299017f406661caa51378f6d0baccb',
    'validation-holdout': 'e02fbe64194785125f65f81f9e17eb10dc57ce70833bc52deb0f72e0347227c2',
    'validation-assessment': '3b56b90ec8ec5f89c19d760cff8174940dc78882e0d391dd84967ab6502a24e8',
    'sampling': '5d9fdd5f04e120caab2bebcce2429a4e91a9197f35a15e8e5fe1b26118204ed2',
    'holdout': '7c53df4976567e759f28f7bb708be1b769f170a6b58148d98255d13ee7998b1f',
    'assessment': 'dc344fff84a9bc0f642256e2e00a4d82ba0255e204e152409c3d56ea11aee33b',
    'challenge': '2d0e8d3b7746ab7db5297ea7e90758b8b3668d5e8f0ba5acc569132e69cb9d07',
}


def _read(part):
    base = BASE.model.risk.previous.prior.previous.BASE
    path = base.PROBE.with_name(f'classification-gameplay-{part}.json')
    obj, digest = base.sample._read(path)
    source = part.replace('assessment', 'holdout')
    if digest != DIGESTS[part] or (part.endswith('assessment') and obj.get('source') != DIGESTS[source]):
        raise ValueError('Unexpected gameplay sample or source')
    return obj['rows']


def _part(name, validation):
    return _read(('validation-' if validation else '') + name)


def predict(validation=False):
    """Rebuild the starting classification. No sampling tag or assessment enters inference."""
    seen = BASE.fit()[1] | {r[0] for r in BASE._read('holdout')} | {r[0] for r in prior._read('sampling')}
    if validation:
        seen.update(r[0] for r in _read('sampling'))
    rows, entries = {}, []
    for i, group, year, genres, known, related, evidence in _part('holdout', validation):
        if (type(i) is not int or i <= 0 or i in seen or i in rows or type(related) is not bool
                or group not in GROUPS or type(year) is not int or not 1990 <= year <= 2024):
            raise ValueError('Unexpected sample, duplicate or prior AppID')
        rows[i] = dict(group=group, year=year, related=related, evidence=evidence)
        entries.append((i, genres, known))
    current, locked = BASE.priority_table.baseline(rows, entries, BASE.REVIEW.CATEGORIES)
    for i, row in rows.items():
        row['result'] = play_review.decide(current[i], i in locked, row['evidence'])
    return rows


def review(rows, view):
    result = []
    for i, row in rows.items():
        r = BASE.checked(row)
        if row['related'] or not r['eligible']:
            continue
        flags = []
        if r['hold']:
            flags.append('hold')
        if r['labels']['selective'] != r['labels']['vote']:
            flags.append('change')
        # Exploratory review after validation. Missing action text is not a veto.
        selected = r['labels']['selective']
        if selected != r['current'] and selected in ('A', 'S', 'M', 'D', 'R') and selected not in r['actions']:
            flags.append('unconfirmed')
        if r['rivals']:
            flags.append('contrast')
        if r['current'] != 'R' and r['votes'].get('R', 0) >= 2:
            flags.append('role')
        if flags and (view == 'all' or view in flags):
            result.append(dict(appid=i, flags=flags, actions=r['actions'], votes=r['votes'],
                               labels=r['labels'], reason=r['hold'], selective_reason=r['selective_reason'],
                               suggestion=None))
    return sorted(result, key=lambda x: (-x['votes'].get('R', 0) if view == 'role' else 0, x['appid']))


def assess(rows, validation=False):
    values = BASE.model.risk.previous.guard.aligned(rows, _part('assessment', validation))
    for v in values.values():
        if (not isinstance(v, str) or len(v) != 4 or any(c not in (*BASE.CODES, '?') for c in v[:2])
                or any(c not in 'YN?' for c in v[2:])):
            raise ValueError('Invalid assessment')
    return values


def measure(rows, labels):
    if (rows.keys() != labels.keys() or any(c not in (*BASE.CODES, '?') for c in labels.values())
            or any(row['related'] for row in rows.values())):
        raise ValueError('Expected aligned, unrelated items')
    batch = {i: BASE.checked(row) for i, row in rows.items()}
    policies = {}
    for key in POLICIES:
        scores = BASE.compare(batch, labels, key)
        changes = Counter()
        for i, r in batch.items():
            vote, new, y = r['labels']['vote'], r['labels'][key], labels[i]
            if vote != new:
                changes['unknown' if y == '?' else 'gains' if y == new else
                        'losses' if y == vote else 'wrong_to_wrong'] += 1
        scores['vs_vote'] = {k: changes[k] for k in ('gains', 'losses', 'wrong_to_wrong', 'unknown')}
        policies[key] = scores
    return dict(rows=len(rows), known=sum(y != '?' for y in labels.values()),
                eligible=sum(r['eligible'] for r in batch.values()), policies=policies,
                reasons=dict(Counter(r['hold'] for r in batch.values() if r['hold'])),
                reverse_review=prior.review_load(batch, labels))


def sampling(rows, validation=False):
    counts = {g: Counter() for g in GROUPS}
    seen = set()
    for i, group, date, source, state in _part('sampling', validation):
        if (type(i) is not int or i <= 0 or i in seen or group not in counts or not isinstance(source, str)
                or source.split('-')[0] != group or not isinstance(state, str) or not state):
            raise ValueError('Invalid sampling record')
        seen.add(i)
        if state in ('included', 'related'):
            r = rows.get(i)
            if (not r or r['group'] != group or r['year'] != int(date[:4])
                    or r['related'] != (state == 'related')):
                raise ValueError('Mismatched pair')
        elif i in rows or not state.startswith(('en_', 'zh_')):
            raise ValueError('Unaccounted exclusion')
        counts[group]['sampled'] += 1
        counts[group][state] += 1
    if not seen.issuperset(rows):
        raise ValueError('Unaccounted game')
    return counts


def report(summary=False, validation=False):
    rows = predict(validation)
    counts = sampling(rows, validation)
    refs = assess(rows, validation)
    panels = {}
    for name in GROUPS:
        panel = {i: r for i, r in rows.items() if r['group'] == name and not r['related']}
        labels = {i: BASE.consensus(refs[i][:2]) for i in panel}
        m = measure(panel, labels)
        info = dict(sampling=dict(counts[name]), consensus=m,
                    agreement=dict(Counter('unknown' if '?' in refs[i][:2] else
                                           'agree' if y != '?' else 'disagree' for i, y in labels.items())))
        if summary:
            for p in m['policies'].values():
                del p['by_class']
        else:
            info['readers'] = {lang: measure(panel, {i: refs[i][j] for i in panel})
                               for j, lang in enumerate(('en', 'zh'))}
        panels[name] = info
    return dict(panels=panels, selective_evaluation='fresh' if validation else 'retrospective')


def challenge():
    """Synthetic, not pooled with public titles. Contrast sees a supplied pair of alternatives."""
    results = []
    for examples in _read('challenge'):
        if len(examples) != 2:
            raise ValueError('Expected paired examples')
        # Unknown starting labels prevent a correct answer by simply retaining an initial class.
        outputs = [model.decide('-', False, x['evidence']) for x in examples]
        target = [x['label'] for x in examples]
        key = next((k for k in model.contrasts.PAIRS if set(k) == set(target)), None)
        if key is None:
            raise ValueError('Unsupported challenge pair')
        results.append(dict(pair=key, expected=target, vote=[r['winner'] for r in outputs],
                            axis=[r['axes'][key] for r in outputs], actions=[r['actions'] for r in outputs]))
    return dict(pairs=len(results), details=results,
                both_correct={k: sum(r[k] == r['expected'] for r in results) for k in ('vote', 'axis')})


def inspect(entry, models):
    texts = local.parse(entry)
    evidence = model.evaluate({0: texts}, models)[0]
    return dict(result=play_review.decide(entry['current'], entry['protected'], evidence), evidence=evidence)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--summary', action='store_true')
    group.add_argument('--review', choices=('hold', 'change', 'role', 'contrast', 'unconfirmed', 'all'))
    group.add_argument('--explain', type=int, metavar='APPID')
    group.add_argument('--challenge', action='store_true', help='Synthetic minimal pairs only')
    group.add_argument('--input', type=Path, help='Anonymous paired descriptions for local inference')
    parser.add_argument('--models', type=Path, help='Pinned multilingual model root for --input')
    parser.add_argument('--validation', action='store_true', help='Use the second, independent sample')
    args = parser.parse_args(argv)
    if args.validation and (args.challenge or args.input):
        parser.error('--validation only applies to public replay')
    if bool(args.input) != bool(args.models):
        parser.error('Pass --models and --input together')
    try:
        if args.input:
            result = inspect(local.read_entry(args.input), args.models)
        elif args.challenge:
            result = challenge()
        elif args.review:
            result = review(predict(args.validation), args.review)
        elif args.explain is not None:
            result = predict(args.validation).get(args.explain)
            if result is None:
                parser.error('Unknown holdout AppID')
        else:
            result = report(args.summary, args.validation)
    except (OSError, ValueError, ImportError):
        parser.error('Invalid or unavailable evidence, model files, input or optional dependencies')
    print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
