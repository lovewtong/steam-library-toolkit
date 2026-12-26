"""Known tradeoffs. IDs select the development cases, never classifier inputs."""
from copy import deepcopy
import unittest

from research.scripts import benchmark_ablation as b


class HistoricalAblations(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.older, cls.newer, _ = b.sample.previous._prepare()
        cls.by_id = {r['appid']: r for r in cls.older + cls.newer}

    def test_frozen_baselines_and_evidence_removals(self):
        for rows, counts in ((self.older, [45, 64, 54, 59, 51, 63, 60, 64, 62, 64, 62]),
                             (self.newer, [30, 38, 38, 33, 38, 33, 35, 37, 37, 38, 37])):
            group = b.evaluate(rows)
            self.assertEqual([group['policies'][k]['correct'] for k in b.POLICIES], counts)
            for row in rows:
                if row['state'] != 'available':
                    continue
                result = b.explain(row)['choices']
                original = b.sample.previous._explain(row)['choices']
                self.assertEqual(result['roles'], original['roles'])
                self.assertEqual(result['full'], original['bilingual'])
                self.assertEqual(result['without_zh'], original['english'])

    def test_guards_stop_some_errors_but_remove_other_correct_suggestions(self):
        for appid, better in ((1727020, True), (2293640, True), (1799580, False), (2755520, False)):
            with self.subTest(appid=appid):
                row = self.by_id[appid]
                truth = b.core.calibration._reference(row)
                choices = b.explain(row)['choices']
                self.assertEqual(choices['guarded'], choices['guard_only'])
                self.assertEqual(choices['guarded'] == truth, better)
                self.assertNotEqual(choices['full'] == truth, better)
        raid = self.by_id[2766600]
        self.assertNotIn(b.core.calibration._reference(raid),
                         [b.explain(raid)['choices'][k] for k in ('full', 'guarded')])

    def test_review_all_nine_without_using_them_as_a_holdout(self):
        residual = {e['appid'] for e in b.sample.previous.benchmark()['groups']['development_gaps']['examples']
                    if e['reference'] != e['choices']['bilingual']}
        expected = {
            2826800: 'no_leading_majority', 1933180: 'multiple_categories', 2019830: 'no_leading_majority',
            3639780: 'protect_rpg', 1141120: 'multiple_categories', 1683400: 'protect_rpg',
            1073870: 'leading_majority', 488730: 'leading_majority', 1706210: 'too_many_categories',
        }
        self.assertEqual(residual, set(expected))
        for aid, reason in expected.items():
            row = self.by_id[aid]
            result = b.explain(row)
            self.assertEqual(result['reason'], reason)
            self.assertEqual(result['choices']['guarded'] == b.core.calibration._reference(row),
                             aid in (1073870, 488730))
        # Also retain the two counterexamples against this fallback.
        for aid in (2884290, 2836750):
            row = self.by_id[aid]
            c = b.explain(row)['choices']
            self.assertEqual(c['full'], b.core.calibration._reference(row))
            self.assertNotEqual(c['guarded'], c['full'])

    def test_all_unscored_rows_still_replay_coverage(self):
        neutral = deepcopy(self.older)
        for row in neutral:
            row.update(labels=[None, None], secondary=[None, None])
        masked = b.evaluate(neutral)
        self.assertEqual((masked['available'], masked['scored']), (112, 0))
        self.assertEqual(masked['reasons'], b.evaluate(self.older)['reasons'])
        self.assertIsNone(masked['policies']['guarded']['accuracy'])
        self.assertEqual(masked['policies']['guarded']['vs_full']['unscored'], 8)
