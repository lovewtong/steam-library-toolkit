"""Fresh public records, policy isolation and locale pairing for P3-8.10."""
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

from research.scripts import benchmark_puzzle as b


class PuzzleHoldout(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows, cls.meta = b.sample.read()

    def test_real_cli_routes_every_view_to_the_matching_replay(self):
        root = Path(__file__).resolve().parents[1]
        for flags, options in (([], {}), (['--summary'], {'summary': True}),
                               (['--explain', '2653790'], {'appid': 2653790}),
                               (['--locales'], {'locales': True})):
            with self.subTest(flags=flags):
                raw = subprocess.check_output([sys.executable, '-B', 'research/scripts/benchmark_puzzle.py', *flags], cwd=root)
                self.assertEqual(json.loads(raw), b.benchmark(**options))

    def test_draw_and_all_frozen_predictions(self):
        report = b.benchmark()
        self.assertEqual(report['fixture_sha256'], '06ef0731c080fec5e3114648a426953634b1ff58d0f5a9e5778f94e587c3111e')
        self.assertEqual(report['excluded_ids'], 6053)
        self.assertEqual(report['primary'], {'narrative': 'objective', 'majority': 'majority'})
        self.assertFalse({row['appid'] for row in self.rows} & b.sample.excluded())
        expected = {
            'narrative': ([48, 46, 2, 0, 44], [21, 23, 22, 24], [2, 2, 0, 0, 0]),
            'majority': ([48, 47, 3, 0, 44], [32, 32, 30, 30], [6, 2, 4, 0, 0]),
        }
        for name, (coverage, hits, delta) in expected.items():
            g = report['groups'][name]
            self.assertEqual([g[k] for k in ('selected', 'available', 'low', 'disagree', 'scored')], coverage)
            self.assertEqual([g['policies'][k]['correct'] for k in b.POLICIES], hits)
            change = g['policies'][b.PRIMARY[name]]['vs_full']
            self.assertEqual([change[k] for k in ('assigned', 'improved', 'regressed',
                                                  'different_miss', 'unscored')], delta)
            for policy in g['policies'].values():
                d = policy['vs_full']
                self.assertEqual(d['assigned'], d['improved'] + d['regressed'] + d['different_miss'] + d['unscored'])
                self.assertEqual(policy['correct'] - hits[0], d['improved'] - d['regressed'])

    def test_predictions_independent_of_sampling_and_references(self):
        for row in self.rows:
            decision = b.explain(row)
            if row['state'] != 'available':
                self.assertEqual(decision, {'state': row['state'], 'appid': row['appid']})
                continue
            old = b.sample.previous.explain(row)
            for k in ('full', 'majority'):
                self.assertEqual(old['choices'][k], decision['choices'][k])
            inputs = {k: row[k] for k in ('state', 'genres', 'tags', 'roles', 'hits', 'evidence', 'puzzle')}
            self.assertEqual(b.explain(dict(inputs, appid=1)), dict(decision, appid=1))

    def test_interface_language_sensitivity_on_the_same_frozen_draw(self):
        # The English store interface returned Czech for one long description.
        # This post-hoc diagnostic must not change the draw or original scores.
        group = [r for r in self.rows if r['group'] == 'narrative']
        filtered = b.evaluate([r for r in group if r['appid'] != 4971930])
        self.assertEqual(filtered['scored'], 43)
        self.assertEqual([filtered['policies'][k]['correct'] for k in b.POLICIES], [20, 22, 21, 23])
        self.assertEqual(b.evaluate(group)['scored'], 44)

    def test_prior_curated_example_is_not_an_independent_success(self):
        # Rollerdrome had a manual review outside the prior search windows.
        group = [r for r in self.rows if r['group'] == 'majority' and r['appid'] != 1294420]
        filtered = b.evaluate(group)
        self.assertEqual(filtered['scored'], 43)
        self.assertEqual([filtered['policies'][k]['correct'] for k in b.POLICIES], [31, 31, 29, 29])
        ratings = {i: [a, c] for i, a, c in json.loads(b.LOCALES.read_bytes())['ratings']}
        paired = b.evaluate(group, ratings=ratings)
        self.assertEqual(paired['paired'], 19)
        for lang, correct in [('en', 14), ('zh', 12)]:
            self.assertEqual([paired[lang][k]['correct'] for k in b.POLICIES], [correct] * 4)

    def test_platformer_counterexamples_are_secondary_hits_only(self):
        for aid in (3044100, 2834320, 1607670):
            row = next(r for r in self.rows if r['appid'] == aid)
            self.assertTrue({5537, 1664} <= set(row['tags']))
            decision = b.explain(row)
            self.assertEqual(decision['baseline_reason'], 'no_evidence')
            self.assertEqual(row['labels'], [decision['choices']['full']] * 2)
            self.assertEqual(row['secondary'], [decision['choices']['majority']] * 2)
            self.assertNotEqual(decision['choices']['full'], decision['choices']['majority'])

    def test_common_titles_and_source_binding(self):
        check = b.benchmark(locales=True)
        self.assertEqual(check['ratings_sha256'], 'dadc39b3cc55a5b7d050ce13ad50e4d4ecc6e44453a5257bb148a7b72c0355c1')
        for name, expected in {
                'narrative': [10, 9, 0, 3, 5, 4, 6, 3, 5, 4, 6],
                'majority': [22, 20, 2, 15, 15, 15, 15, 13, 13, 13, 13]}.items():
            g = check['groups'][name]
            self.assertEqual([g['with_chinese'], g['paired'], len(g['different_references']),
                              *[g[lang][k]['correct'] for lang in ('en', 'zh') for k in b.POLICIES]], expected)
        data = json.loads(b.LOCALES.read_bytes())
        for invalid in (dict(data, source_sha256='0' * 64), dict(data, ratings=data['ratings'][:-1]),
                        dict(data, ratings=data['ratings'] + data['ratings'][:1])):
            with patch.object(b, 'LOCALES') as path, self.assertRaises(ValueError):
                path.read_bytes.return_value = json.dumps(invalid).encode()
                b.benchmark(locales=True)
