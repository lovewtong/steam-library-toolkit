"""Replay bilingual action evidence and crossover readings. No text, training or writes."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
from random import Random

if __package__:
    from . import benchmark_role_priority as previous, cross_language as model
else:
    import benchmark_role_priority as previous
    import cross_language as model


DIGESTS = {
    'aux': '2270d2bfd3f4fdb199363af00aea8532a1f0202e281f55fc8c575e92064263c8',
    'review': 'f056c2136de9f062d65c22c930eae326806f04188a72f822d1088cf4ea530f37',
    'sampling': '8d6ce4b31530e9a6130ef4cfc2fd30fb683ed476e16de9095efc3092c33d1cd2',
    'inputs': '8970707ebabbb2be9384725b9c754ea1a644ce4db8e4753293c0ddbab01b9a77',
    'ratings': '6a933e29f59c20dea8405b1acf1f19595ebc4ac997acad79039eb78b180bcd61',
}
SIZES = {'actions': 24, 'tag': 28, 'existing': 28}
LANGS = model.LANGUAGES
CODES = model.spans.CODES
WINDOWS = ('legacy', 'prefix', 'tokens', 'expanded')


def _read(name):
    path = Path(__file__).resolve().parents[1] / 'tests/fixtures' / f'classification-cross320-{name}.json'
    data = path.read_bytes().replace(b'\r\n', b'\n')
    if hashlib.sha256(data).hexdigest() != DIGESTS[name]:
        raise ValueError('Unexpected bilingual panel')
    obj = json.loads(data)
    if name in ('ratings', 'aux', 'review') and obj.get('source') != DIGESTS['inputs']:
        raise ValueError('Ratings belong to another batch')
    return obj['rows']


def _codes(v):
    if not isinstance(v, str) or v != ''.join(sorted(set(v))) or not set(v) <= set(CODES):
        raise ValueError('Invalid action list')
    return v


def _channel(record):
    n, end, *data, declaration = record
    if (type(n) is not int or type(end) is not int or not 0 < end <= n <= model.LIMIT
            or not isinstance(declaration, list) or declaration != sorted(set(declaration))
            or not set(declaration) <= {'explicit', 'hybrid'}):
        raise ValueError('Invalid channel')
    result = dict(zip(WINDOWS, map(_codes, data), strict=True))
    if n <= model.WINDOW and result['expanded'] != result['prefix']:
        raise ValueError('Short descriptions have identical windows')
    return dict(result, length=n, token_end=end, declaration=declaration)


def sampling():
    old = previous.prior
    sources = (old.previous.prior, old.previous.previous, old.previous, old, previous)
    seen = old.previous.prior.history.all_ids() | {r[0] for s in sources for r in s._read('sampling')}
    fresh, sizes = set(), {k: Counter() for k in SIZES}
    for i, group, state in _read('sampling'):
        if type(i) is not int or i <= 0 or i in seen or group not in sizes:
            raise ValueError('Invalid or repeated sample')
        seen.add(i)
        if state == 'included':
            fresh.add(i)
        elif state != 'related' and not state.startswith(('en_', 'zh_')):
            raise ValueError('Unknown exclusion')
        sizes[group][state] += 1
    if any(sum(sizes[k].values()) != limit for k, limit in SIZES.items()):
        raise ValueError('Missing sample')
    return fresh, sizes


def predict():
    """Replay frozen extraction and alignment without loading judgments."""
    prior = {i for i, r in previous.predict().items() if previous.eligible(r)}
    fresh, _ = sampling()
    rows = {}
    for i, batch, arm, en, zh, links, shared in _read('inputs'):
        if (type(i) is not int or i in rows or batch not in ('fresh', 'prior') or arm not in LANGS
                or i not in (fresh if batch == 'fresh' else prior) or type(links) is not int or links < 0):
            raise ValueError('Invalid game or crossover')
        en, zh = _channel(en), _channel(zh)
        if ((shared and not links)
                or not set(_codes(shared)) <= set(en['expanded']) & set(zh['expanded'])):
            raise ValueError('Both languages must supply their own evidence')
        rows[i] = dict(batch=batch, arm=arm, en=en, zh=zh, links=links, aligned=shared, suggestion=None)
    if rows.keys() != prior | fresh:
        raise ValueError('Incomplete crossover panel')
    for group in (prior, fresh):
        if abs(2 * sum(rows[i]['arm'] == 'en' for i in group) - len(group)) > 1:
            raise ValueError('Unbalanced review assignment')
    return rows


def assess(rows):
    labels = {}
    for i, en, zh in _read('ratings'):
        if type(i) is not int or i in labels:
            raise ValueError('Unexpected label key')
        labels[i] = {}
        for lang, (role, actions) in zip(LANGS, (en, zh), strict=True):
            if role not in ('Y', 'N', '?'):
                raise ValueError('Unknown judgment')
            labels[i][lang] = dict(role=role, actions=_codes(actions))
    if labels.keys() != rows.keys():
        raise ValueError('Incomplete ratings')
    return labels


def _counts(row, label, method, langs, codes):
    tp = fp = fn = 0
    for lang in langs:
        out = set(row[lang][method]).intersection(codes)
        seen = set(label[lang]['actions']).intersection(codes)
        tp += len(out & seen)
        fp += len(out - seen)
        fn += len(seen - out)
    return tp, fp, fn


def _metrics(tp, fp, fn):
    return dict(tp=tp, fp=fp, fn=fn, precision=tp / (tp + fp) if tp + fp else None,
                recall=tp / (tp + fn) if tp + fn else None,
                f1=2 * tp / (2 * tp + fp + fn) if tp + fp + fn else None)


def accuracy(rows, marks, langs=LANGS, codes=CODES):
    # Only the exact 900-character readings have reference labels.
    return {k: _metrics(*map(sum, zip(*[_counts(r, marks[i], k, langs, codes)
                                        for i, r in rows.items()]))) if rows else _metrics(0, 0, 0)
            for k in ('legacy', 'prefix')}


def paired(rows, marks, draws, method='prefix'):
    """Resample games, never individual language channels or actions."""
    if type(draws) is not int or draws <= 0:
        raise ValueError('Expected a positive number of draws')
    pairs = [(*_counts(rows[i], marks[i], 'legacy', LANGS, CODES),
              *_counts(rows[i], marks[i], method, LANGS, CODES)) for i in sorted(rows)]

    def diff(items):
        if not items:
            return None
        values = list(map(sum, zip(*items)))
        a, b = _metrics(*values[:3])['f1'], _metrics(*values[3:])['f1']
        return b - a if None not in (a, b) else None

    delta, rng, values = diff(pairs), Random(320), []
    if delta is not None:
        for _ in range(draws):
            sample = diff(rng.choices(pairs, k=len(pairs)))
            if sample is not None:
                values.append(sample)
    values.sort()
    return dict(delta=delta, draws=draws, valid=len(values), seed=320,
                ci95=[values[int(p * (len(values)-1))] for p in (.025, .975)] if values else None)


def agreement(votes):
    counts = Counter(votes)
    return dict(both_yes=counts['YY'], both_no=counts['NN'],
                en_only=counts['YN'], zh_only=counts['NY'],
                undecided=sum(n for key, n in counts.items() if '?' in key))


def gap(row, view):
    """Actions observed in only one language, regardless of genre votes."""
    return set(row['en'][view]) ^ set(row['zh'][view])


def coverage(rows, view):
    counts = Counter()
    for r in rows.values():
        a, b = (set(r[k][view]) for k in LANGS)
        counts.update(dict(en_only=len(a-b), zh_only=len(b-a), shared=len(a & b),
                           empty=int(not (a | b)), different=int(a != b)))
    return dict(counts)


def measure(rows, marks, draws=5000):
    votes = {i: ''.join(marks[i][lang]['role'] for lang in LANGS) for i in rows}
    scores = accuracy(rows, marks)
    langs = {lang: accuracy(rows, marks, (lang,)) for lang in LANGS}
    delta = paired(rows, marks, draws)
    def nondecreasing(values, key):
        a, b = (values[k][key] for k in ('legacy', 'prefix'))
        return None not in (a, b) and b >= a
    passed = bool(delta['ci95'] and delta['ci95'][0] > 0 and nondecreasing(scores, 'precision')
                  and all(nondecreasing(s, 'recall') for s in langs.values()))
    # Only count a recovery when the original evidence is still present on BOTH sides.
    closed = sum(len(gap(r, 'prefix') & set(r['en']['expanded']) & set(r['zh']['expanded']))
                 for r in rows.values())
    return dict(n=len(rows), votes=agreement(votes.values()),
                by_reader_a={lang: agreement(votes[i] for i, r in rows.items() if r['arm'] == lang)
                             for lang in LANGS},
                scores=scores, languages=langs, actions={c: accuracy(rows, marks, codes=(c,)) for c in CODES},
                paired=delta, criteria_met=passed, coverage={k: coverage(rows, k) for k in WINDOWS},
                closed=closed, aligned_codes=sum(len(r['aligned']) for r in rows.values()),
                linked_games=sum(bool(r['links']) for r in rows.values()))


def supplementary(rows):
    """Post-hoc audit of long-window hits, sentence links and independent token-budget readings."""
    results = {k: dict(tail=Counter(), links=Counter()) for k in ('prior', 'fresh')}
    arms = {lang: [] for lang in LANGS}
    counts, seen = [], set()
    for i, follow, checks in _read('review'):
        if type(i) is not int or i not in rows or i in seen:
            raise ValueError('Unknown or duplicate review')
        seen.add(i)
        row = rows[i]
        result = results[row['batch']]
        if (follow is not None) != (row['batch'] == 'prior'):
            raise ValueError('Token review is available only for prior games')
        if follow is not None:
            arm, en, zh = follow
            if arm not in LANGS or any(v[0] not in ('Y', 'N', '?') for v in (en, zh)):
                raise ValueError('Unknown review arm or response')
            arms[arm].append(en[0] + zh[0])
            marks = {k: dict(actions=_codes(v[1])) for k, v in zip(LANGS, (en, zh))}
            counts.append(_counts(row, marks, 'tokens', LANGS, CODES))
        reviewed = set()
        for kind, identifier, y in checks:
            if (kind, identifier) in reviewed or y not in ('Y', 'N', '?'):
                raise ValueError('Repeated or invalid check')
            reviewed.add((kind, identifier))
            if kind == 'pair' and type(identifier) is int and 0 <= identifier < row['links']:
                result['links'][y] += 1
            elif kind in LANGS and identifier in CODES and identifier in row[kind]['expanded']:
                result['tail'][y] += 1
            else:
                raise ValueError('Check does not match any observed evidence')
        if sum(k == 'pair' for k, _ in reviewed) != row['links']:
            raise ValueError('Missing sentence review')
    if set(rows) != seen or abs(len(arms['en']) - len(arms['zh'])) > 1:
        raise ValueError('Missing or unbalanced token reviews')
    results['budget'] = dict(votes=agreement(arms['en'] + arms['zh']),
                             by_reader_a={k: agreement(v) for k, v in arms.items()},
                             scores=_metrics(*map(sum, zip(*counts))))
    return results


def _broad_sources(rows):
    aux = {}
    for i, en, zh in _read('aux'):
        if type(i) is not int or i in aux:
            raise ValueError('Duplicate gameplay source')
        aux[i] = {}
        for lang, codes in zip(LANGS, (en, zh)):
            if codes != sorted(set(codes)) or set(codes) - set(model.core.ACTION_KEYS):
                raise ValueError('Unknown action code')
            aux[i][lang] = codes
    if set(aux) != set(rows):
        raise ValueError('Misaligned gameplay source')

    return aux


def explain(appid):
    rows = predict()
    if appid not in rows:
        return None
    aux = _broad_sources(rows)[appid]
    row = rows[appid]
    for lang in LANGS:
        ch = row[lang]
        ch['combined'] = model.combine(ch['legacy'], aux[lang], ch['prefix'])
    return row


def sensitivity(rows, marks):
    """Compare to a broader baseline. Historical growth may mean either skills or level."""
    aux = _broad_sources(rows)

    def merge(codes):
        return set(codes.replace('E', 'L'))

    out = {}
    for batch in ('prior', 'fresh'):
        group = {i: r for i, r in rows.items() if r['batch'] == batch}
        combined, answers = {}, {}
        for i, r in group.items():
            combined[i], answers[i] = {}, {}
            for lang in LANGS:
                union = model.combine(r[lang]['legacy'], aux[i][lang], r[lang]['prefix'])
                wide = {model.BROAD[c] for c in aux[i][lang] if c in model.BROAD} | merge(r[lang]['legacy'])
                combined[i][lang] = dict(legacy=wide, prefix=merge(r[lang]['prefix']),
                                         union={'L' if c == 'growth_or_equipment' else c for c in union})
                answers[i][lang] = dict(actions=merge(marks[i][lang]['actions']))
        broad = accuracy(combined, answers)
        broad['union'] = _metrics(*map(sum, zip(*[_counts(r, answers[i], 'union', LANGS, CODES)
                                                  for i, r in combined.items()])))
        out[batch] = dict(without_equipment=accuracy(group, marks, codes='BLPQ'),
                          merged_growth=broad, paired=paired(combined, answers, 5000),
                          union_paired=paired(combined, answers, 5000, 'union'))
    return out


def report():
    rows = predict()
    marks = assess(rows)
    prior = {i: r for i, r in rows.items() if r['batch'] == 'prior'}
    fresh = {i: r for i, r in rows.items() if r['batch'] == 'fresh'}
    original = previous.assess(previous.predict())
    conflicts = {i: r for i, r in prior.items() if original[i][2:] in ('YN', 'NY')}
    primary = {i: r for i, r in prior.items() if original[i][:2] == 'RR'}
    return dict(sampling=sampling()[1], prior=measure(prior, marks), fresh=measure(fresh, marks),
                supplementary=supplementary(rows), sensitivity=sensitivity(rows, marks),
                old=agreement(original[i][2:] for i in prior),
                rechecked=agreement(marks[i]['en']['role'] + marks[i]['zh']['role'] for i in conflicts),
                main_cases={i: {k: sorted(set(r['en'][k] + r['zh'][k])) for k in WINDOWS}
                            for i, r in primary.items()})


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--explain', type=int, metavar='APPID')
    args = p.parse_args()
    output = report() if args.explain is None else explain(args.explain)
    if output is None:
        p.error('Game not in the frozen study')
    print(json.dumps(output, indent=2, allow_nan=False))
