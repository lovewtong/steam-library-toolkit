"""Check the frozen draw, paired predictions and coverage using public and synthetic inputs."""
from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
import json
import unittest
from unittest.mock import patch

from research.scripts import benchmark_fusion as fusion


def search_windows():
    # Two shooter synonyms count as one category. The second category can be at rank five.
    return {str(start): [[4_000_000_000 + start + n, [1774, 1663] if n % 5 == 0 else [1774, 19, 21, 492, 1664]]
                         for n in range(24)] for start in fusion.WINDOWS}


def game(aid, first='休闲/益智', second='休闲/益智'):
    return {'appid': aid, 'window': 900, 'state': 'available', 'genres': ['Action'],
            'tags': [19, 21, 492, 5537, 1625], 'labels': [first, second],
            'hits': fusion.descriptions.extract_hits(short_description='puzzle platformer')}


def sample():
    windows = search_windows()
    rows = [dict(game(aid), group=group, window=window)
            for group, window, aid in fusion.draw(windows, set())]
    # Unavailable pages are kept in the draw. Page evidence may differ from search tags.
    first = rows[0]
    rows[0] = dict(group='general', window=first['window'], appid=first['appid'], state='too_few_tags')
    rows[-1]['labels'] = [None, None]
    return {'windows': windows, 'rows': rows}


class FusionBenchmarkTests(unittest.TestCase):
    def test_frozen_cohorts_and_paired_results(self):
        result = fusion.benchmark()
        self.assertEqual(result['fixture_sha256'],
                         '5edede0bdc3b2e9e342cbc3adfe6d327875d0c0c0865b1cda91e4bbe9400b3ad')
        for key, counts, correct, changes in (
                ('development', [96, 2, 16, 2, 76], [27, 41, 44, 48], [4, 4, 4, 0, 0, 0.125]),
                ('general', [64, 1, 7, 0, 56], [29, 35, 42, 42], [0, 0, 0, 0, 0, None]),
                ('mixed', [60, 1, 9, 0, 50], [16, 22, 16, 19], [5, 4, 3, 0, 1, 0.25])):
            group = result['groups'][key]
            self.assertEqual([group[k] for k in ('selected', 'unavailable', 'insufficient', 'disagree', 'scored')],
                             counts)
            self.assertEqual([group['policies'][k]['correct'] for k in ('table', 'description', 'v1', 'v2')],
                             correct)
            paired = group['v2_vs_v1']
            self.assertEqual([group['recovered_conflicts']['assigned'], paired['changed'], paired['improved'],
                              paired['regressed'], paired['different_miss'], paired['exact_p']], changes)
            self.assertEqual(group['v2_vs_description']['net'], correct[3] - correct[1])
        self.assertEqual(result['groups']['mixed']['v2_vs_description']['regressed'], 3)

    def test_old_holdout_is_development_and_legacy_policies_still_match(self):
        legacy = fusion.holdout.benchmark()
        with patch.object(fusion, 'FIXTURE') as fixture, \
                patch('steam_library_toolkit.classification.overrides.load_overrides', side_effect=AssertionError), \
                patch('steam_library_toolkit.sources.store.get_response', side_effect=AssertionError):
            fixture.read_bytes.return_value = json.dumps(sample()).encode()
            result = fusion.benchmark()
        self.assertEqual(result['development_sha256'], legacy['fixture_sha256'])
        self.assertEqual(result['versions'], ['description-v3', 'tag-preview-v1', 'tag-preview-v2'])
        self.assertEqual(set(result['groups']), {'development', 'general', 'mixed'})
        development = result['groups']['development']
        for key in ('selected', 'unavailable', 'available', 'insufficient', 'disagree', 'scored'):
            self.assertEqual(development[key], legacy[key])
        for name, previous in (('table', 'table'), ('description', 'description'), ('v1', 'combined5')):
            self.assertEqual(development['policies'][name], legacy['policies'][previous])
        self.assertEqual(result['groups']['general']['available'], 63)
        self.assertEqual(result['groups']['mixed']['available'], 64)
        self.assertEqual(result['groups']['mixed']['insufficient'], 1)
        json.dumps(result, allow_nan=False)

    def test_draw_per_window_then_pool_after_exclusion_and_deduplication(self):
        windows = search_windows()
        expected = fusion.draw(windows, set())
        self.assertEqual([i for _, _, i in expected[:8]], [4_000_000_000 + n for n in
                         (915, 922, 918, 919, 903, 913, 906, 902)])
        self.assertEqual([w for group, w, _ in expected if group == 'general'],
                         [start for start in fusion.WINDOWS for _ in range(8)])
        self.assertEqual(expected[64], ('mixed', 5700, 4_000_005_708))
        self.assertEqual(expected[-1], ('mixed', 11900, 4_000_011_907))
        self.assertEqual(len({i for _, _, i in expected}), 128)
        self.assertTrue(all(i % 5 for _, _, i in expected[64:]))
        short = fusion.draw({k: v[:15] for k, v in windows.items()}, set())
        self.assertGreater(len(short), 64)
        self.assertLess(len(short), 128)
        for entries in windows.values():
            entries.extend([entries[0], [1, []], [2, [1774, 1664]]])
            entries.reverse()
        windows['2600'].extend(windows['900'])
        self.assertEqual(fusion.draw(windows, {1, 2}), expected)

    def test_reject_invalid_or_insufficient_search_snapshots(self):
        for entry in ([True, []], [1, [False]], [1, [1, 1]], [1, [1, 2, 3, 4, 5, 6]], [1, [], 'extra']):
            windows = search_windows()
            windows['900'].append(entry)
            with self.subTest(entry=entry), self.assertRaises(ValueError):
                fusion.draw(windows, set())
        with self.assertRaises(ValueError):
            fusion.draw({k: v[:7] for k, v in search_windows().items()}, set())
        with self.assertRaisesRegex(ValueError, 'No mixed'):
            fusion.draw({k: [[aid, [1774]] for aid, _ in v] for k, v in search_windows().items()}, set())
        with self.assertRaisesRegex(ValueError, 'No available'):
            fusion.evaluate([{'appid': 10, 'window': 900, 'state': 'too_few_tags'}])

    def test_reject_shifted_selection_and_unverified_evidence(self):
        data = sample()
        for edit in (dict(group='mixed'), dict(window=2600), dict(appid=1), dict(name='extra'),
                     dict(tags=[1, 2, 3, 3, 4]), dict(labels=['bogus', None])):
            modified = deepcopy(data)
            modified['rows'][1].update(edit)
            with self.subTest(edit=edit), patch.object(fusion, 'FIXTURE') as fixture, self.assertRaises(ValueError):
                fixture.read_bytes.return_value = json.dumps(modified).encode()
                fusion.benchmark()
        with self.assertRaises(ValueError):
            fusion.evaluate([game(1), game(1)])

    def test_recovered_conflicts_keep_unscored_items_out_of_paired_outcomes(self):
        rows = [game(1), game(2, '动作/冒险', '动作/冒险'), game(3, 'RPG', 'RPG'),
                game(4, None), game(5, 'RPG'), dict(game(6), hits=[])]
        with patch.object(fusion.holdout, '_predictions', wraps=fusion.holdout._predictions) as predict:
            result = fusion.evaluate(rows)
        self.assertEqual(predict.call_args_list[:2], predict.call_args_list[2:4])
        self.assertEqual(predict.call_args_list[0].args, tuple(rows[0][k] for k in ('genres', 'tags', 'hits')))
        self.assertEqual(result['v2_vs_v1'], {'changed': 3, 'improved': 1, 'regressed': 1,
                                              'different_miss': 1, 'net': 0, 'exact_p': 1.0})
        self.assertEqual(result['recovered_conflicts']['assigned'], 5)
        self.assertEqual(result['recovered_conflicts']['scored'], 3)
        self.assertEqual(result['recovered_conflicts']['correct'], 1)
        v1, v2 = (result['policies'][k] for k in ('v1', 'v2'))
        self.assertEqual(v1['decisions']['assigned']['counts']['conflict'], 6)
        self.assertEqual(v2['decisions']['assigned']['abstained'], 1)
        self.assertEqual(v2['changes']['coverage'], 5 / 6)
        self.assertEqual(v2['changes']['precision'], 1 / 3)
        unscored = fusion.evaluate(rows[3:5])
        self.assertEqual((unscored['disagree'], unscored['insufficient']), (1, 1))
        self.assertIsNone(unscored['v2_vs_v1']['exact_p'])
        self.assertIsNone(unscored['policies']['v2']['changes']['precision'])

    def test_summary_keeps_aggregate_decisions_and_omits_record_details(self):
        output = StringIO()
        with patch.object(fusion, 'FIXTURE') as fixture, redirect_stdout(output):
            fixture.read_bytes.return_value = json.dumps(sample()).encode()
            fusion.main(['--summary'])
        report = json.loads(output.getvalue())
        self.assertEqual(report['groups']['general']['policies']['v1']['conflicts'], 63)
        for key in ('appid', 'labels', 'tags', 'hits', 'windows', 'confusion', 'per_class', 'by_confidence'):
            self.assertNotIn(f'"{key}"', output.getvalue())


if __name__ == '__main__':
    unittest.main()
