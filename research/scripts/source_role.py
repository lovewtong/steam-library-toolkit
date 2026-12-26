"""Two factorizations of secondary RPG probability. No ratings or library writes."""
import hashlib
import json
from math import log

if __package__:
    from . import core_gameplay as core, role_model as model
else:
    import core_gameplay as core
    import role_model as model


PARAMS = core.PARAMS.with_name('classification-source-role-model.json')
DIGEST = 'e7e8c82f1ccb4a7ac992826cf74709bfe9ae76db337d349fdd8918fbf844dbbd'
HEADS = ('primary', 'conditional', 'presence', 'fraction', 'direct', 'common', 'rich_any', 'rich_fraction')
METHODS = ('forward', 'reverse', 'matched', 'direct', 'calibrated', 'supported')


def parameters():
    raw = PARAMS.read_bytes().replace(b'\r\n', b'\n')
    if hashlib.sha256(raw).hexdigest() != DIGEST:
        raise ValueError('Unexpected source weights')
    return json.loads(raw)


def support(genres, tags, signs):
    """Use only observed RPG evidence. Neither current class nor rival metadata is an input."""
    obs = model.base.observe(genres, tags)
    explicit, hybrid = model.channels(signs)[:2]
    return (int('R' in obs['specific']), obs['weights'].get('R', 0.), explicit, hybrid)


def logit_input(p):
    if type(p) not in (float, int) or not 0 <= p <= 1:
        raise ValueError('Invalid score')
    return 1., log(max(p, 1e-12)) - log(max(1 - p, 1e-12))


def score(x, weights):
    return model.side_probability(x, weights)


def estimates(text, evidence, params):
    p = score(text, params['primary'])
    q = score(text, params['conditional'])
    u = score(text, params['presence'])
    v = score(text, params['fraction'])
    full = text + evidence
    reverse = u * v
    values = dict(forward=(1 - p) * q, reverse=reverse, matched=score(text, params['common']) * v,
                  direct=score(text, params['direct']),
                  calibrated=score(logit_input(reverse), params['calibration']),
                  supported=score(full, params['rich_any']) * score(full, params['rich_fraction']))
    return dict(primary=p, conditional=q, presence=u, fraction=v, secondary=values,
                support=dict(zip(('genre', 'tag', 'explicit', 'hybrid'), evidence, strict=True)),
                suggestion=None)


def predict(features, genres, tags, signs, params):
    return estimates(core.unpack(features)[2]['actions'], support(genres, tags, signs), params)


def replay(entries, models):
    """Accept the six anonymous fields from the earlier bilingual study."""
    if not isinstance(entries, list) or not entries:
        raise ValueError('Expected a nonempty anonymous list')
    prepared = [core.role_inference.text.prepare(entry)[1] for entry in entries]
    pairs = [{k: entry[k] for k in ('en', 'zh')} for entry in entries]
    features = core.encode(pairs, models)
    params = parameters()
    results = []
    for r, f, texts in zip(entries, features, prepared, strict=True):
        signs = {k: model.role_evidence.cues(core.strip_urls(t), k) for k, t in texts.items()}
        result = predict(f, r['genres'], r['tags'], signs, params)
        result['eligible'] = not r['protected'] and r['current'] != '-'
        results.append(result)
    return results


if __name__ == '__main__':
    import argparse
    from pathlib import Path

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--models', type=Path, required=True)
    parser.add_argument('--input', type=Path, required=True)
    args = parser.parse_args()
    try:
        print(json.dumps(replay(core.runtime.read_entry(args.input), args.models), indent=2, allow_nan=False))
    except (ImportError, ValueError, OSError):
        parser.error('Check the local models, runtime and anonymous input')
