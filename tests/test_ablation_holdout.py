"""Frozen P3-8.9 sample, paired policy changes and reference sensitivity."""
import json
import unittest
from unittest.mock import patch

from research.scripts import benchmark_ablation as b


class AblationHoldout(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        older, newer, cls.rows, cls.meta = b.sample.prepare()
        cls.previous_ids = {r['appid'] for r in older + newer}

    def test_draw_coverage_and_paired_counts(self):
        result = b.benchmark()
        self.assertEqual(result['fixture_sha256'], 'b2d3b4734af3e7791deb659d19acff37e6af0a847ef67eb2d66d80afcf8ae106')
        self.assertEqual(result['excluded_ids'], 5202)
        self.assertEqual(result['primary'], 'guarded')
        self.assertTrue(self.previous_ids.isdisjoint(r['appid'] for r in self.rows))
        expected = {
            'narrative': ([36, 35, 3, 2, 30], [7, 7, 7, 7, 7, 7, 10, 8, 7, 8, 8], [3, 1, 0, 2, 0]),
            'combat': ([36, 35, 2, 0, 33], [13, 21, 21, 14, 18, 20, 19, 24, 22, 21, 22], [1, 1, 0, 0, 0]),
            'rpg': ([36, 28, 1, 0, 27], [11, 13, 12, 12, 12, 13, 13, 14, 12, 13, 12], [1, 0, 1, 0, 0]),
        }
        for group, (counts, hits, changes) in expected.items():
            g = result['groups'][group]
            self.assertEqual([g[k] for k in ('selected', 'available', 'insufficient', 'disagree', 'scored')], counts)
            self.assertEqual([g['policies'][k]['correct'] for k in b.POLICIES], hits)
            delta = g['policies']['guarded']['vs_full']
            self.assertEqual([delta[k] for k in ('assigned', 'improved', 'regressed', 'different_miss', 'unscored')],
                             changes)
            for policy in g['policies'].values():
                d = policy['vs_full']
                self.assertEqual(d['assigned'], d['improved'] + d['regressed'] + d['different_miss'] + d['unscored'])
                self.assertEqual(policy['correct'] - g['policies']['full']['correct'], d['improved'] - d['regressed'])

    def test_all_decisions_ignore_ids_and_references_and_preserve_previous_policy(self):
        for row in self.rows:
            aid = row['appid']
            original = b.explain(row)
            if row['state'] != 'available':
                self.assertEqual(original, {'appid': aid, 'state': row['state']})
                continue
            previous = b.sample.previous._explain(row)['choices']
            self.assertEqual(original['choices']['full'], previous['bilingual'])
            self.assertEqual(original['choices']['without_zh'], previous['english'])
            stripped = {k: row[k] for k in ('state', 'genres', 'hits', 'tags', 'roles', 'evidence')}
            self.assertEqual(b.explain(dict(stripped, appid=1)), dict(original, appid=1))

    def test_reference_change_reverses_the_primary_delta_on_identical_predictions(self):
        result = b.benchmark(locales=True)
        self.assertEqual(result['ratings_sha256'], '24185542c72240d5716464443c415d554ea4e58be268fcd4b8807889eff5ac64')
        groups = result['groups']
        self.assertEqual([(g['with_chinese'], g['paired'], len(g['different_references'])) for g in groups.values()],
                         [(33, 27, 1), (30, 26, 3), (27, 25, 3)])
        for lang, counts in (('en', [35, 36, 40]), ('zh', [37, 36, 42])):
            self.assertEqual([sum(g['correct'][k][lang] for g in groups.values())
                              for k in ('full', 'guarded', 'majority')], counts)
        self.assertIn(1786930, groups['combat']['different_references'])

    def test_reject_changed_tag_order_even_when_all_five_ids_match(self):
        data = json.loads(b.sample.FIXTURE.read_bytes())
        row = next(r for r in data['rows'] if r['appid'] == 3297630)
        before = b.explain(row)['choices']['guarded']
        row['tags'].reverse()
        self.assertNotEqual(b.explain(row)['choices']['guarded'], before)
        with patch.object(b.sample, 'FIXTURE') as source:
            source.read_bytes.return_value = json.dumps(data).encode()
            with self.assertRaises(ValueError):
                b.sample.prepare()

    def test_reject_changed_source_or_incomplete_ratings(self):
        data = json.loads(b.LOCALES.read_bytes())
        for invalid in (dict(data, source_sha256='0' * 64), dict(data, ratings=data['ratings'][1:]),
                        dict(data, ratings=data['ratings'] + data['ratings'][:1])):
            with patch.object(b, 'LOCALES') as source:
                source.read_bytes.return_value = json.dumps(invalid).encode()
                with self.assertRaises(ValueError):
                    b._locales(self.rows, self.meta)
