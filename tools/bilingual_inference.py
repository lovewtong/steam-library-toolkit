"""Optional CPU inference on anonymous English / Simplified Chinese descriptions.

Uses only the pinned local model files. No downloads, game IDs or library writes.
"""
import argparse
import hashlib
import io
import json
from pathlib import Path
import re
import sys

from steam_library_toolkit.classification.overrides import unique_object

if __package__:
    from . import bilingual_model as model
else:
    import bilingual_model as model


MANIFEST = Path(__file__).resolve().parents[1] / 'tests/fixtures/classification-bilingual-models.json'
PIN = 'cd1107970cac13fac3ae7da7727e006f83c646ae9cecf2aa23ce1b0b7082cafe'
LIMITS = {'english': 256, 'mini': 128, 'e5': 512}


def manifest():
    body = MANIFEST.read_bytes().replace(b'\r\n', b'\n')
    if hashlib.sha256(body).hexdigest() != PIN:
        raise ValueError('Unexpected model manifest')
    return json.loads(body)


def verified(root, pins, key):
    data = (root / key).read_bytes()
    if hashlib.sha256(data).hexdigest() != pins[key]:
        raise ValueError(f'Wrong file content for {key}')
    return data


def parse(entry):
    if (not isinstance(entry, dict) or set(entry) != {'current', 'protected', 'en', 'zh'}
            or type(entry['protected']) is not bool or entry['current'] not in (*model.CLASSES, '-')):
        raise ValueError('Expected current, protected, en, zh only')
    texts = {}
    for lang in model.LANGUAGES:
        if not isinstance(entry[lang], str):
            raise ValueError('Expected two plain text descriptions')
        # Keep the exact character window. Removing spaces can change subword tokens.
        value = entry[lang].replace('[title]', ' ').replace('[link]', ' ')[:900]
        if (len(re.findall('[A-Za-z]', value)) < 16 if lang == 'en'
                else len(re.findall('[一-龥]', value)) < 30):
            raise ValueError(f'Insufficient {lang} text for the paired experiment')
        texts[lang] = value
    return texts


def load_components(root, name):
    """Read verified bytes before any model parsing. Load optional dependencies on demand."""
    if name not in LIMITS:
        raise ValueError('Unknown encoder')
    pins = manifest()

    def raw(filename):
        return verified(root, pins, f'{name}/{filename}')

    tokenizer = raw('tokenizer.json')
    import numpy as np
    import onnxruntime as ort
    from tokenizers import Tokenizer

    tok = Tokenizer.from_str(tokenizer.decode('utf-8'))
    tok.no_padding()
    tok.enable_truncation(max_length=LIMITS[name])
    ort.disable_telemetry_events()
    opt = ort.SessionOptions()
    opt.intra_op_num_threads = 4
    opt.inter_op_num_threads = 1
    opt.add_session_config_entry('session.intra_op.allow_spinning', '0')
    session = ort.InferenceSession(raw('model.onnx'), sess_options=opt, providers=['CPUExecutionProvider'])
    inputs = [v.name for v in session.get_inputs()]
    heads = {f'{name}_{n}': np.load(io.BytesIO(raw(f'{n}.npy')), allow_pickle=False) for n in (854, 983)}
    if any(x.shape != (384, 8) or not np.isfinite(x).all() for x in heads.values()):
        raise ValueError('Invalid projection')

    def embed(text):
        tokens = tok.encode(('query: ' if name == 'e5' else '') + text)
        fields = dict(input_ids=tokens.ids, attention_mask=tokens.attention_mask, token_type_ids=tokens.type_ids)
        feed = {k: np.array([fields[k]], np.int64) for k in inputs}
        hidden = session.run(['last_hidden_state'], feed)[0][0]
        mask = np.asarray(tokens.attention_mask, dtype=bool)
        if name == 'english':
            # Reproduce the historical English feature extractor's rounding.
            pooled = (hidden * mask.astype(np.int64)[:, None]).sum(0).astype(np.float32)
        else:
            pooled = hidden[mask].mean(axis=0, dtype=np.float32)
        size = np.linalg.norm(pooled)
        if not np.isfinite(size) or size <= 0:
            raise ValueError('Invalid sentence embedding')
        return pooled / size

    def project(vector):
        return {k: [round(float(v), 7) for v in vector @ coef] for k, coef in heads.items()}

    return embed, project


def load_head(root, name):
    embed, project = load_components(root, name)
    return lambda text: project(embed(text))


def read_entry(path):
    return json.loads(path.read_text(encoding='utf-8-sig'), object_pairs_hook=unique_object)


def inspect_local(entry, root):
    texts = parse(entry)
    evidence = {k: dict(cues=model.cues(t), scores={}) for k, t in texts.items()}
    for name in model.ENCODERS:
        infer = load_head(root, name)
        for lang in model.LANGUAGES:
            evidence[lang]['scores'].update(infer(texts[lang]))
        del infer
    result = model.decide(entry['current'], entry['protected'], evidence)
    return dict(result, evidence=evidence)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--models', type=Path, required=True, help='Local pinned encoder and head directory')
    parser.add_argument('--input', type=Path, required=True, help='Anonymous JSON object with en, zh, current, protected')
    args = parser.parse_args(argv)
    try:
        result = inspect_local(read_entry(args.input), args.models)
    except OSError:
        parser.error('Cannot read local input, manifest or model files')
    except ImportError:
        parser.error('Missing optional dependencies: numpy, onnxruntime and tokenizers')
    except ValueError:
        parser.error('Invalid input, model file or model manifest')
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
