"""Compare paired offline review exports against two independently assigned label sets."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

from steam_library_toolkit.classification.overrides import MAIN_TO_PRIMARY, unique_object
from steam_library_toolkit.classification.rules import GENRE_RULES
from steam_library_toolkit.sources.descriptions import matched

if __package__:
    from .classification_metrics import build_metrics, preview_prediction
else:
    from classification_metrics import build_metrics, preview_prediction


VERSION_PAIRS = (('description-v1', 'description-v2'), ('description-v2', 'description-v3'))


def _check(condition):
    if not condition:
        raise ValueError('Invalid or unpaired evaluation inputs')


def _index(rows):
    _check(isinstance(rows, list) and rows)
    result = {}
    for row in rows:
        _check(isinstance(row, dict))
        key = row.get('appid')
        _check(type(key) is int and 0 < key <= 0xffffffff and key not in result)
        result[key] = row
    return result


def _reviewers(first, second):
    left, right = _index(first), _index(second)
    _check(left.keys() == right.keys())
    for row in first + second:
        _check(row['confidence'] in ('high', 'medium', 'low'))
        _check(row['label'] in MAIN_TO_PRIMARY or (row['label'] is None and row['confidence'] == 'low'))
        other = row.get('alternative')
        _check(other is None or (other in MAIN_TO_PRIMARY and other != row['label']))
    return left, right


def _prediction(row):
    return preview_prediction(row['table']['main_category'], row['description_preview'])


def _changes(pairs):
    changed = [(before, after, preferred) for before, after, preferred in pairs if before != after]
    better = sum(after == preferred for _, after, preferred in changed)
    worse = sum(before == preferred for before, _, preferred in changed)
    return {'changed': len(changed), 'improved': better, 'regressed': worse,
            'different_miss': len(changed) - better - worse, 'net': better - worse}


def _evidence(row, version):
    preview = row['description_preview']
    if 'rule_version' not in preview:
        _check(preview['decision'] == 'unavailable')
        return None
    _check(preview['rule_version'] == version)
    _check(preview['identity_state'] == 'matched')
    _check(preview['reference'] == f"https://store.steampowered.com/app/{row['appid']}/")
    return {key: preview[key] for key in ('source', 'requested_language', 'fetched_at', 'fields')}


def _check_inference(original, row):
    _check('main_category' not in (original['applied_override'] or {}))
    for proof in (original['table']['primary_evidence'], original['picker']['evidence']['fields']['primary']):
        _check(isinstance(proof, dict) and proof.get('state') in ('unknown', 'inferred')
               and proof.get('source') in ('genre_rules', 'unknown'))
    suggestion = original['description_preview']
    target = row['table']['main_category']
    _check(suggestion['decision'] == 'suggest' and suggestion['confidence'] == 'high'
           and target == suggestion['candidate'] and row['description_preview']['decision'] == 'unchanged')
    _check(row['picker']['analysis']['primary'] == row['table']['mapped_primary'] == MAIN_TO_PRIMARY[target])
    evidence = row['table']['primary_evidence']
    _check(evidence == row['picker']['evidence']['fields']['primary'])
    _check(evidence['source'] == 'description_rules' and evidence['state'] == 'inferred')
    _check(evidence['previous_category'] == original['table']['main_category'])
    _check(evidence['description_source'] == suggestion['source'])
    for key in ('rule_version', 'reference', 'confidence', 'hits', 'support', 'fetched_at', 'perspective'):
        _check(evidence[key] == suggestion[key])
    genre = row.get('genre_evidence')
    _check(isinstance(genre, dict) and genre.get('state') == 'present' and matched(row['appid'], genre))
    _check(evidence.get('genre_source') == genre['source']
           and evidence.get('genre_fetched_at') == genre['fetched_at'])
    aliases = {g.casefold() for category, names in GENRE_RULES if category == target for g in names}
    _check({'genre', 'action_genre'}.intersection(suggestion['support']))
    if 'action_genre' in suggestion['support']:
        _check(target == '射击' and evidence['previous_category'] == '动作/冒险')
        aliases.update(('action', '动作'))
    _check(isinstance(row['genres'], list) and all(isinstance(g, str) for g in row['genres']))
    corroboration = sorted(aliases.intersection(g.strip().casefold() for g in row['genres']))
    _check(corroboration and evidence.get('matched_genres') == corroboration)


def _applied_predictions(baseline, candidate, new, applied):
    """Validate the whole independent full-scope run, even outside the scored sample."""
    version = candidate['description_preview']['rule_version']
    _check(version == 'description-v3' and candidate['description_preview']['scope'] == 'full')
    _check(applied['kind'] == 'classification_review_queue')
    info = applied['description_preview']
    _check(info['scope'] == 'full' and info['rule_version'] == version and info['advisory_only'] is True)
    runs = [report.get('run_id') for report in (baseline, candidate, applied)]
    _check(all(isinstance(run, str) and run for run in runs) and len(set(runs)) == 3)
    # All previews are advisory, even on a rebuilt library. Only the saved
    # policy and lineage distinguish a genuine zero-change run from a copy.
    _check('description_policy' in candidate and applied.get('description_policy') == version)
    _check(applied.get('operation') == 'classification_rebuild'
           and applied.get('parent_run_id') == candidate['run_id'])
    for key in ('schema_version', 'scope', 'membership', 'membership_sources', 'membership_observed_at'):
        _check(applied.get(key) == candidate.get(key))
    actual = _index(applied['items'])
    _check(actual.keys() == new.keys())
    predictions = {}
    for i, row in actual.items():
        original = new[i]
        for key in ('name', 'genres', 'applied_override'):
            _check(row[key] == original[key])
        _prediction(row)
        _check(_evidence(row, version) == _evidence(original, version))
        suggestion = original['description_preview']
        replay = row['description_preview']
        _check(replay['hits'] == suggestion['hits'])
        predictions[i] = row['table']['main_category']
        if predictions[i] == original['table']['main_category']:
            _check(row['table'] == original['table'] and row['picker'] == original['picker'])
            _check(replay['decision'] == suggestion['decision'] and replay['candidate'] == suggestion['candidate']
                   and replay['confidence'] == suggestion['confidence'])
        else:
            _check_inference(original, row)
    _check(type(applied.get('description_inferred')) is int and applied['description_inferred'] ==
           sum(predictions[i] != new[i]['table']['main_category'] for i in new))
    return predictions


def _scores(current, predictions, agreed, count='suggestions'):
    return {
        'preferred': sum(predictions[i] == labels[0] for i, labels in agreed.items()),
        'including_alternative': sum(predictions[i] in labels for i, labels in agreed.items()),
        count: sum(predictions[i] != current[i] for i in current),
        'vs_table': _changes((current[i], predictions[i], labels[0]) for i, labels in agreed.items()),
    }


def evaluate(baseline, candidate, first, second, sample, *, applied=None, metrics=False):
    """Abstentions retain the saved table class. Never filter by prediction availability."""
    left, right = _reviewers(first, second)
    _check(isinstance(sample, list) and all(type(i) is int for i in sample))
    _check(len(sample) == len(left) and set(sample) == left.keys())
    old, new = (_index(report['items']) for report in (baseline, candidate))
    _check(left.keys() <= old.keys() and old.keys() == new.keys())
    scope = baseline['description_preview']['scope']
    _check(scope in ('short', 'full'))
    versions = tuple(report['description_preview']['rule_version'] for report in (baseline, candidate))
    _check(versions in VERSION_PAIRS)
    for report in (baseline, candidate):
        _check(report['kind'] == 'classification_review_queue')
        _check(report.get('description_policy') is None and report.get('description_inferred') is None)
        info = report['description_preview']
        _check(info['scope'] == scope and info['advisory_only'] is True)
    for i in old:
        # Apart from the preview, both exports must describe the same frozen queue.
        _check(old[i]['table'].get('primary_evidence', {}).get('source') != 'description_rules')
        _check(old[i].get('picker', {}).get('evidence', {}).get('fields', {}).get('primary', {}).get('source')
               != 'description_rules')
        _check({k: v for k, v in old[i].items() if k != 'description_preview'} ==
               {k: v for k, v in new[i].items() if k != 'description_preview'})
        _prediction(old[i])
        _prediction(new[i])
        _check(_evidence(old[i], versions[0]) == _evidence(new[i], versions[1]))
        # A failed refresh, unavailable input or manual review changes eligibility,
        # independently of the rules. Never score it as an algorithm difference.
        eligibility = {'historical', 'unavailable', 'reviewed'}
        before = old[i]['description_preview']['decision']
        after = new[i]['description_preview']['decision']
        if before in eligibility or after in eligibility:
            _check(before == after)

    agreed = {}
    counts = Counter()
    for i, a in left.items():
        b = right[i]
        if 'low' in (a['confidence'], b['confidence']):
            counts['insufficient'] += 1
        elif a['label'] != b['label']:
            counts['disagree'] += 1
        else:
            shared = a.get('alternative') if a.get('alternative') == b.get('alternative') else None
            agreed[i] = (a['label'], shared)
    result = {'scope': scope, 'assigned': len(left), 'scored': len(agreed),
              'versions': list(versions),
              'insufficient': counts['insufficient'], 'disagree': counts['disagree']}
    current = {i: old[i]['table']['main_category'] for i in left}
    prior = {i: _prediction(old[i]) for i in left}
    suggested = {i: _prediction(new[i]) for i in left}
    for key, predictions in (('table', current), ('baseline', prior), ('candidate', suggested)):
        result[key] = _scores(current, predictions, agreed)
    result['vs_baseline'] = _changes((prior[i], suggested[i], pair[0]) for i, pair in agreed.items())
    result['confidence'] = {}
    for level in ('high', 'medium', 'low'):
        group = {i for i in left if new[i]['description_preview']['confidence'] == level}
        result['confidence'][level] = {
            'suggestions': len(group),
            'vs_baseline': _changes((prior[i], suggested[i], agreed[i][0]) for i in group & agreed.keys()),
            **_changes((current[i], suggested[i], agreed[i][0]) for i in group & agreed.keys())}
    actual = None
    if applied is not None:
        actual = _applied_predictions(baseline, candidate, new, applied)
        result['applied'] = {
            **_scores(current, actual, agreed, count='applied'),
            'vs_baseline': _changes((prior[i], actual[i], pair[0]) for i, pair in agreed.items()),
            'vs_candidate': _changes((suggested[i], actual[i], pair[0]) for i, pair in agreed.items()),
        }
    if metrics:
        # Validate the entire queue above. Score just the preassigned cohort,
        # using exactly the same exclusions as the original paired comparison.
        result['metrics'] = build_metrics(
            {i: labels[0] for i, labels in agreed.items()}, current,
            baseline={i: old[i]['description_preview'] for i in current},
            candidate={i: new[i]['description_preview'] for i in current},
            applied={i: actual[i] for i in current} if actual is not None else None)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ('baseline', 'candidate', 'first', 'second', 'sample'):
        parser.add_argument('--' + arg, required=True, type=Path)
    parser.add_argument('--applied', type=Path,
                        help='Full v3 review export from reclassify --use-descriptions on the candidate run')
    parser.add_argument('--metrics', action='store_true',
                        help='Include per-class scores, confusion, coverage, abstentions and change precision')
    args = parser.parse_args(argv)
    try:
        _check(not args.first.samefile(args.second))
        inputs = {k: json.loads(v.read_text(encoding='utf-8-sig'), object_pairs_hook=unique_object)
                  for k, v in vars(args).items() if isinstance(v, Path)}
        if args.applied is not None:
            _check(isinstance(inputs['applied'], dict))
        result = evaluate(**inputs, metrics=args.metrics)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        parser.error('Check paired review exports, unique AppIDs and reviewer labels')
    print(json.dumps(result, indent=2, ensure_ascii=not args.metrics, allow_nan=False))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
