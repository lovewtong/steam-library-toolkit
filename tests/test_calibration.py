"""Safety, numerical and leakage checks for the offline calibration experiment."""
from copy import deepcopy
from math import log
import unittest
from unittest.mock import patch

from research.scripts import benchmark_calibration as bench
from research.scripts import evidence_weights as model
from steam_library_toolkit.classification import descriptions


def case(tags, text=''):
    return model.extract(['Action'], tags, descriptions.extract_hits(short_description=text))


class EvidenceTests(unittest.TestCase):
    def test_best_original_rank_only_and_no_title_or_identity(self):
        a = case([19, 1774, 1663, 1664, 4255, 9551])
        b = case([19, 1774, 21, 1664, 492])
        self.assertEqual(a, b)
        self.assertEqual(a.first, '射击')
        self.assertTrue(a.eligible)
        self.assertEqual(a.candidates['射击'], (1., 0., 0., 1., .75, 1.))
        self.assertEqual(a.candidates['休闲/益智'][-2], .25)
        self.assertNotIn('模拟经营', a.candidates)
        self.assertEqual(case([19], 'visual novel').candidates['独立/其他'][2], 1.)
        self.assertEqual(case([19], 'action adventure').candidates['动作/冒险'][2], 1.)

    def test_abstain_for_ties_protected_decisions_and_table_winners(self):
        mixed = case([1774, 1664])
        self.assertIsNone(model.propose(mixed, (0.,) * 6))
        self.assertIsNone(model.propose(mixed, (0., 2., 0., 0., 1., 0.)))
        weights = (0., 0., 0., 1., 1., 0.)
        self.assertEqual(model.propose(mixed, weights), ('射击', 2.))
        for protected in (case([1774]), case([1774], 'visual novel'),
                          case([5537, 1625], 'puzzle platformer'),
                          case([1774, 1664], 'visual novel and puzzle game')):
            self.assertFalse(protected.eligible)
            self.assertIsNone(model.propose(protected, weights))

    def test_each_game_has_unit_weight_even_if_label_is_absent(self):
        with patch.object(model, '_logistic') as fit:
            model.fit_weights([(case([1774, 1664]), 'RPG'), (case([19]), '动作/冒险')])
        rows, = fit.call_args.args
        self.assertEqual([y for _, y, _ in rows], [0, 0, 0, 1])
        self.assertEqual([w for _, _, w in rows], [1/3, 1/3, 1/3, 1.])

    def test_regularized_fit_and_sparse_calibration_fallback(self):
        beta = model._logistic([((1., 0.), v, 1.) for v in (1, 0, 1, 1)])
        self.assertAlmostEqual(beta[0], log(3), places=6)
        self.assertEqual(beta[1], 0.)
        self.assertEqual((model.sigmoid(-1000), model.sigmoid(1000)), (0., 1.))
        for proposals in ([(0., 1)], [(0., 1), (1., 0)]):
            (intercept, slope), rate = model.calibrate(proposals)
            self.assertEqual(slope, 0.)
            self.assertAlmostEqual(model.sigmoid(intercept), rate)
        with self.assertRaises(ValueError):
            model.calibrate([])
        with self.assertRaises(ValueError):
            model.fit_weights([(case([19]), 'RPG')])

    def test_leave_complete_window_out_before_calibration(self):
        groups = {win: [(case([1774, 1664]), '射击'), (case([1774, 1664]), '动作/冒险')]
                  for win in [0, 1, 2]}
        with patch.object(model, 'fit_weights', return_value=(0., 0., 0., 0., 1., 0.)) as train:
            fitted = model.fit(groups)
        self.assertEqual(fitted['out_of_fold_proposals'], 6)
        self.assertEqual(fitted['out_of_fold_matches'], 3)
        self.assertEqual(train.call_count, 4)
        for held, call in enumerate(train.call_args_list[:-1]):
            observed = [id(c) for c, _ in call.args[0]]
            expected = [id(c) for win, pairs in groups.items() if win != held for c, _ in pairs]
            self.assertCountEqual(observed, expected)

    def test_probability_diagnostics_use_paired_proposals(self):
        stats = bench._reliability([(.25, 0), (.75, 1)])
        self.assertEqual(stats['brier'], .0625)
        self.assertAlmostEqual(stats['log_loss'], -log(.75))
        self.assertEqual([b['count'] for b in stats['bins']], [1, 0, 0, 1, 0])
        self.assertIsNone(bench._reliability([])['brier'])
        self.assertEqual(sum(g['count'] for g in bench._reliability(
            [(p, 0) for p in (0., .3, .5, .7, .9, 1.)])['bins']), 6)


class CalibrationBenchmarkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch('steam_library_toolkit.classification.overrides.load_overrides', side_effect=AssertionError), \
                patch('steam_library_toolkit.sources.store.get_response', side_effect=AssertionError):
            cls.report = bench.benchmark()
        cls.fixture, _ = bench._read(bench.FIXTURE)

    def test_frozen_inputs_and_independent_group_counts(self):
        result = self.report
        self.assertEqual(result['fixture_sha256'],
                         '540bbd42eaf2eb93fad91cbeec9868b87a1a7647e1ba2a3308dc5b07260322f2')
        fitted = result['model']
        self.assertEqual([fitted[k] for k in ('folds', 'training_games', 'out_of_fold_proposals',
                                             'out_of_fold_matches')], [12, 182, 32, 15])
        self.assertEqual(result['primary'], 'calibrated70')
        groups, excluded, _ = bench.development()
        self.assertTrue(set(groups).isdisjoint(bench.WINDOWS))
        self.assertEqual(len(excluded), 1228)
        self.assertTrue(excluded.isdisjoint(r['appid'] for r in self.fixture['rows']))
        for name, counts, correct, paired, brier in (
                ('general', [80, 79, 3, 18, 0, 61], [31, 39, 47, 49, 49, 48, 47], [2, 2, 0, 0], .1984722),
                ('mixed', [80, 79, 61, 13, 0, 66], [24, 35, 25, 30, 36, 35, 25], [30, 19, 8, 3], .2177812)):
            group = result['groups'][name]
            self.assertEqual([group[k] for k in ('selected', 'available', 'eligible', 'insufficient', 'disagree',
                                                'scored')], counts)
            policies = group['policies']
            self.assertEqual([policies[k]['correct'] for k in ('table', 'description', 'v2', 'first_tag',
                                                               'weighted', 'calibrated50', 'calibrated70')], correct)
            delta = policies['weighted']['vs_v2']
            self.assertEqual([delta[k] for k in ('changed', 'improved', 'regressed', 'different_miss')], paired)
            self.assertEqual(group['post_hoc_corroboration_vs_calibrated50'], {'compared': 79, 'different': 0})
            self.assertAlmostEqual(group['calibration']['calibrated']['brier'], brier, places=6)
            for values in group['calibration'].values():
                self.assertEqual(values['scored'], paired[0])
                self.assertEqual(sum(x['count'] for x in values['bins']), paired[0])

    def test_declared_threshold_is_unreachable_and_never_lowered_silently(self):
        diagnostic = self.report['threshold_diagnostics']
        self.assertAlmostEqual(diagnostic['proposal_probability_upper_bound'], .6851307, places=6)
        self.assertEqual(diagnostic['unreachable'], ['calibrated70', 'calibrated90'])
        for group in self.report['groups'].values():
            self.assertEqual(group['policies'][self.report['primary']], group['policies']['v2'])
        for row in self.fixture['rows']:
            if row['state'] == 'available':
                _, estimates = bench._decide(bench._case(row), self.report['model'])
                if estimates:
                    self.assertLessEqual(estimates['calibrated'], diagnostic['proposal_probability_upper_bound'] + 1e-12)

    def test_explanation_and_predictions_do_not_read_the_holdout_label(self):
        row = next(r for r in self.fixture['rows'] if r['appid'] == 383270)
        edited = dict(row, labels=[None, None])
        fit = self.report['model']
        with patch.object(model, 'fit', return_value=fit):
            example = bench.benchmark(explain=383270)
            self.assertEqual(bench.benchmark(explain=4270390)['state'], 'order_mismatch')
            with self.assertRaisesRegex(ValueError, 'outside'):
                bench.benchmark(explain=0)
        self.assertEqual(example, bench._explain(edited, fit))
        self.assertNotIn('labels', example)
        target = example['choices']['weighted']
        self.assertEqual(target, '休闲/益智')
        z = sum(example['logit_contributions'][target].values())
        self.assertAlmostEqual(model.sigmoid(z), example['proposal_probabilities']['raw'])
        self.assertEqual(bench.evaluate([edited], fit)['calibration']['calibrated']['scored'], 0)
        with self.assertRaisesRegex(ValueError, 'Duplicate'):
            bench.evaluate([row, edited], fit)

    def test_mismatched_page_must_not_supply_any_features(self):
        bad = deepcopy(next(r for r in self.fixture['rows'] if r['state'] == 'order_mismatch'))
        expected = [(bad['group'], bad['window'], bad['appid'])]
        bad['tags'] = [1774]
        with self.assertRaises(ValueError):
            bench._verify_draw({'rows': [bad]}, expected, allow_mismatch=True)
        with self.assertRaises(ValueError):
            bench._verify_draw({'rows': []}, expected)


if __name__ == '__main__':
    unittest.main()
