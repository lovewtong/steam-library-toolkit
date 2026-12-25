
import json
from unittest import TestCase, mock

from research.scripts import benchmark_relations as bench, relation_metrics as metrics


class TestRelationBenchmark(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.replay = bench.report()

    def test_development_is_not_independent(self):
        first, repeat = (self.replay['development'][k] for k in ('first', 'repeat'))
        self.assertEqual([first['total'], repeat['total']], [198, 180])
        for key, count in [('scope', 4), ('surface', 13), ('relation', 18)]:
            classes = repeat['methods'][key]['classes']
            self.assertEqual((classes['S']['support'], classes['S']['tp']), (27, count))
            self.assertEqual(classes['C']['tp'], 87)

    def test_paired_and_selection(self):
        data = self.replay['test']
        self.assertEqual((data['pooled']['total'], data['pooled']['unresolved']), (278, 10))
        self.assertEqual(data['changes'], {'?NS': 1, 'SNS': 4})
        self.assertEqual(data['agreement']['review_games'], 119)
        self.assertEqual((data['selective']['kept'], data['selective']['errors']), (39, 1))
        self.assertEqual((data['paired']['games'], data['paired']['positive_games']), (139, 26))
        self.assertAlmostEqual(data['paired']['delta'], 40/65 - 32/61)
        self.assertEqual(data['paired']['ci95'][0], 0.)
        self.assertAlmostEqual(data['paired']['ci95'][1], 7/33)
        self.assertEqual(data['paired']['zero_draws'], 272)
        # One unscored N -> S and nine unscored non-S -> non-S.
        self.assertAlmostEqual(data['sensitivity']['min_delta'], 40/75 - 32/70)
        self.assertAlmostEqual(data['sensitivity']['max_delta'], 42/67 - 32/62)
        self.assertFalse(data['statistical_gate']['lower_bound'])
        self.assertFalse(data['passed'])
        self.assertFalse(data['production_enabled'])
        json.dumps(data, allow_nan=False)

    def test_language_panel_and_no_evidence(self):
        data = self.replay['test']
        self.assertNotIn('nli', data['pooled']['methods'])
        self.assertNotIn('nli_adjusted', data['languages']['zh']['methods'])
        self.assertEqual(data['languages']['en']['methods']['nli']['n'], 134)
        self.assertIsNone(data['pooled']['methods']['mini']['classes']['N']['precision'])
        self.assertIsNone(data['groups']['puzzle']['methods']['relation']['classes']['S']['recall'])
        self.assertEqual(set(data['groups']), set(bench.FAMILIES))

    def test_reading_separation(self):
        with mock.patch.object(bench, '_read', wraps=bench._read) as read:
            counts, _, out = bench.predict()
            self.assertEqual(set(x.args[0] for x in read.call_args_list), {'sampling', 'inputs', 'development'})
        self.assertEqual(sum(sum(v.values()) for v in counts.values()), 168)
        self.assertEqual(len(out), 139)
        self.assertFalse(any('truth' in row for pair in out.values() for row in pair.values()))
        with self.assertRaises(ValueError):
            bench.assess(dict(list(out.items())[1:]))

    def test_invalid_development_or_selection(self):
        original = bench._read
        for key, job in (('sampling', bench.sampling), ('inputs', bench.predict), ('development', bench.development)):
            rows = original(key)
            dup = rows[:-1] + [rows[0]]
            with mock.patch.object(bench, '_read', side_effect=lambda k: dup if k == key else original(k)):
                with self.assertRaises(ValueError):
                    job()
        dev_id = original('development')[0][0]
        rows = original('sampling')
        rows[0][0] = dev_id
        with mock.patch.object(bench, '_read', return_value=rows):
            with self.assertRaises(ValueError):
                bench.sampling()

    def test_scoring_fails_closed(self):
        for x in (True, 'nan', float('inf'), float('nan'), -1.001):
            with self.assertRaises(ValueError):
                list(bench._scores('zh', [[0., .1, x], [0., .1, .2]]))
        with self.assertRaises(ValueError):
            list(bench._scores('en', [[1, 0, 0]] * 2 + [[-1, 0, 0]]))
        with self.assertRaises(ValueError):
            list(bench._scores('zh', [[0, 0, 1]] * 3))
        with self.assertRaises(ValueError):
            metrics.reference('ZZ')
        self.assertIsNone(metrics.reference('??'))
        self.assertIsNone(metrics.reference('SN'))

    def test_missing_support_and_complete_abstention(self):
        rows = [dict(id=1, lang=l, group='cards', truth=None, review=True,
                     **{m: 'N' for m in metrics.METHODS}) for l in metrics.LANGS]
        result = metrics.report(rows, draws=2)
        self.assertIsNone(result['paired']['delta'])
        self.assertIsNone(result['selective']['risk'])
        self.assertFalse(result['passed'])
        with self.assertRaises(ValueError):
            metrics.report(rows[:1])
        with self.assertRaises(ValueError):
            metrics.report(rows * 2)

    def test_nearest_center_uses_only_resolved_examples(self):
        examples = [([.9, .5, .1], 'C'), ([.1, .4, .1], 'S'), ([.2, .3, .7], 'N')]
        params = metrics.fit(examples)
        self.assertEqual(params, metrics.fit(examples + [([1, 1, 1], None)]))
        self.assertEqual(metrics.adjusted([.8, .4, 0.], params), 'C')
        with self.assertRaises(ValueError):
            metrics.fit(examples[:2])
