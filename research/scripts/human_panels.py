"""双人离线盲评。只比较两份判断，身份和独立性须由组织者另行核实。"""
import argparse
import hashlib
import json
from pathlib import Path

if __package__:
    from . import evidence_metrics, evidence_review as review
else:
    import evidence_metrics
    import evidence_review as review


STUDY = 'id2-325'
PENDING = ('missing', 'single', 'uncertain', 'type_disagreement', 'span_disagreement')


def panels(snippets):
    """Bind each reader's deck to the original inputs, slot and exact permutation."""
    original = review.deck(snippets)
    slots = {}
    for slot in ('A', 'B'):
        study = f'{STUDY}-{slot}'
        seed = f"{study}:{original['digest']}:".encode('ascii')
        order = sorted(range(len(snippets)), key=lambda i: hashlib.sha256(seed + str(i).encode('ascii')).digest())
        if slot == 'B' and order == slots['A']['order'] and len(order) > 1:
            order = order[1:] + order[:1]
        digest = hashlib.sha256(seed + json.dumps(order, separators=(',', ':')).encode('ascii')).hexdigest()
        rows = [original['rows'][i].copy() for i in order]
        slots[slot] = dict(order=order, deck=dict(study=study, digest=digest, rows=rows))
    return slots


def _votes(panel, answers):
    deck = panel['deck']
    votes = [None] * len(panel['order'])
    if answers is None:
        return votes
    if not isinstance(answers, dict) or answers.get('study') != deck['study']:
        raise ValueError('答卷与评阅者批次不符')
    # Validate the slot before adapting its name to the shared 3.24 validator.
    # That validator also checks the slot-specific digest, indices, spans and notes.
    review.validate(deck, dict(answers, study=review.STUDY))
    for i, row in zip(panel['order'], answers['rows'], strict=True):
        if row['value'] in ('G', 'R'):
            votes[i] = [row['value'], row['source'][:], row['target'][:]]
        elif row['value']:
            votes[i] = [row['value']]
    return votes


def _status(a, b):
    if a is None and b is None:
        return 'missing'
    if a is None or b is None:
        return 'single'
    if '?' in (a[0], b[0]):
        return 'uncertain'
    if a[0] != b[0]:
        return 'type_disagreement'
    if not evidence_metrics.agrees(a, b):
        return 'span_disagreement'
    return 'agreed'


def compare(snippets, a=None, b=None):
    """Restore original order. Agreement means matching labels and both directed spans overlapping."""
    slots = panels(snippets)
    left = _votes(slots['A'], a)
    right = _votes(slots['B'], b)
    rows = [[x, y] for x, y in zip(left, right, strict=True)]
    pending = {key: [] for key in PENDING}
    summary = dict.fromkeys((*PENDING, 'agreed'), 0)
    summary.update(total=len(rows), question_marks=0)
    for i, (x, y) in enumerate(rows):
        state = _status(x, y)
        summary[state] += 1
        summary['question_marks'] += (x == ['?']) + (y == ['?'])
        if state != 'agreed':
            pending[state].append(i)
    return dict(study=STUDY, digests={k: v['deck']['digest'] for k, v in slots.items()},
                rows=rows, summary=summary, needs_review=pending, independence_verified=False)


def write_pages(snippets, directory):
    """Create an unused directory. Each standalone file contains only its own masked deck."""
    pages = {}
    for slot, panel in panels(snippets).items():
        page = review.render(panel['deck'])
        pages[slot] = page.replace('<strong>关系复核</strong>', f'<strong>独立复核 · {slot}</strong>', 1)
    directory.mkdir()
    for slot, page in pages.items():
        with (directory / f'{slot}.html').open('x', encoding='utf-8', newline='\n') as stream:
            stream.write(page)


def _load(path):
    if path is None:
        return None
    answers = review.read(path)
    if not isinstance(answers, dict):
        raise ValueError('答卷格式不符')
    return answers


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--input', type=Path, required=True, help='仅含 lang、text 的短句数组，每段最多 360 个码点')
    parser.add_argument('--html-dir', type=Path, help='新建目录，分别将 A.html 和 B.html 交给两名读者独立评阅')
    parser.add_argument('--a', type=Path, help='A 的导出答卷')
    parser.add_argument('--b', type=Path, help='B 的导出答卷')
    args = parser.parse_args()
    if bool(args.html_dir) == bool(args.a or args.b):
        parser.error('生成页面请用 --html-dir，比较进度请用 --a 或 --b，可同时给两份答卷。')
    try:
        snippets = review.read(args.input)
        if args.html_dir:
            write_pages(snippets, args.html_dir)
        else:
            result = compare(snippets, _load(args.a), _load(args.b))
            print(json.dumps(result, separators=(',', ':')))
    except FileExistsError:
        parser.error('目标已存在，请指定新目录。')
    except (OSError, ValueError, RecursionError):
        parser.error('请检查路径、原文批次、答卷归属及选段范围。')


if __name__ == '__main__':
    main()
