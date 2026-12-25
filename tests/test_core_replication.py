"""Frozen replication, data separation and error accounting for ID2-3.16."""
import unittest
from unittest.mock import patch

from research.scripts import benchmark_core_gameplay as study, fit_core_gameplay as fit, role_feedback


class CoreReplicationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = study.predict()

    def test_seven_historical_folds_exclude_new_draw_and_reproduce_weights(self):
        examples, groups = fit.history()
        self.assertEqual(len(groups), 7)
        self.assertEqual(len(examples), 858)
        self.assertFalse(set(examples) & {r[0] for r in study._read('sampling')})
        self.assertEqual(fit.fit(examples, groups), study.core.parameters())
        with self.assertRaises(ValueError):
            fit.fit(examples, [groups[0], groups[0]])

    def test_forecast_and_review_do_not_use_ratings(self):
        real = study._read
        old = study.prior._read

        def allow_inputs(func):
            def read(k):
                self.assertNotEqual(k, 'assessment')
                return func(k)
            return read

        with patch.object(study, '_read', side_effect=allow_inputs(real)), patch.object(
                study.prior, '_read', side_effect=allow_inputs(old)), patch.object(
                study.prior.history, 'historical', side_effect=AssertionError):
            rows = study.predict()
            for key in study.RANKS:
                q = study.queue(rows, key, 20)
                self.assertEqual(len(q), 20)
                self.assertEqual(q, sorted(q, key=lambda d: (-d['score'], d['appid'])))
                for item in q:
                    row = rows[item['appid']]
                    self.assertTrue(study.eligible(row))
                    self.assertNotEqual(row['result']['current'], 'R')
                    self.assertIsNone(item['suggestion'])
            key, mapping = role_feedback.panel(rows, study='316')
            answers = [dict(id=code, main='', rpg='') for code in mapping]
            answers[0].update(main='R', rpg='N')
            response = dict(version=1, rows=answers, key=key)
            comparison = role_feedback.compare(rows, response, study='316')
            self.assertEqual(comparison['primary_answered'], 1)
            self.assertIn('inconsistent_answers', comparison['disagreements'][0]['reasons'])
            with self.assertRaises(ValueError):
                role_feedback.compare(rows, response)
            with self.assertRaises(ValueError):
                role_feedback.compare(rows, dict(response, rows=answers[:-1]), study='316')

    def test_strict_scores_ignore_identity_order_metadata_and_both_other_views(self):
        panel = study._read('holdout')[:3]
        altered = []
        for i, row in enumerate(reversed(panel)):
            altered.append([10000001 + i, 'general', 2000, ['RPG'], [122], True, False,
                            [[[0.] * 8] * 4, {'en': [], 'zh': []}], None, row[-1]])
        result = study.replay(altered)
        for new, previous in zip(result.values(), reversed(panel), strict=True):
            self.assertEqual(new['strict'], self.rows[previous[0]]['strict'])
            self.assertIsNone(new['strict']['suggestion'])
            self.assertFalse(study.eligible(new))
        self.assertEqual(study.queue(result, 'actions', 20), [])

    def test_counts_follow_actual_decisions_and_game_level_comparisons(self):
        report = study.report()
        m = study.assess(self.rows)
        active = {i: r for i, r in self.rows.items() if study.eligible(r)}
        self.assertEqual(sum(sum(c.values()) for c in report['sampling'].values()), 208)
        self.assertEqual(len(active) + report['related'] + report['locked'], len(self.rows))
        p = report['natural']['policies']
        comparison = report['paired']
        self.assertEqual(comparison['n'], report['natural']['known'])
        self.assertEqual(comparison['hit_delta'], p['dropout']['hits'] - p['refit']['hits'])
        self.assertEqual(comparison['utility_delta'], p['dropout']['utility'] - p['refit']['utility'])
        self.assertNotIn('mention', report['without_mention']['groups'])
        for key, values in report['strict'].items():
            task = key if key in ('any_role', 'secondary') else 'main'
            self.assertEqual(values['positives'], sum(study.metrics.targets(m[i])[task] == 1 for i in active))
            self.assertEqual(values['n'] + values['unknown'], len(active))
        d = report['diagnosis']
        for k in ('pure', 'raw', 'gated'):
            self.assertLessEqual(d[k]['tp'], d['positives'])
            self.assertLessEqual(d[k]['fp'], d['known'] - d['positives'])

    def test_invalid_batch_and_budget_are_rejected(self):
        for n in (0, True, -1):
            with self.assertRaises(ValueError):
                study.queue(self.rows, 'actions', n)
        with patch.object(study, '_read', return_value=[study.prior._read('sampling')[0]]), self.assertRaises(ValueError):
            study.sampling({})
        with patch.dict(study.DIGESTS, holdout='0' * 64), self.assertRaises(ValueError):
            study.assess(self.rows)
        with patch.object(study, '_read', return_value=[[1, 'RRYY'], [1, 'RRYY']]), self.assertRaises(ValueError):
            study.assess({1: {}})

    def test_no_positive_or_known_labels(self):
        marks = dict.fromkeys(self.rows, '????')
        diag = study.diagnose(self.rows, marks)
        self.assertEqual(diag['known'], 0)
        self.assertIsNone(diag['binary']['actions']['recall'])
        self.assertIsNone(study.paired(self.rows, marks)['utility_ci95'])


if __name__ == '__main__':
    unittest.main()
