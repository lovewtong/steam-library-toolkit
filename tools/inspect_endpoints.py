"""Compare proposed action/goal or action/outcome spans against frozen 3.26 behavior."""
import argparse
import json
from pathlib import Path

if __package__:
    from . import action_endpoints, evidence_review, relation_fusion
else:
    import action_endpoints
    import evidence_review
    import relation_fusion


def choose(previous, candidates, *, closed=False):
    """A matched baseline stays fixed. Tied incompatible readings remain open for review."""
    if previous != ['N']:
        return previous
    usable = [c for c in candidates if c['status'] == 'allow' and
              (not closed or (c['source_known'] and c['target_known']))]
    return relation_fusion._choose(usable, [1] * len(usable))[0]


def inspect(snippets):
    data = evidence_review.deck(snippets)
    rows = []
    for i, r in enumerate(data['rows']):
        text, lang = r['text'], r['lang']
        previous = relation_fusion.analyze(text, lang)['selected']
        candidates = action_endpoints.candidates(text, lang)
        rows.append(dict(index=i, lang=lang, previous=previous, candidates=candidates,
                         closed=choose(previous, candidates, closed=True),
                         selected=choose(previous, candidates), suggestion=None))
    return dict(rows=rows, digest=data['digest'], production_enabled=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--html', type=Path, help='New private comparison file')
    args = parser.parse_args()
    try:
        snippets = evidence_review.read(args.input)
        output = inspect(snippets)
        if args.html:
            if __package__:
                from . import endpoint_report
            else:
                import endpoint_report
            if args.html.suffix.lower() != '.html':
                parser.error('Expected a new .html file')
            page = endpoint_report.render(snippets, output)
            with args.html.open('x', encoding='utf8', newline='\n') as handle:
                handle.write(page)
        print(json.dumps(output, indent=2, allow_nan=False))
    except FileExistsError:
        parser.error('Use a new report path')
    except (ValueError, OSError, RecursionError):
        parser.error('Check the input or report path')


if __name__ == '__main__':
    main()
