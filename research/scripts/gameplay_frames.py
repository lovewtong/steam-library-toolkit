"""Local, selective extraction of one player action and its purpose or effect per clause.

All positions are half-open Unicode offsets into the input. No scores, category
assignments or reference readings are used. A missing frame means abstention.
"""
import re

if __package__:
    from . import mechanism_evidence as lex
else:
    import mechanism_evidence as lex


# Recognizing a player verb is insufficient to establish a result. The latter
# must describe a change, a transfer, or access to another action via a modal.
_CHANGE_EN = set((
    'acquire activate add affect appear attract award become boost bring change convert decrease '
    'develop disappear discover double drop earn enable enhance evolve expand expose fill gain '
    'generate get give grant grow heal improve increase learn lose lower obtain open power produce '
    'provide raise receive recover reduce refill regenerate release remove replenish reset restore '
    'reveal rise shorten spawn strengthen summon transform trigger uncover unlock upgrade yield'
).split())
_CHANGE_ZH = set((
    '产生 优化 伤害 使得 出现 减少 击退 升级 升高 变化 变为 变成 变得 取得 召唤 启动 启用 回升 回满 '
    '增加 增强 增长 复原 失去 学会 学习 开启 开放 引发 影响 得到 恢复 成为 打开 扩大 掌握 掉落 '
    '提升 提高 揭开 揭示 改变 激活 消失 涌现 点亮 生效 生产 生成 翻倍 获得 获取 补充 解开 解锁 '
    '触发 让出 赚取 赢得 转化 转换 进化 释放 重置 降低 降落 露出'
).split())
_VERBS_EN = _CHANGE_EN | set(lex._ENGLISH) | set((
    'assemble banish cast click close connect cross cut decipher deposit dispatch distribute '
    'drag drink eat eliminate enter exchange fire guard hit insert light match merge mine navigate '
    'pay press pull push raid read rotate select set slide stack step stop switch throw touch visit'
).split())
_VERBS_ZH = _CHANGE_ZH | set(lex._CHINESE) | set((
    '买入 修好 凑齐 切换 制成 合并 启动 喝下 填满 安放 完工 射中 把握 投入 投掷 抽出 拖动 拾取 '
    '按下 推动 放入 旋转 点燃 点击 碰到 穿戴 穿过 累积 组装 翻转 装上 走进 走到 踩下 踩上 选定 '
    '采摘 销售 集齐 释放 连接'
).split())


def _words(items, lang):
    suffix = r'\b' if lang == 'en' else ''
    return re.compile('(?:' + '|'.join(sorted(items, key=lambda s: (-len(s), s))) + ')' + suffix, re.I)


_ACTION = {
    'en': _words({form for word in _VERBS_EN for form in lex._forms(word)}
                 | {'level up', 'take down', 'pick up', 'set up', 'spending', 'winning', 'stepping'}, 'en'),
    'zh': _words(_VERBS_ZH, 'zh'),
}
_CHANGE = {
    'en': _words({form for word in _CHANGE_EN for form in lex._forms(word)}
                 | {word.rstrip('e') + 'ed' for word in _CHANGE_EN}
                 | {'given', 'lost', 'won', 'made', 'dropped', 'rose', 'gained', 'level up'}, 'en'),
    'zh': _words(_CHANGE_ZH, 'zh'),
}
_PLAYER = {
    'en': re.compile(r'(?:you|players?)\b', re.I),
    'zh': re.compile(r'(?:你们?|您|玩家们?)'),
}
# Keep the world subject separate. "Your shield regenerates" does not mean
# the player performs an action called "shield".
_WORLD = {
    'en': re.compile(r'(?:(?:the|a|an|your|its|new|next|all|special|additional|extra|secret) +){0,5}'
                     r'(?:(?:hidden|locked|bonus|final|last|additional|next|new|first|second|base|attack) +)?(?:doors?|gates?|levels?|areas?|zones?|maps?|paths?|stages?|'
                     r'rewards?|chests?|skills?|routes?|options?|powers?|abilities|ability|rooms?|'
                     r'score|damage|speed|power|health|stamina|energy|mana|strength|shield|resources?|'
                     r'income|prices?|production|buildings?|world|environment|enemies|boss|enemy)\b', re.I),
    'zh': re.compile(r'(?:玩家的|你的|下一|下个|一个|新的?|额外的?|隐藏的?|这扇|所有|该|一|个|座|道|扇){0,6}'
                     r'(?:城|大|石|闸|铁|木|暗|秘密|隐藏|技能|游戏|世界|角色|基础|最大|建筑|敌人|挑战)?'
                     r'(?:关卡|通道|通路|门|地图|区域|世界|环境|路线|道路|房间|技能|能力|'
                     r'奖励|宝箱|资源|收入|产量|价格|分数|积分|得分|攻击力|伤害|速度|防御力|生命值?|血量|'
                     r'体力|能量|法力|护盾|状态|敌人|怪物|选项|难度|属性)'),
}
_MODIFIER = {
    'en': re.compile(r"(?:(?:will|can|may|must|then|now|also|automatically|immediately|permanently|"
                     r"gradually|successfully|instantly|directly|be|is|are|have|already|['’]ll)\b *){0,6}", re.I),
    'zh': re.compile(r'(?:将会|就会|即可|便可|就能|可以|能够|便|会|将|可|能|就|也|则|还|被|得以|立即|自动|'
                     r'直接|逐渐|永久|成功|马上|立刻|额外|需要|必须){0,6}'),
}
_STOP = re.compile(r'\b(?:and|or|then|while|when|before|after|if|by|to|but|which|that|instead)\b|'
                   r'然后|接着|随后|同时|或者|并|再去|以及|之后|从而|如果|此时|[，,、]', re.I)
_DENY = re.compile(r'\b(?:without|cannot|neither|nor|unless|fail(?:s|ed)? to|prevent(?:s|ed)?|'
                   r'trailer|developers?|wishlist|patch|updates?|tutorial|discount|dlc|suppose|'
                   r'would|might|perhaps|possibly|chance)\b|不会|未能|不再|并未|没能|没有|既不|'
                   r'并非|从未|可能|也许|或许|有机会|概率|不一定|如果不|未完成|假如|禁止|无须|除非|未曾|不要|不想|不让', re.I)


def _endpoint(text, lo, hi, lang, result, enabled=False):
    """Parse a bounded subject + modifier + predicate + optional object."""
    while lo < hi and text[lo] in ' \t,，':
        lo += 1
    while hi > lo and text[hi-1] in ' \t,，':
        hi -= 1
    if lo >= hi:
        return None
    subject = _PLAYER[lang].match(text, lo, hi)
    if subject and text[subject.end():].startswith('的'):
        subject = None
    # Try a predicate before interpreting a leading noun as a world subject.
    # In 'gain health', 'health' is the object and cannot perform the action.
    world = (result and not subject and not _ACTION[lang].match(text, lo, hi)
             and _WORLD[lang].match(text, lo, hi))
    if world:
        subject = world
    pos = subject.end() if subject else lo
    while pos < hi and text[pos].isspace():
        pos += 1
    if enabled and text[pos:pos+3].lower() == 'to ':
        pos += 3
    if not result and text.startswith('通过', pos) and _ACTION[lang].match(text, pos+2, hi):
        pos += 2
    mod = _MODIFIER[lang].match(text, pos, hi)
    capability = re.search(r'\bcan\b|可以|能够|就能|得以', mod[0], re.I)
    pred = _CHANGE if result and (world or not (capability or enabled)) else _ACTION
    verb = pred[lang].match(text, mod.end(), hi)
    if not verb:
        return None
    if lang == 'en' and not result and verb[0].lower() not in _VERBS_EN and ' ' not in verb[0]:
        # A third-person singular verb cannot be a second-person imperative.
        if not verb[0].lower().endswith('ing'):
            return None
    if not result and ('被' in mod[0] or
                       (lang == 'en' and re.search(r'\b(?:is|are|be)\b', mod[0], re.I))):
        # A player who is acted on is not necessarily the agent.
        return None
    stop = _STOP.search(text, verb.end(), hi)
    end = stop.start() if stop else hi
    obj = lex._noun(text, verb.end(), end, 0)
    if obj and text[obj[0]] == '了':
        obj = lex._noun(text, obj[0]+1, end, 0)
    role = 'world' if world else 'player' if subject else 'implied_player'
    return role, list(subject.span()) if subject else None, list(verb.span()), obj


# Each rule divides one clause into two phrases. A leading purpose or an
# outcome followed by a condition reverses surface order, not causal order.
_CUES = {
    'en': (
        ('G', 'goal_first', r'^ *(?:in order )?to +'),
        ('G', 'means_first', r'^ *by +(?=\w+ing\b)'),
        ('R', 'condition_first', r'^ *(?:when(?:ever)?|once|if|after|upon|every time|each time) +'),
        ('R', 'condition_last', r'\b(?:when(?:ever)?|once|if|after|upon|every time|each time) +'),
        ('R', 'consequence', r'\b(?:(?:which |that )?(?:allows?|enables?|lets?|allowing|enabling|letting) '
         r'(?=you|players?)|thus |thereby |as a result,? |which |in turn,? )'),
        ('R', 'consequence', r', +(?=(?:unlock|grant|yield|provid|increas|reduc|boost|open)ing\b)'),
        ('G', 'means_last', r'\bby +(?=\w+ing\b)'),
        ('G', 'goal', r'\b(?:in order to|so as to|so that|so(?= you can)|to) +'),
    ),
    'zh': (
        ('G', 'goal_first', r'^ *为了'),
        ('G', 'means_first', r'^ *(?:借助|通过)(?=.+[,，])'),
        ('R', 'condition_first', r'^ *(?:每当|当|一旦|每次|如果|只要|随着)'),
        ('R', 'condition_last', r'取决于|依赖于|基于'),
        ('R', 'consequence', r'之后|以后|后(?!(?:面|方|续|来|期))|时(?=[,，])|因此|从而|进而|即可|'
         r'便可|就能|才能|就会|便能|就可以|将会|让(?=你|玩家|您)|使得?|可(?=解锁|获得|提升|获取|触发|开启)'),
        ('G', 'goal', r'以便|用以|以此|旨在|来(?!(?:自|到|临|的|不及))|以(?=获|提|防|击|达|完|抵|换|赢|解|避|生|扩|恢)'),
    ),
}
_CUES = {lang: [(k, name, re.compile(expr, re.I)) for k, name, expr in specs]
         for lang, specs in _CUES.items()}
_PIVOT = {'en': re.compile(r',|\bthen\b', re.I),
          'zh': re.compile(r'[,，]|之后|时(?=[,，就])|后(?=[,，就])|来(?=解|提|获|击)|即可|就能|就会|才能|便可|可以')}
_COORD = re.compile(r'\b(?:and|or|then|while)\b|并且|并|接着|然后|同时|随后|再去|以及|[,，]', re.I)


def _extract(part, lang):
    found = []
    for default_kind, pattern, rule in _CUES[lang]:
        for cue in rule.finditer(part):
            kind = default_kind
            if pattern == 'goal':
                before = part[:cue.start()].rstrip()
                if lex._PASSIVE.search(before) or re.search(r'\b(?:get|try|plan|wish|start|hope|aim|begin)$', before, re.I):
                    continue
                if lang == 'zh' and cue[0] == '来' and before.endswith(('起', '以', '下', '回', '过')):
                    continue
            if pattern.endswith('_first'):
                pivot = _PIVOT[lang].search(part, cue.end())
                if not pivot:
                    continue
                left, right = (cue.end(), pivot.start()), (pivot.end(), len(part))
                if pattern == 'means_first' and pivot[0] in ('即可', '就能', '就会', '才能', '便可'):
                    kind = 'R'
            else:
                left, right = (0, cue.start()), (cue.end(), len(part))
            # Do not carry a result or purpose across another action. A nearest
            # coordinated action is usable if the prefix also belongs to a player.
            inherited = None
            cut = list(_COORD.finditer(part, *left))
            if cut and part[cut[-1].end():left[1]].strip():
                inherited = _endpoint(part, left[0], cut[0].start(), lang, False)
                if not inherited:
                    continue
                left = (cut[-1].end(), left[1])
            if pattern in ('goal_first', 'condition_last', 'means_last'):
                left, right = right, left
            a = _endpoint(part, *left, lang, False)
            enabled = re.search(r'allow|enabl|lett?ing|lets?|让|使', cue[0], re.I)
            if lang == 'zh' and re.search('(?:即可|便可|就能|才能|便能|就可以)', cue[0]):
                enabled = True
            b = _endpoint(part, *right, lang, kind == 'R', enabled)
            if not a or not b:
                continue
            actor, actor_span, action, obj = a
            if inherited and not actor_span and inherited[1] and inherited[1][1] <= action[0]:
                actor, actor_span = inherited[:2]
            target_actor, target_span, target, effect = b
            if target_actor == 'implied_player':
                target_actor = 'player'
            found.append(dict(kind=kind, actor=actor, actor_span=actor_span, source=action, object=obj,
                              target_actor=target_actor, target_actor_span=target_span, target=target,
                              target_object=effect, connector=list(cue.span()), pattern=pattern))
    return min(found, key=lambda row: row['connector'][0], default=None)


def frames(text, lang):
    """Return directed predicate pairs for anonymous en/zh snippets of ≤360 code points."""
    if (not isinstance(text, str) or not text.strip() or len(text) > lex.LIMIT
            or lang not in ('en', 'zh')):
        raise ValueError('Expected one anonymous en or zh snippet')
    result = []
    masked = lex.facts.MASK(text)
    for base, part in lex._clause(masked):
        end = base + len(part)
        if masked[end:end + 1] in ('?', '？'):
            continue
        if (not part or _DENY.search(part) or lex._NONPLAY.search(part)
                or lex.facts._NEGATED.search(part) or lex.facts._CITATION.search(part)):
            continue
        frame = _extract(part, lang)
        if frame:
            for key, span in frame.items():
                if isinstance(span, list):
                    frame[key] = [base + v for v in span]
            result.append(frame)
    return result
