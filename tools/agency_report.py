"""Offline, read-only comparison of Chinese player-action candidates and their actors."""
from collections import Counter
from html import escape

if __package__:
    from . import endpoint_report, evidence_metrics, evidence_review, verb_review
else:
    import endpoint_report
    import evidence_metrics
    import evidence_review
    import verb_review


_ACTORS = dict(player='玩家', other='其他主体', world='世界或系统', unknown='主体不明')
_STATES = dict(play='可操作', review='待核', block='排除')
_SOURCES = dict(lexicon='动词表', slot='句中位置', compound='复合动词', pos='词性标注')
_REASONS = dict(
    actor_player='明确指向玩家', actor_other='由其他主体执行', actor_world='世界或系统行为',
    implied='隐含玩家', inherited='沿用前文主体', unknown='主体不明', instruction='祈使或指令',
    choice='明示可操作', negation='动作被否定', passive='被动描述', automatic='自动变化',
    outcome='描述结果', objective='描述目的', narrative='剧情或背景', meta='宣传或说明',
    nominal='名词化用法', modal='语气不确定', modifier='用作修饰语', generic='宽泛动作',
    concrete='具体操作', weak='证据较弱', conditional='条件动作', sequence='并列或顺序动作',
    withdrawn='操作已撤销', delegate='委托他人执行',
)
_FILTERS = dict(all='全部文案', **endpoint_report._GROUPS, **_STATES, multi='多候选', empty='无候选')

_STYLE = """
*{box-sizing:border-box}body{max-width:1040px;margin:auto;padding:24px 4vw 56px;background:#f4f6f6;
color:#172f3b;font:16px/1.6 system-ui,"Microsoft YaHei",sans-serif;overflow-wrap:anywhere}
header{background:#133547;color:white;border-radius:16px;padding:20px 24px}
header small{color:#a8e8d9;letter-spacing:.04em}h1{font-size:clamp(1.45rem,4vw,2rem);margin:4px 0}
header p{color:#e5f2f6;margin:0}small,aside,code,.reason{font-size:.88rem;color:#49606b}
a{color:#00675b}main{margin-block:14px}fieldset{border:0;padding:0;margin:16px 0;min-width:0}
legend{padding:0 0 6px;font-size:.88rem;color:#49606b}.options,.compare{display:grid;gap:8px;
grid-template-columns:repeat(5,minmax(0,1fr))}label,details{border:1px solid #d0dcdf;background:white}
label,summary{cursor:pointer}label{display:flex;align-items:center;justify-content:space-between;
border-radius:9px;padding:8px 12px;min-height:44px}label strong{font-variant-numeric:tabular-nums}
input{position:absolute;width:1px;height:1px;clip-path:inset(50%);margin:0}
label:hover{border-color:#00675b}input:checked+label{background:#00675b;border-color:#00675b;color:white}
input:disabled+label{background:#edf1f2;color:#5a6c74;cursor:default;border-color:transparent}
input:focus-visible+label,:focus-visible{outline:3px solid #ae6009;outline-offset:2px}
details{padding-inline:18px;border-radius:12px;margin-bottom:10px}
summary{padding:13px 0}summary::marker{color:#007064}summary b{margin-right:.7em}
summary:hover{color:#00675b}.preview{display:block;margin-top:4px}details[open] .preview{display:none}
blockquote{margin:2px 0 14px;padding-left:12px;border-left:3px solid #659698;font-size:1.1em}
blockquote,bdi,mark{white-space:pre-wrap;unicode-bidi:isolate}mark{border-radius:4px;padding:1px 2px}
.actor{background:#ffe5a9;color:#49320e}.action{background:#b8f0df;color:#003f31}
.compare{grid-template-columns:repeat(2,minmax(0,1fr));margin-bottom:12px}
.compare section{padding:9px 14px;border-radius:8px;background:#f1f4f6}
.compare section+section{background:#e6f6f1}.compare small{display:block;font-weight:600}
code{font-size:.82rem;white-space:nowrap}.candidate{border-top:1px solid #dae3e5;padding:12px 0}
.line{display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 12px}
.line strong{border-radius:6px;font-size:.88rem;padding:2px 8px;color:#035242;background:#cef3e8}
.candidate.review strong{background:#ffefc7;color:#753e03}.candidate.block strong{color:#902f24;background:#fbe6e0}
.line small{margin-left:auto}.reason{margin:5px 0 0}.empty p{color:#49606b}
@supports not selector(body:has(input:checked)){fieldset{display:none}}
@media(max-width:760px){body{font-size:15px;padding-top:14px}header,details{padding-inline:12px}
header small{font-size:.76rem;letter-spacing:0}
.options{grid-template-columns:repeat(2,minmax(0,1fr));gap:6px}label{padding:6px 10px}
.compare{grid-template-columns:minmax(0,1fr)}.line{gap:6px 10px}.line small{margin-left:0}}
"""


def _action(text, span):
    return evidence_review._span(text, span) and span[1] - span[0] <= verb_review.LIMIT


def _validate(text, row):
    """Check every slice, including rejected candidates and the prior rule's independent pick."""
    for key in ('selected', 'previous'):
        if row.get(key) != ['N'] and not _action(text, row.get(key)):
            raise ValueError('Invalid action selection')
    seen, playable = set(), []
    for item in row['candidates']:
        if (not isinstance(item, dict) or not _action(text, item.get('span'))
                or tuple(item['span']) in seen or 'actor_span' not in item
                or item['actor_span'] is not None and (
                    not evidence_review._span(text, item['actor_span'])
                    or evidence_metrics.overlap(item['span'], item['actor_span']))
                or any(not isinstance(item.get(key), str) or item[key] not in allowed
                       for key, allowed in (('actor', _ACTORS), ('status', _STATES), ('source', _SOURCES)))
                or item['status'] == 'play' and item['actor'] != 'player'
                or not isinstance(item.get('reasons'), list)
                or not all(isinstance(r, str) for r in item['reasons'])
                or type(item.get('score')) is not int):
            raise ValueError('Invalid action evidence')
        seen.add(tuple(item['span']))
        if item['status'] == 'play':
            playable.append(item)
    best = min(playable, key=lambda c: (-c['score'], c['span']), default=None)
    if row['selected'] != (best['span'] if best else ['N']):
        raise ValueError('Expected the highest-ranked playable action')
    return best


def _quote(text, best):
    if not best:
        return escape(text)
    spans = [(best['span'], 'action')]
    if best['actor_span']:
        spans.append((best['actor_span'], 'actor'))
    parts, end = [], 0
    for (a, b), css in sorted(spans):
        parts.extend((escape(text[end:a]), f'<mark class="{css}">{escape(text[a:b])}</mark>'))
        end = b
    return ''.join(parts) + escape(text[end:])


def _slice(text, span):
    if span == ['N']:
        return '<small>未选出动作</small>'
    a, b = span
    return f'<bdi>{escape(text[a:b])}</bdi> <code>[{a}, {b})</code>'


def _candidate(text, item, best):
    state = item['status']
    label = _STATES[state]
    if state == 'play':
        label += ' · 首选' if item is best else ' · 备选'
    actor = _ACTORS[item['actor']]
    evidence = _slice(text, item['actor_span']) if item['actor_span'] else '未定位主体原文'
    reasons = '、'.join(_REASONS.get(r, '需核对原文') for r in item['reasons']) or '未提供理由'
    return (f'<article class="candidate {state}{" chosen" if item is best else ""}">'
            f'<div class="line"><strong>{label}</strong><b>{_slice(text, item["span"])}</b>'
            f'<span>{actor} · {evidence}</span>'
            f'<small>{_SOURCES[item["source"]]} · 得分 {item["score"]}</small></div>'
            f'<p class="reason">{reasons}</p></article>')


def _entry(text, row, totals):
    best = _validate(text, row)
    items = row['candidates']
    old, new = row['previous'], row['selected']
    change = endpoint_report._group(old, new)
    states = Counter(c['status'] for c in items)
    tags = [change, *states]
    if len(items) != 1:
        tags.append('multi' if items else 'empty')
    totals.update(tags)
    counts = ' · '.join(f'{label} {states[k]}' for k, label in _STATES.items() if states[k])
    preview = escape(text[:46]) + ('…' if len(text) > 46 else '')
    i = row['index'] + 1
    evidence = ''.join(_candidate(text, item, best) for item in sorted(items, key=lambda c: c['span']))
    if not evidence:
        evidence = '<p>未提取到动作候选，仍可能有遗漏。</p>'
    return (f'<details id="row-{i}" class="{" ".join(tags)}"{" open" if i == 1 else ""}>'
            f'<summary><b>{i:03d} · {_FILTERS[change]}</b><small>{counts or "无候选"}</small>'
            f'<span class="preview"><bdi>{preview}</bdi></span></summary>'
            f'<blockquote>{_quote(text, best)}</blockquote><div class="compare">'
            f'<section><small>原规则（含修订）</small>{_slice(text, old)}</section>'
            f'<section><small>3.30 本次首选</small>{_slice(text, new)}</section></div>'
            f'{evidence}</details>')


def render(snippets, report):
    """Bind to the complete ordered deck and display only masked text and known labels."""
    deck = evidence_review.deck(snippets)
    if (not isinstance(report, dict) or report.get('production_enabled') is not False
            or report.get('digest') != deck['digest'] or not isinstance(report.get('rows'), list)
            or len(report['rows']) != len(deck['rows'])):
        raise ValueError('Expected a matching offline report')
    entries, totals = [], Counter(all=len(deck['rows']))
    for i, (prompt, row) in enumerate(zip(deck['rows'], report['rows'], strict=True)):
        if (not isinstance(row, dict) or type(row.get('index')) is not int or row['index'] != i
                or prompt['lang'] != 'zh' or row.get('lang', 'zh') != 'zh'
                or not isinstance(row.get('candidates'), list)):
            raise ValueError('Invalid action row')
        entries.append(_entry(prompt['text'], row, totals))
    controls, rules = [], []
    for key, label in _FILTERS.items():
        flag = ' checked' if key == 'all' else (' disabled' if not totals[key] else '')
        controls.append(f'<input type="radio" name="filter" id="filter-{key}"{flag}>'
                        f'<label for="filter-{key}">{label}<strong>{totals[key]}</strong></label>')
        if key != 'all':
            rules.append(f'body:has(#filter-{key}:checked) details:not(.{key}){{display:none}}')
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';base-uri 'none';form-action 'none'">
<title>玩家动作归属 · ID2-3.30</title><style>{_STYLE}{''.join(rules)}</style></head><body>
<header id="top"><small>STEAM LIBRARY　/　ID2-3.30　/　本地复核</small>
<h1>哪些动作由玩家执行？</h1><p>共 {totals['all']} 条文案，按原序编号。首选变化仅供对照，不写回分类。</p></header>
<fieldset><legend>按文案筛选 · 同一句可以包含多种状态，展开后显示全部候选。</legend>
<div class="options">{''.join(controls)}</div></fieldset>
<p>原文标出 <mark class="action">首选动作</mark> 和能定位的 <mark class="actor">主体</mark>。候选按原文顺序排列。</p>
<aside>可操作的动作中，得分最高的入选。同分时依次取较早的起点、终点。得分不代表概率。
区间按 Unicode 码点从 0 计数，不含右端点。</aside>
<main>{''.join(entries)}</main><a href="#top">返回筛选 ↑</a></body></html>"""
