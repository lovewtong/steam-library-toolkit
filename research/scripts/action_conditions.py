"""Recognize stated changes and reversed conditionals. Return hypotheses for review only."""
import re

if __package__:
    from . import action_outcomes as initial
else:
    import action_outcomes as initial


# Each expression names the two predicates separately. A marker alone never
# entails a relationship. "Unlock X when you reach Y" has its result first.
_EN_SOURCE = r'(?P<source>[a-z]+(?:[’\x27-][a-z]+)?)\b'
_EN_RESULT = (r'\b(?P<target>(?:unlock|open|boost|increase|decrease|grow|double|regain|restore|earn|'
              r'generate|lose|level up|change|expand|evolve|acquire|gain|transform|discover|receive|'
              r'obtain|become|affect|impact|determine|influence|improve|deal|pay|reveal|advance|appear|'
              r'uncover|move|drop|grant|award|reward|progress|develop|provide|learn|give|reduce|'
              r'remove|add|modify|shape)(?:d|s|es|ed|ing)?|given|lost|paid|won|brought|shaping)\b')
_ZH_SOURCE = (r'(?P<source>决策|选择|操作|行动|完成|达成|通关|升到|挑战|积攒|探索|收集|采集|获取|获得|解锁|'
              r'击败|升级|提升|战胜|击杀|消灭|组建|招募|学习|强化|使用|消耗|打出|建造|穿戴|收获|'
              r'种植|购买|生产|建成|解开|击中|发现|组合|合成|到达|搜集|赢得|发动|放置|保持|赚取|'
              r'成功|训练|打倒|扩建|达到|打败|装备|培养|找到|进阶|攻击|战斗|搭配|执行|发展|经营|'
              r'查看|研究|进化|制作|交换|触发|收服|交易|释放|前进|打破|累积|射击|拾取|击破|穿过|'
              r'定制|解救|成长|抵达|攻克|突破|进入|分配|捕获|摧毁|投资|提取|猎杀|击退|复制|消除|'
              r'打通|收取|运用|损失|死亡|失败)')
_ZH_RESULT = (r'(?P<target>影响|改变|生成|出现|进化|解锁|获得|赢得|收获|掌握|发挥|得到|提高|提升|带来|增加|'
              r'增强|进入|减少|降低|造成|恢复|成长|升级|学习|学会|开启|决定|激活|发现|触发|提供|'
              r'打开|释放|扩展|扩大|带给|获取|生产|翻倍|加强|变得|失去|面对|看见|成为|改善|暴露|'
              r'重置|揭开|损失|知道|找到|消失|强化|拥有|进阶|累积|产生|取得|转化|演变|加快|解开|'
              r'赋予|塑造|推动)')
_RULES = {
    'en': [
        (r'(?P<cue>\b(?:when|once|if|after|as|whenever|each time|every time) (?:you|players?) )'
         + _EN_SOURCE + r'[^,;#]{0,55}, *(?:you(?:[’\x27]ll)? |the |your )?[^,;#]{0,30}?' + _EN_RESULT),
        (_EN_RESULT + r'[^,;#]{0,45}?(?P<cue>\b(?:as|when|once|after|whenever|if) '
         r'(?:(?:you|players?) |(?=\w+ing\b)))' + _EN_SOURCE),
        (r'\b(?:after|upon) (?=\w+ing\b)' + _EN_SOURCE +
         r'[^,;#]{0,48}(?P<cue>, *(?:you|players?) (?:can |will |may )?)' + _EN_RESULT),
        (r'\b(?:your|each|every) (?P<source>choices?|actions?|decisions?|moves?|victor(?:y|ies))'
         r'(?P<cue> (?:you make |will |can |directly |permanently )*)' + _EN_RESULT),
        (r'\b(?:you |players? )?' + _EN_SOURCE + r' [^,;#]{1,48}?(?P<cue>, (?:thus |thereby )?)(?=\w+ing\b)' + _EN_RESULT),
    ],
    'zh': [
        (_ZH_SOURCE + r'[^，,。#]{0,19}?(?P<cue>之后|后|时|从而|便可|即可|也能|可以|才能|就能|'
         r'能够|能|会|将|让你|使你|可|因此)[,， ]?(?:你们?|玩家|您|将会|可|会|能|就|直接|自动|还|都|被|以|立即|进一步){0,5}' + _ZH_RESULT),
        (r'(?P<cue>当你|只要|每次|如果|随着|通过|一旦)[^，,。#]{0,10}?' + _ZH_SOURCE +
         r'[^，,。#]{0,23}?[，,][^，,。#]{0,15}?' + _ZH_RESULT),
        (_ZH_SOURCE + r'[^，,。#]{0,15}?(?P<cue>[，,])(?:可以|就能|就会|将会|有机会|立即|你会|可|自动)?'
         r'(?=解锁|获得|得到|触发|激活|开启|赢得)' + _ZH_RESULT),
        (_ZH_RESULT + r'[^，,。#]{1,15}?(?P<cue>取决于|随着|依赖于|基于)[^，,。#]{0,6}?' + _ZH_SOURCE),
    ],
}
_RULES = {lang: tuple(re.compile(rule, re.I) for rule in rules) for lang, rules in _RULES.items()}
_INVALID = re.compile(
    r'\b(?:from|to|by|a|the|in|and|they|it|your|is|was|are|can|will|have|enemies|enemy|boss|opponent|'
    r'with|an|at|its|there|you|when|as|that|each|all|feel|want|like|wish|prefer|just|need|playable|their)\b',
    re.I)
_SEPARATE = re.compile(r'\b(?:while|then|before|but|rather than|want to|in order to|and then)\b'
                       r'|然后|从未|不再|以便|未能|同时|并且|想要|无法|以及|并不|不必|不可|不需要|没有', re.I)


def evidence(text, lang):
    """Expose the first distinct outcome in mention order, with both anchor positions."""
    candidates = initial.evidence(text, lang)
    for start, clause in initial.lex._clause(initial.lex.facts.MASK(text)):
        if initial._NON_GAME.search(clause) or initial.lex.facts._CITATION.search(clause):
            continue
        for rule in _RULES[lang]:
            for match in rule.finditer(clause):
                actor = initial.lex._actor(clause, match.start('source'))
                if (not actor or _INVALID.fullmatch(match['source']) or _SEPARATE.search(match[0])
                        or initial.lex.facts._NEGATED.search(match[0])):
                    continue
                spans = {k: [start+x for x in match.span(k)] for k in ('source', 'target', 'cue')}
                candidates.append(dict(kind='R', actor=actor, connector=spans['cue'], source=spans['source'],
                                       target=spans['target'], pattern='change'))
    ordered = sorted(candidates, key=lambda row: (min(row['source'], row['target']), row['connector'][0]))
    # Multiple matching cues can describe one edge. Keep the first claim only.
    return ordered[:1]
