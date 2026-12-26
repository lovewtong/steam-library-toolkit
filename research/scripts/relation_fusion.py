"""Compare local, directed gameplay claims without updating the user's classification."""
import argparse
import json
from pathlib import Path
import re

if __package__:
    from . import action_conditions, evidence_metrics as metrics, evidence_review, gameplay_frames
    from . import human_panels, local_scope, mechanism_patterns, result_frames, scoped_results
else:
    import action_conditions
    import evidence_metrics as metrics
    import evidence_review
    import gameplay_frames
    import human_panels
    import local_scope
    import mechanism_patterns
    import result_frames
    import scoped_results


# A change verb can itself link an action and an outcome, with no "if"
# or "after". Require an action as the grammatical subject. Avoid crossing
# an intervening goal, sentence boundary or coordinate clause.
_EFFECTS = {
    'en': re.compile(r"^\s*(?P<src>[a-z]+ing)\b(?P<obj>[^.,;!?，。！？；#\n]{1,55}?)"
                     r"\s+(?:will\s+)?(?:automatically\s+)?(?P<dst>grants?|unlocks?|"
                     r"reveals?|restores?|opens?|increases?|reduces?|creates?|triggers?|"
                     r"awards?|activates?|generates?|replenishes?|improves?)\b", re.I),
    'zh': re.compile(r"^\s*(?:你们?|玩家们?|您)?(?P<src>[\u4e00-\u9fff]{2})(?P<obj>[^,，。；;！？!?#\n]{1,20}?)"
                     r"(?:将会|就会|会|将|即可|便可|就能|必定)(?:自动|直接|立即)?"
                     r"(?P<dst>获得|带来|解锁|得到|出现|增加|减少|提升|提高|生成|恢复|开启|改变|触发|激活|降低|赢得|打开|释放)"),
}
_INTERRUPTION = re.compile(r"\b(?:to|for|and|or|that|which|after|before|who|where|if|not|never|"
                           r"without|can|may|will)\b|来|而|并|以及|随后|通过|为了|之后|前|才能|不会|无法|可能|后|以便|然后", re.I)


def _anchors(text, lang):
    masked = gameplay_frames.lex.facts.MASK(text)
    for offset, clause in gameplay_frames.lex._clause(masked):
        match = _EFFECTS[lang].match(clause)
        if not match or _INTERRUPTION.search(match['obj']) or not _known(match['src'], lang):
            continue
        if lang == 'zh' and match['obj'].endswith(('不', '未', '没', '也许', '大概', '可能', '的')):
            continue
        yield dict(kind='R', source=[offset + v for v in match.span('src')],
                   target=[offset + v for v in match.span('dst')])


# The scorer uses first mentions. Retain every other claim for the reviewer,
# including votes that would be vetoed if their window were read in isolation.
_DETECTORS = (
    ('expanded', mechanism_patterns.evidence), ('conditions', action_conditions.evidence),
    ('frames', gameplay_frames.frames), ('result_only', result_frames.frames),
    ('scope_hint', scoped_results.inspect), ('anchor', _anchors),
)
_RESULT = re.compile(
    r'\b(?:when|once|upon|after|whenever|if|thereby|thus|as a result|which|every time|each time|'
    r'enabl(?:es?|ing)|allows?|allowing|letting|granting|unlocking)\b|每当|每次|如果|只要|一旦|当|'
    r'会带来|通过|之后|以后|时[，,]|后|则会|就会|将会|便可|便能|即可|才能|就能|从而|导致|使得|让你|影响|取决于', re.I)
_DUBIOUS = re.compile(r'(?:automatically|immediately|sometimes|when|if|only|first|then|during|'
                      r'once|and|more|finally|also|even|simply|still|again|which|where|without|'
                      r'you|this|each|your|every|them|they|it|that|the|by|with|from|a|an|'
                      r'也会|就会|就能|自动|直接|继续|可以|能够|玩家|需要|必须|可能|'
                      r'如果|其中|这是|你的|他们|你们|然后|不断|立即|每次|将会|进行中)', re.I)


def _span(claim):
    a, b = claim[1:]
    return min(a[0], b[0]), max(a[1], b[1])


def _known(word, lang):
    return bool(gameplay_frames._ACTION[lang].fullmatch(word))


def _collect(text, lang):
    """Re-run extractors in local windows, always lifting offsets into the original sentence."""
    seen = {}
    masked = gameplay_frames.lex.facts.MASK(text)
    whole = (0, len(text))
    bounds = [whole] + sorted({tuple(x) for x in local_scope.windows(masked, lang)} - {whole})
    for left, right in bounds:
        local = (left, right) != whole
        part = masked[left:right] if local else text
        if not part.strip(' \t\n#\r'):
            continue
        for name, detector in _DETECTORS:
            for item in detector(part, lang):
                start, end = ([left + x for x in item[key]] for key in ('source', 'target'))
                claim = [item['kind'], start, end]
                metrics.validate(claim, len(text))
                key = (claim[0], *start, *end)
                row = seen.setdefault(key, dict(claim=claim, methods=[]))
                method = ('local_' if local else '') + name
                if method not in row['methods']:
                    row['methods'].append(method)
    return list(seen.values())


def _evaluate(text, lang, item):
    claim = item['claim']
    verdict = local_scope.judge(text, lang, claim)
    lo, hi = _span(claim)
    a, b = verdict['scope']
    item.update(verdict, scope=[min(lo, a), max(hi, b)])
    methods = {m.removeprefix('local_') for m in item['methods']}
    predicates = [text[slice(*r)] for r in claim[1:]]
    # The strength of the best supporting path is independent of duplicates.
    structural = bool(methods & {'frames', 'result_only', 'anchor'})
    known = sum(_known(w, lang) for w in predicates)
    rank = 3 if structural else 2 if known == 2 else 1 if known else 0
    if item['status'] != 'allow':
        return rank
    weak = any(_DUBIOUS.fullmatch(w) for w in predicates)
    if methods == {'scope_hint'}:
        item.update(status='uncertain', reasons=['hint_only'])
    elif weak:
        item.update(status='uncertain', reasons=['weak_predicate'])
    elif not structural and claim[0] == 'R' and not _RESULT.search(text[max(a, lo-34):hi]):
        item.update(status='uncertain', reasons=['weak_predicate'])
    elif not structural and not known and not re.search(
            r'\b(?:in order to|so that|by \w+ing|when you|once you)\b|以便|为了|通过|一旦|就能|后[，,]', text[a:b], re.I):
        item.update(status='uncertain', reasons=['weak_predicate'])
    return rank


def _choose(items, ranks):
    eligible = [(item['claim'], rank) for item, rank in zip(items, ranks, strict=True)
                if item['status'] == 'allow']
    if not eligible:
        return ['N'], 'withheld' if items else 'none'
    # Compare explanations of the first assertion. A second, independent
    # assertion cannot win simply because it has more extractors behind it.
    first = min(_span(claim)[1] for claim, _ in eligible)
    overlap = [(claim, rank) for claim, rank in eligible if _span(claim)[0] < first]
    best = max(rank for claim, rank in overlap)
    choices = [claim for claim, rank in overlap if rank == best]
    decision = 'compare' if len(eligible) > 1 else 'inspect'
    if any(not metrics.agrees(left, right) for i, left in enumerate(choices) for right in choices[i+1:]):
        return ['N'], 'compare'
    return min(choices, key=lambda c: (_span(c)[1] - _span(c)[0], c)), decision


def analyze(text, lang):
    candidates = _collect(text, lang)
    masked = gameplay_frames.lex.facts.MASK(text)
    ranks = [_evaluate(masked, lang, c) for c in candidates]
    selected, decision = _choose(candidates, ranks)
    return dict(lang=lang, decision=decision, selected=selected, candidates=candidates, suggestion=None)


def audit(snippets, a=None, b=None):
    data = evidence_review.deck(snippets)
    rows = [dict(index=i, **analyze(item['text'], item['lang'])) for i, item in enumerate(data['rows'])]
    annotations = human_panels.compare(snippets, a, b)
    rated = []
    for row, item, votes in zip(rows, data['rows'], annotations['rows'], strict=True):
        row['reference'] = None
        # Keep incomplete and disputed cases in the unverified denominator.
        if None in votes:
            rated.append(dict(truth=None, selected=row['selected']))
            continue
        record = metrics.assess(dict(size=len(item['text']), selected=row['selected']), votes, ('selected',))
        if record['truth']:
            row['reference'] = record['truth']
            row['matched'] = record['hits']['selected'] if row['selected'][0] != 'N' else None
        rated.append(record)
    scores = metrics.summarize(rated, ('selected',)) if annotations['summary']['agreed'] else None
    return dict(digest=data['digest'], rows=rows, agreement=annotations['summary'], scores=scores,
                independence_verified=False, production_enabled=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--input', required=True, type=Path)
    parser.add_argument('--a', type=Path)
    parser.add_argument('--b', type=Path)
    parser.add_argument('--html', type=Path, help='Create a new private evidence file')
    args = parser.parse_args()
    try:
        snippets = evidence_review.read(args.input)
        result = audit(snippets, human_panels._load(args.a), human_panels._load(args.b))
        if args.html:
            if __package__:
                from . import fusion_report
            else:
                import fusion_report
            if args.html.suffix.lower() != '.html':
                parser.error('Use a new .html file for the report')
            html = fusion_report.render(snippets, result)
            with args.html.open('x', encoding='utf-8', newline='\n') as stream:
                stream.write(html)
        print(json.dumps(result, indent=2, allow_nan=False))
    except FileExistsError:
        parser.error('Use a new report path')
    except (ValueError, RecursionError, OSError):
        parser.error('Check input, reader slots or output path')


if __name__ == '__main__':
    main()
