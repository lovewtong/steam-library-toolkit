"""Compare two tag and description rules on separate, frozen public Steam samples offline."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

from steam_library_toolkit.classification import descriptions, tag_preview
from steam_library_toolkit.classification.overrides import unique_object

if __package__:
    from . import benchmark_tag_holdout as holdout
    from .classification_metrics import build_metrics, preview_prediction
    from .evaluate_description_preview import _changes
else:
    import benchmark_tag_holdout as holdout
    from classification_metrics import build_metrics, preview_prediction
    from evaluate_description_preview import _changes


FIXTURE = holdout.FIXTURES / 'classification-fusion.json'
WINDOWS = (900, 2600, 4200, 5700, 8500, 11900, 15600, 23000)


def _check(condition):
    if not condition:
        raise ValueError('Invalid public fusion fixture')


def draw(windows, excluded, *, starts=WINDOWS, seed='slt-p3-8.4-v1:', limit=64, per_window=8):
    """Select on search snapshots alone. Reserve each window's general sample first."""
    def rank(appid):
        return hashlib.sha256(f'{seed}{appid}'.encode()).digest()

    _check(isinstance(windows, dict) and set(windows) == set(map(str, starts)))
    _check(type(per_window) is int and per_window > 0 and type(limit) is int and limit > 0)
    seen = set(excluded)
    general, mixed = [], []
    for start in starts:
        entries = windows[str(start)]
        _check(isinstance(entries, list) and len(entries) <= 100)
        candidates = {}
        for entry in entries:
            _check(isinstance(entry, list) and len(entry) == 2)
            aid, tags = entry
            _check(holdout._valid_id(aid) and isinstance(tags, list) and len(tags) <= 5
                   and all(map(holdout._valid_id, tags)) and len(set(tags)) == len(tags))
            if aid not in seen:
                _check(candidates.setdefault(aid, tags) == tags)
        ordered = sorted(candidates, key=rank)
        _check(len(ordered) >= per_window)
        general.extend(('general', start, aid) for aid in ordered[:per_window])
        for aid in ordered[per_window:]:
            if len({tag_preview.GAMEPLAY[t][1] for t in candidates[aid] if t in tag_preview.GAMEPLAY}) >= 2:
                mixed.append(('mixed', start, aid))
        seen.update(candidates)
    if not mixed:
        raise ValueError('No mixed gameplay candidates in the search snapshot')
    mixed.sort(key=lambda entry: rank(entry[2]))
    return general + mixed[:limit]


def evaluate(rows):
    """Replay both versions on identical evidence. Score only agreed, non-low labels."""
    _check(rows and tag_preview.TOP == 5)
    table, description, v1, v2, truth = {}, {}, {}, {}, {}
    seen = set()
    low = disagree = 0
    for row in rows:
        holdout._verify_row(row)
        aid = row['appid']
        _check(aid not in seen)
        seen.add(aid)
        if row['state'] != 'available':
            continue
        inputs = row['genres'], row['tags'], row['hits']
        current, before = holdout._predictions(*inputs, version=tag_preview.LEGACY_VERSION)
        base, after = holdout._predictions(*inputs, version=tag_preview.RULE_VERSION)
        _check(current == base and before['description'] == after['description'])
        table[aid], description[aid] = current, before['description']
        v1[aid], v2[aid] = before['combined5'], after['combined5']
        first, second = row['labels']
        if first is None or second is None:
            low += 1
        elif first != second:
            disagree += 1
        else:
            truth[aid] = first

    if not table:
        raise ValueError('No available games in this cohort')
    text = build_metrics(truth, table, candidate=description)['policies']
    tags = build_metrics(truth, table, baseline=v1, candidate=v2)['policies']
    policies = {'table': text['table'], 'description': text['candidate'],
                'v1': tags['baseline'], 'v2': tags['candidate']}
    def paired(baseline, ids):
        changes = _changes((preview_prediction(table[i], baseline[i]), preview_prediction(table[i], v2[i]),
                            truth[i]) for i in ids)
        changes['exact_p'] = holdout.exact_paired_p(changes['improved'], changes['regressed'])
        return changes

    recovered = {i for i in table if v1[i]['decision'] == 'conflict' and v2[i]['decision'] == 'suggest'}
    scored = recovered & truth.keys()
    recovery = paired(v1, scored)
    recovery.update(assigned=len(recovered), scored=len(scored),
                    correct=sum(v2[i]['candidate'] == truth[i] for i in scored))
    return {'selected': len(rows), 'unavailable': len(rows) - len(table), 'available': len(table),
            'insufficient': low, 'disagree': disagree, 'scored': len(truth), 'policies': policies,
            'v2_vs_v1': paired(v1, truth), 'v2_vs_description': paired(description, truth),
            'recovered_conflicts': recovery}


def benchmark():
    previous_raw, previous, prior_ids = holdout.load_fixture()
    excluded = prior_ids.union(*previous['windows'].values())
    raw = FIXTURE.read_bytes().replace(b'\r\n', b'\n')
    fixture = json.loads(raw, object_pairs_hook=unique_object)
    _check(isinstance(fixture, dict) and set(fixture) == {'windows', 'rows'})
    expected = draw(fixture['windows'], excluded)
    rows = fixture['rows']
    _check(isinstance(rows, list) and all(isinstance(row, dict) for row in rows))
    _check([(row.get('group'), row.get('window'), row.get('appid')) for row in rows] == expected)
    groups = {'development': evaluate(previous['rows'])}
    for group in ('general', 'mixed'):
        groups[group] = evaluate([{k: v for k, v in row.items() if k != 'group'}
                                  for row in rows if row['group'] == group])
    return {'fixture_sha256': hashlib.sha256(raw).hexdigest(),
            'development_sha256': hashlib.sha256(previous_raw).hexdigest(),
            'versions': [descriptions.RULE_VERSION, tag_preview.LEGACY_VERSION, tag_preview.RULE_VERSION],
            'groups': groups}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--summary', action='store_true', help='Keep aggregate counts, rates and paired changes')
    args = parser.parse_args(argv)
    result = benchmark()
    if args.summary:
        for group in result['groups'].values():
            for policy in group['policies'].values():
                for key in ('confusion', 'per_class', 'by_confidence'):
                    policy.pop(key, None)
                if 'decisions' in policy:
                    assigned = policy.pop('decisions')['assigned']
                    policy.update(conflicts=assigned['counts']['conflict'], abstained=assigned['abstained'],
                                  abstention_rate=assigned['abstention_rate'])
    print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
