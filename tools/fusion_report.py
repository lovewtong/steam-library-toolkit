"""Static coordinator view. Only masked snippets and allowlisted labels reach the page."""
from html import escape

if __package__:
    from . import evidence_metrics, evidence_review
else:
    import evidence_metrics
    import evidence_review


_GROUPS = dict(compare='多条待比较', inspect='可复核', withheld='暂不采用', none='未提取')
_KINDS = dict(G='目的', R='结果', N='无明确关系')
_STATES = dict(allow='保留', block='排除', uncertain='待核')
_METHODS = dict(expanded='原词表加句式', conditions='原条件规则', frames='固定结构',
                result_only='开放谓词', scope_hint='局部提示', anchor='条件锚点')
_REASONS = dict(
    clear='局部未发现反证', cross_sentence='跨越独立句', non_player='行动主体不是玩家',
    non_predicate='端点是副词或虚词', negated='行动或变化被否定', retracted='后文明确撤销',
    withdrawal_uncertain='后文提到撤销，但语气或条件不明确',
    question='疑问句', modal='可能性或设想', exception='例外或附加前提',
    coordination='多项并列、次序或跨度过宽', attribution='引述或非玩法上下文',
    hint_only='局部提示需人工确认', actor_switch='行动主体发生变化', weak_predicate='谓词不明确')
_CSS = """
*{box-sizing:border-box}body{background:#f6f5ef;color:#14322f;font:16px/1.7 system-ui,"Microsoft YaHei",sans-serif;
max-width:1060px;margin:auto;padding:28px 4vw 64px;overflow-wrap:anywhere}
header{border-radius:18px;padding:clamp(18px,4vw,36px);background:#103c36;color:#fff}
small,code{font:600 13px/1.55 monospace}h1{font-size:clamp(1.55rem,4vw,2.35rem);margin:.2em 0}
h2{font-size:1.35em;margin:1.8em 0 .5em}p{margin:.5em 0}a{color:inherit}
nav{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,170px),1fr));gap:10px;margin:20px 0}
nav a,details{background:white;border:1px solid #cddbd5;border-radius:12px;padding:14px;margin:0 0 10px}
nav a{display:flex;justify-content:space-between;text-decoration:none;align-items:center;margin:0}
nav strong{font-size:1.5em}summary{cursor:pointer}summary:hover,nav a:hover{color:#046552}
:focus-visible{outline:3px solid #aa691e;outline-offset:3px}
blockquote{margin:1em 0;padding:12px;border-left:3px solid #457868;background:#f3f7f5;white-space:pre-wrap}
article{border-top:1px solid #dce2db;padding:14px 0}article:last-child{padding-bottom:0}
article b{display:inline-block;padding:1px 8px;border-radius:5px;color:#105448;background:#d7f1e7}
.block b{color:#912b23;background:#ffe6df}.uncertain b{color:#72400b;background:#fff0c8}
mark{color:#103b30;background:#c6ede2;padding:1px 3px}mark.end{color:#573c14;background:#ffe3ac}
.flow{font-weight:600}code,aside{color:#4e655e;font-size:.88rem}section{white-space:pre-wrap}
@media(max-width:540px){nav{grid-template-columns:1fr 1fr}nav a{padding:9px;font-size:14px}}
"""


def _method(key):
    prefix = '局部 · ' if key.startswith('local_') else ''
    return prefix + _METHODS.get(key.removeprefix('local_'), '其他来源')


def _candidate(text, item, selected):
    claim = item['claim']
    evidence_metrics.validate(claim, len(text))
    kind, src, dst = claim
    scope = item['scope']
    if not evidence_review._span(text, scope):
        raise ValueError('Invalid scope')
    lo, hi = scope
    parts = []
    for span, cls in sorted(((src, 'start'), (dst, 'end'))):
        a, b = span
        if not lo <= a < b <= hi:
            raise ValueError('Predicate outside scope')
        parts += [escape(text[lo:a]), f'<mark class="{cls}">{escape(text[a:b])}</mark>']
        lo = b
    parts.append(escape(text[lo:hi]))

    def point(span):
        a, b = span
        return f'{escape(text[a:b])} <code>[{a}, {b})</code>'

    status = item['status']
    state = _STATES[status]
    reason = '、'.join(_REASONS.get(k, '需核对原文') for k in item['reasons'])
    sources = ' / '.join(dict.fromkeys(map(_method, item['methods'])))
    rank = '复核首选' if selected == claim else '未选项'
    return (f'<article class="{status}"><b>{state} · {rank}</b>　{reason}'
            f'<p class="flow">行动　{point(src)} → {_KINDS[kind]}　{point(dst)}</p>'
            f'<section><code>作用范围 [{scope[0]}, {hi})</code>　{"".join(parts)}</section>'
            f'<aside>来源　{sources}</aside></article>')


def render(snippets, report):
    deck = evidence_review.deck(snippets)
    if report.get('digest') != deck['digest']:
        raise ValueError('Mismatched snippet digest')
    groups = {key: [] for key in _GROUPS}
    for i, (item, row) in enumerate(zip(deck['rows'], report['rows'], strict=True)):
        if type(row['index']) is not int or row['index'] != i or row['lang'] != item['lang']:
            raise ValueError('Mismatched snippet order')
        text = item['text']
        selected = row['selected']
        if selected != ['N'] and not any(c['status'] == 'allow' and c['claim'] == selected
                                         for c in row['candidates']):
            raise ValueError('Selected claim must be an allowed candidate')
        refs = row.get('reference')
        label = f'<p>两份答卷一致 · {_KINDS[refs]}</p>' if refs is not None else ''
        if refs is not None and type(row.get('matched')) is bool:
            label += '<p>首选与两份答卷相符。</p>' if row['matched'] else '<p>首选与两份答卷未完全相符。</p>'
        if row['decision'] == 'compare' and selected == ['N']:
            label += '<p>候选之间有分歧，暂不选出首条关系。</p>'
        candidates = ''.join(_candidate(text, c, selected) for c in row['candidates'])
        if not candidates:
            candidates = '<p>没有找到候选。原文仍可能包含明确关系。</p>'
        intro = escape(text[:52]) + ('…' if len(text) > 52 else '')
        groups[row['decision']].append(
            f'<summary><small>{i+1:03d} · {item["lang"].upper()}</small>　{intro}</summary>'
            f'<blockquote>{escape(text)}</blockquote>{label}{candidates}')
    nav, sections = [], []
    for key, entries in groups.items():
        name = _GROUPS[key]
        nav.append(f'<a href="#{key}">{name}<strong>{len(entries)}</strong></a>')
        sections.append(f'<h2 id="{key}">{name}</h2>')
        if not entries:
            sections.append('<aside>暂无记录</aside>')
        for j, entry in enumerate(entries):
            sections.append(f'<details{" open" if j == 0 else ""}>{entry}</details>')
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';base-uri 'none';form-action 'none'">
<title>玩法关系 · 证据复核</title><style>{_CSS}</style>
<header id="top"><small>STEAM LIBRARY　/　ID2–3.26</small><h1>哪段原文支持这条关系？</h1>
<p>共 {len(deck['rows'])} 句。先看行动和目标，再核对否定、条件或例外修饰了哪一段。</p>
多个方法可能使用同一条证据，不能重复计票。首选只供复核，不会写回分类。</header>
<nav>{''.join(nav)}</nav>
<p><mark>行动</mark> → <mark class="end">目的或结果</mark>　按语义方向排列。区间按整条文案的 Unicode 码点从 0 计数，不含右端点。</p>
<aside>编号为材料原序。页面包含文案与判断，仅供本地核对，请勿用作盲评材料。</aside>
{''.join(sections)}<p><a href="#top">返回概览 ↑</a></p></html>"""
