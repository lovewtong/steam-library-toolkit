"""Synthetic checks for calibration scores and selective error rates."""
import json
import math
from unittest import TestCase

from research.scripts.confidence_metrics import calibration, wilson


def forecast(**values):
    # Reverse insertion order to detect accidental reliance on dict order.
    return dict.fromkeys('DNMPTRSA', 0.0) | values


class CalibrationTests(TestCase):
    def test_multiclass_losses_and_weighted_top_label_ece(self):
        result = calibration([
            (forecast(A=.6, S=.4), 'A'),
            (forecast(A=.65, S=.35), 'S'),
            (forecast(A=.25, S=.25, R=.25, T=.25), 'A'),
        ])
        self.assertEqual((result['n'], result['hits']), (3, 2))
        self.assertAlmostEqual(result['brier'], (.32 + .845 + .75) / 3)
        self.assertAlmostEqual(result['nll'], -math.log(.6 * .35 * .25) / 3)
        self.assertEqual(result['bins'][6], dict(n=2, confidence=.625, accuracy=.5))
        self.assertEqual(result['bins'][2], dict(n=1, confidence=.25, accuracy=1))
        self.assertAlmostEqual(result['ece'], (2 * .125 + .75) / 3)

    def test_tie_order(self):
        labels = 'ASRTPMND'
        for first, second in zip(labels, labels[1:]):
            with self.subTest(first=first, second=second):
                probabilities = forecast(**{first: .5, second: .5})
                self.assertEqual(calibration([(probabilities, first)])['hits'], 1)
                self.assertEqual(calibration([(probabilities, second)])['hits'], 0)

    def test_exact_one_and_zero_truth_probability(self):
        perfect = calibration([(forecast(D=1), 'D')])
        for field in ('brier', 'ece', 'nll'):
            self.assertEqual(perfect[field], 0)
        wrong = calibration([(forecast(D=1), 'M')])
        self.assertEqual(wrong['brier'], 2)
        self.assertEqual(wrong['ece'], 1)
        self.assertAlmostEqual(wrong['nll'], -math.log(1e-15))
        self.assertEqual(wrong['bins'][9], dict(n=1, confidence=1, accuracy=0))
        self.assertEqual(wrong['risk_curve'][-1],
                         dict(threshold=1, accepted=1, coverage=1, hits=0, risk=1))
        json.dumps(wrong, allow_nan=False)

    def test_inclusive_thresholds_and_bin_boundaries(self):
        below = math.nextafter(.9, 0)
        result = calibration([
            (forecast(P=.95, N=.05), 'P'),
            (forecast(P=.9, N=.1), 'N'),
            (forecast(P=below, N=1 - below), 'P'),
        ])
        self.assertEqual([b['n'] for b in result['bins']], [0] * 8 + [1, 2])
        points = result['risk_curve']
        self.assertEqual([p['threshold'] for p in points],
                         [0, .3, .4, .5, .6, .7, .8, .9, .95, 1])
        for point in points[:7]:
            self.assertEqual((point['accepted'], point['hits'], point['risk'], point['coverage']),
                             (3, 2, 1 / 3, 1))
        self.assertEqual(points[7], dict(threshold=.9, accepted=2, hits=1, risk=.5, coverage=2 / 3))
        self.assertEqual(points[8], dict(threshold=.95, accepted=1, hits=1, risk=0, coverage=1 / 3))
        self.assertEqual(points[9], dict(threshold=1, accepted=0, hits=0, risk=None, coverage=0))

    def test_empty_cohort(self):
        result = calibration([])
        self.assertEqual((result['n'], result['hits']), (0, 0))
        for field in ('brier', 'nll', 'ece'):
            self.assertIsNone(result[field])
        self.assertEqual(result['bins'], [dict(n=0, confidence=None, accuracy=None)] * 10)
        for point in result['risk_curve']:
            self.assertEqual((point['accepted'], point['hits']), (0, 0))
            self.assertIsNone(point['coverage'])
            self.assertIsNone(point['risk'])
        json.dumps(result, allow_nan=False)

    def test_invalid_rows_fail_instead_of_changing_the_cohort(self):
        valid = forecast(A=1)
        missing = valid.copy()
        del missing['D']
        invalid = [
            None, (), (valid,), (valid, 'A', 'S'), (None, 'A'), (missing, 'A'),
            (forecast(A=1, X=0), 'A'), (forecast(A=.9), 'A'), (forecast(A=.6, S=.6), 'S'),
            (forecast(A=1.1, S=-.1), 'A'), (valid, 'X'), (valid, 'AS'), (valid, None),
        ]
        for value in (None, '1', True, math.nan, math.inf, -math.inf):
            invalid.append((forecast(A=value), 'A'))
        for row in invalid:
            with self.subTest(row=row), self.assertRaises(ValueError):
                calibration([(valid, 'A'), row])
        with self.assertRaises(ValueError):
            calibration(None)


class WilsonTests(TestCase):
    def test_two_sided_interval(self):
        low, high = wilson(1, 10)
        self.assertAlmostEqual(low, .0178762131)
        self.assertAlmostEqual(high, .4041500268)

    def test_endpoint_counts_and_empty_sample(self):
        self.assertIsNone(wilson(0, 0))
        self.assertEqual(wilson(0, 10)[0], 0)
        self.assertAlmostEqual(wilson(0, 10)[1], .2775327999)
        self.assertAlmostEqual(wilson(10, 10)[0], .7224672001)
        self.assertEqual(wilson(10, 10)[1], 1)

    def test_invalid_counts(self):
        for errors, n in ((0, -1), (-1, 2), (1, 0), (3, 2), (True, 1), (0, False), (1.0, 2), (0, math.inf)):
            with self.subTest(errors=errors, n=n), self.assertRaises(ValueError):
                wilson(errors, n)
