"""Synthetic checks for sampling, reference separation and paired reporting."""
import unittest
from unittest.mock import patch

from research.scripts import benchmark_roles as bench


def windows():
    return {str(k): [] for k in bench.WINDOWS}


def example(i=1):
    return {'window': 1774000, 'group': 'combat', 'appid': i, 'state': 'available',
            'genres': ['Action'], 'tags': [1774, 1646, 19, 21, 492], 'hits': [], 'actions': [],
            'roles': [], 'labels': ['动作/冒险'] * 2, 'secondary': ['射击'] * 2}


class GameplayRoleBenchmarkTests(unittest.TestCase):
    def test_draw_uses_first_window_and_both_categories_only(self):
        data = windows()
        data['3799000'] = [[11, [3799]], [12, [3799, 1664]], [13, [11014, 1664]], [14, [3799, 11014]]]
        data['11014000'] = [[11, [3799, 1664]]]
        data['1663000'] = [[13, [1663, 3955]], [15, [1774, 1646]], [16, [1774, 1664]]]
        self.assertEqual(bench.draw(data, {12}), [('narrative', 3799000, 13), ('combat', 1663000, 15)])
        for bad in ([True, [1663, 3955]], [19, [1663, 1663]], [19, [1, 2, 3, 4, 5, 6]]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                bench.draw({**data, '3799000': [bad]}, set())
        del data['1663000']
        with self.assertRaises(ValueError):
            bench.draw(data, set())

    def test_secondary_and_unscored_changes_use_separate_denominators(self):
        rows = [example(), dict(example(2), labels=['射击'] * 2, secondary=[None, None]),
                dict(example(3), labels=['策略'] * 2), dict(example(4), labels=['RPG', '策略']),
                dict(example(5), labels=[None, None], secondary=[None, None]),
                {'window': 1774000, 'group': 'combat', 'appid': 6, 'state': 'age_screen'}]
        choices = dict(v2='动作/冒险', corroborated='射击', guard='动作/冒险', roles='动作/冒险', reason='test')
        with patch.object(bench.gameplay_roles, 'decide', return_value=choices) as decide:
            report = bench.evaluate(rows)
        self.assertEqual(decide.call_count, 5)
        self.assertTrue(all(call == decide.call_args for call in decide.call_args_list))
        self.assertEqual([report[k] for k in ('selected', 'available', 'scored', 'insufficient', 'disagree',
                                               'agreed_secondary')], [6, 5, 3, 1, 1, 2])
        policy = report['policies']['corroborated']
        self.assertEqual((policy['correct'], policy['secondary_only']), (1, 2))
        self.assertEqual(policy['vs_v2']['new_secondary_misses'], 2)
        main = report['policies']['roles']
        self.assertEqual(main['vs_v2']['assigned'], 0)
        delta = main['vs_corroborated']
        self.assertEqual([delta[k] for k in ('assigned', 'changed', 'improved', 'regressed', 'different_miss')],
                         [5, 3, 1, 1, 1])
        self.assertEqual([x['appid'] for x in report['examples'] if not x['reference']], [4, 5])
        self.assertIn('roles', report['examples'][0]['vs_corroborated'])
        self.assertNotIn('roles', report['examples'][0]['vs_v2'])

    def test_reject_injected_fields_bad_evidence_and_unpaired_rows(self):
        row = example()
        for bad in (dict(roles=[{'text': 'unexpected'}]), dict(state='age_screen'), dict(roles=None),
                    dict(title='unexpected'), dict(group='narrative'), dict(labels=[]), dict(roles=[{}])):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                bench.evaluate([dict(row, **bad)])
        with self.assertRaises(ValueError):
            bench.evaluate([row, row])
        with self.assertRaises(ValueError):
            bench.evaluate([])

    def test_explanation_checks_full_draw_but_does_not_show_labels(self):
        data = windows()
        data['1774000'] = [[1, [1774, 1646]]]
        fixture = {'windows': data, 'rows': [example()]}
        with patch.object(bench, '_excluded', return_value=set()), \
                patch.object(bench.core.calibration, '_read', return_value=(fixture, 'mock')):
            explanation = bench.benchmark(explain=1)
            self.assertEqual(set(explanation), {'appid', 'choices', 'eligible', 'roles', 'hits', 'tags'})
            self.assertEqual(set(explanation['choices']), {'v2', 'corroborated', 'guard', 'roles', 'reason'})
            fixture['rows'][0].update(labels=[None, None], secondary=[None, None])
            self.assertEqual(bench.benchmark(explain=1), explanation)
            with self.assertRaises(ValueError):
                bench.benchmark(explain=2)
            data['1774000'].append([2, [1774, 1646]])
            with self.assertRaises(ValueError):
                bench.benchmark(explain=1)
