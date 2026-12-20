"""Offline RPG study on anonymous bilingual records. Never reads ratings or writes classifications."""
import argparse
import json
from pathlib import Path

if __package__:
    from . import reliability_inference as text, role_model as model
else:
    import reliability_inference as text
    import role_model as model


def encode(texts, models, *, stress=False):
    """Encode once per real channel. Re-embed edited text only when an explicit term changed."""
    batches = []
    for pair in texts:
        if pair.keys() != {'en', 'zh'}:
            raise ValueError('Both English and Chinese descriptions are required')
        docs = [pair]
        if stress:
            docs.append({k: model.role_evidence.strip_mentions(t) for k, t in pair.items()})
        batches.append(docs)
    outputs = [[dict(evidence={k: {} for k in pair},
                     cues={k: model.role_evidence.cues(t, k) for k, t in pair.items()})
                for pair in docs] for docs in batches]
    for name in ('mini', 'e5'):
        infer = text.runtime.load_head(models, name)
        for docs, items in zip(batches, outputs, strict=True):
            for j, pair in enumerate(docs):
                for lang, content in pair.items():
                    if j and content == docs[0][lang]:
                        scores = items[0]['evidence'][lang][name]['scores']
                    else:
                        scores = infer(content)[name + '_983']
                    items[j]['evidence'][lang][name] = dict(scores=scores)
        del infer
    return outputs


def replay(entries, models):
    if not isinstance(entries, list) or not entries:
        raise ValueError('Expected a nonempty anonymous batch')
    texts = [text.prepare(r)[1] for r in entries]
    params = model.parameters()
    features = encode(texts, models)
    return [model.decide(r['current'], r['protected'], x['evidence'], x['cues'],
                         r['genres'], r['tags'], params)
            for r, (x,) in zip(entries, features, strict=True)]


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--models', type=Path, required=True)
    p.add_argument('--input', type=Path, required=True)
    args = p.parse_args(argv)
    try:
        result = replay(text.runtime.read_entry(args.input), args.models)
    except (OSError, ImportError, ValueError):
        p.error('Check bilingual input, optional runtime and local model files')
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == '__main__':
    main()
