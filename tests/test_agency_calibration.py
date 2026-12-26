"""Offline operability rates, uncertainty and leave-one-game-out diagnostics."""
import json
from pathlib import Path
import subprocess
import sys
import unittest

from research.scripts import agency_calibration as calibration


class AgencyCalibration(unittest.TestCase):
    def test_pinned_revised_probes(self):
        model = calibration.build()
        self.assertEqual((model['probes'], model['known'], model['unresolved']), (133, 115, 18))
        self.assertFalse(model['human_verified'] or model['production_enabled'] or model['independent_evaluation'])
        for status, yes, no, unknown, errors in (
                ('play', 25, 13, 9, 13), ('review', 6, 34, 6, None), ('block', 11, 26, 3, 11)):
            g = model['groups'][status]
            self.assertEqual((g['yes'], g['no'], g['unresolved'], g['decision_errors']), (yes, no, unknown, errors))
            self.assertEqual(g['decision_risk'], None if errors is None else errors / (yes + no))
            self.assertEqual(g['support'], yes + no)
            self.assertEqual(g['probability'], (yes + 1) / (yes + no + 2))
            self.assertFalse(g['accepted'])
            self.assertEqual(calibration.apply(model, status),
                             {k: g[k] for k in ('probability', 'support', 'lower', 'accepted')})
        self.assertAlmostEqual(model['groups']['play']['lower'], 0.4989210355)
        self.assertEqual(model['loo']['games'], 115)
        self.assertAlmostEqual(model['loo']['brier'], 0.1957299004)
        self.assertAlmostEqual(model['loo']['global_brier'], 0.2358534095)

    def test_leave_out_from_both_estimates_even_if_actor_disagrees(self):
        probes = [(('P', 'Y'), [('P', 'Y'), ('O', 'Y')]),
                  (('P', 'Y'), [('P', 'N'), ('P', 'N')]),
                  (('?', '?'), [('?', 'Y'), ('?', 'Y')]),
                  (('W', 'N'), [('W', '?'), ('W', '?')]),
                  (('W', 'N'), [('W', 'N'), ('W', 'Y')])]
        model = calibration._fit(probes)
        self.assertEqual(model['unresolved'], 2)
        self.assertEqual(model['loo']['games'], 3)
        # The singleton review has no peers, so its held-out Laplace estimate is 1/2.
        self.assertAlmostEqual(model['loo']['brier'], ((1/3 - 1)**2 + (2/3)**2 + (1/2 - 1)**2) / 3)
        self.assertAlmostEqual(model['loo']['global_brier'], (2 * (1/2 - 1)**2 + (3/4)**2) / 3)
        self.assertEqual(calibration.apply(model, 'block'),
                         dict(probability=None, support=0, lower=0.0, accepted=False))
        self.assertIsNone(calibration._fit(probes[-2:])['loo']['brier'])

    def test_gate_uses_unsmoothed_wilson_lower_and_only_allows_play(self):
        for count in (14, 15, 16):
            model = calibration._fit([(('P', code), [('P', 'Y'), ('P', 'Y')])
                                      for code in ('Y', '?', 'N') for _ in range(count)])
            for status in ('play', 'review', 'block'):
                result = calibration.apply(model, status)
                self.assertEqual(result['accepted'], status == 'play' and count == 16)
                self.assertAlmostEqual(result['lower'], count / (count + 3.8414588207))

    def test_import_is_lazy_and_cli_uses_only_pinned_evidence(self):
        script = Path(calibration.__file__).resolve()
        lazy = 'import sys, agency_calibration as c; assert "benchmark_action_agency" not in sys.modules'
        subprocess.run([sys.executable, '-B', '-c', lazy], cwd=script.parent, check=True)
        result = subprocess.run([sys.executable, '-B', script], cwd=script.parent, check=True, capture_output=True)
        self.assertEqual(json.loads(result.stdout), calibration.build())
        rejected = subprocess.run([sys.executable, '-B', script, '--input', 'untrusted.json'], capture_output=True)
        self.assertEqual(rejected.returncode, 2)
