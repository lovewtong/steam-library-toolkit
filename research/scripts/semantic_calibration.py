"""Inspect semantic frames and compare two independently collected offline answer sheets."""
import argparse
from collections import Counter
import json
from pathlib import Path

if __package__:
    from . import calibration_report, result_frames, scoped_results
    from . import evidence_metrics as metrics, evidence_review, gameplay_frames, human_panels, inspect_evidence
else:
    import calibration_report
    import result_frames
    import scoped_results
    import evidence_metrics as metrics
    import evidence_review
    import gameplay_frames
    import human_panels
    import inspect_evidence


METHODS = ('expanded', 'frames')


def edge(links):
    return [links[0][k] for k in ('kind', 'source', 'target')] if links else ['N']


def proposals(snippets):
    """Make predictions without accepting any answers, on exactly the visible characters."""
    visible = evidence_review.deck(snippets)['rows']
    old = inspect_evidence.inspect(snippets)['rows']
    rows = []
    for item, previous in zip(visible, old, strict=True):
        frames = gameplay_frames.frames(item['text'], item['lang'])
        rows.append(dict(index=previous['index'], lang=item['lang'], size=len(item['text']),
                         expanded=edge(previous['lexical'] or previous['fallback']),
                         conditions=edge(previous['conditions']), frames=edge(frames), relations=frames,
                         status='inspect' if frames else 'abstain', suggestion=None))
    return rows


def candidates(row):
    """Collapse identical spans, keeping each source. Never count correlated outputs as votes."""
    entries = []
    for method, claim in (('expanded', row['expanded']), ('conditions', row['conditions']),
                          ('frames', row['frames']), ('result_only', edge(row['result_candidates']))):
        if claim[0] == 'N':
            continue
        existing = next((v for v in entries if v['claim'] == claim), None)
        if existing:
            existing['methods'].append(method)
        else:
            entries.append(dict(claim=claim, methods=[method]))
    return entries


def audit(snippets, a=None, b=None):
    """Report agreement and measured hits separately. Never infer a reviewer's identity."""
    predictions = proposals(snippets)
    for item, proposal in zip(evidence_review.deck(snippets)['rows'], predictions, strict=True):
        # A separate R-only hypothesis must not replace the mixed-task prediction.
        proposal['result_candidates'] = result_frames.frames(item['text'], item['lang'])
        proposal['result_status'] = 'inspect' if proposal['result_candidates'] else 'abstain'
        proposal['scope_hints'] = ([] if proposal['result_candidates'] else
                                   scoped_results.inspect(item['text'], item['lang']))
        proposal['candidates'] = candidates(proposal)
        n = len(proposal['candidates'])
        proposal['review'] = 'compare' if n > 1 else 'inspect' if n or proposal['scope_hints'] else 'no_claim'
    panel = human_panels.compare(snippets, a, b)
    decided, counts = [], Counter()
    for proposal, votes in zip(predictions, panel['rows'], strict=True):
        proposal['reference'] = None
        if None in votes or ['?'] in votes:
            continue
        scored = metrics.assess(proposal, votes, METHODS)
        if not scored['truth']:
            continue
        proposal['reference'] = scored['truth']
        proposal['matches'] = {key: scored['hits'][key] if proposal[key] != ['N'] else None
                               for key in METHODS}
        candidate = edge(proposal['result_candidates'])
        proposal['matches']['result_only'] = (all(metrics.agrees(candidate, vote) for vote in votes)
                                              if candidate[0] == 'R' else None)
        if scored['truth'] in ('G', 'R'):
            counts['positive'] += 1
            counts['exact_both_spans'] += votes[0] == votes[1]
        decided.append(scored)
    return dict(agreement=panel['summary'], positive_span_check=dict(positive=counts['positive'],
                exact_both_spans=counts['exact_both_spans']), rows=predictions,
                scores_on_agreement=metrics.summarize(decided, METHODS) if decided else None,
                reviewer_independence='unverified', production_enabled=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--input', required=True, type=Path)
    parser.add_argument('--a', type=Path)
    parser.add_argument('--b', type=Path)
    parser.add_argument('--html', type=Path, help='Save a new private coordinator page with visible snippets.')
    args = parser.parse_args()
    try:
        def load(path):
            data = evidence_review.read(path)
            if data is None:
                raise ValueError('Empty input')
            return data
        snippets = load(args.input)
        a, b = load(args.a) if args.a else None, load(args.b) if args.b else None
        result = audit(snippets, a, b)
        if args.html:
            if args.html.suffix.lower() != '.html':
                parser.error('Use a new .html file for the private report.')
            html = calibration_report.render(snippets, result, a, b)
            with args.html.open('x', encoding='utf-8', newline='\n') as stream:
                stream.write(html)
        print(json.dumps(result, indent=2, allow_nan=False))
    except FileExistsError:
        parser.error('The report already exists. Please use a new file name.')
    except (ValueError, OSError, RecursionError):
        parser.error('Check the snippets and panel-specific answer exports.')


if __name__ == '__main__':
    main()
