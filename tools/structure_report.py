"""Read-only Chinese event and relationship review for an ordered, masked deck."""
from collections import Counter
from html import escape

if __package__:
    from . import agency_report as agency, endpoint_report, evidence_metrics, evidence_review
else:
    import agency_report as agency
    import endpoint_report
    import evidence_metrics
    import evidence_review


_CONTROLS = dict(direct='直接操作', delegated='委托执行', automatic='自动发生',
                 objective='目的或目标', excluded='非操作描述', uncertain='控制不明')
_KINDS = dict(trigger='触发', delegate='委托', purpose='目的', sequence='先后顺序', parallel='并列', resource='资源')
_REASONS = dict(agency._REASONS, embedded='嵌入从句', main_clause='主句动作', resource='涉及资源',
                explicit='原文明示', action_slot='位于动作位置', tool='使用工具', context='依据上下文',
                reported='转述内容', uncertain='证据不足', parallel='并列动作')
_ROLES = dict(actor_span='主体', object_span='对象', tool_span='工具')
_FILTERS = dict(all='全部文案', multi='多动作', linked='有关系', delegated='有委托', automatic='有自动行为',
                changed='首选变化', accepted='通过校准', review='整句待核', uncertain='有待核事件', empty='无事件')

_STYLE = agency._STYLE + """
summary .decision{color:#00675b;font-weight:600;margin-right:.8em}
details.review .decision{color:#8a4600}
.roles{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));margin:8px 0;gap:5px 12px}
.roles dt,.cue small{font-size:.85rem;color:#49606b}
.roles dd{margin:0}.roles div{min-width:0}.event.chosen{border-color:#348e80}.event .line small{margin:0}
.relations{background:#f1f4f6;padding:10px 14px;margin:2px 0 14px;border-radius:8px}
.relations h2{font-size:1rem;margin:0 0 6px}
.link{display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 12px;padding:6px 0}
.link+.link{border-top:1px solid #d0dcdf}.link strong{color:#00675b}
.cue{margin-left:auto}.cue small{margin-right:.4em}
@media(max-width:760px){.roles{grid-template-columns:1fr}.roles div{display:flex;gap:10px;align-items:baseline}
.roles dt{flex-shrink:0}.cue{flex-basis:100%;margin:0}.link{column-gap:8px}}
"""


def _validate(text, row):
    """Preserve event indices and ranking, checking even unselected and blocked evidence."""
    for key in ('previous', 'selected'):
        if row.get(key) != ['N'] and not agency._action(text, row.get(key)):
            raise ValueError('Invalid action span')
    if (type(row.get('accepted')) is not bool or not isinstance(row.get('events'), list)
            or not isinstance(row.get('links'), list)):
        raise ValueError('Invalid event row')
    seen, first = set(), None
    for event in row['events']:
        if (not isinstance(event, dict) or not agency._action(text, event.get('span'))
                or tuple(event['span']) in seen
                or any(not isinstance(event.get(key), str) or event[key] not in values for key, values in (
                    ('actor', agency._ACTORS), ('control', _CONTROLS), ('status', agency._STATES)))
                or not isinstance(event.get('reasons'), list)
                or not all(isinstance(reason, str) for reason in event['reasons'])):
            raise ValueError('Invalid event evidence')
        seen.add(tuple(event['span']))
        for role in _ROLES:
            if role not in event or event[role] is not None and (
                    not evidence_review._span(text, event[role])
                    or evidence_metrics.overlap(event['span'], event[role])):
                raise ValueError('Invalid event role')
        if event['status'] == 'play':
            if event['actor'] != 'player' or event['control'] != 'direct':
                raise ValueError('Expected direct player action')
            if first is None:
                first = event
    if row['selected'] != (first['span'] if first else ['N']) or row['accepted'] and first is None:
        raise ValueError('Unsupported action selection or acceptance')
    for link in row['links']:
        if (not isinstance(link, dict) or not isinstance(link.get('kind'), str) or link['kind'] not in _KINDS
                or any(type(link.get(k)) is not int or not 0 <= link[k] < len(row['events'])
                       for k in ('left', 'right'))
                or link['left'] == link['right'] or not evidence_review._span(text, link.get('cue'))):
            raise ValueError('Invalid event link')
    return first


def _event(text, number, item, first):
    state = item['status']
    label = agency._STATES[state]
    if state == 'play':
        label += ' · 建议动作' if item is first else ' · 备选'
    roles = []
    for key, role in _ROLES.items():
        actor = agency._ACTORS[item['actor']] + ' · ' if key == 'actor_span' else ''
        value = agency._slice(text, item[key]) if item[key] else '<small>未定位</small>'
        roles.append(f'<div><dt>{role}</dt><dd>{actor}{value}</dd></div>')
    reasons = '、'.join(_REASONS.get(r, r if r.isascii() and r.isidentifier() else '需核对原文')
                       for r in item['reasons']) or '未提供理由'
    rates = ''
    if 'calibration' in item:
        c = item['calibration']
        if (not isinstance(c, dict) or type(c.get('support')) is not int or c['support'] < 1
                or any(type(c.get(k)) not in (int, float) or not 0 <= c[k] <= 1 for k in ('probability', 'lower'))):
            raise ValueError('Invalid calibration evidence')
        rates = (f'<p class="reason">历史同组 {c["support"]} 条 · 平滑可操作率 {c["probability"]:.1%}'
                 f' · 95% 区间下限 {c["lower"]:.1%}。仅描述分组，单句仍需核实。</p>')
    return (f'<article class="event candidate {state}{" chosen" if item is first else ""}">'
            f'<div class="line"><small>事件 {number}</small><b>{agency._slice(text, item["span"])}</b>'
            f'<strong>{label}</strong><span>{_CONTROLS[item["control"]]}</span></div>'
            f'<dl class="roles">{"".join(roles)}</dl><p class="reason">依据　{reasons}</p>{rates}</article>')


def _link(text, events, link):
    def endpoint(index):
        return f'<span>事件 {index + 1}　{agency._slice(text, events[index]["span"])}</span>'

    arrow = '↔' if link['kind'] == 'parallel' else '→'
    return (f'<div class="link">{endpoint(link["left"])}<strong>{arrow} {_KINDS[link["kind"]]} {arrow}</strong>'
            f'{endpoint(link["right"])}<span class="cue"><small>连接词</small>'
            f'{agency._slice(text, link["cue"])}</span></div>')


def _entry(text, row, totals):
    first = _validate(text, row)
    events, links = row['events'], row['links']
    old, new = row['previous'], row['selected']
    controls = {e['control'] for e in events}
    flags = dict(multi=len(events) > 1, linked=bool(links), empty=not events,
                 delegated='delegated' in controls or any(k['kind'] == 'delegate' for k in links),
                 automatic='automatic' in controls, changed=old != new,
                 accepted=row['accepted'], review=not row['accepted'],
                 uncertain=any(e['status'] == 'review' for e in events))
    tags = [key for key, enabled in flags.items() if enabled]
    totals.update(tags)
    decision = '通过校准可用' if row['accepted'] else ('待核 · 未确认通过校准' if first else '待核 · 无建议动作')
    change = endpoint_report._GROUPS[endpoint_report._group(old, new)]
    preview = escape(text[:46]) + ('…' if len(text) > 46 else '')
    evidence = ''.join(_event(text, i, e, first) for i, e in enumerate(events, 1))
    if not events:
        evidence = '<p>未提取到事件，仍可能有遗漏。</p>'
    if links:
        relations = ''.join(_link(text, events, link) for link in links)
        evidence += f'<section class="relations"><h2>事件关系</h2>{relations}</section>'
    i = row['index'] + 1
    return (f'<details id="row-{i}" class="{" ".join(tags)}"{" open" if i == 1 else ""}>'
            f'<summary><b>{i:03d} · {change}</b><span class="decision">{decision}</span>'
            f'<small>{len(events)} 个事件 · {len(links)} 条关系</small>'
            f'<span class="preview"><bdi>{preview}</bdi></span></summary>'
            f'<blockquote>{agency._quote(text, first)}</blockquote><div class="compare">'
            f'<section><small>3.30 首选</small>{agency._slice(text, old)}</section>'
            f'<section><small>3.31 建议动作</small>{agency._slice(text, new)}</section></div>'
            f'{evidence}</details>')


def render(snippets, report):
    """Render only the matching masked deck, never raw report fields or original snippets."""
    deck = evidence_review.deck(snippets)
    if (not isinstance(report, dict) or report.get('production_enabled') is not False
            or report.get('digest') != deck['digest'] or not isinstance(report.get('rows'), list)
            or len(report['rows']) != len(deck['rows'])):
        raise ValueError('Expected a matching offline report')
    entries, totals = [], Counter(all=len(deck['rows']))
    for i, (prompt, row) in enumerate(zip(deck['rows'], report['rows'], strict=True)):
        if (not isinstance(row, dict) or type(row.get('index')) is not int or row['index'] != i
                or prompt['lang'] != 'zh' or row.get('lang', 'zh') != 'zh'):
            raise ValueError('Invalid event row')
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
<title>语义事件复核 · ID2-3.31</title><style>{_STYLE}{''.join(rules)}</style></head><body>
<header id="top"><small>STEAM LIBRARY　/　ID2-3.31　/　本地复核</small>
<h1>谁执行了动作，动作之间有什么关系？</h1>
<p>共 {totals['all']} 条文案，{totals['accepted']} 条通过校准可用，{totals['review']} 条待核。仅供离线研究，不写回分类。</p></header>
<fieldset><legend>按文案筛选 · 同一句可符合多项条件。展开后查看该句的全部事件和关系。</legend>
<div class="options">{''.join(controls)}</div></fieldset>
<p>原文标出 <mark class="action">建议动作</mark> 和可定位的 <mark class="actor">主体</mark>。
建议动作取事件列表中首个判为玩家可直接操作的动作。只有通过校准门槛的建议才标为“通过校准可用”。</p>
<aside>未校准、缺少对应记录或未达到门槛的建议均待核。事件编号从 1 开始，↔ 表示并列，无法据此判断先后。
区间按原文 Unicode 码点从 0 计数，不含右端点。</aside>
<main>{''.join(entries)}</main><a href="#top">返回筛选 ↑</a></body></html>"""
