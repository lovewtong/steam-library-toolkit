"""Read-only shadow classification for anonymous local records. No Steam or write path."""
import argparse
import json
from pathlib import Path
import re

if __package__:
    from . import bilingual_inference as runtime, metadata_reliability as model
else:
    import bilingual_inference as runtime
    import metadata_reliability as model


FIELDS = {'current', 'protected', 'genres', 'tags', 'en', 'zh'}


def _duplicate_channels(texts):
    return len({re.sub(r'[\W_]+', '', t).casefold() for t in texts.values()}) == 1


def prepare(entry):
    if (not isinstance(entry, dict) or entry.keys() != FIELDS
            or entry['current'] not in (*model.cal.CLASSES, '-') or type(entry['protected']) is not bool):
        raise ValueError('Invalid shadow record')
    obs = model.observe(entry['genres'], entry['tags'])
    cleaned, texts, state = {}, {}, {}
    for lang, pattern, minimum in (('en', '[A-Za-z]', 16), ('zh', '[一-龥]', 30)):
        if not isinstance(entry[lang], str):
            raise ValueError('Expected text or an empty string')
        cleaned[lang] = entry[lang].replace('[title]', ' ').replace('[link]', ' ')
        text = cleaned[lang][:900]
        state[lang] = 'missing' if not text.strip() else 'short'
        if len(re.findall(pattern, text)) >= minimum:
            state[lang] = 'used'
            texts[lang] = text
    # A separator can shift the cutoff, and distinct full texts can share a model input.
    if len(texts) == 2 and (_duplicate_channels(cleaned) or (texts != cleaned and _duplicate_channels(texts))):
        raise ValueError('Duplicate language channels')
    return obs, texts, state


def explain(model_key, current, features, obs, params, eligible):
    """Return the exact additive logit difference between two alternatives."""
    x = model.design(model_key, features, current, obs)
    coef = params[model_key]
    p = model.cal.probabilities(x, coef)
    choice, reason = model.gate(p, current, eligible)
    winner = model.previous._winner(p)
    delta = {}
    alternative = None
    if model_key == 'metadata' and not (obs['specific'] or obs['broad'] or obs['weights']):
        winner, p, choice = None, None, current
        reason = 'no_evidence' if eligible else 'locked'
    elif eligible:
        alternative = model.previous._winner({c: v for c, v in p.items() if c != current})
    if alternative is not None:
        a, b = (model.cal.CLASSES.index(c) for c in (alternative, current))
        delta = {model.COLUMNS[j]: (left - right) * weight
                 for j, left, right, weight in zip(model.DESIGNS[model_key], x[a], x[b], coef, strict=True)}
    return dict(model=model_key, current=current, candidate=winner, probabilities=p, observation=obs,
                alternative=alternative, logit_delta=delta, simulation=choice, reason=reason, suggestion=None)


def replay(entries, models=None):
    """Share each encoder across a batch, including mixed single/dual-language rows."""
    if not isinstance(entries, list) or not entries:
        raise ValueError('Expected a nonempty anonymous batch')
    inputs = [prepare(e) for e in entries]
    params = model.parameters()
    evidence = [{lang: {} for lang in texts} for _, texts, _ in inputs]
    if any(evidence):
        if models is None:
            raise ValueError('Models required for text')
        for name in ('mini', 'e5'):
            infer = runtime.load_head(models, name)
            for (_, texts, _), views in zip(inputs, evidence, strict=True):
                for lang, text in texts.items():
                    views[lang][name] = dict(scores=infer(text)[name + '_983'])
            del infer
    results = []
    for entry, (obs, texts, state), views in zip(entries, inputs, evidence, strict=True):
        key = 'adaptive' if len(texts) == 2 else next(iter(texts), 'metadata')
        current = entry['current']
        eligible = not entry['protected'] and current != '-'
        lang = key if key in ('en', 'zh') else None
        x = model.views(views, current, lang) if texts else None
        result = explain(key, current, x, obs, params, eligible)
        results.append(dict(result, text_status=state, protected=entry['protected']))
    return results


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input', type=Path, required=True, help='JSON list, no titles or IDs')
    p.add_argument('--models', type=Path, help='Pinned local models, required for text')
    args = p.parse_args(argv)
    try:
        rows = replay(runtime.read_entry(args.input), args.models)
    except (OSError, ImportError, ValueError):
        p.error('Check anonymous input, optional runtime and local model files')
    print(json.dumps(rows, allow_nan=False, indent=2))


if __name__ == '__main__':
    main()
