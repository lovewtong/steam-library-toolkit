"""Probe the role of RPG mechanics in each language. Offline, no library updates."""
import argparse
import hashlib
import json
from math import exp
from pathlib import Path
import re

if __package__:
    from . import character_choices as choices, declaration_scope
else:
    import character_choices as choices
    import declaration_scope


LANGS = choices.prior.LANGUAGES
CLASSES = 'CSN'  # core, secondary, no positive evidence
BASE = ('explicit', 'hybrid', 'L', 'B', 'Q', 'P', 'E', 'growth_or_equipment', 'choice', 'system', 'combination')
LOOPS = ('deck', 'management', 'puzzle', 'defense', 'shooter', 'platform', 'strategy', 'survival')
FEATURES = BASE + LOOPS + ('competing', 'repeated', 'competing_explicit', 'competing_system')
PARAMS = Path(__file__).resolve().parents[1] / 'tests/fixtures/classification-loops322-model.json'
MODEL_SHA256 = '0225a2093c9491f9c9437a5fc9fc163c06f55577e3804299c778d1ab3334af94'
_RULES = {
    'deck': (r'\b(?:deck[- ]?build\w*|card (?:game|battler)|(?:build|craft|construct|assemble|customize) (?:a |your )?(?:own )?decks?)\b',
             r'牌组构[筑建]|卡组构[筑建]|[卡纸]牌(?:游戏|对战|战斗|构筑)|(?:构筑|构建|组建|打造|组装)(?:你|自己|专属|的){0,4}[牌卡]组'),
    'management': (r'\b(?:(?:management|farming|business) sim(?:ulation|ulator)?|(?:manage|run|operate|grow|build) (?:a |an |your )?(?:own )?(?:farm|business|shop|city|colony|restaurant|company|factory))\b',
                   r'模拟经营|经营模拟|城市建造|(?:管理|经营|建造|运营)(?:你的|自己的|一家|一座|一个)?(?:农场|餐厅|城市|商店|公司|殖民地|工厂)'),
    'puzzle': (r'\b(?:puzzle (?:game|platformer)|match[- ](?:three|3)|(?:solve|complete) (?:\w+ ){0,2}puzzles?)\b',
               r'解[谜密]游戏|益智游戏|三消|(?:解决|解开|破解)(?:各种|复杂|众多|的){0,3}谜[题团]'),
    'defense': (r'\b(?:tower defen[cs]e|build (?:defensive )?towers|defend (?:your |the )?(?:base|castle) (?:from|against))\b',
                r'塔防|建造(?:防御塔|炮塔)|抵御(?:一波波|一波又一波|敌人)'),
    'shooter': (r'\b(?:shooter|shoot[ -]?[’\x27]?em[ -]?up|shooting game|(?:aim|reload) and (?:shoot|fire))\b',
                r'射击(?:游戏|类|玩法|闯关)|[一三]人称射击|瞄准(?:和|并)?(?:开火|射击)'),
    'platform': (r'\b(?:platformer|platforming game|jump (?:between|across|over) (?:\w+ ){0,2}platforms)\b',
                 r'平台(?:跳跃|动作|游戏)|横[版向]卷轴|跳跃闯关'),
    'strategy': (r'\b(?:(?:real[- ]time|turn[- ]based|grand) strategy|strategy game|(?:command|deploy|lead) (?:an |your |the )?(?:army|troops|units|fleet))\b',
                 r'即时战略|(?:回合制|大战略|战棋|策略)(?:策略|游戏)|(?:指[挥揮]|部署|统领)(?:你的|自己的)?(?:军队|部队|军团|舰队)'),
    'survival': (r'\b(?:survival (?:game|crafting|sandbox)|(?:gather|collect|harvest) (?:scarce )?resources|build (?:a |your )?shelters?)\b',
                 r'生存(?:游戏|建造|沙盒)|(?:采集|搜集|收集)资源|(?:建造|搭建)庇护所'),
}
_PATTERNS = {lang: [(name, re.compile(_RULES[name][j], re.I)) for name in LOOPS]
             for j, lang in enumerate(LANGS)}
_VETO = re.compile(r"\b(?:not|no|never|without|unlike|isn't|isn’t|inspired by|fans of|similar to)\b"
                   r"|并非|不是|无需|不必|没有|不含|不像|灵感|借鉴|不同于", re.I)


def competing(text, lang):
    """Return at most one offset per family per clause, preserving caller offsets."""
    masked = choices.prior.spans.mask_quoted(text[:choices.prior.WINDOW])
    found = []
    for start, clause, _ in choices.clauses(masked, choices.prior.WINDOW):
        for kind, rule in _PATTERNS[lang]:
            for match in rule.finditer(clause):
                left = declaration_scope.local_context(clause[max(0, match.start() - 64):match.start()])
                # In 'non-linear deckbuilding' the prefix belongs to the adjective.
                negative = re.sub(r'\bnon-(?=[a-z])', 'non', left.casefold())
                if _VETO.search(left) or choices.prior.role_context.evidence._NEGATIVE.search(negative):
                    continue
                found.append((kind, start + match.start(), start + match.end()))
                break
    return found


def extract(pair):
    """Summarize each 900-character window independently, without tags or title fields."""
    if (not isinstance(pair, dict) or pair.keys() != set(LANGS)
            or any(not isinstance(v, str) or len(v) > 50000 for v in pair.values())):
        raise ValueError('Expected anonymous English and Chinese descriptions')
    # A closing quote or a longer word past the cutoff must not alter the visible prefix.
    pair = {k: v[:choices.prior.WINDOW] for k, v in pair.items()}
    old = choices.prior.analyze(pair)['channels']
    result = {}
    for lang in LANGS:
        text = pair[lang]
        channel = old[lang]
        masked = choices.prior.spans.mask_quoted(text).translate(choices._FOLD)
        actions = choices.extract(masked, lang)['hits']
        checks = choices.choice_context.review(masked[:choices.prior.WINDOW], lang, actions)
        flags = set(channel['declaration']) | set(channel['combined']) | {s[0] for s in channel['prefix']}
        if checks['unflagged']:
            flags.add('choice')
        if 'choice' in flags or 'L' in flags and flags & set('BQPE'):
            flags.add('system')
        if len(flags & set('LBQPE')) >= 3:
            flags.add('combination')
        spans = competing(text, lang)
        if spans:
            flags.update(name for name, _, _ in spans)
            flags.add('competing')
            if len(spans) > 1:
                flags.add('repeated')
            for key in ('explicit', 'system'):
                if key in flags:
                    flags.add('competing_' + key)
        result[lang] = dict(features=[k for k in FEATURES if k in flags], competitors=spans,
                            actions=channel['prefix'], frames=declaration_scope.anchors(text))
    return result


def parameters():
    data = PARAMS.read_bytes()
    if hashlib.sha256(data.replace(b'\r\n', b'\n')).hexdigest() != MODEL_SHA256:
        raise ValueError('Unexpected gameplay weights')
    return json.loads(data)


def probabilities(logits):
    highest = max(logits)
    values = [exp(v - highest) for v in logits]
    return [v / sum(values) for v in values]


def evaluate(features, params):
    """Local contributions explain the margin over the runner-up, not correctness."""
    flags = set(features)
    if len(flags) != len(features) or flags - set(FEATURES):
        raise ValueError('Invalid gameplay features')
    labels = dict(declaration='C' if 'explicit' in flags else
                  'S' if flags & {'hybrid', 'system'} else 'N')
    for method, keys in [('mechanics', BASE), ('loops', FEATURES)]:
        terms = ['bias', *(k for k in keys if k in flags)]
        weights = params[method]
        logits = [sum(weights[t][j] for t in terms) for j in range(3)]
        top, second, _ = sorted(range(3), key=logits.__getitem__, reverse=True)
        labels[method] = CLASSES[top]
    return dict(labels=labels, runner_up=CLASSES[second],
                scores=dict(zip(CLASSES, probabilities(logits))),
                margin=logits[top] - logits[second],
                contributions={k: weights[k][top] - weights[k][second] for k in terms})


def analyze(pair, params):
    channels = {lang: dict(row, **evaluate(row['features'], params)) for lang, row in extract(pair).items()}
    for row in channels.values():
        row['scope'] = declaration_scope.scoped(row['labels']['declaration'], row['frames'])
    labels = {r['labels']['loops'] for r in channels.values()}
    if len(labels) > 1:
        status = 'conflict'
    elif labels == {'N'}:
        status = 'insufficient'
    elif all(set(r['features']) & {'explicit', 'hybrid', 'system'} for r in channels.values()):
        status = 'concordant'
    else:
        status = 'weak'
    return dict(channels=channels, status=status, suggestion=None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', required=True, type=Path, help='JSON array of anonymous en/zh pairs')
    args = parser.parse_args()
    try:
        data = choices.prior.runtime.read_entry(args.input)
        if not isinstance(data, list) or not data:
            raise ValueError('Empty batch')
        weights = parameters()
        print(json.dumps([analyze(pair, weights) for pair in data], indent=2, allow_nan=False))
    except (OSError, ValueError, TypeError):
        parser.error('Check anonymous descriptions and local parameters')


if __name__ == '__main__':
    main()
