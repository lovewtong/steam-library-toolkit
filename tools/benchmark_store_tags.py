"""Replay public store genres and tag positions without user data or per-game rules."""
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / 'tests' / 'fixtures' / 'classification-store-tags.json'
if not __package__:
    sys.path.insert(0, str(ROOT / 'src'))

from steam_library_toolkit.classification.rules import genre_category
from steam_library_toolkit.classification.tag_preview import LEGACY_VERSION, combine, match_tags

if __package__:
    from .classification_metrics import build_metrics
else:
    from classification_metrics import build_metrics


def benchmark():
    raw = FIXTURE.read_bytes().replace(b'\r\n', b'\n')
    games = json.loads(raw)
    table, candidate, seen = {}, {}, set()
    for game in games:
        aid, genres, tags = game['appid'], game['genres'], game['tags']
        if type(aid) is not int or aid <= 0 or aid in seen:
            raise ValueError('Invalid public sample')
        seen.add(aid)
        if genres == tags == []:
            continue  # Age screen. Neither side has usable inputs.
        if (not genres or len(tags) != 5 or any(type(i) is not int or i <= 0 for i in tags)
                or len(set(tags)) != 5):
            raise ValueError('Incomplete public sample')
        category, proof = genre_category(genres)
        table[aid] = category
        item = {'table': {'main_category': category, 'primary_evidence': proof},
                'picker': {'evidence': {'fields': {}}}, 'applied_override': None,
                'description_preview': {'decision': 'unavailable', 'hits': []}}
        candidate[aid] = combine(item, {'state': 'present', 'matches': match_tags(tags)}, version=LEGACY_VERSION)
    truth = {game['appid']: game['label'] for game in games if game['appid'] in table}
    return {'rule_version': LEGACY_VERSION, 'fixture_sha256': hashlib.sha256(raw).hexdigest(),
            'selected': len(seen), 'unavailable': len(seen) - len(table),
            'metrics': build_metrics(truth, table, candidate=candidate)}


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    print(json.dumps(benchmark(), ensure_ascii=False, allow_nan=False, indent=2))
