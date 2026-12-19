"""Read-only list expansion and selective reranking of RPG conflicts."""
import hashlib
import re
import unicodedata

if __package__:
    from . import benchmark_rpg_guard as guard, rpg_guard, rpg_control
else:
    import benchmark_rpg_guard as guard
    import rpg_guard
    import rpg_control


prior = guard.prior
model = prior.model
CLASSES = tuple(model.review.CATEGORIES)
GENRE = {'Action': 'A', 'Adventure': 'A', 'RPG': 'R', 'Strategy': 'T', 'Simulation': 'M',
         'Sports': 'D', 'Racing': 'D', 'Casual': 'P'}
# Historical outside-pair mode from ID2-2. No probe labels are consulted.
COMMON = {'A': 'P', 'S': 'A'}
RULES = {
    'A': r'stealth|sneak(?:ing)?|infiltrat(?:e|ion)|parkour|platform(?:er|ing)|melee|parry|dodge',
    'S': r'gunplay|gunfights?|shooters?|shoot (?:down|enemies|your)|aim and fire|bullet hell',
    'P': r'puzzles?|solve (?:the )?riddles?|match[- ]three|logic challenges?',
    'T': r'tower defen[sc]e|turn[- ]based tactics|deck[- ]?build(?:er|ing)|command (?:your )?(?:army|troops)',
    'M': r'simulator|simulation|manage (?:your |a )?(?:farm|shop|factory|city|restaurant)|city[- ]builder',
    'D': r'racing|race (?:your |against )|football|basketball|soccer',
    'auto': r'auto[- ]?(?:attacks?|battle|combat|fire|shooting)|(?:shoots?|attacks?|fires?|firing) '
            r'automatically|automatically (?:shoots?|attacks?|fires?)|(?:combat|attacks?|shots?|weapons?) '
            r'(?:(?:is|are) )?(?:automated|automatic|on (?:its|their) own)',
}
_PATTERNS = {k: re.compile(r'\b(?:' + v + r')\b') for k, v in RULES.items()}


def cues(body):
    """A cue is a feature, never by itself a decision. Keep negations out."""
    if not isinstance(body, dict) or set(body) - {'short_description', 'about_the_game'}:
        raise ValueError('Expected description fields')
    found = set()
    for _, part in model.text.fragments(**body):
        for clause in re.split(r'[.!?;\n]|\b(?:but|whereas|however|while)\b',
                               unicodedata.normalize('NFKC', part).lower()):
            text = ' '.join(clause.split())
            if rpg_guard._OTHER.search(text):
                continue
            for key, pattern in _PATTERNS.items():
                scope = text.replace('automatically', '') if key == 'auto' else text
                if pattern.search(text) and not rpg_guard._CONTEXT.search(scope):
                    found.add(key)
    return [k for k in RULES if k in found]


def prepare(row, genres, ranks, extra, mode):
    """Construct the prediction allowlist. Neither identity nor assessments are features."""
    if not isinstance(genres, list) or not all(isinstance(g, str) for g in genres):
        raise ValueError('Expected store genres')
    if not isinstance(extra, list) or extra != [k for k in RULES if k in extra]:
        raise ValueError('Unknown or duplicate cue')
    if mode not in guard.model.MODES:
        raise ValueError('Unknown model variant')
    if mode == 'profile':
        ranks = None
    elif not isinstance(ranks, dict) or set(ranks) != set(model.RANK) or not all(
            model.review.decode(ranks[k]) for k in model.RANK):
        raise ValueError('Expected complete lexical and vector rankings')
    current, protected = row['current'], row['protected']
    if current not in (*CLASSES, '-') or type(protected) is not bool:
        raise ValueError('Invalid current class or protection')
    trial = row['trial']
    partner, _ = trial['pair']
    pair = [partner, 'R']
    raw = row['results'][mode]
    active = set(row['cues']['active'])
    control = set(row['control'])
    auto = 'auto' in extra or 'automatic' in control
    direct = set(extra) - {'auto'}
    direct.update(active.intersection(('A', 'S')))
    direct.update(c for c in ('A', 'S') if 'direct_' + c in control)
    if 'route' in active:
        direct.add('R')
    weak = {k for k in ('A', 'S') if 'broad_' + k in control}
    if active.intersection(('party', 'growth', 'kit', 'quest')):
        weak.add('R')
    if auto:
        direct.discard('S')
    return dict(pair=pair, current=current, protected=protected or trial['protected'],
                margin=raw['margin'], old=raw['labels']['baseline'], threshold=raw['labels']['threshold'],
                control=raw['labels']['control'], auto=auto, route='route' in active,
                conflict=bool(set(row['cues']['mixed']) & {*pair, 'route'}),
                genre=list(dict.fromkeys(GENRE[k] for k in genres if k in GENRE)),
                ranks=ranks, direct=sorted(direct), weak=sorted(weak))


def features(item, c):
    partner, rpg = item['pair']
    values = dict(partner=int(c == partner), rpg=int(c == rpg), current=int(c == item['current']),
                signed_margin=item['margin'] * ((c == partner) - (c == rpg)),
                genre=int(c in item['genre']), direct=int(c in item['direct']), weak=int(c in item['weak']),
                auto_rpg=int(item['auto'] and c == rpg))
    if item['ranks']:
        lex, fp = (item['ranks'][k].index(c) for k in model.RANK)
        values.update(lex=1 / (1 + lex), fp=1 / (1 + fp), joint=int(lex == fp == 0))
    return values


def fit(items):
    """One set of coefficients for all classes. Each game contributes one positive and seven negatives."""
    data = [(features(x, c), 1 if c == y else -1) for x, y in items for c in CLASSES]
    if not data or any(y not in CLASSES for _, y in items):
        raise ValueError('Expected known training classes')
    return model.ridge(data, tuple(data[0][0]))


def scores(item, weights):
    return {c: round(model.score(features(item, c), weights)[0], 10) for c in CLASSES}


def train(data):
    """Make folds at game level, before expanding classes. Calibrate only on old correct rows."""
    ordered = sorted(data, key=lambda i: hashlib.sha256(f'id2-37-fold:{i}'.encode()).digest())
    values = [data[i] for i in ordered]
    margins = []
    for fold in range(5):
        weights = fit([v for j, v in enumerate(values) if j % 5 != fold])
        for item, y in values[fold::5]:
            if item['protected'] or y != item['current'] or y not in item['pair']:
                continue
            s = scores(item, weights)
            margins.append(round(max(v for k, v in s.items() if k != y) - s[y], 10))
    n = len(margins)
    k = (9 * (n + 1) + 9) // 10
    if k > n:
        raise ValueError('Insufficient calibration examples')
    return dict(weights=fit(values), cutoff=max(0.0, sorted(margins)[k - 1]),
                examples=len(values), calibration=n, order=k)


def candidate_lists(item, s):
    """Same maximum of one extra slot. Keep a matched-budget control for partial lists."""
    pair = item['pair']
    default = COMMON[pair[0]]
    outside = [k for k in CLASSES if k not in pair]
    third = max(outside, key=s.get)
    # Fixed order breaks display ties only. Tied winners never change the class.
    options = {
        'pair': list(pair),
        'common': pair + [default],
        'genre': pair + [next((c for c in item['genre'] if c in outside), default)],
        'expanded': pair + [third],
        'free_three': sorted(CLASSES, key=s.get, reverse=True)[:3],
    }
    if item['ranks']:
        for name in model.RANK:
            options[name] = pair + [next(c for c in item['ranks'][name] if c in outside)]
        same = options['lex'] == options['fp']
        options['agreed'] = options['lex'] if same else list(pair)
        options['matched'] = options['common'] if same else list(pair)
    return options


def choose(item, trained):
    s = scores(item, trained['weights'])
    choices = candidate_lists(item, s)
    old = item['current']
    third = choices['expanded'][-1]
    order = sorted(CLASSES, key=s.get, reverse=True)
    best = order[0]
    gap = round(s[best] - s[order[1]], 10)
    pair = sorted(item['pair'], key=s.get, reverse=True)
    labels = dict.fromkeys(('retain', 'old', 'threshold', 'control', 'pair', 'expanded', 'gap', 'guarded'), old)
    eligible = not item['protected'] and old in pair
    if not eligible:
        reason = 'protected' if item['protected'] else 'outside_pair'
    else:
        for k in ('old', 'threshold', 'control'):
            labels[k] = item[k]
        if s[pair[0]] > s[pair[1]]:
            labels['pair'] = pair[0]
        if gap > 0:
            labels['expanded'] = best
        if gap > trained['cutoff']:
            labels['gap'] = best
        if gap == 0:
            reason = 'tie'
        elif best == old:
            reason = 'unchanged'
        elif gap <= trained['cutoff']:
            reason = 'narrow_gap'
        elif old == 'R' and item['auto']:
            reason = 'automatic_combat'
        elif old == 'R' and (item['route'] or item['conflict']):
            reason = 'competing_evidence'
        elif best == third and best not in item['direct']:
            reason = 'no_direct_support'
        elif best == 'R' and not item['route']:
            reason = 'unverified_rpg'
        else:
            labels['guarded'] = best
            reason = 'passes_screen'
    return dict(current=old, eligible=eligible, lists=choices, labels=labels, scores=s, gap=gap,
                third=third, reason=reason, suggestion=None, cutoff=trained['cutoff'])


def inspect_local(entry, models, cutoffs):
    """Use only explicit fields. Absent neural rankings select a separately fitted text/tag model."""
    if not isinstance(entry, dict) or not {'current', 'tags'} <= entry.keys():
        raise ValueError('Supply current and tags')
    body = {k: v for k, v in entry.items() if k not in ('tags', 'genres', 'current', 'protected', 'ranks')}
    extra = cues(body)
    ranks = entry.get('ranks')
    mode = 'profile' if ranks is None else 'combined'
    signals = guard.model.extract(body)
    control = rpg_control.detect(body)['observed']
    trial = model.inspect(entry['tags'], model.observations(body), models, ranks,
                          protected=entry.get('protected', False))
    results = guard._decisions(trial, signals, entry['current'], control, {mode: cutoffs[mode]}, trial['protected'])
    row = dict(current=entry['current'], protected=trial['protected'], trial=trial, results=results,
               cues=signals, control=control)
    return prepare(row, entry.get('genres', []), ranks, extra, mode)
