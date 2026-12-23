"""Inspect directed gameplay claims. All proposals are independent of user corrections."""
import argparse
import json
from pathlib import Path

if __package__:
    from . import action_conditions, evidence_metrics, evidence_review, mechanism_evidence, mechanism_patterns
else:
    import action_conditions
    import evidence_metrics
    import evidence_review
    import mechanism_evidence
    import mechanism_patterns


def inspect(snippets, answers=None):
    data = evidence_review.deck(snippets)
    rows = []
    for i, snippet in enumerate(data['rows']):
        text, lang = snippet['text'], snippet['lang']
        primary = mechanism_evidence.evidence(text, lang)
        extra = [] if primary else mechanism_patterns.evidence(text, lang)
        outcomes = action_conditions.evidence(text, lang)
        rows.append(dict(index=i, lang=lang, lexical=primary, fallback=extra, conditions=outcomes,
                         review='check_evidence' if primary or extra or outcomes else 'no_link_recovered',
                         suggestion=None))
    result = dict(digest=data['digest'], rows=rows)
    if answers is not None:
        corrected = evidence_review.corrections(snippets, answers)
        result['corrections'] = corrected
        for item in corrected['corrections']:
            row = rows[item['index']]
            reference = [item['value']]
            if item['value'] != 'N':
                reference += [item['source'], item['target']]
            matches = {}
            for key, edges in (('lexical', row['lexical']), ('expanded', row['lexical'] or row['fallback']),
                               ('conditions', row['conditions'])):
                # The condition detector covers R only. A G vote is outside its task.
                if key == 'conditions' and reference[0] == 'G':
                    matches[key] = None
                    continue
                guess = [edges[0][k] for k in ('kind', 'source', 'target')] if edges else ['N']
                matches[key] = evidence_metrics.agrees(guess, reference)
            row['matches'] = matches
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--answers', type=Path)
    args = parser.parse_args()
    try:
        snippets = evidence_review.read(args.input)
        answers = evidence_review.read(args.answers) if args.answers else None
        if args.answers and answers is None:
            raise ValueError('Missing answers')
        print(json.dumps(inspect(snippets, answers), indent=2, allow_nan=False))
    except (ValueError, OSError, RecursionError):
        parser.error('Expected anonymous sentences and a matching export from the same review page')


if __name__ == '__main__':
    main()
