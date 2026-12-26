"""独立复核匿名短句中的目的与结果关系，导出按原文码点定位的证据。"""

import argparse
import base64
import hashlib
import json
from pathlib import Path

if __package__:
    from .relation_review import _text, _visible, _visible_text, read
else:
    from relation_review import _text, _visible, _visible_text, read


STUDY = 'id2-324'
LIMIT = 360
TEMPLATE = Path(__file__).with_suffix('.html')


def deck(snippets):
    """Mask in place, binding the batch to original text, language, order and visible text."""
    if not isinstance(snippets, list) or not snippets:
        raise ValueError('需要非空的短句数组')
    rows = []
    for row in snippets:
        if (not isinstance(row, dict) or row.keys() != {'lang', 'text'}
                or row['lang'] not in ('zh', 'en')):
            raise ValueError('仅接受 lang 和 text')
        _text(row['text'], LIMIT)
        visible = _visible_text(row['text'])
        if len(visible) != len(row['text']) or not _visible(visible):
            raise ValueError('短句被截断或脱敏后没有可读文字')
        rows.append(dict(lang=row['lang'], text=visible))
    payload = json.dumps([STUDY, snippets, rows], sort_keys=True, ensure_ascii=False, separators=(',', ':'))
    return dict(study=STUDY, digest=hashlib.sha256(payload.encode('utf-8')).hexdigest(), rows=rows)


def render(data):
    template = TEMPLATE.read_text(encoding='utf-8')
    if any(template.count(key) != 1 for key in ('__DATA__', '__SCRIPT_HASH__', '<script>')):
        raise ValueError('页面模板不完整')
    script = template.split('<script>', 1)[1].split('</script>', 1)[0]
    signature = base64.b64encode(hashlib.sha256(script.encode('utf-8')).digest()).decode('ascii')
    body = json.dumps(data, ensure_ascii=True).replace('<', r'\u003c')
    return template.replace('__SCRIPT_HASH__', signature).replace('__DATA__', body)


def _span(text, span):
    return (isinstance(span, list) and len(span) == 2 and all(type(n) is int for n in span)
            and 0 <= span[0] < span[1] <= len(text) and _visible(text[slice(*span)]))


def validate(data, answers):
    """Check a complete ordered answer sheet, including blank and doubtful entries."""
    if (not isinstance(answers, dict) or answers.keys() != {'study', 'digest', 'rows'}
            or answers['study'] != STUDY or answers['digest'] != data['digest']
            or not isinstance(answers['rows'], list) or len(answers['rows']) != len(data['rows'])):
        raise ValueError('批次或条目数不符')
    for i, row in enumerate(answers['rows']):
        if (not isinstance(row, dict) or not {'index', 'value'} <= row.keys() <=
                {'index', 'value', 'source', 'target', 'note'}
                or type(row['index']) is not int or row['index'] != i
                or row['value'] not in ('G', 'R', 'N', '?', '')):
            raise ValueError('条目顺序、字段或判断不符')
        _text(row.get('note', ''), 240)
        source, target = row.get('source'), row.get('target')
        if row['value'] in ('G', 'R'):
            text = data['rows'][i]['text']
            if not (_span(text, source) and _span(text, target)
                    and (source[1] <= target[0] or target[1] <= source[0])):
                raise ValueError('请选取两个互不重叠的原文片段')
        elif source is not None or target is not None:
            raise ValueError('只有目的或结果关系可附带选段')


def corrections(snippets, answers):
    """Return only determinate judgments. All ranges are half-open code point offsets."""
    data = deck(snippets)
    validate(data, answers)
    rows = answers['rows']
    items = [dict(index=r['index'], value=r['value'], source=r.get('source'), target=r.get('target'))
             for r in rows if r['value'] in ('G', 'R', 'N')]
    return dict(study=STUDY, digest=data['digest'], total=len(rows),
                blank=sum(r['value'] == '' for r in rows), undecided=sum(r['value'] == '?' for r in rows),
                corrections=items)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--input', type=Path, required=True, help='仅含 lang、text 的匿名短句数组，每段最多 360 个码点')
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--html', type=Path, help='新建离线复核页，已有文件不会覆盖')
    mode.add_argument('--answers', type=Path, help='核验答卷，输出从 0 开始的下标、判断和左闭右开的原文码点区间')
    args = parser.parse_args()
    try:
        snippets = read(args.input)
        if args.html:
            if args.html.suffix.lower() != '.html':
                raise ValueError('需要 .html 后缀')
            page = render(deck(snippets))
            with args.html.open('x', encoding='utf-8', newline='\n') as stream:
                stream.write(page)
        else:
            print(json.dumps(corrections(snippets, read(args.answers)), separators=(',', ':')))
    except FileExistsError:
        parser.error('目标文件已存在，请另取文件名。')
    except (OSError, ValueError, RecursionError):
        parser.error('请核对短句内容及顺序、答卷格式与文件路径。')


if __name__ == '__main__':
    main()
