"""Synthetic tests for independent RPG role targets and binary forecasts."""
from math import log
from unittest import TestCase

from research.scripts.role_metrics import binary, targets


class RoleTargetTests(TestCase):
    def test_primary_rpg_excludes_secondary_even_with_uncertain_presence(self):
        for votes, any_role in [('YY', 1), ('NN', 0), ('YN', None), ('??', None)]:
            with self.subTest(votes=votes):
                self.assertEqual(targets('RR' + votes),
                                 dict(main=1, secondary=0, any_role=any_role))

    def test_secondary_needs_known_non_rpg_primary_and_agreement(self):
        for label in 'ASTPMND':
            for votes, expected in [('YY', 1), ('NN', 0), ('NY', None), ('Y?', None)]:
                with self.subTest(label=label, votes=votes):
                    self.assertEqual(targets(label * 2 + votes),
                                     dict(main=0, secondary=expected, any_role=expected))

    def test_presence_does_not_require_a_known_primary(self):
        for marks, expected in [('AS??', None), ('ASYY', 1), ('R?NN', 0), ('??YY', 1)]:
            with self.subTest(marks=marks):
                self.assertEqual(targets(marks), dict(main=None, secondary=None, any_role=expected))

    def test_reject_malformed_marks(self):
        for marks in [None, [], 'RRY', 'RRYY\n', 'RYNN', 'AAAY', 'aayy']:
            with self.subTest(marks=marks), self.assertRaises(ValueError):
                targets(marks)


class RoleScoreTests(TestCase):
    def test_threshold_ties_and_unknowns(self):
        rows = [(.8, 1), (.5, 1), (.5, 0), (.4, 1), (.1, 0), (.99, None)]
        result = binary(rows)
        self.assertEqual(result, binary(rows[::-1]))
        self.assertEqual((result['n'], result['unknown'], result['positives']), (5, 1, 3))
        self.assertEqual(tuple(result[k] for k in ('tp', 'fp', 'fn', 'tn')), (2, 1, 1, 1))
        self.assertEqual(result['precision'], 2 / 3)
        self.assertEqual(result['recall'], 2 / 3)
        self.assertAlmostEqual(result['average_precision'], (1 + 2 / 3 + 3 / 4) / 3)
        self.assertAlmostEqual(result['brier'], (.04 + .25 + .25 + .36 + .01) / 5)
        self.assertAlmostEqual(result['nll'], -log(.8 * .5 * .5 * .4 * .9) / 5)

    def test_empty_and_unknown(self):
        for rows in [[], [(.5, None)]]:
            self.assertEqual(binary(rows), dict(
                n=0, unknown=len(rows), positives=0, brier=None, nll=None,
                average_precision=None, tp=0, fp=0, fn=0, tn=0, precision=None, recall=None))

    def test_zero_denominators_and_extreme_probabilities(self):
        negative = binary([(1, 0)])
        self.assertIsNone(negative['average_precision'])
        self.assertIsNone(negative['recall'])
        self.assertEqual(negative['precision'], 0)
        positive = binary([(0, 1)])
        self.assertIsNone(positive['precision'])
        self.assertEqual(positive['recall'], 0)
        self.assertEqual(positive['average_precision'], 1)
        for result in (negative, positive):
            self.assertEqual(result['brier'], 1)
            self.assertAlmostEqual(result['nll'], -log(1e-15))
        self.assertEqual(binary([(1, 1), (0, 0)])['nll'], 0)

    def test_reject_invalid_forecasts_even_when_truth_unknown(self):
        for rows in [None, [None], [(1,)], [(0, 2)], [(.5, True)], [(1, '1')],
                     [(None, 1)], [(True, 0)], [(-.1, 1)],
                     [(1.1, None)], [(float('nan'), None)], [(float('inf'), 1)]]:
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                binary(rows)
