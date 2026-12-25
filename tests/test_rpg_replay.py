"""Replay actual tag pairs, including abstentions and the pre-review control."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from research.scripts import benchmark_rpg_pairs as b


sample = b.sample


class PairReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        history, _ = sample.prior.development()
        previous, _ = sample.prior.probe()
        cls.rows, cls.digest, _ = sample.probe()
        cls.pairs = [r for rows in (*history.values(), previous, cls.rows) for r in rows
                     if r['state'] == 'available' and b.model.pair(r['tags'])]
        cls.result = b.benchmark()

    def test_draw_and_source_binding(self):
        self.assertEqual(self.digest, '94e6a7d19ba70c72c4af7d556a4d73965971cc49085bbd7ac500ca8286b6276e')
        self.assertEqual(self.result['probe_sha256'], self.digest)
        self.assertEqual(self.result['review_sha256'],
                         '50f0dc7ea4eaa3376b1fb87f6722e6d3926cdecd285123dfb913677f85de7992')
        self.assertEqual(self.result['draw'], {
            'windows': 25, 'records': 2383, 'distinct': 1781, 'history': 11415, 'unseen': 996,
            'eligible': {'action_rpg': 144, 'shooter_rpg': 62}})
        self.assertTrue(sample.excluded().isdisjoint(r['appid'] for r in self.rows))
        self.assertEqual(len({r['appid'] for r in self.pairs}), 107)
        with self.assertRaises(ValueError):
            sample.prior.single_review(self.rows, sample.SOURCE, path=sample.REVIEW)
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'sample.json'
            path.write_bytes(sample.PROBE.read_bytes().replace(b'\r\n', b'\n').replace(b'\n', b'\r\n'))
            with patch.object(sample, 'PROBE', path):
                self.assertEqual(sample.probe()[1], self.digest)

    def test_reject_modified_row_and_reference_leaks(self):
        r = self.rows[0]
        expected = tuple(r[k] for k in ('group', 'window', 'appid', 'tags'))
        for change in (dict(tags=r['tags'][::-1]), dict(group='shooter_rpg'), dict(appid=float(r['appid'])),
                       dict(labels=[None, None]), dict(secondary=[]), dict(state='age_screen')):
            with self.subTest(change=change), self.assertRaises(ValueError):
                sample.verify({**r, **change}, expected)
        with self.assertRaises(ValueError):
            b.evaluate([r, r], ratings={})
        with self.assertRaises(ValueError):
            b.evaluate([r], ratings={1: (None, None)})

    def test_eligibility_and_preserved_results_match_the_prior_experiment(self):
        for row in self.pairs:
            old = b.prior.explain(row)
            new = b.explain(row)
            self.assertEqual(new['previous_eligible'], old['scope'] == 'supported_pair')
            for policy in ('cautious', 'activity'):
                self.assertEqual(new['choices'][policy], old['choices'][policy])
            if new['needs_review']:
                self.assertIsNone(new['suggestion'])
                self.assertEqual(new['choices']['selective'], old['choices']['activity'])
                self.assertIsNone(new['secondary'])

    def test_both_snapshots_and_alias_delta(self):
        def snapshot(frozen, expected):
            data = {str(r['appid']): b.model.decide(**{k: r[k] for k in b.prior.FEATURES}, as_frozen=frozen)
                    for r in self.pairs}
            raw = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()
            self.assertEqual(hashlib.sha256(raw).hexdigest(), expected)
            return data

        old = snapshot(True, '603403162f0303046657726a3d8ee3c7039de8073f09435a547dd53749cb1abe')
        new = snapshot(False, '1d9d1c97aacd2957c043929a3645f1ba9d9f93fa1e9b1808fdfc3913ffc51635')
        self.assertEqual({i for i in old if old[i] != new[i]}, {'4089110', '4527100', '3658030'})
        self.assertEqual({i for i in old if old[i]['review_hint'] != new[i]['review_hint']},
                         {'4089110', '4527100'})
        for i in old:
            self.assertEqual(old[i]['choices']['selective'], new[i]['choices']['selective'])
            for key in ('suggestion', 'secondary', 'reason'):
                self.assertEqual(old[i][key], new[i][key])

    def test_development_references_and_actual_changes(self):
        history = self.result['development']
        self.assertEqual({k: tuple(v[p]['selected'] for p in b.model.PAIRS) for k, v in history.items()},
                         {'p389': (16, 7), 'p3810': (10, 0), 'p3811': (18, 6), 'p3812': (0, 10)})
        examples = {}
        for name, groups in history.items():
            for g in groups.values():
                self.assertEqual(g['reference'], 'single_exploratory' if name == 'p3812' else 'two_agree')
                examples.update((r['appid'], r) for r in g['examples'])
        self.assertEqual({i for i, r in examples.items() if r['suggestion']}, {4709020, 4743900, 3634750})
        self.assertEqual({i for i, r in examples.items() if r['choices']['activity'] != r['choices']['selective']},
                         {3634750})
        self.assertEqual(examples[3634750]['suggestion'], examples[3634750]['reference'])
        self.assertEqual(examples[4743900]['secondary'], b.model.RPG)
        self.assertEqual(examples[3936450]['reason'], 'prior_conflict')

    def test_probe_coverage_and_abstentions(self):
        groups = self.result['probe']
        for name, expected in {'action_rpg': (19, 10, 1, 9, 9, 4, 3, 9, 9, 8, 11, 9),
                               'shooter_rpg': (16, 14, 5, 0, 7, 2, 2, 3, 3, 2, 5, 3)}.items():
            g = groups[name]
            self.assertEqual(g['reference'], 'single_exploratory')
            self.assertEqual((g['selected'], g['available'], g['review']), (20, 20, 20))
            self.assertEqual((g['previous_supported'], g['previous_changes'], g['suggested'],
                              g['secondary']['suggestions']), (0, 0, 0, 0))
            signals = g['evidence_coverage']
            self.assertEqual((signals['player_tasks'], signals['focus'], signals['build_decisions'],
                              signals['leveling'], signals['candidates']), (0, 0, 0, 2, 0))
            self.assertEqual((g['scored'], g['secondary_scored'], g['reference_outside_pair'],
                              g['previous_eligible'], signals['frames'], g['review_hints'], g['hints_correct'],
                              *(g['policies'][p]['correct'] for p in b.POLICIES)), expected)
        self.assertEqual(groups['shooter_rpg']['policies']['first']['vs_activity']['unscored'], 3)
        self.assertEqual(groups['action_rpg']['policies']['frame']['vs_activity']['regressed'], 1)
        self.assertEqual(groups['shooter_rpg']['policies']['frame']['vs_activity']['different_miss'], 1)

    def test_queue_and_explanation_are_label_free(self):
        with patch.object(sample.prior, 'single_review', side_effect=AssertionError):
            queue = b.benchmark(review=True)
            self.assertEqual(len(queue), 40)
            self.assertEqual(sum(bool(row['hint']) for row in queue), 6)
            self.assertEqual(sum(bool(row['hint']) for row in b.benchmark(review=True, as_frozen=True)), 4)
            self.assertTrue(all(set(row) == {'appid', 'pair', 'current', 'reason', 'hint'} for row in queue))
            self.assertEqual(b.benchmark(appid=4089110)['review_hint'], b.model.A)
            with self.assertRaises(ValueError):
                b.benchmark(appid=4940640)
        row = self.rows[0]
        changed = b.explain(dict(row, appid=1, title='Action!', group='other', labels=['RPG'] * 2))
        self.assertEqual(changed, dict(b.explain(row), appid=1))

    def test_direct_cli_frozen_summary(self):
        root = Path(__file__).resolve().parents[1]
        raw = subprocess.check_output([sys.executable, '-B', 'research/scripts/benchmark_rpg_pairs.py',
                                       '--as-frozen', '--summary'], cwd=root)
        result = json.loads(raw)
        self.assertEqual(result, b.benchmark(as_frozen=True, summary=True))
        self.assertEqual(result['profile'], 'as_frozen')
        self.assertNotIn('examples', result['probe']['action_rpg'])
