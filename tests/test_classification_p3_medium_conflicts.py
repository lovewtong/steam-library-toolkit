"""Replay editorial decisions independently of personal files and current store data."""
from collections import Counter
import unittest
from urllib.parse import urlsplit

from steam_library_toolkit.classification.five import classify_one
from steam_library_toolkit.classification.overrides import read_rules
from steam_library_toolkit.classification.tables import classify_library
from steam_library_toolkit.paths import BUILTIN_RULES_FILE
from tools.review_classification_sample import evaluate, FIXTURES


class MediumAndConflictReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rules = read_rules(BUILTIN_RULES_FILE)
        report = evaluate(FIXTURES['p3-medium-conflicts'])
        cls.rows = {r['appid']: r for r in report['results']}
        cls.sample_count = report['samples']

    def test_both_cohorts_and_outcomes_are_accounted_for(self):
        self.assertEqual(self.sample_count, 88)
        self.assertEqual(len(self.rows), 88)
        outcomes = Counter((r['signal'], r['outcome']) for r in self.rows.values())
        self.assertEqual(outcomes, {
            ('medium', 'adopted'): 53, ('medium', 'kept'): 14, ('medium', 'reclassified'): 3,
            ('medium', 'deferred'): 4, ('conflict', 'kept'): 8, ('conflict', 'reclassified'): 6,
        })
        self.assertEqual({i for i, r in self.rows.items() if r['outcome'] == 'deferred'},
                         {1199030, 1598780, 2719290, 3167020})
        changed = {i for i, r in self.rows.items() if r['baseline']['main_category'] != r['actual']['main_category']}
        moved = {i for i, r in self.rows.items() if r['baseline']['primary'] != r['actual']['primary']}
        self.assertEqual(len(changed), 62)
        self.assertEqual(moved, changed - {1336490, 1363080})

    def test_both_classifiers_and_field_scope(self):
        for aid, row in self.rows.items():
            with self.subTest(appid=aid):
                # None of these AppIDs had a rule in the frozen baseline.
                game = {k: row[k] for k in ('appid', 'name', 'genres')}
                table = classify_library([game], {})[0]
                five = classify_one(game, {})['analysis']
                self.assertEqual(row['baseline'], {'main_category': table['main_category'],
                                                   'primary': five['primary'], 'sub': five['sub']})
                ref = urlsplit(row['reference'])
                self.assertEqual(ref.scheme, 'https')
                if ref.hostname == 'store.steampowered.com':
                    self.assertRegex(ref.path, rf'^/(?:news/)?app/{aid}/')
                self.assertEqual(row['mismatches'], [])
                self.assertEqual(row['actual'], row['expected'])
                self.assertEqual(row['candidate'] is None, row['signal'] == 'conflict')
                self.assertEqual(row['candidate'] == row['actual']['main_category'], row['outcome'] == 'adopted')
                self.assertEqual(row['baseline'] == row['actual'], row['outcome'] in ('kept', 'deferred'))
                proofs = [row['table_fields']['main_category'], row['fields']['primary']]
                if row['outcome'] == 'deferred':
                    self.assertNotIn(str(aid), self.rules)
                    self.assertEqual(row['reviewed_fields'], [])
                    self.assertTrue(row['deferred_reason'])
                    self.assertTrue(all(p['state'] != 'reviewed' for p in proofs))
                    continue
                rule = self.rules[str(aid)]
                self.assertEqual(set(rule), {'reason', 'reference', 'main_category'})
                self.assertEqual(row['reviewed_fields'], ['main_category'])
                for proof in proofs:
                    self.assertEqual(proof['state'], 'reviewed')
                    self.assertEqual(proof['reference'], row['reference'])
                    self.assertEqual(proof['reason'], rule['reason'])
                for key in ('sub', 'vibe', 'intensity', 'slogan'):
                    self.assertNotEqual(row['fields'][key]['state'], 'reviewed')

    def test_public_titles_on_unrelated_appids_do_not_receive_corrections(self):
        for aid, row in self.rows.items():
            with self.subTest(appid=aid):
                other = {'appid': 4000000000 + aid, 'name': row['name'], 'genres': row['genres']}
                self.assertEqual(classify_one(other, self.rules), classify_one(other, {}))
                self.assertEqual(classify_library([other], self.rules), classify_library([other], {}))
