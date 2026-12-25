"""独立盲评中文短句中的首个玩家动作与直接关系。"""
import argparse
import base64
import hashlib
import json
from pathlib import Path

if __package__:
    from . import evidence_review as review
    from .verb_review import LIMIT
else:
    import evidence_review as review
    from verb_review import LIMIT


STUDY = 'id2-332-edge'
KINDS = tuple('SADRPT')
TEMPLATE = Path(__file__).with_suffix('.html')


def panels(snippets):
    """Keep each permutation private. Bind the original and masked text to this study."""
    source = review.deck(snippets)
    if any(row['lang'] != 'zh' for row in source['rows']):
        raise ValueError('仅接受中文短句')
    indices = list(range(len(snippets)))
    slots = {}
    for slot in ('A', 'B'):
        study = f'{STUDY}-{slot}'
        seed = f"{study}:{source['digest']}:".encode('ascii')
        order = sorted(indices, key=lambda i: hashlib.sha256(seed + str(i).encode('ascii')).digest())
        while ((len(order) > 2 and order == indices)
               or (len(order) > 1 and slot == 'B' and order == slots['A']['order'])):
            order = order[1:] + order[:1]
        digest = hashlib.sha256(seed + json.dumps(order, separators=(',', ':')).encode('ascii')).hexdigest()
        rows = [source['rows'][i].copy() for i in order]
        slots[slot] = dict(order=order, deck=dict(study=study, digest=digest, rows=rows))
    return slots


def _span(text, span):
    return review._span(text, span) and span[1] - span[0] <= LIMIT


def _edges(text, values):
    if values is None:
        return None
    if not isinstance(values, list):
        raise ValueError('关系必须为数组')
    if values == ['?']:
        return ['?']
    result, seen = [], set()
    for edge in values:
        if not isinstance(edge, list) or len(edge) != 5 or edge[2] not in KINDS:
            raise ValueError('关系类型或格式不符')
        left, kind, right = edge[:2], edge[2], edge[3:]
        if not (_span(text, left) and _span(text, right)
                and (left[1] <= right[0] or right[1] <= left[0])):
            raise ValueError('请选择两个互不重叠的动词区间')
        pair = tuple(sorted((tuple(left), tuple(right))))
        if pair in seen:
            raise ValueError('同一对动词只能有一条直接关系')
        seen.add(pair)
        if kind == 'A' and right < left:
            left, right = right, left
        result.append([*left, kind, *right])
    return result


def _votes(panel, answers):
    deck = panel['deck']
    votes = [dict(pick=None, edges=None) for _ in deck['rows']]
    if answers is None:
        return votes
    if (not isinstance(answers, dict) or answers.keys() != {'study', 'digest', 'rows'}
            or answers['study'] != deck['study'] or answers['digest'] != deck['digest']
            or not isinstance(answers['rows'], list) or len(answers['rows']) != len(votes)):
        raise ValueError('答卷与材料、席位或条数不符')
    for j, row in enumerate(answers['rows']):
        if (not isinstance(row, dict) or row.keys() != {'index', 'pick', 'edges'}
                or type(row['index']) is not int or row['index'] != j):
            raise ValueError('答卷字段或顺序不符')
        text, pick = deck['rows'][j]['text'], row['pick']
        if pick is not None and pick not in (['N'], ['?']) and not _span(text, pick):
            raise ValueError('首个动作或区间不符')
        votes[panel['order'][j]] = dict(pick=None if pick is None else pick[:], edges=_edges(text, row['edges']))
    return votes


def compare(snippets, a=None, b=None):
    """Restore both votes in input order. Only compare fully decided rows for exact agreement."""
    slots = panels(snippets)
    left, right = _votes(slots['A'], a), _votes(slots['B'], b)
    rows = [[x, y] for x, y in zip(left, right, strict=True)]
    decided = [(x, y) for x, y in rows if all(v not in (None, ['?']) for vote in (x, y) for v in vote.values())]
    agreed = sum(x['pick'] == y['pick'] and sorted(x['edges']) == sorted(y['edges']) for x, y in decided)
    return dict(rows=rows, summary=dict(total=len(rows), both_decided=len(decided), agreed=agreed))


def render(deck):
    template = TEMPLATE.read_text(encoding='utf-8')
    if any(template.count(key) != 1 for key in ('__DATA__', '__SCRIPT_HASH__', '__LIMIT__', '<script>')):
        raise ValueError('页面模板不完整')
    template = template.replace('__LIMIT__', str(LIMIT))
    script = template.split('<script>', 1)[1].split('</script>', 1)[0]
    signature = base64.b64encode(hashlib.sha256(script.encode('utf-8')).digest()).decode('ascii')
    body = json.dumps(deck, ensure_ascii=True).replace('<', r'\u003c')
    return template.replace('__SCRIPT_HASH__', signature).replace('__DATA__', body)


def write_pages(snippets, directory: Path):
    """Write one standalone masked page per reader into a new directory."""
    pages = {slot: render(panel['deck']) for slot, panel in panels(snippets).items()}
    directory.mkdir()
    for slot, page in pages.items():
        with (directory / f'{slot}.html').open('x', encoding='utf-8', newline='\n') as stream:
            stream.write(page)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--input', type=Path, required=True, help='仅含 lang 和 text 的中文短句数组')
    parser.add_argument('--html-dir', type=Path, help='新建目录，分别生成 A.html 和 B.html')
    for slot in ('a', 'b'):
        parser.add_argument('--' + slot, type=Path, help=f'读取席位 {slot.upper()} 的 JSON 答卷')
    args = parser.parse_args()
    if bool(args.html_dir) == bool(args.a or args.b):
        parser.error('请选择生成页面或核验一至两份答卷。')
    try:
        snippets = review.read(args.input)
        if args.html_dir:
            write_pages(snippets, args.html_dir)
        else:
            answers = {slot: review.read(path) for slot, path in (('a', args.a), ('b', args.b)) if path}
            if None in answers.values():
                raise ValueError('答卷为空')
            print(json.dumps(compare(snippets, **answers), separators=(',', ':')))
    except FileExistsError:
        parser.error('目标已存在，请指定新目录。')
    except (OSError, ValueError, RecursionError):
        parser.error('请检查材料、答卷、席位和文件路径。')


if __name__ == '__main__':
    main()
