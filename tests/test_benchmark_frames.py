"""Contract checks for the frozen exploratory panels and their scoring boundary."""
import unittest
from unittest.mock import patch

from research.scripts import benchmark_frames as bench


class FrameBenchmark(unittest.TestCase):
    def test_independent_samples_and_no_adoption(self):
        data = bench.samples()
        ids = [{r['id'] for r in data[k]} for k in bench.PANEL]
        self.assertFalse(ids[0] & ids[1])
        self.assertEqual(list(map(len, ids)), [298, 72])
        result = bench.report(draws=30)
        self.assertEqual(result['archive']['mixed']['total'], 380)
        self.assertEqual(result['archive']['mixed']['unresolved'], 23)
        self.assertEqual(result['probe']['mixed']['total'], 72)
        self.assertEqual(result['contrasts']['frames']['total'], 48)
        self.assertEqual(result['reference'], 'paired_ai_readings')
        self.assertIsNone(result['human_calibration'])
        self.assertFalse(result['production_enabled'])

    def test_result_trial_counts_false_result_on_a_goal(self):
        row = dict(id=1, size=9, lang='en', conditions=['N'], frames=['R', [0, 2], [3, 5]],
                   expanded=['G', [0, 2], [3, 5]], labels=[['G', [0, 2], [3, 5]]] * 2)
        scored = bench._outcome(row)
        self.assertEqual(scored['truth'], 'N')
        counts = bench.metrics.summarize([scored], bench.OUTCOMES)['methods']['frames']
        self.assertEqual(counts['false_on_negative'], 1)
        self.assertEqual(counts['hits'], 0)
        row['labels'] = [row['labels'][0], ['N']]
        self.assertIsNone(bench._outcome(row)['truth'])

    def test_reject_unbound_missing_and_duplicate_votes(self):
        real = bench._load
        for transform in (lambda r: r.update(parent='changed'), lambda r: r['rows'].pop(),
                          lambda r: r['rows'].append(r['rows'][0])):
            def load(name):
                value = real(name)
                if name == 'readings':
                    transform(value)
                return value
            with patch.object(bench, '_load', side_effect=load), self.assertRaises(ValueError):
                bench.samples()

    def test_pinned_fixtures_are_checked_before_reading(self):
        with patch.dict(bench.PINS, predictions='modified'), self.assertRaises(ValueError):
            bench.samples()

    def test_reserved_result_sample_is_separate(self):
        data = bench.report(draws=15)
        reserve = data['reserve']
        self.assertEqual(reserve['total'], 100)
        self.assertEqual(reserve['languages']['en']['total'], 50)
        self.assertEqual(reserve['languages']['zh']['total'], 50)
        self.assertEqual(set(reserve['methods']), {'conditions', 'frames', 'open_predicates'})
        self.assertEqual(sum(reserve['reference_counts'].values()) + reserve['unresolved'], 100)
        self.assertIn('non_result', reserve['counts'])
        self.assertNotIn('N', reserve['counts'])
        self.assertFalse(all(reserve['result_checks'].values()))
