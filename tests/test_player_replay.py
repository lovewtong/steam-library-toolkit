"""Reproduce the fixed draw and separate evidence coverage from retained predictions."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from research.scripts import benchmark_player_tasks as b, benchmark_rpg_pairs as old


s = b.sample


class PlayerReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dev, cls.history = s.development()
        cls.rows, cls.digest, cls.audit = s.probe()
        cls.all_dev = [r for rows in cls.dev.values() for r in rows]
        cls.result = b.benchmark()

    def test_draw_hashes_and_previous_windows(self):
        self.assertEqual(self.history, '09195795ae8d38d4964aca217675fec8508d27f818536ab33e9bb592f9a50a01')
        self.assertEqual(self.digest, 'f8d7cbcaef939887b358758620f206f6a9a91f14e6e7e90562aca43e6c144bc0')
        self.assertEqual(self.result['review_sha256'],
                         '0114fab0b41b7ea53444aaf2f9f06f94189da151d4c0fcd145d2838e9ecac45b')
        self.assertEqual(self.audit, {'windows': 32, 'records': 2586, 'distinct': 1881, 'history': 12411,
                                     'unseen': 841, 'eligible': {'action_rpg': 137, 'shooter_rpg': 42}})
        history = s.excluded()
        self.assertTrue(history.issuperset(r['appid'] for r in self.all_dev))
        self.assertTrue(history.isdisjoint(r['appid'] for r in self.rows))
        windows = json.loads(s.PROBE.read_bytes())['windows']
        self.assertEqual(s.draw(dict(reversed(list(windows.items()))))[0],
                         [(r['group'], r['window'], r['appid'], r['tags']) for r in self.rows])
        self.assertEqual(len({r['appid'] for r in self.all_dev + self.rows}), 147)

    def test_reject_substituted_history(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'history.json'
            data = json.loads(s.HISTORY.read_bytes())
            for substituted in [dict(data, sources=data['sources'][::-1]), dict(data, records=data['records'][1:]),
                                dict(data, labels=[]), dict(data, records=data['records'][::-1])]:
                path.write_text(json.dumps(substituted), encoding='utf8')
                with patch.object(s, 'HISTORY', path), self.assertRaises(ValueError):
                    s.development()

    def test_unavailable_and_malformed_rows(self):
        row = self.rows[0]
        expected = tuple(row[k] for k in ('group', 'window', 'appid', 'tags'))
        missing = dict(appid=row['appid'], group=row['group'], window=row['window'], state='age_screen')
        s.verify(missing, expected)
        for altered in (dict(missing, player=[]), dict(row, labels=[None, None]), dict(row, tags=row['tags'][::-1]),
                        dict(row, player=None), {k: v for k, v in row.items() if k != 'player'}):
            with self.assertRaises(ValueError):
                s.verify(altered, expected)
        empty = b.evaluate([missing], ratings={})
        self.assertEqual((empty['selected'], empty['available'], empty['scored']), (1, 0, 0))
        self.assertEqual(empty['policies']['player']['review'], 0)
        with self.assertRaises(ValueError):
            b.evaluate([row, row], ratings={})
        with self.assertRaises(ValueError):
            b.evaluate([row], ratings={})
        with self.assertRaises(ValueError):
            b.activity_sample.single_review(self.rows, self.history, path=s.REVIEW)

    def test_frozen_decisions_and_prior_parity(self):
        for rows, digest in [(self.all_dev, '74f0d776475b2b47cc79b1ae2ad3c37f3dce9baf61d3bd0a461f40ce5dc2faa9'),
                             (self.rows, 'a8426c8d0effc2ab503170fdf5f23bc7f00a63f2119b6d052be03a87ae56aa78')]:
            decisions = {str(r['appid']): b.explain(r) for r in rows}
            raw = json.dumps(decisions, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()
            self.assertEqual(hashlib.sha256(raw).hexdigest(), digest)
            for r in rows:
                d, before = decisions[str(r['appid'])], old.explain(r)
                self.assertEqual(d['previous']['primary'], before['choices']['selective'])
                self.assertEqual(d['previous']['suggestion'], before['suggestion'])
                for p in b.POLICIES:
                    candidate = d[p]
                    self.assertEqual(candidate['primary'], candidate['suggestion'] or d['fallback'])
                    self.assertNotEqual(candidate['primary'], candidate['secondary'])
                    if candidate['suggestion'] is None:
                        self.assertIsNone(candidate['secondary'])
                    else:
                        self.assertIsNone(candidate['hint'])

    def test_history_changes_are_scored_separately(self):
        history = self.result['development']
        changes = set()
        for name, expected in {'p389': (23, 22, 8, 8, 8), 'p3810': (10, 9, 6, 6, 6),
                               'p3811': (24, 22, 16, 16, 17), 'p3812': (10, 8, 2, 2, 2),
                               'p3813': (40, 35, 12, 12, 13)}.items():
            groups = history[name].values()
            self.assertEqual((sum(g['available'] for g in groups), sum(g['scored'] for g in groups),
                              *(sum(g['policies'][p]['correct'] for g in groups) for p in b.POLICIES)), expected)
            for g in groups:
                self.assertEqual(g['reference'], 'single_exploratory' if name in ('p3812', 'p3813') else 'two_agree')
                for x in g['examples']:
                    if x['previous']['primary'] != x['player']['primary']:
                        changes.add(x['appid'])
                        self.assertEqual(x['player']['suggestion'], x['reference'])
        self.assertEqual(changes, {3936450, 3009600})
        self.assertEqual(history['p3811']['action_rpg']['policies']['player']['secondary']['both_correct'], 2)

    def test_probe_misses_and_unknowns(self):
        groups = self.result['probe']
        for name, values in {'action_rpg': (19, 13, 2, 10, 0), 'shooter_rpg': (17, 12, 7, 9, 2)}.items():
            g = groups[name]
            p = g['policies']['player']
            self.assertEqual((g['selected'], g['available'], p['review']), (20, 20, 20))
            self.assertEqual((g['scored'], g['secondary_scored'], g['reference_outside_pair'],
                              p['correct'], p['hints_correct']), values)
            self.assertEqual((g['tasks'], p['suggested'], p['vs_previous']['assigned']), (0, 0, 0))
            self.assertEqual(sum(g['mismatches'].values()), g['scored'] - p['correct'])
            for row in g['examples']:
                self.assertEqual(bool(row['mismatch']),
                                 bool(row['reference'] and row['reference'] != row['player']['primary']))
        self.assertEqual(groups['action_rpg']['mismatches'],
                         {'insufficient_activity': 5, 'encounter_without_support': 2, 'reference_outside_pair': 2})
        self.assertEqual(groups['shooter_rpg']['mismatches'], {
            'insufficient_activity': 2, 'reference_outside_pair': 3,
            'description_conflict': 1, 'hint_matches_reference': 2})

    def test_unscored_change_does_not_count_as_improvement(self):
        row = next(r for r in self.all_dev if r['appid'] == 3936450)
        result = b.evaluate([row], ratings={3936450: (None, None)})
        p = result['policies']['player']
        self.assertEqual(p['vs_previous']['unscored'], 1)
        self.assertEqual((p['vs_previous']['changed'], p['suggested_scored'], p['suggested_correct']), (0, 0, 0))
        self.assertEqual(result['mismatches'], {})

    def test_review_and_trace_need_no_single_readings(self):
        with patch.object(b.activity_sample, 'single_review', side_effect=AssertionError):
            queue = b.benchmark(review=True)
            self.assertEqual(len(queue), 40)
            self.assertEqual({d['appid'] for d in queue if d['hint']}, {1429160, 2062330})
            self.assertTrue(all(set(d) == {'appid', 'pair', 'current', 'hint', 'reason'} for d in queue))
            traced = b.benchmark(appid=3936450)
            self.assertEqual(traced['previous_route'], 'language_conflict')
            self.assertEqual(traced['player']['secondary'], 'RPG')
            self.assertFalse({'labels', 'reference', 'group', 'mismatch'} & traced.keys())
            with self.assertRaises(ValueError):
                b.benchmark(appid=4940640)
        row = self.rows[0]
        self.assertEqual(b.explain(dict(row, appid=1, group='other', labels=['RPG', 'RPG'], name='test')),
                         dict(b.explain(row), appid=1))

    def test_cli_summary(self):
        raw = subprocess.check_output([sys.executable, '-B', 'research/scripts/benchmark_player_tasks.py', '--summary'],
                                      cwd=Path(__file__).resolve().parents[1])
        summary = json.loads(raw)
        self.assertEqual(summary, b.benchmark(summary=True))
        self.assertNotIn('examples', summary['probe']['action_rpg'])
