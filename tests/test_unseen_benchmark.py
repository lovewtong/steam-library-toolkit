"""A fixed synthetic challenge. Match counts measure the fixture, not a user library."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from steam_library_toolkit.classification.descriptions import RULE_VERSION
from steam_library_toolkit.classification.overrides import MAIN_TO_PRIMARY
from tools import benchmark_unseen as unseen


class UnseenBenchmark(unittest.TestCase):
    def test_unseen_gameplay_without_title_or_appid_rules(self):
        with patch('steam_library_toolkit.classification.overrides.load_overrides', side_effect=AssertionError), \
                patch('steam_library_toolkit.sources.store.get_response', side_effect=AssertionError), \
                patch.object(unseen, 'classify_run', wraps=unseen.classify_run) as classify, \
                patch.object(unseen, 'review_queue', wraps=unseen.review_queue) as review:
            policies = unseen.benchmark()['metrics']['policies']
        self.assertEqual([c.args[2].get('description_policy') for c in classify.call_args_list], [None, RULE_VERSION])
        for call in classify.call_args_list:
            rows, rules, _ = call.args
            self.assertEqual(rules, {})
            self.assertEqual([r['appid'] for r in rows], list(range(4000050000, 4000050040)))
            self.assertTrue(all(r['name'] == 'Anonymous' and 'label' not in r for r in rows))
        review.assert_called_once()
        self.assertEqual(review.call_args.kwargs['descriptions'], 'full')
        self.assertEqual(set(policies), {'table', 'candidate', 'applied'})
        table, candidate, applied = (policies[k] for k in ('table', 'candidate', 'applied'))
        self.assertEqual(candidate['decisions']['scored']['total'], 40)
        self.assertEqual({k: v['support'] for k, v in table['per_class'].items() if v['support']},
                         {k: 5 for k in MAIN_TO_PRIMARY if k != '其他'})

        # Floors permit future improvements. Reject gains that hide new automatic regressions.
        self.assertGreaterEqual(candidate['correct'], 22)
        self.assertGreaterEqual(applied['correct'], max(21, table['correct']))
        self.assertEqual(applied['changes']['regressed'], 0)

    def test_reject_appid_gameplay_evidence_even_when_primary_does_not_change(self):
        fact = {'tag': '卡牌', 'reason': 'fixture', 'reference': 'fixture'}
        with patch('steam_library_toolkit.classification.tables.gameplay_evidence', return_value=fact), \
                self.assertRaisesRegex(ValueError, 'AppID'):
            unseen.benchmark()

    def test_cli_reproducible_aggregate_only(self):
        with tempfile.TemporaryDirectory() as cwd:
            result = subprocess.run([sys.executable, '-B', unseen.__file__], cwd=cwd,
                                    capture_output=True, check=True, timeout=30)
            self.assertEqual(list(Path(cwd).iterdir()), [])
        self.assertEqual(result.stderr, b'')
        report = json.loads(result.stdout)
        self.assertEqual(report, unseen.benchmark())
        self.assertEqual(set(report), {'rule_version', 'fixture_sha256', 'metrics'})
        self.assertEqual(report['rule_version'], RULE_VERSION)
        # A changed challenge needs an explicit rebaseline, even if its scores still pass.
        self.assertEqual(report['fixture_sha256'],
                         'cbae9b3180c8fa527dd31220bbd667c688aed30e466aa0d6b282ff1e2c34f7e2')
        raw = (Path(__file__).parent / 'fixtures' / 'classification-unseen.json').read_bytes()
        output = json.dumps(report, ensure_ascii=False)
        self.assertNotIn('appid', output.lower())
        self.assertNotIn('Anonymous', output)
        self.assertNotIn('40000500', output)
        for item in json.loads(raw):
            self.assertNotIn(item['short'], output)
            self.assertNotIn(item['long'], output)
