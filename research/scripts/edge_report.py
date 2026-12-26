"""Read-only offline comparison of masked action pairs and independent first picks."""
from collections import Counter
from html import escape

if __package__:
    from . import edge_metrics, evidence_review
else:
    import edge_metrics
    import evidence_review


KINDS = dict(S='先后', A='并列', D='下令执行', R='资源复用', P='手段与目标', T='自动后果')
FILTERS = dict(all='全部', miss='候选漏提', extra='候选多提', positive='参考有关系',
               negative='参考无关系', pending='关系未决')
STATUS = dict(missing='双方未读', single='一方未读', unknown='存疑', disagreement='分歧')
HEAD = """<!doctype html>
<html lang="zh-CN"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'none'; connect-src 'none'; base-uri 'none'; form-action 'none'; style-src 'unsafe-inline'">
<title>玩法关系对照</title>
<style>
:root{--ink:#192f38;--dim:#506672;--sea:#08655e;--line:#d6e0df;--mist:#e7f4f0}
*{box-sizing:border-box}
body{background:#f4f6f4;color:var(--ink);font:16px/1.65 "Segoe UI","Microsoft YaHei",sans-serif}
main{width:min(1180px,96%);margin:24px auto;overflow-wrap:anywhere}
h1,h2,h3,p{margin:0 0 6px}
h1{font-size:clamp(23px,3vw,32px)}
h2{font-size:19px;font-weight:500;white-space:pre-wrap}
h3{font-size:16px}
small,p,footer{color:var(--dim);font-size:14px}
input{position:absolute;clip-path:inset(50%)}
label{display:inline-block;padding:7px 13px;margin:8px 6px 5px 0;border-radius:9px;
 background:white;border:1px solid var(--line);cursor:pointer;font-size:15px}
input:focus-visible+label{outline:3px solid #cb641b;outline-offset:2px}
input:checked+label{background:var(--sea);color:white}
label:hover{border-color:var(--sea)}
article{margin:14px 0;padding:18px;border:1px solid var(--line);border-radius:16px;background:white}
h2 small{display:inline-block;margin-right:12px;font-family:monospace}
.grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px}
.grid>div{border-radius:9px;padding:10px 12px;background:#f4f6f7}
.grid .reference{background:var(--mist)}
.pending .reference{background:#fff6e5}
.reference>span{display:block;margin-top:5px}
.line{display:block;margin-top:6px}
.line b{font-size:14px;margin-right:8px}
.hit-tag,.reference h3{color:var(--sea)}
.extra-tag,.pending .status{color:#97461f}
.miss-tag{color:#a32e44}
.line em{display:inline-block;color:#364e66;font-size:14px;font-style:normal;margin:0 5px}
.line small{font:13px Consolas,monospace;margin-left:4px}
footer{border-top:1px solid var(--line);margin-top:12px;padding-top:8px}
footer span{display:inline-block;margin-right:14px}
@media(max-width:820px){
 .grid{grid-template-columns:minmax(0,1fr)}
 article{padding:12px}main{margin:12px auto}
 label{margin:4px 4px 2px 0;padding:7px 9px}
 footer span{display:block}
}
"""


def _span(text, span):
    start, end = span
    return f'<bdi>{escape(text[start:end])}</bdi><small>[{start},{end})</small>'


def _line(text, edge, badge=''):
    kind = edge[2]
    arrow = '—' if kind == 'A' else '→'
    return (f'<span class="line">{badge}{_span(text, edge[:2])}'
            f'<em>{kind} · {KINDS[kind]} {arrow}</em>{_span(text, edge[3:])}</span>')


def _reading(text, value, *, pick=False):
    if value is None:
        return '未读'
    if value == ['?']:
        return '存疑'
    if pick:
        return '无首选' if value == ['N'] else _span(text, value)
    return ''.join(_line(text, edge) for edge in value) or '无直接关系'


def _reference(text, a, b, *, pick=False):
    status = edge_metrics._status(a, b)
    if status == 'known':
        return a, f'双方一致 · {_reading(text, a, pick=pick)}'
    readings = ' '.join(f'<span>{seat}　{_reading(text, v, pick=pick)}</span>' for seat, v in [('A', a), ('B', b)])
    return None, f'<strong class="status">{STATUS[status]}</strong>　{readings}'


def _comparison(text, edges, reference):
    if reference is None:
        return _reading(text, edges), {'pending'}
    actual, expected = set(map(tuple, edges)), set(map(tuple, reference))
    flags = {'positive' if expected else 'negative'}
    lines = []
    for name, label, group in [('hit', '命中', actual & expected), ('extra', '多提', actual - expected),
                               ('miss', '漏提', expected - actual)]:
        if group:
            flags.add(name)
            badge = f'<b class="{name}-tag">{label}</b>'
            lines.extend(_line(text, e, badge) for e in sorted(group))
    return ''.join(lines) or '无直接关系 · 一致', flags


def _article(index, text, record, method):
    if (type(record) is not dict or type(record.get('votes')) is not list or len(record['votes']) != 2
            or type(record.get('predictions')) is not dict
            or not {'basic', 'syntax', 'graph', 'chains', method} <= record['predictions'].keys()):
        raise ValueError('每句需要两份答卷和完整的方法预测')
    a, b = [edge_metrics.validate_vote(v, len(text)) for v in record['votes']]
    predictions = {k: edge_metrics.validate_vote(v, len(text), prediction=True)
                   for k, v in record['predictions'].items()}
    reference, reading = _reference(text, a['edges'], b['edges'])
    basic, candidate = predictions['basic'], predictions[method]
    base, _ = _comparison(text, basic['edges'], reference)
    proposal, flags = _comparison(text, candidate['edges'], reference)
    _, picks = _reference(text, a['pick'], b['pick'], pick=True)
    body = f"""<article class="{' '.join(sorted(flags))}" id="row-{index}">
<h2><small>#{index:03}</small>{escape(text)}</h2>
<div class="grid">
<div class="reference"><h3>关系参考</h3>{reading}</div>
<div class="basic"><h3>基线 · basic</h3>{base}</div>
<div class="candidate"><h3>候选 · {escape(method)}</h3>{proposal}</div>
</div>
<footer class="picks"><span><strong>首选动作</strong>　{picks}</span>
<span>基线　{_reading(text, basic['pick'], pick=True)}</span>
<span>候选　{_reading(text, candidate['pick'], pick=True)}</span></footer>
</article>"""
    return body, flags


def render(snippets, records, method='chains'):
    """Return standalone HTML in original order. Filter counts are sentences, not links."""
    rows = evidence_review.deck(snippets)['rows']
    if (type(records) is not list or len(records) != len(rows) or any(r['lang'] != 'zh' for r in rows)
            or type(method) is not str or not method.strip() or method == 'basic'):
        raise ValueError('需要中文短句、逐句对应记录及候选方法')
    counts, articles = Counter(all=len(rows)), []
    for index, (row, record) in enumerate(zip(rows, records, strict=True), 1):
        body, flags = _article(index, row['text'], record, method)
        counts.update(flags)
        articles.append(body)
    rules = ''.join(f'#{key}:checked~section>article:not(.{key}){{display:none}}\n'
                    for key in FILTERS if key != 'all')
    controls = ''.join(f'<input type="radio" name="filter" id="{key}"{" checked" if key == "all" else ""}>'
                       f'<label for="{key}">{label} · {counts[key]}</label>' for key, label in FILTERS.items())
    return HEAD + rules + f"""</style></head><body><main>
<h1>玩法关系对照</h1>
<p>基线 basic 与候选 {escape(method)} · 离线只读。两份答卷的全部关系一致才作为参考。未决句只展示各方结果。首选动作单独判断。</p>
<p>位置按 Unicode 码点从 0 开始，含起点、不含终点。→ 表示方向，— 表示并列。筛选按句计数，同一句可能既漏提又多提。</p>
{controls}
<section>{''.join(articles)}</section></main></body></html>"""
