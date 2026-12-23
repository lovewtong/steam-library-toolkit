"""Supplementary English entailment check. Does not train or change the main policy."""
import hashlib
import math

if __package__:
    from . import gameplay_calibration as cal
else:
    import gameplay_calibration as cal


PINS = {
    'tokenizer.json': '82139106e603ee4e1d5bc99d056ccbed5a92bc24848b1b5a7137c26e00d0dbf6',
    'model_quint8_avx2.onnx': '44391a5241a62e0083c1a8899a71e69a092b95aea5ba89e14062925468eceac7',
    'config.json': '8b0e41caff7567c0f53e6983f35591c3dec59507c9173ab125c5823394fb57f3',
}
# Independent hypotheses. Their scores do not sum to one across genres.
HYPOTHESES = {
    'A': 'The player explores dangerous places, dodges obstacles or fights enemies in close combat.',
    'S': 'The main task is to aim and fire at targets or shoot incoming enemies.',
    'R': 'The player develops a character or a party over a long adventure through quests, choices and abilities.',
    'T': 'The player plans tactical moves, deploys forces and commands units to win battles.',
    'P': 'The main activity is solving puzzles or playing short casual challenges.',
    'M': 'The player operates vehicles for work, performs everyday tasks or runs a business or team.',
    'N': 'The player mainly reads and follows a story through dialogue and illustrations.',
    'D': 'The player competes in sporting events or races to achieve the best score, position or time.',
}
MARGIN = 0.20


def load(folder, hypotheses=None):
    hypotheses = dict(HYPOTHESES if hypotheses is None else hypotheses)
    if not hypotheses or any(not isinstance(text, str) or not text.strip()
                             for text in hypotheses.values()):
        raise ValueError('Expected nonempty entailment hypotheses')

    def checked(name):
        raw = (folder / name).read_bytes()
        if hashlib.sha256(raw).hexdigest() != PINS[name]:
            raise ValueError('Unexpected local entailment files')
        return raw

    checked('config.json')  # Fixed order: contradiction, entailment, neutral.
    tokenizer = checked('tokenizer.json')
    model = checked('model_quint8_avx2.onnx')
    import numpy as np
    import onnxruntime as ort
    from tokenizers import Tokenizer

    tok = Tokenizer.from_str(tokenizer.decode('utf-8'))
    tok.no_padding()
    tok.enable_truncation(max_length=256, strategy='only_first')
    ort.disable_telemetry_events()
    opt = ort.SessionOptions()
    opt.intra_op_num_threads = 4
    opt.inter_op_num_threads = 1
    opt.add_session_config_entry('session.intra_op.allow_spinning', '0')
    session = ort.InferenceSession(model, sess_options=opt, providers=['CPUExecutionProvider'])
    names = [v.name for v in session.get_inputs()]

    def infer(text):
        scores = {}
        for code, hypothesis in hypotheses.items():
            pair = tok.encode(text, hypothesis)
            inputs = dict(input_ids=pair.ids, token_type_ids=pair.type_ids, attention_mask=pair.attention_mask)
            feed = {k: np.asarray([inputs[k]], dtype=np.int64) for k in names}
            values = session.run(None, feed)[0][0]
            if values.shape != (3,) or not np.isfinite(values).all():
                raise ValueError('Invalid entailment output')
            exp = [math.exp(float(v) - float(max(values))) for v in values]
            scores[code] = round(exp[1] / sum(exp), 7)
        return scores

    return infer


def check(result, scores):
    """Veto a change or require corroboration. This check cannot propose a new class."""
    if (not isinstance(scores, dict) or scores.keys() != set(cal.CLASSES)
            or any(type(v) not in (int, float) or not 0 <= v <= 1 for v in scores.values())):
        raise ValueError('Expected one valid entailment score per class')
    old = result['current']
    candidate = result['labels']['supported']
    active = result['eligible'] and candidate != old
    delta = round(scores[candidate] - scores[old], 7) if active else None
    return dict(delta=delta, veto=candidate if active and delta > -MARGIN else old,
                confirm=candidate if active and delta >= MARGIN else old, suggestion=None)
