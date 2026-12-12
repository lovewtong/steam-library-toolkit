import unittest

from steam_library_toolkit.classification.overrides import read_rules
from steam_library_toolkit.paths import BUILTIN_RULES_FILE
from tools.review_classification_sample import evaluate, FIXTURES


class HighConfidenceReviewTests(unittest.TestCase):
    def test_main_category_only_and_ambiguous_game_deferred(self):
        rules = read_rules(BUILTIN_RULES_FILE)
        rows = evaluate(FIXTURES['p3-high'])['results']
        self.assertEqual(len({r['appid'] for r in rows}), 16)
        self.assertNotIn('1188930', rules)
        self.assertEqual({r['appid'] for r in rows if r['baseline'] == r['expected']}, {314830, 1627720})
        self.assertEqual(sum(r['baseline']['primary'] != r['expected']['primary'] for r in rows), 13)
        for row in rows:
            with self.subTest(appid=row['appid']):
                rule = rules[str(row['appid'])]
                self.assertEqual(set(rule), {'main_category', 'reason', 'reference'})
                self.assertEqual(rule['reference'], row['reference'])
                self.assertEqual(row['actual'], row['expected'])
                self.assertEqual(row['mismatches'], [])
                self.assertEqual(row['table_fields']['main_category']['state'], 'reviewed')
                self.assertEqual(row['fields']['primary']['state'], 'reviewed')
                self.assertNotEqual(row['fields']['sub']['state'], 'reviewed')
