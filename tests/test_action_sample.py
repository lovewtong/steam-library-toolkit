"""Frozen samples are intentionally separate from synthetic action matcher tests."""
from copy import deepcopy
import json
from unittest.mock import patch
import unittest

from research.scripts import benchmark_actions as bench, compare_action_locales as locales


class ActionSampleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = bench.benchmark()
        cls.groups = cls.report['groups']

    def test_sampling_and_evidence_boundary(self):
        self.assertEqual(self.report['fixture_sha256'],
                         '6bacca7f35dff3140c6672a2dd0d0521959227d69d5d52eb075d4d8bbec49409')
        self.assertEqual(self.report['excluded_ids'], 4496)
        dev, fresh, _ = bench._prepare()
        self.assertEqual((len(dev), len(fresh)), (112, 72))
        self.assertFalse({r['appid'] for r in fresh} & {r['appid'] for r in dev})
        self.assertEqual(len({r['appid'] for r in fresh}), 72)
        self.assertEqual(bench.benchmark(explain=3173920), {'appid': 3173920, 'state': 'no_english'})
        for row in fresh:
            if row['state'] != 'available':
                continue
            clean = dict(row, labels=[None, None], secondary=[None, None])
            self.assertEqual(bench._explain(row), bench._explain(clean))

    def test_do_not_use_development_gain_as_holdout_gain(self):
        for group, sizes, coverage, scores, outcomes in (
                ('development_gaps', [29, 29, 0, 0, 29], [0, 12, 22, 7, 7, 0], [0, 0, 20, 20], [20, 20, 0, 0, 0]),
                ('development', [112, 112, 8, 10, 94], [19, 50, 53, 19, 15, 3], [26, 45, 63, 64], [23, 20, 1, 0, 2]),
                ('narrative', [36, 31, 1, 0, 30], [12, 27, 14, 12, 8, 0], [6, 17, 17, 18], [3, 2, 1, 0, 0]),
                ('combat', [36, 35, 4, 0, 31], [1, 27, 8, 15, 7, 2], [11, 13, 16, 20], [9, 7, 0, 1, 1])):
            with self.subTest(group=group):
                result = self.groups[group]
                self.assertEqual([result[k] for k in ('selected', 'available', 'insufficient', 'disagree', 'scored')],
                                 sizes)
                self.assertEqual([result['coverage'][k] for k in ('previous_actions', 'zh_available', 'en',
                                                                  'zh', 'both', 'conflict')], coverage)
                self.assertEqual([result['policies'][k]['correct'] for k in ('v2', 'roles', 'english', 'bilingual')],
                                 scores)
                delta = result['policies']['bilingual']['vs_roles']
                self.assertEqual([delta[k] for k in ('assigned', 'improved', 'regressed', 'different_miss',
                                                      'unscored')], outcomes)
        self.assertEqual(self.groups['development_gaps']['reasons'],
                         {'no_evidence': 7, 'multiple_categories': 2, 'both': 7, 'english_only': 13})

    def test_language_can_add_or_withhold_a_suggestion(self):
        expected = {
            1140290: ('english_only', '休闲/益智', '休闲/益智'),
            3324320: ('language_conflict', '射击', '动作/冒险'),
            1141120: ('multiple_categories', '动作/冒险', '动作/冒险'),
            2293640: ('chinese_only', '动作/冒险', '射击'),
            2016820: ('chinese_only', '模拟经营', '休闲/益智'),
        }
        for aid, decision in expected.items():
            result = bench.benchmark(explain=aid)
            self.assertFalse({'reference', 'secondary', 'labels'} & result.keys())
            self.assertEqual(tuple(result['choices'][k] for k in ('reason', 'english', 'bilingual')), decision)

    def test_secondary_language_analysis_only_uses_joint_consensus(self):
        comparison = locales.sensitivity()
        self.assertEqual(comparison['ratings_sha256'],
                         '8db83bb6c66b21a5496acb2d84e3c56441c389a465c4e7064051bf8bb1373b5e')
        n, c = (comparison['groups'][k] for k in ('narrative', 'combat'))
        self.assertEqual((n['paired'], c['paired']), (24, 23))
        self.assertEqual([i['appid'] for i in n['different_references']], [2293640])
        self.assertEqual(c['different_references'], [])
        self.assertEqual(n['correct']['bilingual'], {'en': 13, 'zh': 14})
        self.assertEqual(c['correct']['bilingual'], {'en': 15, 'zh': 15})
        original = json.loads(locales.FIXTURE.read_bytes())
        for change in ('duplicate', 'omitted', 'foreign_id', 'invalid_label', 'wrong_source'):
            modified = deepcopy(original)
            entries = modified['ratings']
            if change == 'duplicate':
                entries.append(entries[0])
            elif change == 'omitted':
                entries.pop()
            elif change == 'foreign_id':
                entries[0][0] = 1140290
            elif change == 'invalid_label':
                entries[0][1] = 'unknown'
            else:
                modified['source_sha256'] = 'other'
            with patch.object(bench, 'benchmark', return_value=self.report), \
                    patch.object(locales, 'FIXTURE') as fixture, self.assertRaises(ValueError):
                fixture.read_bytes.return_value = json.dumps(modified).encode()
                locales.sensitivity()
