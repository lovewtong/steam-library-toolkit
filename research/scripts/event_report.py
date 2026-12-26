"""Read-only event graphs for local review, with offsets in the original snippet."""
from html import escape

if __package__:
    from . import endpoint_report, evidence_metrics, evidence_review, fusion_report
else:
    import endpoint_report
    import evidence_metrics
    import evidence_review
    import fusion_report


_ROLES = dict(actor='主体', object='对象', tool='工具', place='地点')
_REASONS = dict(endpoint_report._REASONS, weak_context='缺少玩家动作证据',
                ambiguous_head='动词边界不明确', other_actor='可能由其他主体执行',
                coordination='动作并列或跨分句', clear='有明确线索')
_STYLE = """
*{box-sizing:border-box}body{margin:auto;max-width:1080px;padding:22px 4vw 64px;color:#162e38;
background:#f3f5f4;font:16px/1.6 system-ui,"Microsoft YaHei",sans-serif;overflow-wrap:anywhere}
header{background:#163945;color:#fff;border-radius:16px;padding:18px 24px}
header small{color:#a8e5d6;letter-spacing:.05em}h1{font-size:clamp(1.5rem,4vw,2rem);margin:4px 0}
h2{font-size:1.2rem;margin:24px 0 10px;display:flex;align-items:center;justify-content:space-between}
h2:target{color:#00685b}a{color:inherit}h2 a{font-size:.85rem;font-weight:500}
p{margin:.3em 0}aside,small,code{font-size:.88rem;color:#4e636a}code{font-size:.82rem;white-space:nowrap}
nav,.compare,.chain,.orphans{display:grid;gap:12px;grid-template-columns:repeat(2,minmax(0,1fr))}
nav{grid-template-columns:repeat(4,minmax(0,1fr));margin:14px 0}
nav a,details{border:1px solid #cedad9;border-radius:12px;background:#fff}
nav a{display:flex;align-items:center;justify-content:space-between;text-decoration:none;padding:8px 14px}
nav strong{font-size:1.4rem;color:#006858}details{padding:0 18px;margin-bottom:10px}
summary{padding:12px 0;cursor:pointer}summary::marker{color:#007969}
summary:hover,nav a:hover{color:#006858}nav a:hover{border-color:#007969}
:focus-visible{outline:3px solid #ae5f04;outline-offset:3px}details[open] .preview{display:none}
blockquote{margin:0 0 12px;padding-left:12px;border-left:3px solid #4f918c;font-size:1.08em}
blockquote,mark,bdi{white-space:pre-wrap;unicode-bidi:isolate}
mark{background:#bbf0de;color:#003f31;border-radius:4px;padding:1px 3px}
mark.end{background:#ffe3ae;color:#54320b}.compare section,.node{padding:10px 14px;border-radius:9px}
.compare section{background:#f1f3f5}.compare section+section{background:#eaf7f4}
.compare small{font-weight:600}.compare aside{margin-top:6px}.compare p{margin-bottom:0}
.compare mark,.node mark{display:inline-block;max-width:100%}
.diff{color:#36505a;margin:10px 0;font-size:.9rem}
article{border-top:1px solid #dce4e2;padding:14px 0}.verdict{display:flex;gap:6px 14px;
align-items:baseline;flex-wrap:wrap;margin:0 0 10px}.verdict strong{border-radius:6px;
font-size:.9rem;padding:2px 9px;background:#d5f4e9;color:#075247}
.block strong{background:#ffe6e2;color:#922718}.uncertain strong{background:#ffefc7;color:#784103}
.chain{grid-template-columns:minmax(0,1fr) auto minmax(0,1fr);align-items:stretch}
.link{align-self:center;text-align:center;font-size:.9rem;font-weight:600}
.link span{display:block;font-size:2em;line-height:1;color:#426568}
.node{border:1px solid #cdddda}.node small{margin-right:8px}.node mark{font-weight:600}
.roles{margin:8px 0 0;display:grid;grid-template-columns:auto minmax(0,1fr);gap:4px 12px;
font-size:.92rem}.roles dt,.unknown{color:#576c74}dd{margin:0}.orphans{margin:8px 0 14px}
@media(max-width:700px){body{font-size:15px}header,details{padding-inline:12px}
header small{letter-spacing:0;font-size:.78rem}
nav,.compare,.chain,.orphans{gap:8px;grid-template-columns:minmax(0,1fr)}
nav{grid-template-columns:1fr 1fr}nav a{padding:6px 10px}.link{display:flex;align-items:center;
gap:6px;justify-content:center}.link span{transform:rotate(90deg)}}
"""


def _evidence(text, span, css=None):
    a, b = span
    word = escape(text[a:b])
    label = f'<mark class="{css}">{word}</mark>' if css else f'<bdi>{word}</bdi>'
    return f'{label} <code>[{a}, {b})</code>'


def _node(text, node, index, css):
    roles = []
    for key, label in _ROLES.items():
        value = node[key]
        word = _evidence(text, value) if value else '<span class="unknown">未知</span>'
        roles.append(f'<dt>{label}</dt><dd>{word}</dd>')
    return (f'<section class="node"><small>事件 {index+1}</small>{_evidence(text, node["verb"], css)}'
            f'<dl class="roles">{"".join(roles)}</dl></section>')


def _graph(text, nodes, edges, selected):
    """Validate isolated nodes and withheld edges too. Never infer support from the old pick."""
    verbs, relations = set(), set()
    for node in nodes:
        if (not isinstance(node, dict) or not evidence_review._span(text, node.get('verb'))
                or tuple(node['verb']) in verbs
                or not _ROLES.keys() <= node.keys() or any(
                    node[k] is not None and (not evidence_review._span(text, node[k])
                                             or evidence_metrics.overlap(node[k], node['verb'])) for k in _ROLES)):
            raise ValueError('Invalid event evidence')
        verbs.add(tuple(node['verb']))

    parts, linked = [], set()
    first = ['N']
    for edge in edges:
        if (not isinstance(edge, dict) or not isinstance(edge.get('status'), str)
                or edge['status'] not in endpoint_report._STATES
                or not isinstance(edge.get('reasons'), list)
                or not all(isinstance(r, str) for r in edge['reasons'])
                or not evidence_review._span(text, edge.get('cue'))
                or any(type(edge.get(k)) is not int or not 0 <= edge[k] < len(nodes)
                       for k in ('source', 'target'))):
            raise ValueError('Invalid event relation')
        src, dst = edge['source'], edge['target']
        claim = [edge.get('kind'), nodes[src]['verb'], nodes[dst]['verb']]
        endpoint_report._check(text, claim)
        key = claim[0], src, dst
        if key in relations:
            raise ValueError('Duplicate event relation')
        relations.add(key)
        linked.update((src, dst))
        status = edge['status']
        label = endpoint_report._STATES[status]
        if status == 'allow':
            chosen = claim == selected
            if first == ['N']:
                first = claim
            label += ' · 事件首选' if chosen else ' · 备选'
        reason = '、'.join(_REASONS.get(r, '需核对原文') for r in edge['reasons']) or '未提供理由'
        parts.append(
            f'<article class="edge {status}"><p class="verdict"><strong>{label}</strong>'
            f'<span>{reason}</span><small>线索　{_evidence(text, edge["cue"])}</small></p>'
            f'<div class="chain">{_node(text, nodes[src], src, "start")}'
            f'<div class="link">{fusion_report._KINDS[claim[0]]}<span>→</span></div>'
            f'{_node(text, nodes[dst], dst, "end")}</div></article>')
    if selected != first:
        raise ValueError('Expected the first allowed relation')
    if not edges:
        parts.append('<p class="diff">未提取到候选关系，仍可能有遗漏。</p>')
    if len(linked) < len(nodes):
        single = ''.join(_node(text, node, i, 'single') for i, node in enumerate(nodes) if i not in linked)
        parts.append(f'<small>未连接的事件</small><div class="orphans">{single}</div>')
    return ''.join(parts)


def _quote(text, selected):
    parts, end = [], 0
    if selected != ['N']:
        for (a, b), css in sorted(zip(selected[1:], ('start', 'end'), strict=True)):
            parts.extend((escape(text[end:a]), f'<mark class="{css}">{escape(text[a:b])}</mark>'))
            end = b
    return ''.join(parts) + escape(text[end:])


def _difference(old, new):
    if old == new:
        return '两种方法均未选出关系' if old == ['N'] else '关系类型、方向和两端位置一致'
    if old == ['N']:
        return '事件图新增了一条首选关系'
    if new == ['N']:
        return '事件图未选出首选关系，旧首选仅供对照'
    changes = ['关系类型变化'] if old[0] != new[0] else []
    if old[1:] == [new[2], new[1]]:
        changes.append('方向相反')
    else:
        if old[1] != new[1]:
            changes.append('行动位置变化')
        if old[2] != new[2]:
            changes.append('目标位置变化')
    return '、'.join(changes)


def render(snippets, report):
    """Bind to the ordered, masked deck. Render fixed labels and masked slices only."""
    deck = evidence_review.deck(snippets)
    if (not isinstance(report, dict) or report.get('production_enabled') is not False
            or report.get('digest') != deck['digest'] or not isinstance(report.get('rows'), list)
            or len(report['rows']) != len(deck['rows'])):
        raise ValueError('Expected a matching offline report')
    groups = {key: [] for key in endpoint_report._GROUPS}
    for i, (item, row) in enumerate(zip(deck['rows'], report['rows'], strict=True)):
        if (not isinstance(row, dict) or type(row.get('index')) is not int or row['index'] != i
                or item['lang'] != 'zh' or row.get('lang') != item['lang']
                or not isinstance(row.get('nodes'), list) or not isinstance(row.get('edges'), list)):
            raise ValueError('Invalid event row')
        text = item['text']
        old, new = row.get('previous'), row.get('selected')
        endpoint_report._check(text, old)
        endpoint_report._check(text, new)
        graph = _graph(text, row['nodes'], row['edges'], new)
        counts = ' · '.join(f'{label} {n}' for key, label in endpoint_report._STATES.items()
                            if (n := sum(e['status'] == key for e in row['edges'])))
        preview = escape(text[:46]) + ('…' if len(text) > 46 else '')
        group = groups[endpoint_report._group(old, new)]
        group.append(
            f'<details id="row-{i+1}"{"" if group else " open"}><summary>'
            f'<small>{i+1:03d} · {item["lang"].upper()}　{len(row["nodes"])} 个事件 · {counts or "无候选"}'
            f'</small><span class="preview">　<bdi>{preview}</bdi></span></summary>'
            f'<blockquote>{_quote(text, new)}</blockquote><div class="compare">'
            f'<section><small>3.27 旧首选</small>{endpoint_report._flow(text, old)}</section>'
            f'<section><small>3.28 独立事件首选</small>{endpoint_report._flow(text, new)}</section></div>'
            f'<p class="diff">{_difference(old, new)}</p>{graph}</details>')
    nav, sections = [], []
    for key, name in endpoint_report._GROUPS.items():
        entries = groups[key]
        nav.append(f'<a href="#{key}">{name}<strong>{len(entries)}</strong></a>')
        sections.append(f'<h2 id="{key}">{name} · {len(entries)}<a href="#top">返回概览 ↑</a></h2>')
        sections.extend(entries or ['<aside>暂无记录</aside>'])
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';base-uri 'none';form-action 'none'">
<title>玩法事件图 · 首选对照</title><style>{_STYLE}</style></head><body>
<header id="top"><small>STEAM LIBRARY　/　ID2–3.28　/　本地复核</small><h1>玩法事件图</h1>
共 {len(deck['rows'])} 条文案，按原序编号。事件图独立选择关系。首选有变化不代表判断更准确。</header>
<nav aria-label="按首选变化跳转">{''.join(nav)}</nav>
<p><mark>行动</mark> → <mark class="end">目的或结果</mark>　箭头按语义方向排列。原文只高亮事件首选，图中列出全部候选。</p>
<aside>同一条文案中，编号相同的事件可连接多条关系。角色未知表示未定位到原文证据。区间按 Unicode 码点从 0 计数，不含右端点。页面仅供本地复核，不写回分类。</aside>
<main>{''.join(sections)}</main><p><a href="#top">返回概览 ↑</a></p></body></html>"""
