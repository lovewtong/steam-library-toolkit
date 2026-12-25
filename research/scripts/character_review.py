"""Build an offline reading desk or score an export against the same anonymous inputs."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import unicodedata

if __package__:
    from . import character_choices as choices
else:
    import character_choices as choices


STUDY = 'id2-321'
TEMPLATE = Path(__file__).with_name('character_review.html')


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(',', ':')).encode('utf-8')).hexdigest()


_APP = re.compile(
    r'(?<![a-z0-9_])(?:app[ _-]?id\s*[:=]?\s*\d+'
    r'|(?:store\.steampowered\.com/|steam://)(?:app|run|rungameid)/\d+[^\s,;!。，；！）)\]]*)', re.I)
_WIDTH = str.maketrans({i: i - 0xFEE0 for i in range(0xFF01, 0xFF5F)})


def _visible_text(text):
    # Use a length-preserving search copy. A Chinese character next to AppID
    # isn't a regex word boundary. Keep the original punctuation for excerpts.
    text = choices.prior.core.strip_urls(text)
    chars = list(text)
    for match in _APP.finditer(text.translate(_WIDTH)):
        chars[match.start():match.end()] = ' ' * len(match[0])
    return ''.join(chars[:choices.prior.WINDOW])



def deck(pairs, arm):
    """Hash the full input too. Hidden continuations can affect truncation guards."""
    if not isinstance(pairs, list) or not pairs or arm not in ('a', 'b', 'both'):
        raise ValueError('Invalid panel')
    clean = [choices.prior._clean(item)[0] for item in pairs]
    seed = _digest([STUDY, pairs])
    games = sorted(range(len(pairs)), key=lambda i: _digest([seed, i]))
    plan = [(i, lang) for index, i in enumerate(games) for j, lang in enumerate(('en', 'zh'))
            if arm == 'both' or (index + j) % 2 == int(arm == 'b')]
    plan.sort(key=lambda key: _digest([seed, arm, key]))
    rows = [dict(id=f'S{n:03}', lang=lang, text=_visible_text(clean[i][lang]))
            for n, (i, lang) in enumerate(plan, 1)]
    if any(not _visible(r['text']) for r in rows):
        raise ValueError('No anonymous text left to review')
    return dict(study=STUDY, digest=_digest([seed, arm, rows]), rows=rows), plan


def render(data):
    # Descriptions are untrusted content. Only data may enter the JSON script tag.
    body = json.dumps(data, ensure_ascii=True).replace('<', r'\u003c')
    template = TEMPLATE.read_text(encoding='utf-8')
    if template.count('__DATA__') != 1:
        raise ValueError('Invalid HTML template')
    return template.replace('__DATA__', body)


def _visible(value):
    return any(not c.isspace() and unicodedata.category(c) not in ('Cc', 'Cf') for c in value)


def validate(data, answers):
    if (not isinstance(answers, dict) or answers.keys() != data.keys() or answers['study'] != STUDY
            or answers['digest'] != data['digest'] or not isinstance(answers['rows'], list)
            or len(answers['rows']) != len(data['rows'])):
        raise ValueError('Unexpected panel')
    values = []
    for prompt, raw in zip(data['rows'], answers['rows'], strict=True):
        if (not isinstance(raw, dict) or raw.keys() != {'id', 'value', 'quote', 'note'}
                or raw['id'] != prompt['id'] or raw['value'] not in ('Y', 'N', '?', '')
                or any(not isinstance(raw[k], str) or len(raw[k]) > 240 for k in ('quote', 'note'))):
            raise ValueError('Invalid answer')
        quote = raw['quote']
        quote.encode('utf-8')
        raw['note'].encode('utf-8')
        if (quote or raw['value'] == 'Y') and (not _visible(quote) or quote not in prompt['text']):
            raise ValueError('Invalid evidence')
        values.append(raw['value'])
    return values


def compare(pairs, arm, answers):
    """Single-reader results stay separate from frozen research assessments."""
    data, plan = deck(pairs, arm)
    marks = validate(data, answers)
    methods = {'baseline': [0, 0, 0, 0], 'roles': [0, 0, 0, 0]}
    for (index, lang), value in zip(plan, marks, strict=True):
        if value not in ('Y', 'N'):
            continue
        result = choices.analyze(pairs[index])['channels'][lang]
        for method, hit in (('baseline', bool(result['baseline'])), ('roles', bool(result['prefix']['hits']))):
            # tp, fp, fn, tn
            methods[method][int(value == 'N') + 2 * int(not hit)] += 1
    return dict(total=len(marks), blank=marks.count(''), undecided=marks.count('?'),
                scores={k: dict(zip(('tp', 'fp', 'fn', 'tn'), v, strict=True)) for k, v in methods.items()})


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input', required=True, type=Path, help='Anonymous bilingual pairs, in fixed order')
    p.add_argument('--arm', choices=('a', 'b', 'both'), default='both', help='a and b show complementary languages')
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument('--html', type=Path, help='New HTML file containing private input excerpts')
    mode.add_argument('--answers', type=Path, help='Validate and score the JSON export locally')
    args = p.parse_args()
    read = choices.prior.runtime.read_entry
    try:
        pairs = read(args.input)
        if args.html:
            if args.html.suffix.lower() != '.html':
                raise ValueError('Expected .html')
            content = render(deck(pairs, args.arm)[0])
            with args.html.open('x', encoding='utf-8', newline='\n') as stream:
                stream.write(content)
        else:
            print(json.dumps(compare(pairs, args.arm, read(args.answers)), indent=2))
    except FileExistsError:
        p.error('Destination exists, choose a new file')
    except (OSError, ValueError, RecursionError):
        p.error('Check descriptions, review arm, answer file and output path')


if __name__ == '__main__':
    main()
