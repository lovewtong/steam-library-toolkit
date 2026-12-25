"""Synthetic pairing and leakage checks for the bilingual action experiment."""
from collections import Counter
import unittest
from unittest.mock import patch

from research.scripts import benchmark_actions as bench


def example(i=1, window=3000):
    return {'window': window, 'group': 'combat', 'appid': i, 'state': 'available',
            'genres': ['Action'], 'tags': [1774, 1646, 19, 21, 492], 'hits': [], 'actions': [],
            'roles': [], 'labels': ['射击'] * 2, 'secondary': ['动作/冒险'] * 2,
            'evidence': {'en': [], 'zh': [], 'zh_fields': []}}


class ActionBenchmarkTests(unittest.TestCase):
    def test_draw_deduplication_precedes_filtering_and_exclusion(self):
        windows = {str(k): [] for k in bench.WINDOWS}
        windows['1000'] = [[5, [1664]], [6, [3799, 1664]], [7, [1664, 11014]]]
        windows['1100'] = [[5, [1664, 11014]]]
        windows['4000'] = [[6, [1774, 1646]], [8, [1774, 1625]]]
        self.assertEqual(bench.draw(windows, {7}), [('narrative', 1000, 6), ('combat', 4000, 8)])
        for row in ([True, []], [5, [1, 1]], [6, [1, 2, 3, 4, 5, 6]]):
            with self.subTest(row=row), self.assertRaises(ValueError):
                bench.draw({**windows, '2100': [row]}, set())
        del windows['4000']
        with self.assertRaises(ValueError):
            bench.draw(windows, set())

    def test_development_can_add_only_evidence_in_original_order(self):
        rows = [example(i, 1774000) for i in (1, 2)]
        extra = [dict(appid=row['appid'], evidence=row.pop('evidence')) for row in rows]
        self.assertEqual(bench._join(rows, extra)[0], example(1, 1774000))
        for bad in (extra[:1], extra[::-1], [dict(extra[0], appid=True), extra[1]],
                    [dict(extra[0], labels=['射击', '射击']), extra[1]]):
            with self.assertRaises(ValueError):
                bench._join(rows, bad)

    def test_coverage_counts_games_and_differing_category_sets(self):
        counts = Counter()
        action = {'kind': 'action', 'category': '射击'}
        phrase = {'kind': 'phrase', 'category': '动作/冒险'}
        for en, zh in (([action] * 2, [action, phrase]), ([action], [action]), ([], [phrase]), ([], [])):
            bench._coverage(counts, dict(en=en, zh=zh, zh_fields=['short_description']))
        self.assertEqual([counts[key] for key in ('zh_available', 'zh', 'en', 'en_action', 'zh_phrase',
                                                   'both', 'either', 'zh_only', 'conflict', 'multiple_categories')],
                         [4, 3, 2, 2, 2, 2, 3, 1, 1, 1])

    def test_missing_pages_are_not_negative_observations(self):
        row = dict(appid=1, group='combat', window=3000, state='no_english')
        report = bench.evaluate([row])
        self.assertEqual((report['selected'], report['available'], report['scored']), (1, 0, 0))
        self.assertEqual(report['coverage']['zh_available'], 0)
        self.assertIsNone(report['policies']['bilingual']['accuracy'])
        for bad in (dict(row, tags=[]), dict(row, evidence=example()['evidence']), dict(row, state='unexpected'),
                    dict(example(), title='text'), dict(example(), evidence=None), dict(example(), group='narrative')):
            with self.assertRaises(ValueError):
                bench.evaluate([bad])
        with self.assertRaises(ValueError):
            bench.evaluate([row, example()])

    def test_reference_is_hidden_and_unscored_changes_are_counted(self):
        rows = [example(), dict(example(2), labels=['动作/冒险'] * 2, secondary=[None, None]),
                dict(example(3), labels=['RPG', '策略']), dict(example(4), labels=[None, None], secondary=[None, None])]
        choices = dict(v2='动作/冒险', roles='动作/冒险', english='射击', bilingual='射击', reason='example')
        with patch.object(bench.action_evidence, 'decide', return_value=choices) as decide:
            result = bench.evaluate(rows)
            self.assertEqual(decide.call_count, len(rows))
            self.assertTrue(all(call == decide.call_args for call in decide.call_args_list))
        self.assertEqual([result[k] for k in ('available', 'scored', 'insufficient', 'disagree')], [4, 2, 1, 1])
        paired = result['policies']['bilingual']['vs_roles']
        self.assertEqual([paired[k] for k in ('assigned', 'changed', 'unscored', 'improved', 'regressed')],
                         [4, 2, 2, 1, 1])
        self.assertEqual(result['policies']['bilingual']['vs_english']['assigned'], 0)
        self.assertEqual(result['policies']['roles']['secondary_only'], 1)
        with patch.object(bench, '_prepare', return_value=([], rows, {})):
            explanation = bench.benchmark(explain=1)
            self.assertFalse({'reference', 'labels', 'secondary'} & explanation.keys())
            self.assertEqual([h['rank'] for h in explanation['tags']], [1, 2])
            rows[0].update(labels=[None, None], secondary=[None, None])
            self.assertEqual(bench.benchmark(explain=1), explanation)
            with self.assertRaises(ValueError):
                bench.benchmark(explain=999)
