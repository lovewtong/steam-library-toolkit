"""离线复核游戏文案中的 RPG 证据。只生成独立的校正清单。"""

import argparse
import base64
import hashlib
import json
from pathlib import Path
import re
import unicodedata


STUDY = 'id2-323'
WINDOW = 900
TEMPLATE = Path(__file__).with_name('relation_review.html')

# Keep the desk independent of model code and optional project dependencies.
# As in character_review, search a width-folded copy and mask *before* slicing.
_WIDTH = str.maketrans({i: i - 0xFEE0 for i in range(0xFF01, 0xFF5F)})
_URL = re.compile(r'(?:https?://|steam://|www\.|(?:store\.steampowered|steamcommunity)\.com/)[^\s<>"“”。，、；！？（）【】]*', re.I)
_URL_WIDTH = {k: v for k, v in _WIDTH.items() if chr(k) not in '，；！？（）'}
_MASK = re.compile(
    r'\[(?:title|link)\]'
    r'|(?<![a-z0-9_])(?:(?:steam[ _-]?)?app[ _-]?id|steam[ _-]?id(?:64)?)\s*(?:[:=]\s*)?\d+'
    r'|(?<![a-z0-9_])steam_\d+:\d+:\d+|\[U:\d+:\d+\]'
    r'|(?<!\d)7656119\d{10}(?!\d)', re.I)


def _visible_text(text):
    chars = list(text[:WINDOW])
    for rule, fold in ((_URL, _URL_WIDTH), (_MASK, _WIDTH)):
        for match in rule.finditer(text.translate(fold)):
            if match.start() >= WINDOW:
                break
            end = min(WINDOW, match.end())
            chars[match.start():end] = ' ' * (end - match.start())
    return ''.join(chars)


def _visible(value):
    return any(not c.isspace() and unicodedata.category(c) not in ('Cc', 'Cf') for c in value)


def _text(value, limit):
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError('文字格式或长度不符')
    value.encode('utf-8')  # Reject unpaired surrogates, including in hidden continuations.


def _pairs(fields):
    obj = dict(fields)
    if len(obj) != len(fields):
        raise ValueError('JSON 包含重名字段')
    return obj


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'), object_pairs_hook=_pairs)


def deck(pairs, selection=None):
    """Return anonymous prompts and a separate, never-embedded positional map."""
    if not isinstance(pairs, list) or not pairs:
        raise ValueError('需要非空的双语文案数组')
    for pair in pairs:
        if not isinstance(pair, dict) or pair.keys() != {'en', 'zh'}:
            raise ValueError('文案仅接受 en 和 zh')
        for text in pair.values():
            _text(text, 50000)
            if not _visible(text):
                raise ValueError('文案为空')
    if selection is None:
        selection = [[i, lang] for i in range(len(pairs)) for lang in ('en', 'zh')]
    if not isinstance(selection, list) or not selection:
        raise ValueError('需要非空的选段数组')
    rows, plan, seen = [], [], set()
    for item in selection:
        if (not isinstance(item, list) or len(item) != 2 or type(item[0]) is not int
                or not 0 <= item[0] < len(pairs) or item[1] not in ('en', 'zh')):
            raise ValueError('选段的下标或语言不符')
        i, lang = item
        if (i, lang) in seen:
            raise ValueError('选段重复')
        seen.add((i, lang))
        plan.append((i, lang))
        visible = _visible_text(pairs[i][lang])
        if not _visible(visible):
            raise ValueError('选段脱敏后没有可读文字')
        rows.append(dict(id=f'R{len(rows)+1:03}', lang=lang, text=visible))
    payload = json.dumps([STUDY, pairs, plan, rows], sort_keys=True, ensure_ascii=False, separators=(',', ':'))
    digest = hashlib.sha256(payload.encode('utf-8')).hexdigest()
    return dict(study=STUDY, digest=digest, rows=rows), plan


def render(data):
    template = TEMPLATE.read_text(encoding='utf-8')
    if any(template.count(key) != 1 for key in ('__DATA__', '__SCRIPT_HASH__', '<script>')):
        raise ValueError('页面模板不完整')
    script = template.split('<script>', 1)[1].split('</script>', 1)[0]
    signature = base64.b64encode(hashlib.sha256(script.encode('utf-8')).digest()).decode('ascii')
    # Never interpolate prose into executable code, attributes or HTML markup.
    body = json.dumps(data, ensure_ascii=True).replace('<', r'\u003c')
    return template.replace('__SCRIPT_HASH__', signature).replace('__DATA__', body)


def validate(data, answers):
    """Validate the whole export before returning any marks."""
    if (not isinstance(answers, dict) or answers.keys() != {'study', 'digest', 'rows'}
            or answers['study'] != STUDY or answers['digest'] != data['digest']
            or not isinstance(answers['rows'], list) or len(answers['rows']) != len(data['rows'])):
        raise ValueError('批次或条目数不符')
    values = []
    for prompt, raw in zip(data['rows'], answers['rows'], strict=True):
        if (not isinstance(raw, dict) or not {'id', 'value'} <= raw.keys() <= {'id', 'value', 'quote', 'note'}
                or raw['id'] != prompt['id'] or raw['value'] not in ('C', 'S', 'N', '?', '')):
            raise ValueError('条目顺序、字段或判断不符')
        quote = raw.get('quote', '')
        _text(quote, 240)
        _text(raw.get('note', ''), 240)
        if (quote or raw['value'] in ('C', 'S')) and (not _visible(quote) or quote not in prompt['text']):
            raise ValueError('缺少引文或引文与本段不符')
        values.append(raw['value'])
    return values


def corrections(pairs, selection, answers):
    data, plan = deck(pairs, selection)
    values = validate(data, answers)
    items = [dict(index=i, lang=lang, value=value)
             for (i, lang), value in zip(plan, values, strict=True) if value in ('C', 'S', 'N')]
    return dict(study=STUDY, digest=data['digest'], total=len(plan), blank=values.count(''),
                undecided=values.count('?'), corrections=items)


def compare(pairs, selection, answers):
    """Join validated marks after prediction. Never treat blank or doubtful marks as N."""
    if __package__:
        from . import relation_policy
    else:
        import relation_policy
    report = corrections(pairs, selection, answers)
    visible = [{lang: _visible_text(text) for lang, text in pair.items()} for pair in pairs]
    selected = {r['index'] for r in report['corrections']}
    predictions = {i: relation_policy.explain(visible[i]) for i in sorted(selected)}
    for row in report['corrections']:
        game = predictions[row['index']]
        channel = game['channels'][row['lang']]
        row.update(scope=channel['scope'], relation=channel['relation'], review=game['review'])
    report['matches'] = {m: sum(r['value'] == r[m] for r in report['corrections'])
                         for m in ('scope', 'relation')}
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--input', type=Path, required=True, help='仅含 en、zh 的匿名文案数组')
    parser.add_argument('--selection', type=Path, help='按展示次序列出 [从 0 开始的下标, 语言] 的 JSON 文件')
    parser.add_argument('--compare', action='store_true', help='核验答卷后，用脱敏文案复算并列出新旧规则与答卷一致的数量')
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--html', type=Path, help='新建离线复核页，已有文件不会覆盖')
    mode.add_argument('--answers', type=Path, help='核验导出的 JSON，仅输出校正清单与统计')
    args = parser.parse_args()
    if args.compare and not args.answers:
        parser.error('--compare 需要 --answers')
    try:
        pairs = read(args.input)
        selection = read(args.selection) if args.selection else None
        if args.selection and selection is None:
            raise ValueError('选段不可为 null')
        if args.html:
            if args.html.suffix.lower() != '.html':
                raise ValueError('需要 .html 后缀')
            page = render(deck(pairs, selection)[0])
            with args.html.open('x', encoding='utf-8', newline='\n') as stream:
                stream.write(page)
        else:
            evaluate = compare if args.compare else corrections
            print(json.dumps(evaluate(pairs, selection, read(args.answers)), indent=2))
    except FileExistsError:
        parser.error('目标文件已存在，请另取文件名。')
    except (OSError, ValueError, RecursionError):
        parser.error('请核对文案、选段顺序、答卷格式与文件路径。')


if __name__ == '__main__':
    main()
