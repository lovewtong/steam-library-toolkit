"""Frozen activity comparisons, including misses and unscored changes."""
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

from research.scripts import benchmark_activity as b


sample = b.sample


class ActivityReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.history, _ = sample.development()
        cls.probe, cls.sha = sample.probe()
        cls.result = b.benchmark()

    def test_sources_and_draw(self):
        self.assertEqual(self.result['history_sha256'], 'f71cd40db34f75c1265725b7933fdce7878086090c01c291ddf3e54df1ed4189')
        self.assertEqual(self.result['probe_sha256'], '51578503ed67d31eef6a916d53bd292218819a873432a3d4744dd8758cbacae8')
        self.assertEqual(self.result['ratings_sha256'], '83620221ccadda745195605a3928f331eb4793489449448bc0e6a16768df4671')
        prior_ids = sample.excluded()
        self.assertEqual(len(prior_ids), 10621)
        self.assertTrue(prior_ids.issuperset(q['appid'] for rows in self.history.values() for q in rows))
        self.assertTrue(prior_ids.isdisjoint(q['appid'] for q in self.probe))
        windows = json.loads(sample.PROBE.read_bytes())['windows']
        self.assertEqual(len(windows), 34)
        self.assertEqual(sum(len(w) for w in windows.values()), 3268)
        self.assertEqual(len({i for w in windows.values() for i, _ in w} - prior_ids), 794)
        self.assertEqual(sample.draw(windows, prior_ids), [(r['group'], r['window'], r['appid']) for r in self.probe])

    def test_paired_totals_and_prior_decisions(self):
        for name, expected in {
                'p389': (108, 98, 90, 51, 56, 53, 51, 34),
                'p3810': (96, 93, 88, 55, 54, 57, 55, 21),
                'p3811': (72, 72, 66, 37, 42, 39, 42, 45)}.items():
            result = self.result['development'][name]
            self.assertEqual(result['reference'], 'two_agree')
            self.assertEqual((result['selected'], result['available'], result['scored'],
                              *(result['policies'][k]['correct'] for k in b.POLICIES),
                              result['scope']['supported_pair']), expected)
            self.assertEqual(result['secondary']['cautious'], {
                k: v for k, v in sample.previous.evaluate(self.history[name])['secondary'].items()
                if k != 'references'})
        for rows in (*self.history.values(), self.probe):
            for r in rows:
                if r['state'] != 'available':
                    continue
                d = b.explain(r)
                old = sample.previous.explain(r)
                for key in ('cautious', 'combined'):
                    self.assertEqual(d['choices'][key], old['choices'][key])
                self.assertEqual(d['prior_secondary'], old['secondary'])
                self.assertNotEqual(d['secondary'], d['choices']['activity'])
                if d['scope'] != 'supported_pair':
                    self.assertEqual(d['choices']['activity'], d['choices']['cautious'])
                # The only identity in an explanation must be the envelope AppID.
                anonymous = {key: r[key] for key in b.FEATURES}
                self.assertEqual(b.explain(dict(anonymous, state='available', appid=1)), dict(d, appid=1))

    def test_eleven_early_secondary_misses_include_six_unresolved(self):
        g = self.result['development']['p3811']
        early = {d['appid']: d for d in g['examples'] if d['early_secondary']}
        self.assertEqual(g['early'], dict(available=49, scored=46, matched_secondary=11, corrected=5, still_secondary=6))
        self.assertEqual({i for i, d in early.items() if d['choices']['activity'] == d['reference']},
                         {5326510, 3240010, 4709020, 4743900, 4996440})
        self.assertEqual({i for i, d in early.items() if d['choices']['activity'] == d['reference_secondary']},
                         {4940640, 4391570, 3936450, 3588430, 3184720, 5343870})
        self.assertEqual(early[3936450]['reason'], 'prior_conflict')
        self.assertEqual(early[4743900]['route'], 'english_only')
        self.assertEqual(early[4996440]['route'], 'description_guarded')
        self.assertEqual(early[3184720]['route'], 'description_unchanged')
        self.assertEqual(early[4391570]['route'], 'preview_suggest')
        delta = g['policies']['activity']['vs_cautious']
        self.assertEqual([delta[k] for k in ('assigned', 'changed', 'improved', 'regressed', 'unscored')], [6, 5, 5, 0, 1])
        self.assertEqual(g['policies']['activity']['matched_secondary'], 9)
        self.assertEqual([g['secondary']['activity'][k] for k in ('suggestions', 'both_correct', 'reversed_pairs')],
                         [2, 2, 0])
        self.assertIsNone(next(x['reference'] for x in g['examples'] if x['appid'] == 3590480))

    def test_single_review_is_separate_and_never_counts_as_two(self):
        probe = self.result['probe']
        self.assertEqual(probe['reference'], 'single_exploratory')
        self.assertEqual((probe['selected'], probe['scored'], probe['secondary_scored']), (34, 28, 18))
        self.assertTrue(all('labels' not in r and 'secondary' not in r for r in self.probe))
        self.assertEqual(probe['scope'], dict(tag_fallback=14, supported_pair=13, other_pair=7))
        self.assertEqual(probe['reasons'], dict(outside_scope=21, prior_conflict=1, no_confirmed_activity=12))
        self.assertEqual([probe['policies'][k]['correct'] for k in b.POLICIES], [14, 14, 13, 14])
        self.assertEqual(probe['policies']['activity']['vs_cautious']['assigned'], 0)
        self.assertEqual(probe['secondary']['activity']['suggestions'], 0)
        self.assertEqual(probe['secondary']['cautious']['reversed_pairs'], 2)
        self.assertEqual([(g['selected'], g['scored'], g['policies']['activity']['correct'])
                          for g in self.result['probe_groups'].values()], [(12, 11, 9), (10, 8, 2), (12, 9, 3)])
        self.assertEqual(self.result['probe_groups']['arpg']['reasons'], {'outside_scope': 10})

    def test_controls_regressions_and_paired_accounting(self):
        for g, aid in [(self.result['development']['p3810'], 4401160),
                       (self.result['development']['p3811'], 5461760), (self.result['probe'], 1624830)]:
            item = next(d for d in g['examples'] if d['appid'] == aid)
            self.assertEqual(item['reference'], item['choices']['activity'])
            self.assertNotEqual(item['reference'], item['choices']['reopened'])
            for score in g['policies'].values():
                delta = score['vs_cautious']
                self.assertEqual(delta['changed'] + delta['unscored'], delta['assigned'])
                self.assertEqual(score['correct'] - g['policies']['cautious']['correct'],
                                 delta['improved'] - delta['regressed'])

    def test_early_trace_uses_no_ratings(self):
        with patch.object(sample, 'single_review', side_effect=AssertionError):
            early = b.benchmark(early=True)
            self.assertEqual([len(group) for group in early.values()], [58, 53, 49, 20])
            self.assertEqual(b.benchmark(appid=3039820)['scope'], 'other_pair')
            self.assertNotIn('reference', json.dumps(early))
            with self.assertRaises(ValueError):
                b.benchmark(appid=0)
        for invalid in ([], self.probe + self.probe):
            with self.assertRaises(ValueError):
                b.evaluate(invalid, ratings={1: (None, None)})

    def test_cli_and_api_are_identical(self):
        for args, kwargs in [([], {}), (['--summary'], dict(summary=True)), (['--early'], dict(early=True)),
                             (['--explain', '4996440'], dict(appid=4996440))]:
            raw = subprocess.check_output([sys.executable, '-B', 'research/scripts/benchmark_activity.py', *args],
                                          cwd=Path(__file__).resolve().parents[1])
            self.assertEqual(json.loads(raw), b.benchmark(**kwargs))


class ActivitySourceTests(unittest.TestCase):
    def reject(self, key, check, mutate):
        data = json.loads(getattr(sample, key).read_bytes())
        mutate(data)
        with patch.object(sample, key) as src, self.assertRaises(ValueError):
            src.read_bytes.return_value = json.dumps(data).encode()
            check()

    def test_history_and_review_links_cannot_be_rebound_silently(self):
        for change in (lambda d: d['p389']['sources'].reverse(),
                       lambda d: d['p3810']['records'].reverse(),
                       lambda d: d['p3811'].update(labels=[]),
                       lambda d: d['p3811']['records'][0].append({})):
            self.reject('HISTORY', sample.development, change)
        rows, digest = sample.probe()
        for change in (lambda d: d.update(source_sha256='0' * 64), lambda d: d['ratings'].pop(),
                       lambda d: d['ratings'].reverse(),
                       lambda d: d['ratings'][0].__setitem__(slice(1, 3), ['射击', '射击']),
                       lambda d: d['ratings'][0].__setitem__(slice(1, 3), [None, 'RPG'])):
            self.reject('RATINGS', lambda: sample.single_review(rows, digest), change)

    def test_probe_rejects_injected_labels_unknown_cues_or_different_tags(self):
        for change in (lambda d: d['rows'][0].update(labels=[None, None]),
                       lambda d: d['rows'][0].update(secondary=[None, None]),
                       lambda d: d['rows'][0].update(activity=[{}]),
                       lambda d: d['rows'][0]['tags'].reverse(),
                       lambda d: d['rows'].reverse()):
            self.reject('PROBE', sample.probe, change)
