"""Find a stated gameplay purpose or result in one anonymous sentence. Offline only."""
import argparse
import json
from pathlib import Path
import re

if __package__:
    from . import play_relations as facts
else:
    import play_relations as facts


LIMIT = 360
# The direction is semantic. "Defend the city by building towers" points
# from building to defending even though the author mentions defending first.
_PATTERNS = {
    'en': (
        ('R', 'effect', r'\b(?:(?:which |that )?(?:allows?|enables?|lets?|helps?|allowing|enabling|letting) '
         r'(?:you|players?) (?:to )?|so (?:you|players?) can |thereby |as a result,? |in turn,? )'),
        ('R', 'effect_verb', r'(?:, +(?:thus |thereby )?| +which +)(?=(?:grant|unlock|yield|earn|provide|open|increase|boost|reduce)(?:s|ing)?\b)'),
        ('G', 'goal', r'\b(?:in order to|so as to|to|so that (?:you|players?) can) +'),
        ('G', 'means', r'\bby +(?=\w+ing\b)'),
        ('G', 'goal_first', r'^\s*(?:in order )?to +'),
    ),
    'zh': (
        ('R', 'effect', r'(?:从而|进而|使得?|让|便能|就能|就可以|就会|即可|才能|便可|这样便能|这样就能)'
         r'(?:你们?|玩家|您)?(?:得以|能够|可以|能|将)?'),
        ('G', 'goal', r'以便|以此|用以|旨在|(?:用)?来(?!(?:自|到|临|袭|说|回|的|了|不及))|'
         r'以(?=获|提|保|防|攻|抵|击|战|达|完|通|换|赢|解|收|建|避|打|生|对|应|扩|拯|实|恢)'),
        ('G', 'means_first', r'通过|借助'),
        ('G', 'goal_first', r'为了'),
    ),
}
_RULES = {l: [(k, name, re.compile(p, re.I)) for k, name, p in rules] for l, rules in _PATTERNS.items()}
# Predicate words only. Objects and game metadata cannot trigger links on their own.
_ENGLISH = (
    'access achieve acquire activate adapt allocate apply arrange attack attract avoid balance beat '
    'become block boost break bring build burn buy capture carry cast catch change charge choose '
    'clear climb close collect combine command compete complete connect conquer construct control '
    'convert cover craft create customize damage defeat defend deflect deliver deploy destroy '
    'develop disarm discover distribute dodge double draw drive earn enhance equip escape establish '
    'exchange expand exploit explore expose feed fight find finish fly forge fund gain gather '
    'generate get grant grow guide harvest help hire hunt improve increase interact invest jump '
    'keep kill launch lead learn level light maintain make manage master match maximize mix move '
    'navigate obtain open operate organize outfit outlast outmaneuver outsmart overcome overpower '
    'pass perform pick place plant play power prepare prevent produce progress protect provide '
    'purchase push race raise reach rebuild recover recruit reduce remove repair replace rescue '
    'research resist resolve restore reveal roll rotate run sail save scan secure select sell send '
    'shape shoot solve spend start strengthen strike summon support survive swap tackle take tame '
    'target trade train transform travel trigger uncover unleash unlock upgrade use utilize '
    'vanquish wear wield win withstand work yield'
).split()
_CHINESE = (
    '争取 争夺 交换 交易 优化 使用 供给 保卫 保护 保持 保证 修复 修建 修理 克服 兑换 '
    '养成 冲破 减少 出售 击中 击杀 击毁 击溃 击破 击败 击退 分配 创建 利用 到达 制作 '
    '制造 前往 前进 加入 匹配 升级 占领 参加 发动 发射 发展 发挥 发现 取回 取得 取胜 '
    '召唤 合成 吸引 喂养 培养 增加 增强 存活 学习 守住 守护 安全抵达 安排 完成 定制 实现 '
    '对付 对抗 寻找 射出 射击 射杀 带来 带领 帮助 应付 应对 建成 建立 建起 建造 开发 '
    '开启 开设 开辟 开采 引导 强化 征服 得到 恢复 战斗 战胜 打倒 打出 打击 打开 打破 '
    '打败 打造 执行 扩充 扩大 扩展 扩建 扩张 扮演 找出 找到 投入 抢占 抵御 抵抗 抵挡 '
    '抵达 抽卡 抽取 抽牌 招募 招揽 拯救 拿到 指挥 挑战 挖取 挖掘 挡住 捕获 换取 掌握 '
    '探索 控制 推动 提供 提升 提高 揭开 搜寻 搜集 搭建 搭配 摧毁 撤离 操作 攀登 收取 '
    '收服 收获 收集 改变 攻击 放置 施展 施放 旅行 构建 构筑 模拟 毁灭 活下去 派出 派遣 '
    '消灭 消耗 消除 添加 清除 激发 激活 点亮 点燃 炼制 爆炸 狙击 生产 生存 看见 瞄准 '
    '研究 破坏 破解 破译 确保 种植 积攒 积累 移动 穿越 穿过 突破 管理 繁殖 练习 组合 '
    '组建 组成 组装 经营 维持 翻开 获取 获得 获胜 补充 装备 解决 解出 解密 解开 解救 '
    '解答 解谜 解锁 触发 计算 训练 设计 调整 购买 赚 赚到 赚取 赢取 赢得 躲避 转换 达到 '
    '迎战 运用 还原 进入 进攻 连接 逃离 逃脱 选取 选择 通关 通过 避开 部署 采矿 采集 '
    '释放 铸造 锻造 闯过 防守 防御 防止 阻挡 阻止 降低 雇佣 雇用 领悟 驯养 驯服'
).split()


def _forms(verb):
    stem = verb[:-1] if verb.endswith('e') and not verb.endswith('ee') else verb
    if verb.endswith(('ch', 'sh', 's', 'x')):
        plural = verb + 'es'
    elif re.search(r'[^aeiou]y$', verb):
        plural = verb[:-1] + 'ies'
    else:
        plural = verb + 's'
    if verb in ('run', 'win', 'set', 'hit', 'get', 'stop', 'drop', 'equip'):
        stem += stem[-1]
    return {verb, plural, stem + 'ing'}


_VERBS = {word for verb in _ENGLISH for word in _forms(verb)}
_VERBS.update(('running', 'getting', 'hitting', 'winning', 'setting', 'carrying', 'levelling'))
_ACTION = {
    'en': re.compile(r'\b(?:level up|take down|look for|set up|' + '|'.join(sorted(_VERBS)) + r')\b', re.I),
    'zh': re.compile('|'.join(sorted(_CHINESE, key=len, reverse=True))),
}
_OTHER = re.compile(r'\b(?:npc[s]?|enemies|enemy|opponents?|bots?|boss(?:es)?|foes?|monsters?|ai|rivals?)\b'
                    r'|怪物|对手|敌人|敌方|电脑|非玩家角色', re.I)
_PLAYER = re.compile(r'\b(?:you|players?)\b|玩家|你|您', re.I)
_BOUND = re.compile(r'[。,，!?！？;.；:：#\n]|\b(?:then|when|while|but|and|or)\b|然后|随后|并且|同时|接着|并|再去|而是|但是', re.I)
_PASSIVE = re.compile(r'\b(?:designed|able|ready|need|want|decide|trying|like|learn|how|opportunity|way|'
                      r'ability|chance|access|have|has|used|allows? you|helps? you|order|enables? you) +$'
                      r'|来自$|未来$|原来$|本来$|从来$|归来$|得来$|将来$', re.I)
_NONPLAY = re.compile(r'\b(?:trailer|reviews?|patch|soundtrack|developer|wishlist|tutorial video|dlc|controller support)\b'
                      r'|更新日志|开发者|愿望单|评测|宣传片|支持手柄', re.I)
_BREAK = re.compile(r'[。.!?！？;；#\n]|\b(?:but|however|whereas)\b|但是|然而|而是', re.I)


def _clause(text):
    a = 0
    for match in _BREAK.finditer(text):
        yield a, text[a:match.start()]
        a = match.end()
    yield a, text[a:]


def _actor(part, start):
    context = part[:start]
    actor = 'implied'
    subjects = [(m.start(), 'other') for m in _OTHER.finditer(context)]
    subjects += [(m.start(), 'player') for m in _PLAYER.finditer(context)]
    if subjects:
        actor = max(subjects)[1]
    if actor == 'other' or facts._NEGATED.search(context[-70:]) or facts._CITATION.search(context):
        return None
    return actor


def _nearby(part, left, right, lang, last):
    region = part[left:right]
    verbs = list(_ACTION[lang].finditer(region))
    if not verbs:
        return None
    m = verbs[-1] if last else verbs[0]
    if not last and m.start() > (16 if lang == 'en' else 9):
        return None
    return left + m.start(), left + m.end()


def _noun(part, start, limit, base):
    tail = part[start:limit]
    stop = _BOUND.search(tail)
    if stop:
        tail = tail[:stop.start()]
    value = tail.strip()
    if not value or len(value) > 68:
        return None
    left = base + start + len(tail) - len(tail.lstrip())
    return [left, left + len(value)]


def _link(part, base, lang, marker, kind, pattern):
    a, b = marker.span()
    prefix = part[:a]
    if pattern == 'goal' and _PASSIVE.search(prefix):
        return None
    if pattern == 'goal_first':
        pivot = re.search(r'[,，] *', part[b:])
        if not pivot:
            return None
        a, b = b + pivot.start(), b + pivot.end()
    elif pattern == 'means_first':
        # Through action X, ... Y. Require a real boundary between the actions.
        pivot = re.search(r'[,，]|来(?=[\u4e00-\u9fff])|以便|可(?:以)?|从而|就能|才能', part[b:])
        if not pivot:
            return None
        a, b = b + pivot.start(), b + pivot.end()
        prefix = part[marker.end():a]
        if '从而' in pivot[0] or '就能' in pivot[0]:
            kind = 'R'
    elif pattern == 'goal' and not prefix.strip():
        return None
    if pattern == 'effect' and prefix.rstrip().endswith((',', '，')):
        a = len(prefix.rstrip().rstrip(',，').rstrip())
    earlier = _nearby(part, marker.end() if pattern.endswith('_first') else 0, a, lang, True)
    later = _nearby(part, b, len(part), lang, False)
    if not earlier or not later:
        return None
    middle = part[earlier[1]:a]
    if (_BOUND.search(middle) or len(middle) > (58 if lang == 'en' else 24)
            or facts._NEGATED.search(part[earlier[1]:later[0]])
            or _BOUND.search(part[b:later[0]]) or _OTHER.search(part[b:later[0]])):
        return None
    if lang == 'en' and pattern == 'goal' and (not middle.strip() or later[0] != b):
        return None
    if pattern in ('means', 'goal_first'):
        source, target = later, earlier
    else:
        source, target = earlier, later
    actor = _actor(part, earlier[0])
    if pattern == 'goal_first' and actor:
        actor = _actor(part[b:], later[0] - b)
    if not actor:
        return None
    if pattern == 'goal' and lang == 'zh' and part[a:b] == '来' and prefix.endswith(('起', '以', '下', '回', '过')):
        return None

    def point(span):
        return [base + span[0], base + span[1]]

    return dict(kind=kind, pattern=pattern, actor=actor, connector=point(marker.span()),
                source=point(source), target=point(target),
                object=_noun(part, source[1], a if source == earlier else len(part), base),
                target_object=_noun(part, target[1], a if target == earlier else len(part), base))


def evidence(text, lang):
    if not isinstance(text, str) or not text.strip() or len(text) > LIMIT or lang not in ('en', 'zh'):
        raise ValueError('Expected one anonymous en or zh snippet')
    masked = facts.MASK(text)
    edges = {}
    for base, part in _clause(masked):
        if not part or _NONPLAY.search(part):
            continue
        for kind, name, rule in _RULES[lang]:
            for m in rule.finditer(part):
                link = _link(part, base, lang, m, kind, name)
                if link:
                    edges.setdefault((tuple(link['source']), tuple(link['target'])), link)
    return sorted(edges.values(), key=lambda e: (min(e['source'], e['target']), e['connector'][0]))


def analyze(item):
    if not isinstance(item, dict) or item.keys() != {'text', 'lang'}:
        raise ValueError('Anonymous snippet only')
    links = evidence(item['text'], item['lang'])
    return dict(links=links, review='multiple_links' if len(links) > 1 else
                'inspect_evidence' if links else 'no_explicit_link', suggestion=None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', required=True, type=Path)
    args = parser.parse_args()
    try:
        items = facts.prior.choices.prior.runtime.read_entry(args.input)
        if not isinstance(items, list) or not items:
            raise ValueError('Empty input')
        print(json.dumps([analyze(x) for x in items], indent=2))
    except (OSError, ValueError, RecursionError):
        parser.error('Provide an array of anonymous {lang, text} snippets up to 360 code points')


if __name__ == '__main__':
    main()
