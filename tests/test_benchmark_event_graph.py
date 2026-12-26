"""Recompute the full-set comparison using only public offset evidence."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from research.scripts import benchmark_event_graph as bench
from research.scripts import edge_models, edge_review


class EventGraphBenchmark(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = bench.run()

    def test_primary_results_and_independent_game_counts(self):
        r = self.report
        self.assertEqual((r['checked_exclusions'], r['planned_exclusions']), (2208, 2220))
        self.assertFalse(r['production_enabled'] or r['human_verified'] or r['archive_verified'])
        for name, total, games, known, ref, challenger, score in [
            ('panel', 92, 51, 84, 38, 'graph', (3, 7, 35)),
            ('replication', 108, 108, 96, 47, 'chains', (5, 3, 42)),
            ('transfer', 67, 67, 56, 49, 'pairs_jieba', (21, 29, 28)),
        ]:
            batch = r['batches'][name]
            edges = batch['edges']
            self.assertEqual((edges['total'], batch['games'], edges['known']), (total, games, known))
            z = edges['methods'][challenger]
            self.assertEqual((batch['challenger'], z['support']), (challenger, ref))
            self.assertEqual((z['tp'], z['fp'], z['fn']), score)
            self.assertEqual((edges['paired']['draws'], edges['paired']['seed']), (5000, 332))
        self.assertEqual(r['development']['methods']['graph']['hits'], 37)
        self.assertEqual(r['contrasts']['graph']['complete'], 2)
        self.assertEqual(json.loads(json.dumps(r, allow_nan=False)), r)

    def test_missing_verbs_vs_failure_to_link_them(self):
        batch = self.report['batches']['transfer']
        edges = batch['edges']
        self.assertEqual(batch['endpoint_coverage']['jieba'], {
            '0': dict(reference=3, hits=0), '1': dict(reference=12, hits=1), '2': dict(reference=34, hits=20)})
        self.assertAlmostEqual(edges['paired']['methods']['pairs_jieba']['delta'], 42/99 - 12/59)
        self.assertEqual(edges['methods']['consensus']['tp'], 13)
        for m in edge_models.MODELS:
            self.assertLessEqual(edges['methods'][m]['predicted'], edges['methods']['graph']['predicted'])

    def test_replay_rejects_unrelated_material_and_mutated_positions(self):
        protocol = bench._protocol()
        deck = bench._load('contrasts', protocol)
        rows = [dict(lang='zh', text=t) for _, t, _, _ in bench._sentences(deck)]
        self.assertEqual(bench.replay(rows)['matched'], 108)
        with self.assertRaises(ValueError):
            bench.replay(list(reversed(rows)))
        _, text, _, packed = next(bench._sentences(deck))
        packed[0][0] = [[0, len(text)+1]]
        with self.assertRaises(ValueError):
            bench._predictions(len(text), packed)
        with self.assertRaises(ValueError):
            bench._read('protocol', '0'*64)
        with self.assertRaises(ValueError):
            bench.run([], draws=10)

    def test_private_comparison_requires_two_answers_and_does_not_echo(self):
        data = [dict(lang='zh', text='你先收集木材，再用木材建造木屋。')]
        panels = edge_review.panels(data)
        a, b = [dict(p['deck'], rows=[dict(index=0, pick=[2, 4], edges=[[2, 4, 'R', 11, 13]])])
                for p in panels.values()]
        report = bench.compare(data, a)
        self.assertEqual(report['scores']['edges']['single'], 1)
        self.assertIsNone(report['scores']['edges']['methods']['basic']['recall'])
        self.assertNotIn('paired', report['scores']['pick'])
        self.assertNotIn('木材', str(report))
        self.assertFalse(report['independence_verified'])
        with TemporaryDirectory() as folder:
            path = Path(folder)/'review.html'
            both = bench.compare(data, a, b, html=path)
            self.assertEqual(both['scores']['edges']['known'], 1)
            self.assertEqual(both['scores']['edges']['methods']['chains']['tp'], 1)
            original = path.read_bytes()
            with self.assertRaises(FileExistsError):
                bench.compare(data, html=path)
            self.assertEqual(path.read_bytes(), original)
            with self.assertRaises(ValueError):
                bench.compare(data, a, b, method='pairs_jieba')

    def test_cli_rejects_unbound_options_and_null_answers(self):
        for options in (['--method', 'chains'], ['--input', 'x', '--a', 'a'], ['--xnli', 'path']):
            with (patch.object(sys, 'argv', ['audit', *options]), patch.object(bench.review, 'read', return_value=None),
                  redirect_stderr(StringIO()), redirect_stdout(StringIO()) as output, self.assertRaises(SystemExit)):
                bench.main()
            self.assertEqual(output.getvalue(), '')

    def test_fronted_sequence_uses_text_order_for_pick_and_time_order_for_link(self):
        rows = bench._sentences(bench._load('contrasts', bench._protocol()))
        reverse = []
        for _, text, vote, _ in rows:
            if vote['edges']:
                a, b, kind, c, d = vote['edges'][0]
                if kind == 'S' and a > c:
                    self.assertEqual(vote['pick'], [c, d])
                    reverse.append(text)
                if kind == 'P' and a > c:
                    self.assertEqual(vote['pick'], [a, b])
        self.assertEqual(len(reverse), 4)

    def test_optional_model_inputs_are_masked_and_fail_closed(self):
        data = [dict(lang='zh', text='AppID=1234567 玩家会打开机关。')]
        scores = dict.fromkeys(edge_models.PROMPTS, .2)
        seen = []
        report = edge_models.probe(data, lambda t: seen.append(t) or dict(scores, T=.6))
        self.assertNotIn('1234567', str(seen))
        self.assertEqual(report['rows'], ['T'])
        self.assertFalse(report['production_enabled'])
        for bad in ({'X': 1}, dict(scores, A=float('nan')), dict(scores, T=True)):
            with self.assertRaises(ValueError):
                edge_models.probe(data, lambda _: bad)
        with TemporaryDirectory() as folder:
            (Path(folder)/'config.json').write_bytes(b'{}')
            with self.assertRaises(ValueError):
                edge_models.load(Path(folder), 'xnli')
