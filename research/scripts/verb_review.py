"""为两名读者生成独立的中文玩家动词盲评页，仅供离线研究。"""
import argparse
import base64
import hashlib
import json
from pathlib import Path

if __package__:
    from . import evidence_review as review
else:
    import evidence_review as review


STUDY = 'id2-329-verb'
LIMIT = 12
TEMPLATE = Path(__file__).with_suffix('.html')


def panels(snippets):
    """Keep permutation maps on the organizer's side. Bind even hidden text to the batch."""
    source = review.deck(snippets)
    if any(row['lang'] != 'zh' for row in source['rows']):
        raise ValueError('仅接受中文短句')
    indices = list(range(len(snippets)))
    slots = {}
    for slot in ('A', 'B'):
        study = f'{STUDY}-{slot}'
        seed = f"{study}:{source['digest']}:".encode('ascii')
        order = sorted(indices, key=lambda i: hashlib.sha256(seed + str(i).encode('ascii')).digest())
        # With only two items, distinct permutations necessarily include the input order.
        while ((len(order) > 2 and order == indices)
               or (len(order) > 1 and slot == 'B' and order == slots['A']['order'])):
            order = order[1:] + order[:1]
        digest = hashlib.sha256(seed + json.dumps(order, separators=(',', ':')).encode('ascii')).hexdigest()
        rows = [source['rows'][i].copy() for i in order]
        slots[slot] = dict(order=order, deck=dict(study=study, digest=digest, rows=rows))
    return slots


def _votes(panel, answers):
    deck = panel['deck']
    votes = [None] * len(deck['rows'])
    if answers is None:
        return votes
    if (not isinstance(answers, dict) or answers.keys() != {'study', 'digest', 'rows'}
            or answers['study'] != deck['study'] or answers['digest'] != deck['digest']
            or not isinstance(answers['rows'], list) or len(answers['rows']) != len(votes)):
        raise ValueError('答卷与材料、席位或条数不符')
    for j, row in enumerate(answers['rows']):
        if (not isinstance(row, dict) or row.keys() != {'index', 'vote'}
                or type(row['index']) is not int or row['index'] != j):
            raise ValueError('答卷字段或顺序不符')
        vote = row['vote']
        if vote is None:
            continue
        if vote not in (['N'], ['?']) and not (
                review._span(deck['rows'][j]['text'], vote) and vote[1] - vote[0] <= LIMIT):
            raise ValueError('判断或动词区间不符')
        votes[panel['order'][j]] = vote[:]
    return votes


def _status(a, b):
    if a is None or b is None:
        return 'missing' if a is b else 'single'
    if ['?'] in (a, b):
        return 'uncertain'
    if a == b:
        return 'agreed'
    return 'type_disagreement' if ['N'] in (a, b) else 'span_disagreement'


def compare(snippets, a=None, b=None):
    """Restore original order. Agreement requires two N votes or identical code point ranges."""
    slots = panels(snippets)
    left, right = _votes(slots['A'], a), _votes(slots['B'], b)
    rows = [[x, y] for x, y in zip(left, right, strict=True)]
    summary = dict(total=len(rows), agreed=0, missing=0, single=0, uncertain=0,
                   type_disagreement=0, span_disagreement=0, question_marks=0)
    for pair in rows:
        summary[_status(*pair)] += 1
        summary['question_marks'] += pair.count(['?'])
    return dict(rows=rows, summary=summary)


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
    parser.add_argument('--input', type=Path, required=True, help='仅含 lang 和 text 的中文短句数组，每段 1 至 360 个码点')
    parser.add_argument('--html-dir', type=Path, required=True, help='新建目录，将 A.html 和 B.html 分别交给两位读者')
    args = parser.parse_args()
    try:
        write_pages(review.read(args.input), args.html_dir)
    except FileExistsError:
        parser.error('目标已存在，请指定新目录。')
    except (OSError, ValueError, RecursionError):
        parser.error('请检查材料格式、短句长度及文件路径。')


if __name__ == '__main__':
    main()
