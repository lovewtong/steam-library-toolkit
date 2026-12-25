"""Real replay and previous counterexamples. Never use AppIDs as features."""
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

from research.scripts import benchmark_overlap as b, overlap_language


class OverlapHoldoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows, cls.meta = b.sample.read()

    def test_frozen_coverage_and_primary_and_secondary_counts(self):
        report = b.benchmark()
        self.assertEqual(report['fixture_sha256'], '55f69bc3bbdd7e05e99332f56ef1c4d9e9f75deea157c40da706c440bf7d1959')
        self.assertEqual(report['excluded_ids'], 8666)
        self.assertTrue(b.sample.excluded().isdisjoint(row['appid'] for row in self.rows))
        expected = {
            'platform': ([24, 24, 1, 2, 21], [14, 14, 15, 15, 14, 14], [14, 1, 1, 0, 1, 0, 0, 0]),
            'arpg': ([24, 24, 0, 2, 22], [13, 13, 13, 13, 14, 13], [17, 3, 3, 3, 0, 1, 1, 2]),
            'shooter': ([24, 24, 1, 0, 23], [10, 10, 14, 14, 10, 10], [13, 7, 7, 2, 5, 1, 0, 5]),
        }
        for name, (coverage, scores, secondary) in expected.items():
            g = report['groups'][name]
            self.assertEqual([g[k] for k in ('selected', 'available', 'low', 'disagree', 'scored')], coverage)
            self.assertEqual([g['policies'][k]['correct'] for k in b.POLICIES], scores)
            self.assertEqual([g['secondary'][k] for k in ('references', 'suggestions', 'primary_scored', 'scored',
                                                          'unscored', 'matches', 'both_correct', 'actually_primary')],
                             secondary)
            self.assertEqual(g['policies']['cautious']['vs_objective']['assigned'], 0)
            for policy in g['policies'].values():
                for base in ('full', 'objective', 'combined'):
                    delta = policy['vs_' + base]
                    self.assertEqual(delta['assigned'], delta['changed'] + delta['unscored'])
                    self.assertEqual(policy['correct'] - g['policies'][base]['correct'],
                                     delta['improved'] - delta['regressed'])

    def test_prior_and_current_games_receive_no_identity_or_reference_features(self):
        for row in self.rows + b.prior.development()[0] + b.prior.sample.read()[0]:
            if row['state'] != 'available':
                continue
            decision = b.explain(row)
            fields = {k: row[k] for k in ('state', 'genres', 'tags', 'roles', 'hits', 'evidence', 'puzzle')}
            self.assertEqual(b.explain(dict(fields, appid=1)), dict(decision, appid=1))
            old = b.prior.explain(row)['choices']
            self.assertEqual({k: decision['choices'][k] for k in b.prior.POLICIES}, old)
            self.assertNotEqual(decision['choices']['cautious'], decision['secondary'])

    def test_old_platform_examples_and_new_inversions(self):
        old = {r['appid']: r for r in b.prior.sample.read()[0]}
        for aid in (3044100, 2834320, 1607670):
            d = b.explain(old[aid])
            self.assertEqual(old[aid]['labels'], [d['choices']['cautious']] * 2)
            self.assertEqual(old[aid]['secondary'], [d['secondary']] * 2)
        # Retain counterexamples in which the suggested secondary is the real primary.
        fresh = {r['appid']: r for r in self.rows}
        for aid in (1814870, 3874160, 3649130):
            d = b.explain(fresh[aid])
            self.assertEqual(fresh[aid]['labels'], [d['secondary']] * 2)
            self.assertEqual(fresh[aid]['secondary'], [d['choices']['cautious']] * 2)
        shooter = b.benchmark()['groups']['shooter']['policies']['cautious']['vs_combined']
        self.assertEqual([shooter[k] for k in ('improved', 'regressed', 'different_miss')], [1, 5, 2])

    def test_rating_and_language_supplements_are_bound_to_the_exact_source(self):
        locales = b.benchmark(locales=True)
        self.assertEqual(locales['ratings_sha256'], 'd3c1afbf5a310bd07de635053984bb821a418bca0ea3c75e12b78ec0daddcde3')
        self.assertEqual([(v['with_chinese'], v['paired'], v['different_references'])
                          for v in locales['groups'].values()], [(7, 5, []), (10, 9, [1413660]), (5, 4, [])])
        audit = overlap_language.report()
        self.assertEqual(audit['supplement_sha256'], '425dbc9d2b5f6a7d249d89139cf4285c2e2bfb4c8e565a91fc9b68cf8d27f727')
        self.assertEqual(audit['totals'], {'supported': 71, 'short': 1})
        for obj, path, key, check in ((b, 'LOCALES', 'ratings', lambda: b.benchmark(locales=True)),
                                      (overlap_language, 'SUPPLEMENT', 'counts', overlap_language.report)):
            data = json.loads(getattr(obj, path).read_bytes())
            for invalid in (dict(data, source_sha256='0' * 64), {**data, key: data[key][1:]}):
                with patch.object(obj, path) as source, self.assertRaises(ValueError):
                    source.read_bytes.return_value = json.dumps(invalid).encode()
                    check()

    def test_secondary_as_primary_is_distinct_from_a_full_inversion(self):
        groups = b.benchmark()['groups'].values()
        self.assertEqual(sum(g['secondary']['actually_primary'] for g in groups), 7)
        self.assertEqual(sum(g['secondary']['reversed_pairs'] for g in groups), 3)
        for key, expected in [('cautious', [29, 18, 14]), ('combined', [24, 17, 15]), ('collapsed', [28, 17, 13])]:
            totals = [sum(g['policies'][key]['primary_misses'][field] for g in groups)
                      for field in ('total', 'with_secondary', 'matched_secondary')]
            self.assertEqual(totals, expected)

    def test_cli_matches_api(self):
        root = Path(__file__).resolve().parents[1]
        for args, expected in [([], b.benchmark()), (['--summary'], b.benchmark(summary=True)),
                               (['--locales'], b.benchmark(locales=True)),
                               (['--explain', '3044100'], b.benchmark(appid=3044100))]:
            raw = subprocess.check_output([sys.executable, '-B', 'research/scripts/benchmark_overlap.py', *args], cwd=root)
            self.assertEqual(json.loads(raw), expected)
        raw = subprocess.check_output([sys.executable, '-B', 'research/scripts/overlap_language.py'], cwd=root)
        self.assertEqual(json.loads(raw), overlap_language.report())
