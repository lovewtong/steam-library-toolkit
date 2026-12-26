"""Read-only comparison of the previous selection and new predicate evidence."""
from html import escape

if __package__:
    from . import evidence_metrics, evidence_review, fusion_report
else:
    import evidence_metrics
    import evidence_review
    import fusion_report


_GROUPS = dict(added='新增首选', changed='更换首选', removed='撤下首选', same='首选未变')
_PATTERNS = dict(purpose='目的句', means='手段句', condition='条件句', effect='结果句')
_STATES = dict(allow='保留', block='阻断', uncertain='待核')
_REASONS = dict(fusion_report._REASONS, weak_context='缺少可靠的动作或变化线索',
                ambiguous='存在多个可能的解释')
_STYLE = """
*{box-sizing:border-box}body{max-width:1080px;margin:auto;padding:24px 4vw 60px;background:#f6f5ef;
color:#14322f;font:16px/1.65 system-ui,"Microsoft YaHei",sans-serif;overflow-wrap:anywhere}
header{background:#103c36;color:white;padding:20px 24px;border-radius:16px}
h1{font-size:clamp(23px,4vw,32px);margin:4px 0}h2{font-size:19px;margin:24px 0 8px}
p{margin:5px 0}a{color:inherit}small,code{font:600 13px/1.6 monospace}
nav,.compare{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px;margin:14px 0}
nav a,details{border:1px solid #cedbd5;background:white;border-radius:12px;padding:12px 16px}
nav a{display:flex;justify-content:space-between;align-items:center;text-decoration:none}
nav strong{font-size:22px}summary{cursor:pointer}details{margin-bottom:8px}
summary:hover,nav a:hover{color:#086552}h2:target{color:#0b6954;text-decoration:underline}
:focus-visible{outline:3px solid #ab6819;outline-offset:3px}
aside,code,summary small{font-size:14px;color:#4b645f}details[open] .preview{display:none}
blockquote{margin:10px 0;padding-left:12px;border-left:3px solid #598173}
blockquote,.quote,mark{white-space:pre-wrap;unicode-bidi:isolate}
.compare{grid-template-columns:repeat(2,minmax(0,1fr));margin:10px 0}
.compare section{padding:8px 12px;background:#f4f5f1;border-radius:8px}
.compare section+section{background:#edf6f2}article{border-top:1px solid #dce2db;padding:10px 0}
article:last-child{padding-bottom:0}article b,.new{padding:2px 7px;border-radius:5px;font-size:14px}
mark,article b{color:#103b30;background:#c6ede2}mark{padding:1px 2px}mark.end{color:#573c14;background:#ffe3ac}
.block b{color:#912b23;background:#ffe6df}.uncertain b{color:#72400b;background:#fff0c8}
.new{color:#56358c;background:#efe8ff}article p,.compare p{font-weight:600}
@media(max-width:650px){nav{grid-template-columns:1fr 1fr}.compare{grid-template-columns:1fr}
nav a,details,header{padding:10px 12px}body{font-size:15px}}
"""


def _check(text, claim):
    evidence_metrics.validate(claim, len(text))
    if any(not evidence_review._span(text, span) for span in claim[1:]):
        raise ValueError('Missing visible predicate')


def _flow(text, claim, item=None):
    if claim == ['N']:
        return '<aside>未选出关系</aside>'
    kind, source, target = claim

    def point(span, role, css):
        a, b = span
        badge = ''
        if item is not None:
            badge = ' 表内' if item[role] else ' <span class="new">表外</span>'
        return f'<mark class="{css}">{escape(text[a:b])}</mark> <code>[{a}, {b})</code>{badge}'

    return (f'<p>行动　{point(source, "source_known", "start")} → '
            f'{fusion_report._KINDS[kind]}　{point(target, "target_known", "end")}</p>')


def _candidate(text, item, selected):
    if (not isinstance(item, dict) or not isinstance(item.get('pattern'), str)
            or item['pattern'] not in _PATTERNS or not isinstance(item.get('status'), str)
            or item['status'] not in _STATES or not isinstance(item.get('reasons'), list)
            or not all(isinstance(r, str) for r in item['reasons'])
            or any(type(item.get(key)) is not bool for key in ('source_known', 'target_known'))):
        raise ValueError('Invalid candidate labels')
    claim = item.get('claim')
    _check(text, claim)
    if claim == ['N'] or not evidence_review._span(text, item.get('scope')):
        raise ValueError('Missing candidate or scope')
    lo, hi = item['scope']
    parts = []
    for (a, b), css in sorted(zip(claim[1:], ('start', 'end'), strict=True)):
        if not lo <= a < b <= hi:
            raise ValueError('Predicate outside scope')
        parts.extend((escape(text[lo:a]), f'<mark class="{css}">{escape(text[a:b])}</mark>'))
        lo = b
    parts.append(escape(text[lo:hi]))
    state = item['status']
    match = ' · 与合并后首选相同' if state == 'allow' and claim == selected else ''
    reason = '、'.join(_REASONS.get(r, '需核对原文') for r in item['reasons'])
    return (f'<article class="{state}"><b>{_STATES[state]} · {_PATTERNS[item["pattern"]]}{match}</b>'
            f'　{reason}{_flow(text, claim, item)}<code>作用范围 [{item["scope"][0]}, {hi})</code>　'
            f'<span class="quote">{"".join(parts)}</span></article>')


def _group(previous, selected):
    if previous == selected:
        return 'same'
    if previous == ['N']:
        return 'added'
    return 'removed' if selected == ['N'] else 'changed'


def render(snippets, report):
    """Bind to the ordered deck, then render only masked text and fixed labels."""
    deck = evidence_review.deck(snippets)
    if (not isinstance(report, dict) or report.get('digest') != deck['digest']
            or not isinstance(report.get('rows'), list) or len(report['rows']) != len(deck['rows'])):
        raise ValueError('Mismatched snippet batch')
    groups = {key: [] for key in _GROUPS}
    for i, (item, row) in enumerate(zip(deck['rows'], report['rows'], strict=True)):
        if (not isinstance(row, dict) or type(row.get('index')) is not int or row['index'] != i
                or row.get('lang') != item['lang'] or not isinstance(row.get('candidates'), list)):
            raise ValueError('Invalid snippet row')
        text = item['text']
        previous, selected = row.get('previous'), row.get('selected')
        _check(text, previous)
        _check(text, selected)
        items = row['candidates']
        evidence = ''.join(_candidate(text, c, selected) for c in items)
        if selected not in (previous, ['N']) and not any(
                c['status'] == 'allow' and c['claim'] == selected for c in items):
            raise ValueError('Unsupported selection')
        counts = ' · '.join(f'{label} {n}' for key, label in _STATES.items()
                            if (n := sum(c['status'] == key for c in items)))
        preview = escape(text[:46]) + ('…' if len(text) > 46 else '')
        group = groups[_group(previous, selected)]
        group.append(
            f'<details{"" if group else " open"}><summary><small>{i+1:03d} · {item["lang"].upper()}'
            f'　{counts or "无新候选"}</small><span class="preview">　{preview}</span></summary>'
            f'<blockquote>{escape(text)}</blockquote><div class="compare">'
            f'<section><small>旧首选</small>{_flow(text, previous)}</section>'
            f'<section><small>合并后首选</small>{_flow(text, selected)}</section></div>'
            f'{evidence}</details>')
    nav, sections = [], []
    for key, label in _GROUPS.items():
        entries = groups[key]
        nav.append(f'<a href="#{key}">{label}<strong>{len(entries)}</strong></a>')
        sections.append(f'<h2 id="{key}">{label} · {len(entries)}</h2>')
        sections.extend(entries or ['<aside>暂无记录</aside>'])
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';base-uri 'none';form-action 'none'">
<title>玩法关系 · 首选对照</title><style>{_STYLE}</style></head><body>
<header id="top"><small>STEAM LIBRARY　/　本地复核</small><h1>哪些玩法关系变了？</h1>
共 {len(deck['rows'])} 句，按原序编号。关系类型、方向或选段位置有变化，均计为更换首选。</header>
<nav>{''.join(nav)}</nav>
<p><mark>行动</mark> → <mark class="end">目的或结果</mark>　按语义方向排列。下方证据只列新方法的候选。</p>
<p><span class="new">表外</span> 表示该词未命中旧动词表。命中词表不代表判断正确。未选出关系也可能是漏提。</p>
<aside>区间按整条文案的 Unicode 码点从 0 计数，不含右端点。页面含文案与判断，仅供本地复核，请勿用于盲评。</aside>
{''.join(sections)}<p><a href="#top">返回概览 ↑</a></p></body></html>"""
