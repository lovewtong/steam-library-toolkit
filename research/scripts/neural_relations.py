"""Offline comparison of zero-shot role hypotheses on anonymous EN / ZH text."""
import argparse
import json
from math import fsum
from pathlib import Path

if __package__:
    from . import bilingual_inference as runtime, gameplay_entailment as entailment
else:
    import bilingual_inference as runtime
    import gameplay_entailment as entailment


WINDOW = 900
CLASSES = 'CSN'
ENCODERS = ('mini', 'e5')
HYPOTHESES = {
    'en': {
        'C': (
            'This is a role-playing game, an RPG.',
            'The main activity is developing a character or party through quests, levels and skills.',
            'The player shapes a hero throughout the adventure by choosing abilities, equipment or story paths.',
        ),
        'S': (
            'This game adds some role-playing elements to another genre.',
            'Character upgrades support the main activity of shooting, solving puzzles, managing or surviving.',
            'The player improves heroes or their skills to help win matches, card battles or tactical challenges.',
        ),
        'N': (
            'The description gives no evidence of role-playing or character development.',
            'The player completes action challenges, solves puzzles or follows a story.',
            'The main goal is to win matches, manage resources, build things or achieve a high score.',
        ),
    },
    'zh': {
        'C': (
            '这是一款角色扮演游戏，也就是 RPG。',
            '核心玩法是通过任务、升级和学习技能来培养角色或队伍。',
            '在整个冒险中，玩家通过选择能力、装备或剧情路线来塑造自己的英雄。',
        ),
        'S': (
            '这款游戏在其他类型的玩法中加入了一些角色扮演元素。',
            '角色升级用来辅助射击、解谜、经营或生存等主要玩法。',
            '玩家提升英雄或技能来帮助自己赢得比赛、卡牌对战或战术挑战。',
        ),
        'N': (
            '这段介绍没有提供角色扮演或角色养成的证据。',
            '玩家完成动作挑战、解开谜题或观看剧情。',
            '主要目标是赢得比赛、管理资源、建造物品或获得高分。',
        ),
    },
}


def windows(entry):
    """Slice before tokenization. The caller must remove titles and links upstream."""
    if (not isinstance(entry, dict) or entry.keys() != HYPOTHESES.keys()
            or any(not isinstance(t, str) or not t[:WINDOW].strip() for t in entry.values())):
        raise ValueError('Expected anonymous en and zh descriptions only')
    return {lang: entry[lang][:WINDOW] for lang in HYPOTHESES}


def _chunks(text, tokenizer, prefix='', pair=None):
    """Stay within the verified runtime's token limit, counting pair delimiters."""
    while text:
        encoded = tokenizer.encode(prefix + text, pair)
        if not encoded.overflowing:
            yield text
            return
        end = max(stop for (_, stop), seq in zip(encoded.offsets, encoded.sequence_ids) if seq == 0)
        end = min(end - len(prefix), len(text) - 1)
        # A subword can split into more tokens once its right context is removed.
        while end > 0 and tokenizer.encode(prefix + text[:end], pair).overflowing:
            end -= 1
        if end <= 0:
            raise ValueError('Invalid token boundary')
        yield text[:end]
        text = text[end:]


def _hypotheses(lang):
    return {f'{k}{j}': h for k, group in HYPOTHESES[lang].items() for j, h in enumerate(group)}


def _aggregate(parts, score):
    """Means of independent scores. They are not class probabilities."""
    rows = [(len(t), score(t)) for t in parts]
    size = sum(n for n, _ in rows)
    result = {}
    for k in CLASSES:
        means = []
        for n, row in rows:
            values = [value for key, value in row.items() if key.startswith(k)]
            means.append(n * fsum(values) / len(values))
        result[k] = round(fsum(means) / size, 7)
    return result


def load_method(method, folder):
    """Return a scorer for one anonymous pair. No cross-language pooling or fitted heads."""
    if method not in (*ENCODERS, 'nli'):
        raise ValueError('Unknown relation method')
    from tokenizers import Tokenizer

    if method == 'nli':
        raw = runtime.verified(folder, entailment.PINS, 'tokenizer.json')
        tokenizer = Tokenizer.from_str(raw.decode('utf-8'))
        tokenizer.no_padding()
        tokenizer.no_truncation()
        prompts = _hypotheses('en')
        longest = max(prompts.values(), key=lambda s: len(tokenizer.encode(s).ids))
        tokenizer.enable_truncation(max_length=256, strategy='only_first')
        infer = entailment.load(folder, prompts)

        def nli_score(entry):
            parts = _chunks(windows(entry)['en'], tokenizer, pair=longest)
            return {'en': _aggregate(parts, infer)}

        return nli_score

    raw = runtime.verified(folder, runtime.manifest(), f'{method}/tokenizer.json')
    tokenizer = Tokenizer.from_str(raw.decode('utf-8'))
    tokenizer.no_padding()
    tokenizer.enable_truncation(max_length=runtime.LIMITS[method])
    prefix = 'query: ' if method == 'e5' else ''
    embed, _ = runtime.load_components(folder, method)
    vectors = {lang: {k: embed(h) for k, h in _hypotheses(lang).items()} for lang in HYPOTHESES}

    def similarities(text, lang):
        vector = embed(text)
        return {k: float(vector @ axis) for k, axis in vectors[lang].items()}

    def vector_score(entry):
        return {lang: _aggregate(_chunks(text, tokenizer, prefix), lambda t: similarities(t, lang))
                for lang, text in windows(entry).items()}

    return vector_score


def score_panel(entries, models=None, nli=None):
    """Opaque join keys are never passed to the models. Provide either or both local roots."""
    methods = dict.fromkeys(ENCODERS, models) if models is not None else {}
    if nli is not None:
        methods['nli'] = nli
    if not methods or not isinstance(entries, dict) or not entries:
        raise ValueError('Provide at least one local model directory and one pair')
    texts = {key: windows(entry) for key, entry in entries.items()}
    result = {key: {} for key in texts}
    for method, folder in methods.items():
        score = load_method(method, folder)
        for key, entry in texts.items():
            for lang, values in score(entry).items():
                result[key].setdefault(lang, {})[method] = values
        del score
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, required=True, help='One anonymous JSON object with en and zh')
    parser.add_argument('--models', type=Path, help='Local pinned MiniLM and E5 runtime')
    parser.add_argument('--nli', type=Path, help='Local pinned English NLI directory')
    args = parser.parse_args(argv)
    if not (args.models or args.nli):
        parser.error('Provide --models and/or --nli')
    try:
        entry = windows(runtime.read_entry(args.input))
        result = score_panel({0: entry}, args.models, args.nli)[0]
    except ImportError:
        parser.error('Missing optional dependencies: numpy, tokenizers and onnxruntime')
    except (OSError, ValueError):
        parser.error('Invalid input, manifest or local model directory')
    print(json.dumps(result, allow_nan=False, indent=2))


if __name__ == '__main__':
    main()
