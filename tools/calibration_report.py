"""Read-only coordinator report. Contains text and decisions: never distribute as a blind form."""
from html import escape

if __package__:
    from . import evidence_review, human_panels
else:
    import evidence_review
    import human_panels

_KIND = {'G': '目的', 'R': '结果', 'N': '无明确关系', '?': '待定'}
_STATUS = dict(missing='未填', single='仅一份', uncertain='暂不确定', type_disagreement='类型有分歧',
               span_disagreement='位置或方向有分歧', agreed='两份一致')
_STYLE = """
*{box-sizing:border-box}
body{margin:0 auto;padding:32px 5vw 80px;max-width:1110px;background:#f6f5ef;color:#142e2c;
font:16px/1.7 system-ui,"Microsoft YaHei",sans-serif;overflow-wrap:anywhere}
header{background:#103c36;color:#fff;padding:clamp(15px,4vw,40px);border-radius:16px}
small{font:600 13px/1.7 monospace;letter-spacing:.06em}h1{margin:12px 0;font-size:clamp(23px,4vw,36px)}
p{margin:.55em 0}a{color:inherit}summary{cursor:pointer}summary:hover{color:#12705a}
details{background:#fff;border-radius:14px;border:1px solid #d5ded7;padding:16px;margin:12px 0}
blockquote{background:#f5f8f5;border-left:3px solid #508171;padding:12px;margin:1em 0;white-space:pre-wrap}
b{color:#8a481b}span{display:inline-block;padding:0 .35em;border-radius:4px;background:#d5efea}
em{font-style:normal;background:#ffebc3;padding:0 .35em;border-radius:4px}
section{border-top:1px solid #e2e6de;padding:.45em 0}nav{margin:18px 0}nav a{margin-right:1.3em}
"""


def _part(text, span):
    return escape(text[slice(*span)]) if span else '—'


def _reading(text, vote):
    if not vote:
        return '未填写'
    if len(vote) == 1:
        return _KIND[vote[0]]
    return (f'{_KIND[vote[0]]}　<span>{_part(text, vote[1])}</span> → '
            f'<em>{_part(text, vote[2])}</em>')


def _role(text, frame, target=False):
    actor, verb, obj = ('target_actor', 'target', 'target_object') if target else ('actor', 'source', 'object')
    span = frame.get(actor + '_span')
    who = _part(text, span) if span else '推定玩家'
    return f'{who} · {_part(text, frame[verb])} · {_part(text, frame.get(obj))}'


def render(snippets, result, a=None, b=None):
    """No scripts, external resources, reviewer notes or original unmasked text."""
    panel = human_panels.compare(snippets, a, b)
    texts = evidence_review.deck(snippets)['rows']
    n = panel['summary']
    states = {i: s for s, indices in panel['needs_review'].items() for i in indices}
    groups = dict(dispute=[], pending=[], agreed=[])
    for i, (item, votes, row) in enumerate(zip(texts, panel['rows'], result['rows'], strict=True)):
        text = item['text']
        state = states.get(i, 'agreed')
        tag = 'dispute' if state.endswith('disagreement') else 'agreed' if state == 'agreed' else 'pending'
        entry = [f'<details><summary><small>{i+1:03d} · {item["lang"].upper()}</small>　'
                 f'<b>{_STATUS[state]}</b>　{escape(text[:48])}{"…" if len(text)>48 else ""}</summary>',
                 f'<blockquote>{escape(text)}</blockquote>']
        for who, vote in zip('AB', votes, strict=True):
            entry.append(f'<p>复核 {who}　{_reading(text, vote)}</p>')
        entry.append(f'<section>上轮候选　{_reading(text, row["expanded"]) if row["expanded"] != ["N"] else "未提取"}</section>')
        if row['conditions'] != ['N']:
            entry.append(f'<section>上轮条件规则　{_reading(text, row["conditions"])}</section>')
        if row['review'] == 'compare':
            entry.append('<p><b>有多种关系类型或原文位置，需逐项核对。各方法共用原句，不能按票数决定。</b></p>')
        if not row['relations']:
            entry.append('<section>结构规则未提取到关系。原文中仍可能有依据。</section>')
        for f in row['relations']:
            entry.append(f'<section>结构规则 · {_KIND[f["kind"]]}　连接词「{_part(text, f["connector"])}」'
                         f'<p><span>{_role(text, f)}</span> → <em>{_role(text, f, True)}</em></p></section>')
        for f in row['result_candidates']:
            entry.append(f'<section>结果专项 · 独立显示，不能重复投票'
                         f'<p><span>{_role(text, f)}</span> → <em>{_role(text, f, True)}</em></p></section>')
        for f in row['scope_hints']:
            why = '检查否定词是否仅修饰宾语' if f['reason'] == 'attribute' else '检查逗号后是否另起一件事'
            entry.append(f'<section>人工提示 · {why}，不计入预测'
                         f'<p><span>{_role(text, f)}</span> → <em>{_role(text, f, True)}</em></p></section>')
        groups[tag].append(''.join(entry) + '</details>')
    nav, sections = [], []
    for key, name in [('dispute', '分歧'), ('pending', '证据待补'), ('agreed', '两份一致')]:
        nav.append(f'<a href="#{key}">{name} {len(groups[key])}</a>')
        sections.append(f'<h2 id="{key}">{name}</h2>' + (''.join(groups[key]) or '<p>暂无记录</p>'))
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';base-uri 'none'">
<title>行动与结果 · 复核对照</title><style>{_STYLE}</style>
<header><small>STEAM LIBRARY　/　ID2–3.25</small><h1>有多少判断能对上原文？</h1>
<p>共 {n['total']} 句，两份一致 {n['agreed']} 句，单份 {n['single']} 句，未填 {n['missing']} 句。</p>
仅供组织者查看。请另行确认答卷由两名读者独立完成。页面包含原句和判断，不要用于盲评。</header>
<nav>{''.join(nav)}</nav>
<p>按材料原序编号。选段有交集就算位置相符，未必逐字一致。结构规则按「主体 · 动作 · 对象」显示，横线表示未提取到。只评第一条关系。</p>
{''.join(sections)}</html>"""
