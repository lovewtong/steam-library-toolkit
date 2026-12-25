"""Anonymous role recovery. Deliberately keep judgments out of the scoring path."""
from copy import deepcopy
import math
import unittest
from unittest.mock import patch

from research.scripts import benchmark_role_recovery as study, fit_role_recovery as fit, role_feedback


model = study.model


class RecoveryTests(unittest.TestCase):
    def test_no_duplicate_source_when_removing_genre_and_tags(self):
        fields = ('R', False, ['RPG', 'Strategy'], [4231, 9, 122], [1, 0])
        natural = model.observe(*fields, 'natural')
        self.assertEqual(natural['support'], (1, .5, 1, 0))
        self.assertEqual(natural['context'][:2], (0, 0))
        for v, expected, current in (
                ('name', (1, .5, 0, 0), 'R'),
                ('genre', (0, .5, 1, 0), 'T'),
                ('tag', (1, 0, 1, 0), 'R'),
                ('hidden', (0, 0, 0, 0), 'T')):
            obs = model.observe(*fields, v)
            self.assertEqual(obs['support'], expected)
            self.assertEqual(obs['current'], current)
        self.assertEqual(model.observe(*fields, 'hidden')['context'], (1, .54, .54, 0))
        self.assertEqual(model.observe(*fields, 'rival')['context'], (1, .6, .6, 0))
        self.assertEqual(fields[3], [4231, 9, 122])
        self.assertEqual(fields[2], ['RPG', 'Strategy'])

    def test_never_unlock_protected_or_unknown_games(self):
        for current, protected in (('-', False), ('A', True), ('R', True)):
            for view in model.SCENARIOS:
                v = model.observe(current, protected, ['Adventure', 'RPG'], [122], [1, 0], view)
                self.assertFalse(v['eligible'])
                self.assertEqual(v['current'], current)
        for signs in (['1', 0], [False, 1], [], [0, 2], None):
            with self.assertRaises(ValueError):
                model.observe('T', False, [], [], signs, 'hidden')
        with self.assertRaises(ValueError):
            model.observe('T', False, [], [122, 122], [0, 0], 'hidden')
        for bad in (['invented'], ['unit_growth', 'unit_growth'], ['vehicle_upgrade', 'unit_growth']):
            with self.assertRaises(ValueError):
                model.design((1,), bad, {})

    def test_variants_have_equal_mass_and_no_synthetic_indicator(self):
        records = {i: ((1, float(i)), [], ('A', False, ['Action'], [19], [0, 0])) for i in range(4)}
        samples = []

        def capture(d):
            samples.append(d)
            return []

        with patch.object(fit.study.prior.training, 'fit_binary', side_effect=capture):
            fit.fit(records, [{0: 'AANN', 1: 'TTYY', 2: '????'}])
        for d in samples[-3:]:
            self.assertEqual(len(d), 12)
            self.assertEqual(len(set(x for x, _ in d)), 2)
            self.assertEqual([x[1] for x, y in d], [0.] * 6 + [1.] * 6)
        self.assertNotIn('rival', fit.TRAIN_VIEWS)
        with self.assertRaises(ValueError):
            fit.fit(records, [{1: 'TTYY'}, {1: 'TTYY'}])

    def test_anonymous_inference_rejects_private_fields_and_leaves_input_intact(self):
        entry = dict(current='A', protected=False, genres=['Action'], tags=[19],
                     en='Level up your character and complete optional side quests.',
                     zh='在冒险的路上培养角色，完成支线任务并探索未知的森林，和朋友一起寻找古老的宝藏。')
        old = deepcopy(entry)
        with patch.object(model.core.runtime, 'load_components', side_effect=AssertionError):
            for invalid in (dict(entry, appid=1), dict(entry, protected=1), dict(entry, zh='')):
                with self.assertRaises(ValueError):
                    model.replay([invalid], None)
        features = [[[[0.] * 8, [0.] * 3] for _ in range(4)], dict(en=[], zh=[])]
        with patch.object(model.core, 'encode', return_value=[features] * 2):
            a, b = model.replay([entry, dict(entry, en=entry['en'] + ' https://example.org/RPG')], None)
        self.assertEqual(a, b)
        self.assertIn('character_growth', a['mechanics'])
        self.assertIsNone(a['suggestion'])
        self.assertEqual(old, entry)


class RecoveryPanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = study.predict()

    def test_retrain_from_history(self):
        records, folds = fit.history()
        self.assertEqual([len(f) for f in folds], [111, 85, 37, 69, 169, 187, 200, 179, 155])
        self.assertFalse(set(records) & {v[0] for v in study._read('sampling')})
        self.assertEqual(fit.fit(records, folds), model.parameters())

    def test_logit_identity_and_source_invariance(self):
        params = model.parameters()
        self.assertEqual(len(set(model.COLUMNS)), len(model.COLUMNS))
        for r in list(self.rows.values())[:6]:
            for scenario, v in r['views'].items():
                for task in model.TASKS:
                    terms = model.contributions(r['record'], params, scenario, task)
                    self.assertAlmostEqual(v['scores']['paired'][task],
                                           model.previous.model.sigmoid(sum(terms.values())))
                for m in ('text', 'mechanics'):
                    self.assertEqual(v['scores'][m], r['views']['natural']['scores'][m])
                self.assertTrue(all(math.isfinite(p) and 0 <= p <= 1
                                    for scores in v['scores'].values() for p in scores.values()))
            self.assertIsNone(r['suggestion'])

    def test_no_answer_access_and_no_masked_games_in_queue(self):
        read = study._read

        def guard(name):
            self.assertIn(name, ('sampling', 'holdout'))
            return read(name)

        with patch.object(study, '_read', side_effect=guard), patch.object(
                fit, 'history', side_effect=AssertionError):
            rows = study.predict()
            for method in model.METHODS:
                result = study.queue(rows, method=method, budget=len(rows))
                ids = {item['appid'] for item in result}
                self.assertEqual(ids, {i for i, r in rows.items() if study.eligible(r)})
                self.assertTrue(all(t['current'] not in ('R', '-') and t['suggestion'] is None for t in result))
                self.assertEqual(result, sorted(result, key=lambda v: (-v['score'], v['appid'])))
            original = deepcopy(next(r for r in rows.values() if study.eligible(r)))
            fake = {n: deepcopy(original) for n in range(5, 0, -1)}
            fake[1]['related'] = True
            fake[2]['views']['natural']['current'] = 'R'
            fake[3]['views']['natural']['eligible'] = False
            self.assertEqual([r['appid'] for r in study.queue(fake)], [4, 5])
        with self.assertRaises(ValueError):
            study.queue(rows, budget=True)

    def test_tiers_and_paired_replay(self):
        rows = {i: r for i, r in self.rows.items() if study.eligible(r)}
        marks = study.assess(self.rows)
        result = study.measure(rows, marks)
        ranks = study.review_tiers(rows, marks)
        for t, buckets in ranks.items():
            self.assertEqual(sum(sum(x.values()) for x in buckets.values()), len(rows))
            for method in ('paired', 'observed'):
                for key, field in [('positive', 'tp'), ('negative', 'fp'), ('unknown', 'flagged_unknown')]:
                    self.assertEqual(buckets['both'][key] + buckets[method + '_only'][key], result[t][method][field])
        paired = study.paired_ap(rows, marks, draws=25)
        self.assertEqual(paired, study.paired_ap(dict(reversed(rows.items())), marks, draws=25))
        y = result['any_role']
        if y['paired']['positives']:
            self.assertAlmostEqual(paired['delta'], y['paired']['average_precision'] - y['observed']['average_precision'])
        for label in ('????', 'AANN'):
            a = study.paired_ap(rows, dict.fromkeys(rows, label), draws=5)
            self.assertIsNone(a['ci95'])
        with patch.dict(study.DIGESTS, holdout='x'), self.assertRaises(ValueError):
            study.assess(self.rows)

    def test_answers_bind_to_one_unmodified_panel(self):
        key, ids = role_feedback.panel(self.rows, study='318')
        response = dict(version=1, key=key, rows=[dict(id=k, main='', rpg='') for k in ids])
        response['rows'][0].update(main='R', rpg='N')
        response['rows'][1].update(main='T', rpg='Y')
        response['rows'][2].update(main='?', rpg='N')
        with patch.object(study, 'assess', side_effect=AssertionError):
            result = role_feedback.compare(self.rows, response, study='318')
        self.assertEqual(result['disagreements'][0]['reasons'], ['inconsistent_answers'])
        self.assertEqual([result['tasks'][t]['answered'] for t in model.TASKS], [2, 1, 1])
        with self.assertRaises(ValueError):
            role_feedback.compare(self.rows, dict(response, key='f' * 64), study='318')


if __name__ == '__main__':
    unittest.main()
