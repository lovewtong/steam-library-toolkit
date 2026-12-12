"""Score description-v3 and tag-assisted suggestions from one offline review export."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

from steam_library_toolkit.classification.description_preview import preview as description_preview
from steam_library_toolkit.classification.overrides import MAIN_TO_PRIMARY, unique_object
from steam_library_toolkit.classification.review_queue import REASONS, review_priority
from steam_library_toolkit.classification.tag_preview import validate_tag_report

if __package__:
    from .classification_metrics import build_metrics, preview_prediction
    from .evaluate_description_preview import _changes, _check, _evidence, _index, _reviewers
else:
    from classification_metrics import build_metrics, preview_prediction
    from evaluate_description_preview import _changes, _check, _evidence, _index, _reviewers


def _check_baseline(row, version):
    saved = row['description_preview']
    record = _evidence(row, version)
    if record is not None:
        # Reconstruct the matched observation from the checked reference.
        record.update(requested_appid=row['appid'], returned_appid=row['appid'],
                      historical=saved['decision'] == 'historical',
                      **{k: saved[k] for k in ('read_at', 'identity_state', 'rule_version', 'hits')})
    tags = row['table']['tags']
    _check(isinstance(tags, list) and all(isinstance(t, str) and t.strip() for t in tags)
           and len(tags) == len(set(tags)))
    _check(description_preview(row, record, 'full', tags=tags) == saved)
    preview_prediction(row['table']['main_category'], saved)


def _check_counts(counts):
    # JSON booleans and floats can compare equal to integer counts in Python.
    _check(isinstance(counts, dict) and all(type(n) is int and n > 0 for n in counts.values()))


def _queue(review):
    """Check the entire frozen queue before selecting a scoring cohort."""
    _check(type(review['schema_version']) is int and review['schema_version'] == 1)
    _check(review['kind'] == 'classification_review_queue' and review['scope'] == 'primary_classification')
    _check(isinstance(review['run_id'], str) and review['run_id'].strip())
    _check(re.fullmatch('[a-f0-9]{64}', review['source_manifest_sha256']))
    _check(review['description_policy'] is None and review['description_inferred'] is None)
    info = review['description_preview']
    _check(info['rule_version'] == 'description-v3' and info['scope'] == 'full' and info['advisory_only'] is True)
    rows = _index(review['items'])
    summary = review['summary']
    _check(all(type(summary[k]) is int and summary[k] >= 0 for k in ('games', 'queued', 'not_queued')))
    _check(summary['queued'] == len(rows) and summary['games'] == len(rows) + summary['not_queued'])
    _check(review['reason_labels'] == REASONS)
    tags = review['tag_preview']
    _check(tags['advisory_only'] is True and type(tags['scope']) is int)
    for counts in (summary['reason_counts'], info['decisions'], info['suggestion_confidence'],
                   tags['states'], tags['decisions']):
        _check_counts(counts)
    reasons, decisions, levels = Counter(), Counter(), Counter()
    for row in rows.values():
        table = row['table']
        primary = row['picker']['evidence']['fields'].get('primary', {})
        _check(table['primary_evidence'].get('source') != 'description_rules')
        _check(primary.get('source') != 'description_rules')
        _check(table['mapped_primary'] == MAIN_TO_PRIMARY[table['main_category']])
        priority, expected = review_priority(table['main_category'], table['primary_evidence'],
                                             row['picker']['analysis']['primary'], primary)
        _check(expected and row['reasons'] == expected and type(row['priority']) is int
               and row['priority'] == priority)
        reasons.update(expected)
        _check_baseline(row, info['rule_version'])
        preview = row['description_preview']
        decisions[preview['decision']] += 1
        if preview['decision'] == 'suggest':
            levels[preview['confidence']] += 1
    _check(summary['reason_counts'] == dict(reasons))
    _check(info['decisions'] == dict(decisions) and info['suggestion_confidence'] == dict(levels))
    validate_tag_report(review)
    return rows


def evaluate(review, first, second, sample):
    """Compare both suggestions on the same IDs, including every abstention."""
    try:
        left, right = _reviewers(first, second)
        _check(isinstance(sample, list) and all(type(i) is int for i in sample))
        _check(len(sample) == len(left) and set(sample) == left.keys())
        rows = _queue(review)
        _check(left.keys() <= rows.keys())
    except (AttributeError, KeyError, TypeError, IndexError):
        raise ValueError('Invalid tag evaluation inputs') from None

    low = {i for i in sample if 'low' in (left[i]['confidence'], right[i]['confidence'])}
    truth = {i: left[i]['label'] for i in sample if i not in low and left[i]['label'] == right[i]['label']}
    table = {i: rows[i]['table']['main_category'] for i in sample}
    baseline = {i: rows[i]['description_preview'] for i in sample}
    candidate = {i: rows[i]['tag_preview'] for i in sample}
    metrics = build_metrics(truth, table, baseline=baseline, candidate=candidate)
    changes = _changes((preview_prediction(table[i], baseline[i]), preview_prediction(table[i], candidate[i]),
                        label) for i, label in truth.items())
    return {'scope': 'full', 'versions': ['description-v3', review['tag_preview']['rule_version']],
            'assigned': len(sample), 'scored': len(truth), 'insufficient': len(low),
            'disagree': len(sample) - len(low) - len(truth), 'vs_baseline': changes, 'metrics': metrics}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ('review', 'first', 'second', 'sample'):
        parser.add_argument('--' + arg, required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        _check(not args.first.samefile(args.second))
        inputs = {k: json.loads(v.read_text(encoding='utf-8-sig'), object_pairs_hook=unique_object)
                  for k, v in vars(args).items()}
        result = evaluate(**inputs)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError, OverflowError):
        parser.error('Check the sample AppIDs and independent reviewer labels. Re-export the full review with --appinfo.')
    print(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
