"""A fixed synthetic challenge. Match counts measure the fixture, not a user library."""
from collections import Counter
import json
from pathlib import Path
import unittest

from support import run_bundle
from steam_library_toolkit.classification.descriptions import RULE_VERSION, suggest
from steam_library_toolkit.classification.overrides import MAIN_TO_PRIMARY
from steam_library_toolkit.classification.pipeline import classify_run
from steam_library_toolkit.classification.rules import genre_category
from steam_library_toolkit.sources.descriptions import parse_descriptions, record_descriptions


class UnseenBenchmark(unittest.TestCase):
    def test_unseen_gameplay_without_title_or_appid_rules(self):
        path = Path(__file__).parent / 'fixtures' / 'classification-unseen.json'
        items = json.loads(path.read_text(encoding='utf-8'))
        self.assertEqual(len(items), 40)
        self.assertEqual(Counter(i['label'] for i in items), {k: 5 for k in MAIN_TO_PRIMARY if k != '其他'})
        rows, audit = run_bundle('synthetic', range(4000050000, 4000050000 + len(items)))
        meta = audit['metadata'] = {'effective_fields': {}}
        audit['description_policy'] = RULE_VERSION
        for row, item in zip(rows, items, strict=True):
            row.update(genres=item['genres'], name='Anonymous')
            aid = row['appid']
            rec = dict(state='success', requested_appid=aid, returned_appid=aid, fetched_at=1000,
                       read_at=1001, identity_state='matched', source='store_api')
            block = parse_descriptions({'short_description': item['short'], 'about_the_game': item['long']})
            record_descriptions(aid, {'app_type': 'game', 'descriptions': block}, rec, meta)
            meta['effective_fields'][str(aid)] = {'genres': dict(rec, state='present')}

        table, five = classify_run(rows, {}, audit)
        scores = Counter()
        for tab, game, item in zip(table, five, items, strict=True):
            base = genre_category(item['genres'])[0]
            decision = suggest(base, item['short'], item['long'], genres=item['genres'])
            self.assertEqual(game['analysis']['primary'], MAIN_TO_PRIMARY[tab['main_category']])
            expected = item['label']
            for key, value in [('base', base), ('suggested', decision['candidate'] or base),
                               ('applied', tab['main_category'])]:
                scores[key] += value == expected
                if value != base:
                    scores[key + '_changed'] += 1
                    if base == expected:
                        scores[key + '_regressed'] += 1

        # Floors permit future improvements. Reject gains that hide new automatic regressions.
        self.assertGreaterEqual(scores['suggested'], 22, scores)
        self.assertGreaterEqual(scores['applied'], max(21, scores['base']), scores)
        self.assertEqual(scores['applied_regressed'], 0, scores)
