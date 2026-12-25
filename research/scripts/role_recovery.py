"""Read-only RPG recovery scores from masked bilingual gameplay and optional sources."""
import argparse
import hashlib
import json
from pathlib import Path

from steam_library_toolkit.classification.rules import genre_category

if __package__:
    from . import role_mechanics, source_role as previous
else:
    import role_mechanics
    import source_role as previous


core = previous.core
base = previous.model.base
PARAMS = previous.PARAMS.with_name('classification-recovery-model.json')
DIGEST = '76a24ad50b9efa8a3be4570deaed9322fc520ebebc3cee48cab8df015fba13ec'
TASKS = ('any_role', 'main', 'secondary')
METHODS = ('previous', 'text', 'mechanics', 'observed', 'paired')
SCENARIOS = ('natural', 'genre', 'tag', 'name', 'hidden', 'rival')
SOURCES = ('genre', 'tag', 'explicit', 'hybrid')
CONTEXT = ('specific_current', 'current_tag', 'strongest_other_tag', 'corroboration')
COLUMNS = ('intercept', 'margin', 'agreement', *core.AXES, *core.ACTION_KEYS, *role_mechanics.CODES,
           *SOURCES, *CONTEXT)


def parameters():
    raw = PARAMS.read_bytes().replace(b'\r\n', b'\n')
    if hashlib.sha256(raw).hexdigest() != DIGEST:
        raise ValueError('Unexpected recovery weights')
    return json.loads(raw)


def observe(current, protected, genres, tags, declarations, scenario):
    """Keep rank positions for deleted tags. Recompute the original class only on genre edits."""
    if (current not in (*core.cal.CLASSES, '-') or type(protected) is not bool
            or scenario not in SCENARIOS or not isinstance(declarations, (list, tuple))
            or len(declarations) != 2
            or any(type(v) is not int or v not in (0, 1) for v in declarations)):
        raise ValueError('Invalid recovery observation')
    base.observe(genres, tags)
    hidden = scenario in ('hidden', 'rival')
    if hidden or scenario == 'genre':
        genres = [g for g in genres if base.GENRES.get(g.strip().casefold()) != 'R']
        if scenario == 'rival':
            genres = ['Strategy', *genres]
            tags = [9, *(t for t in tags if t != 9)][:5]
        if not protected and current != '-':
            current = base.CODES.get(genre_category(genres)[0], '-')
    obs = base.observe(genres, tags, hide_role_tags=hidden or scenario == 'tag')
    explicit, hybrid = (0, 0) if hidden or scenario == 'name' else declarations
    value = obs['weights']
    other = max((v for k, v in value.items() if k != 'R'), default=0.)
    support = (int('R' in obs['specific']), value.get('R', 0.), explicit, hybrid)
    # Genre and table class often duplicate one another. No separate vote for current == R.
    context = (int(current != 'R' and current in obs['specific']),
               value.get(current, 0.) if current != 'R' else 0., other,
               int(sum((support[0], support[1] > 0, bool(explicit or hybrid))) >= 2))
    return dict(current=current, eligible=current != '-' and not protected,
                support=support, context=context)


def design(text, codes, observation):
    if (not isinstance(codes, list) or any(c not in role_mechanics.CODES for c in codes)
            or sorted(set(codes)) != codes):
        raise ValueError('Invalid mechanic list')
    enhanced = text + tuple(int(c in codes) for c in role_mechanics.CODES)
    return dict(text=text, mechanics=enhanced, observed=enhanced + observation['support'] + observation['context'])


def predict(record, params, older):
    text, codes, fields = record
    views = {}
    for scenario in SCENARIOS:
        obs = observe(*fields, scenario)
        X = design(text, codes, obs)
        old = previous.estimates(text, obs['support'], older)
        scores = dict(previous=dict(any_role=old['presence'], main=old['primary'],
                                    secondary=old['secondary']['supported']))
        for method in METHODS[1:]:
            x = X['observed' if method == 'paired' else method]
            scores[method] = {k: previous.score(x, params[method][k]) for k in TASKS}
        views[scenario] = dict(obs, scores=scores)
    return dict(views=views, mechanics=codes, suggestion=None)


def contributions(record, params, scenario, task):
    """Exact paired-model logit terms. A fitted weight is not a causal explanation."""
    if task not in TASKS:
        raise ValueError('Invalid task')
    text, codes, fields = record
    x = design(text, codes, observe(*fields, scenario))['observed']
    return {key: a * b for key, a, b in zip(COLUMNS, x, params['paired'][task], strict=True)}


def encode(entries, models):
    if not isinstance(entries, list) or not entries:
        raise ValueError('Expected anonymous games')
    original = [core.role_inference.text.prepare(r)[1] for r in entries]
    pairs = [dict(en=r['en'], zh=r['zh']) for r in entries]
    masked = core.encode(pairs, models)
    results = []
    for r, pair, raw, features in zip(entries, pairs, original, masked, strict=True):
        signs = {k: previous.model.role_evidence.cues(core.strip_urls(t), k) for k, t in raw.items()}
        declarations = list(previous.model.channels(signs)[:2])
        codes = role_mechanics.extract(core.clean_pair(pair))
        results.append([r['current'], r['protected'], r['genres'], r['tags'], declarations, features, codes])
    return results


def unpack(row):
    current, protected, genres, tags, declarations, features, codes = row
    return core.unpack(features)[2]['actions'], codes, (current, protected, genres, tags, declarations)


def replay(entries, models):
    weights, older = parameters(), previous.parameters()
    return [predict(unpack(r), weights, older) for r in encode(entries, models)]


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input', type=Path, required=True)
    p.add_argument('--models', type=Path, required=True)
    args = p.parse_args()
    try:
        print(json.dumps(replay(core.runtime.read_entry(args.input), args.models), indent=2, allow_nan=False))
    except (ImportError, ValueError, OSError):
        p.error('Check local models and the anonymous bilingual input')
