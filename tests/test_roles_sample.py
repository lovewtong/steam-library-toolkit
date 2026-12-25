"""Regression evidence for P3-8.7, kept separate from the four development examples."""
from copy import deepcopy
import json
from unittest.mock import patch
import unittest

from research.scripts import benchmark_roles as bench


class RolesSampleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data, cls.digest = bench.core.calibration._read(bench.FIXTURE)
        cls.report = bench.benchmark()

    def test_frozen_sample_and_source_boundaries(self):
        self.assertEqual(self.digest, '52fdf751d738c172fc1a7b5afce11259a91ec631f393ac8f8b4d5075a0380a25')
        self.assertEqual(self.report['fixture_sha256'], self.digest)
        self.assertEqual(self.report['excluded_ids'], 3818)
        ids = {r['appid'] for r in self.data['rows']}
        self.assertEqual(len(ids), 112)
        self.assertFalse(ids & bench._excluded())
        item = next(r for r in self.data['rows'] if r['appid'] == 1142740)
        self.assertIn('Design & Illustration', item['genres'])
        with self.assertRaises(ValueError):
            bench._verify_row(dict(item, genres=item['genres'] + ['unexpected free text']))

    def test_only_new_decision_is_unscored(self):
        self.assertEqual(self.report['primary'], 'roles')
        for group, sizes, scores, deltas in (
                ('narrative', [64, 64, 4, 9, 51, 40], [7, 19, 19, 19], [15, 13, 12, 0, 1]),
                ('combat', [48, 48, 4, 1, 43, 32], [19, 26, 26, 26], [8, 7, 7, 0, 0])):
            g = self.report['groups'][group]
            self.assertEqual([g[k] for k in ('selected', 'available', 'insufficient', 'disagree',
                                              'scored', 'agreed_secondary')], sizes)
            self.assertEqual([g['policies'][k]['correct'] for k in ('v2', 'corroborated', 'guard', 'roles')],
                             scores)
            policy = g['policies']['roles']
            self.assertEqual([policy['vs_v2'][k] for k in ('assigned', 'changed', 'improved', 'regressed',
                                                           'different_miss')], deltas)
            self.assertEqual(policy['vs_corroborated']['changed'], 0)
            self.assertIsNone(policy['vs_corroborated']['exact_p'])
            changed = [e for e in g['examples'] if 'roles' in e['vs_corroborated']]
            self.assertEqual([(e['appid'], e['reference']) for e in changed],
                             [(2073790, None)] if group == 'narrative' else [])

    def test_only_agreed_misses_are_in_diagnostics(self):
        for group, coverage, breakdown in (
                ('narrative', [52, 17, 15, 17], [32, 7, 17, 8, 31, 30, 17]),
                ('combat', [41, 2, 2, 0], [17, 3, 13, 1, 17, 17, 12])):
            g = self.report['groups'][group]
            self.assertEqual([g[k] for k in ('eligible', 'with_evidence', 'eligible_with_evidence',
                                              'with_in_group_cue')], coverage)
            counts = g['error_counts']
            self.assertEqual([counts[k] for k in ('total', 'outside_scope', 'eligible_without_cues',
                                                   'eligible_with_cues', 'retained_table', 'reference_in_top_five',
                                                   'no_description_or_cues')], breakdown)
            self.assertEqual(counts['total'], g['scored'] - g['policies']['roles']['correct'])
            self.assertEqual(len({m['appid'] for m in g['misses']}), counts['total'])
            for miss in g['misses']:
                self.assertTrue(miss['reference'])
                self.assertNotEqual(miss['reference'], miss['predicted'])

    def test_explanation_stable_when_labels_and_secondary_are_redacted(self):
        clean = deepcopy(self.data)
        for row in clean['rows']:
            row.update(labels=[None, None], secondary=[None, None])
        expected = bench.benchmark(explain=2073790)
        self.assertEqual(expected['choices']['reason'], 'puzzle_goal')
        self.assertFalse({'reference', 'labels', 'secondary'} & expected.keys())
        with patch.object(bench, '_excluded', return_value=bench._excluded()), \
                patch.object(bench.core.calibration, '_read', return_value=(clean, 'redacted')):
            self.assertEqual(bench.benchmark(explain=2073790), expected)
            redacted = bench.benchmark()
            for g in redacted['groups'].values():
                self.assertEqual((g['scored'], g['misses']), (0, []))
                self.assertIsNone(g['policies']['roles']['accuracy'])
            json.dumps(redacted, allow_nan=False)
