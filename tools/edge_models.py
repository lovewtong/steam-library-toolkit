"""Optional offline relation-type checks. Never infer action endpoints from a genre."""
import argparse
import json
import math
from pathlib import Path

if __package__:
    from . import bilingual_inference as runtime, event_graph as graph
else:
    import bilingual_inference as runtime
    import event_graph as graph


# onnx-community/multilingual-MiniLMv2-L6-mnli-xnli-ONNX, 8-bit CPU export.
REVISION = 'ca5daf3d11b6c4b3143b1f4602a2edfb64c3ad7e'
PINS = {
    'config.json': '3ebbbdf3c3803649b49715fd169207c0f42c4250dfea5dd304b1d8b8f745852a',
    'tokenizer.json': 'd0091a328b3441d754e481db5a390d7f3b8dabc6016869fd13ba350d23ddc4cd',
    'model_quantized.onnx': '55614f3c7da74184742eaa0006b978744437aa91de9ba4913db42f94d7844a8f',
}
PROMPTS = dict(
    S='玩家先做一件事，然后再做下一件事。',
    A='玩家可以进行两项并列的操作，没有指定操作顺序。',
    D='玩家下达指令，由其他角色执行任务。',
    R='玩家获取材料，再用得到的材料完成另一项操作。',
    P='玩家采取一项行动，目的是实现另一个目标。',
    T='玩家的行为会使游戏世界自动发生变化。',
    N='这里没有描述玩家操作之间的联系，也没有描述操作引起的结果。',
)
MODELS = ('mini', 'e5', 'xnli')


def _nli(folder):
    raw = {name: runtime.verified(folder, PINS, name) for name in PINS}
    if json.loads(raw['config.json'])['id2label']['0'] != 'entailment':
        raise ValueError('Unexpected entailment labels')
    import numpy as np
    import onnxruntime as ort
    from tokenizers import Tokenizer

    tok = Tokenizer.from_str(raw['tokenizer.json'].decode())
    tok.no_padding()
    tok.no_truncation()
    ort.disable_telemetry_events()
    options = ort.SessionOptions()
    options.intra_op_num_threads = 4
    options.inter_op_num_threads = 1
    options.add_session_config_entry('session.intra_op.allow_spinning', '0')
    model = ort.InferenceSession(raw['model_quantized.onnx'], sess_options=options,
                                 providers=['CPUExecutionProvider'])
    inputs = [v.name for v in model.get_inputs()]

    def entailment(text, hypothesis):
        pair = tok.encode(text, hypothesis)
        if len(pair.ids) > 512:
            raise ValueError('NLI input would be truncated')
        values = dict(input_ids=pair.ids, token_type_ids=pair.type_ids, attention_mask=pair.attention_mask)
        scores = model.run(['logits'], {k: np.asarray([values[k]], np.int64) for k in inputs})[0][0]
        if scores.shape != (3,) or not np.isfinite(scores).all():
            raise ValueError('Invalid NLI outputs')
        probs = np.exp(scores.astype(np.float64) - float(scores.max()))
        return float(probs[0] / probs.sum())

    return lambda text: {k: entailment(text, h) for k, h in PROMPTS.items()}


def load(folder, method):
    if method == 'xnli':
        return _nli(folder)
    if method not in ('mini', 'e5'):
        raise ValueError('Unknown relation probe')
    embed, _ = runtime.load_components(folder, method)
    from tokenizers import Tokenizer

    tok = Tokenizer.from_str(runtime.verified(folder, runtime.manifest(), method+'/tokenizer.json').decode())
    tok.no_padding()
    tok.no_truncation()
    vectors = {k: embed(h) for k, h in PROMPTS.items()}

    def scores(text):
        if len(tok.encode(('query: ' if method == 'e5' else '') + text).ids) > runtime.LIMITS[method]:
            raise ValueError('Embedding input would be truncated')
        vector = embed(text)
        return {k: float(vector @ v) for k, v in vectors.items()}

    return scores


def probe(snippets, score):
    deck = graph.base.evidence_review.deck(snippets)
    rows = []
    for item in deck['rows']:
        if item['lang'] != 'zh':
            raise ValueError('Expected Chinese')
        scores = score(item['text'])
        if (scores.keys() != PROMPTS.keys() or
                not all(type(x) in (float, int) and math.isfinite(x) for x in scores.values())):
            raise ValueError('Unexpected model scores')
        rows.append(max(PROMPTS, key=scores.get))
    return dict(digest=deck['digest'], rows=rows, production_enabled=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--model', choices=MODELS, required=True)
    parser.add_argument('--folder', type=Path, required=True)
    args = parser.parse_args()
    try:
        data = graph.base.evidence_review.read(args.input)
        print(json.dumps(probe(data, load(args.folder, args.model)), indent=2))
    except (ValueError, OSError, ImportError, RecursionError):
        parser.error('Check snippets, lengths and pinned local model files')


if __name__ == '__main__':
    main()
