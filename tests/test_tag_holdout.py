"""Behavior and baseline checks for the first independent Steam tag sample."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from research.scripts import benchmark_tag_holdout as holdout


class TagHoldoutTests(unittest.TestCase):
    def test_frozen_public_sample_and_paired_counts(self):
        with patch('steam_library_toolkit.classification.overrides.load_overrides', side_effect=AssertionError), \
                patch('steam_library_toolkit.sources.store.get_response', side_effect=AssertionError):
            result = holdout.benchmark()
        self.assertEqual(result['fixture_sha256'], '860af85f9f235d7754cc0edc7898b29dbcaa6811a15251b0427305cad16d351c')
        self.assertEqual(result['versions'], ['description-v3', 'tag-preview-v1'])
        self.assertEqual([result[k] for k in ('selected', 'unavailable', 'available', 'insufficient',
                                              'disagree', 'scored')], [96, 2, 94, 16, 2, 76])
        self.assertEqual(result['tags5_vs_tags3'], {
            'changed': 4, 'improved': 2, 'regressed': 1, 'different_miss': 1, 'net': 1, 'exact_p': 1.0})
        self.assertEqual(result['combined5_vs_combined3']['net'], 0)
        self.assertEqual(result['combined5_vs_description']['regressed'], 8)
        policies = result['policies']
        expected = {'table': 27, 'description': 41, 'tags3': 42, 'tags5': 43, 'combined3': 44, 'combined5': 44}
        self.assertEqual({k: p['correct'] for k, p in policies.items()}, expected)
        for policy in policies.values():
            self.assertEqual((policy['assigned'], policy['scored']), (94, 76))
            self.assertEqual(sum(v['support'] for v in policy['per_class'].values()), 76)

    def test_rank_before_matching_and_no_identity_or_labels_in_predictor(self):
        rows = [{'window': 0, 'appid': 1, 'state': 'available', 'genres': ['Action'],
                 'tags': [19, 21, 492, 1774, 1663], 'hits': [], 'labels': ['射击', '射击']}]
        with patch.object(holdout, '_predictions', wraps=holdout._predictions) as predict:
            result = holdout.evaluate(rows)
            alternative = deepcopy(rows)
            alternative[0].update(appid=999, labels=['动作/冒险', '动作/冒险'])
            flipped = holdout.evaluate(alternative)
        self.assertEqual(predict.call_args_list[0], predict.call_args_list[1])
        self.assertEqual(predict.call_args.args, (['Action'], [19, 21, 492, 1774, 1663], []))
        self.assertEqual(result['tags5_vs_tags3']['improved'], 1)
        self.assertEqual(flipped['tags5_vs_tags3']['regressed'], 1)
        self.assertEqual(result['policies']['tags3']['decisions']['scored']['abstained'], 1)

    def test_low_confidence_and_disagreement_never_become_correct_guesses(self):
        row = {'window': 0, 'appid': 1, 'state': 'available', 'genres': ['Adventure'],
               'tags': [19, 21, 492, 1774, 1663], 'hits': [], 'labels': [None, '射击']}
        result = holdout.evaluate([row, dict(row, appid=2, labels=['射击', 'RPG']),
                                   {'window': 0, 'appid': 3, 'state': 'too_few_tags'}])
        self.assertEqual((result['scored'], result['insufficient'], result['disagree']), (0, 1, 1))
        self.assertEqual(result['policies']['tags5']['changes']['assigned'], 2)
        self.assertIsNone(result['policies']['tags5']['accuracy'])
        self.assertIsNone(result['tags5_vs_tags3']['exact_p'])

    def test_rejects_ambiguous_identity_rank_or_evidence(self):
        good = {'window': 0, 'appid': 1, 'state': 'available', 'genres': ['Action'],
                'tags': [19, 21, 492, 1774, 1663], 'hits': [], 'labels': ['射击', '射击']}
        for bad in (dict(good, appid=True), dict(good, labels=['bogus', None]), dict(good, title='title'),
                    dict(good, genres=['unverified free text']),
                    dict(good, tags=[19, 21, 1, 2, 2]), dict(good, tags=[1, 2, 3, 4]),
                    dict(good, hits=[{'field': 'short_description', 'category': '策略', 'term': 'shooter'}])):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                holdout.evaluate([bad])
        with self.assertRaises(ValueError):
            holdout.evaluate([good, good])
        with self.assertRaises(ValueError):
            holdout.evaluate([good, {'window': 0, 'appid': 1, 'state': 'too_few_tags'}])

    def test_selection_precedes_availability_and_ignores_input_order(self):
        data = json.loads(holdout.FIXTURE.read_bytes())
        prior = json.loads((holdout.SHARED_FIXTURES / 'classification-store-tags.json').read_bytes())
        selected = holdout.draw({k: ids[::-1] for k, ids in data['windows'].items()}, {r['appid'] for r in prior})
        self.assertEqual(selected, [(r['window'], r['appid']) for r in data['rows']])
        self.assertEqual(len(set(i for _, i in selected)), 96)
        self.assertEqual(sum(row['state'] == 'too_few_tags' for row in data['rows']), 2)

    def test_exact_paired_test_and_symmetry(self):
        self.assertIsNone(holdout.exact_paired_p(0, 0))
        self.assertEqual(holdout.exact_paired_p(4, 4), 1.0)
        self.assertEqual(holdout.exact_paired_p(0, 6), 2 / 64)
        self.assertEqual(holdout.exact_paired_p(7, 1), holdout.exact_paired_p(1, 7))
        self.assertEqual(holdout.exact_paired_p(7, 1), 18 / 256)

    def test_cli_offline_aggregate_from_an_unrelated_directory(self):
        with tempfile.TemporaryDirectory() as cwd:
            result = subprocess.run([sys.executable, '-B', holdout.__file__, '--summary'],
                                    cwd=cwd, capture_output=True, check=True, timeout=30)
            self.assertEqual(list(Path(cwd).iterdir()), [])
        self.assertEqual(result.stderr, b'')
        report = json.loads(result.stdout)
        self.assertEqual(report['policies']['combined5']['correct'], 44)
        for key in ('appid', 'genres', 'confusion', 'per_class', 'labels', 'hits', 'windows'):
            self.assertNotIn(f'"{key}"', result.stdout.decode('utf-8'))
