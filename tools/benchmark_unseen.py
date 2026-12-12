"""Score the fixed synthetic fixture offline. The fixture SHA-256 uses LF line endings."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / 'tests' / 'fixtures' / 'classification-unseen.json'
sys.path[:0] = [str(ROOT / 'src'), str(ROOT / 'tests')]

from support import run_bundle
from steam_library_toolkit.classification.descriptions import RULE_VERSION
from steam_library_toolkit.classification.overrides import MAIN_TO_PRIMARY
from steam_library_toolkit.classification.pipeline import classify_run
from steam_library_toolkit.classification.review_queue import review_queue
from steam_library_toolkit.sources.descriptions import parse_descriptions, record_descriptions

if __package__:
    from .classification_metrics import build_metrics
else:
    from classification_metrics import build_metrics


def _categories(table, games, *, applied=False):
    sources = {'genre_rules', 'unknown'}
    if applied:
        sources.add('description_rules')
    result = {}
    for tab, game in zip(table, games, strict=True):
        fields = tab['classification_evidence']['fields']
        picker = game['classification_evidence']['fields']
        if (fields['main_category']['source'] not in sources or picker['primary']['source'] not in sources
                or 'appid_evidence' in fields['tags'] or picker['sub']['source'] == 'appid_gameplay'):
            raise ValueError('Unexpected name or AppID rule in synthetic run')
        if (int(game['appid']) != tab['appid']
                or game['analysis']['primary'] != MAIN_TO_PRIMARY[tab['main_category']]):
            raise ValueError('Table and picker disagree')
        result[tab['appid']] = tab['main_category']
    return result


def benchmark():
    raw = FIXTURE.read_bytes().replace(b'\r\n', b'\n')
    items = json.loads(raw)
    rows, audit = run_bundle('synthetic', range(4000050000, 4000050000 + len(items)))
    meta = audit['metadata'] = {'effective_fields': {}}
    for row, item in zip(rows, items, strict=True):
        row.update(genres=item['genres'], name='Anonymous')
        aid = row['appid']
        rec = dict(state='success', requested_appid=aid, returned_appid=aid, fetched_at=1000,
                   read_at=1001, identity_state='matched', source='store_api')
        block = parse_descriptions({'short_description': item['short'], 'about_the_game': item['long']})
        record_descriptions(aid, {'app_type': 'game', 'descriptions': block}, rec, meta)
        meta['effective_fields'][str(aid)] = {'genres': dict(rec, state='present')}

    table, games = classify_run(rows, {}, audit)
    base = _categories(table, games)
    review = review_queue(rows, audit, table, games, {}, audit['run_id'], descriptions='full')
    previews = {item['appid']: item['description_preview'] for item in review['items']}
    if any('title' in p.get('support', ()) for p in previews.values()):
        raise ValueError('Unexpected support from placeholder title')
    applied = _categories(*classify_run(rows, {}, dict(audit, description_policy=RULE_VERSION)), applied=True)

    # Reference labels enter only after all three predictions are complete.
    truth = {row['appid']: item['label'] for row, item in zip(rows, items, strict=True)}
    if truth.keys() != base.keys():
        raise ValueError('Incomplete synthetic run')
    metrics = build_metrics(truth, base, candidate=previews, applied=applied)
    return {'rule_version': RULE_VERSION, 'fixture_sha256': hashlib.sha256(raw).hexdigest(), 'metrics': metrics}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args(argv)
    try:
        report = benchmark()
    except (OSError, ValueError, TypeError, KeyError):
        parser.error('Check the synthetic fixture and classification evidence')
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
