"""Verify the source decomposition without using outcomes to train or rank new games."""
import math
import unittest
from unittest.mock import patch

from research.scripts import benchmark_source_role as study, fit_source_role as training, role_feedback
from research.scripts import diagnose_role_support as sensitivity


class SourceRoleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = study.predict()

    def test_raw_conditionals_have_different_training_populations(self):
        for code, direct, conditional, presence, fraction in (
            ('RRYY', 0, None, 1, 0), ('TTYY', 1, 1, 1, 1), ('AANN', 0, 0, 0, None),
            ('AA?N', None, None, None, None), ('AMYY', None, None, 1, None),
            ('????', None, None, None, None)
        ):
            labels = training.targets(code)
            self.assertEqual([labels[k] for k in ('direct', 'conditional', 'presence', 'fraction')],
                             [direct, conditional, presence, fraction])

    def test_training_rebuild_and_disjoint_ids(self):
        x, groups = training.history()
        self.assertEqual(len(groups), 8)
        self.assertEqual(len(x), 1037)
        self.assertFalse(set(x) & {v[0] for v in study._read('sampling')})
        self.assertEqual(training.fit(x, groups), study.model.parameters())
        with self.assertRaises(ValueError):
            training.fit_heads(x, groups + groups[:1], ('direct',))
        self.assertEqual(training.diagnose_previous()['positive_paths'],
                         {'low_conditional': 21, 'suppressed': 7})

    def test_calibration_never_sees_held_labels(self):
        x = {i: ((1.,), ()) for i in (1, 2, 3)}
        groups = [{i: 'AANN'} for i in x]
        trained = []

        def fake_fit(examples, groups, keys):
            trained.append(set().union(*groups))
            return {k: (0.,) for k in keys}

        with patch.object(training, 'fit_heads', side_effect=fake_fit):
            rows = list(training.cross_scores(x, groups))
        for (i, s, y), ids in zip(rows, trained, strict=True):
            self.assertEqual(ids, set(x) - {i})
            self.assertEqual((s, y), (.25, 0))

    def test_review_is_blind_and_prior_batches_are_rejected(self):
        def guard(fn):
            def read(key):
                self.assertIn(key, ('sampling', 'holdout'))
                return fn(key)
            return read

        with patch.object(study, '_read', side_effect=guard(study._read)), patch.object(
                study.previous, '_read', side_effect=guard(study.previous._read)), patch.object(
                study.prior, '_read', side_effect=guard(study.prior._read)), patch.object(
                training, 'history', side_effect=AssertionError):
            rows = study.predict()
            for key in study.RANKS:
                q = study.queue(rows, key, 20)
                self.assertEqual(len(q), 20)
                self.assertEqual(q, sorted(q, key=lambda x: (-x['score'], x['appid'])))
                self.assertTrue(all(study.eligible(rows[item['appid']]) and item['suggestion'] is None for item in q))
            key, mapping = role_feedback.panel(rows, study='317')
            entries = [dict(id=code, main='', rpg='') for code in mapping]
            entries[0].update(main='R', rpg='N')
            response = dict(version=1, key=key, rows=entries)
            self.assertEqual(role_feedback.compare(rows, response, study='317')['primary_answered'], 1)
            for batch in ('315', '316'):
                with self.assertRaises(ValueError):
                    role_feedback.compare(rows, response, study=batch)

    def test_sources_and_interventions_cannot_modify_pure_scores(self):
        rows = study._read('holdout')[:4]
        copied = [[i + 1, 'role', 2023, ['RPG'], [122], True, False, r[7], r[8], r[9]]
                  for i, r in enumerate(rows)]
        result = study.replay(copied)
        self.assertEqual(study.queue(result, 'supported', 20), [])
        for original, altered in zip(rows, result.values(), strict=True):
            a, b = self.rows[original[0]]['estimates'], altered['estimates']
            for name in set(study.RANKS) - {'supported'}:
                self.assertEqual(a['secondary'][name], b['secondary'][name])
            self.assertIsNone(b['suggestion'])
            self.assertEqual(b['secondary']['forward'], (1 - b['primary']) * b['conditional'])
            self.assertEqual(b['secondary']['reverse'], b['presence'] * b['fraction'])
            self.assertEqual(set(altered['ablation']['gate'].values()), {altered['lexical']['current']})

    def test_link_text_is_not_a_genre_declaration(self):
        base = dict(current='A', protected=False, genres=[], tags=[],
                    en='Collect coins and solve mysteries along the river.',
                    zh='沿着河流收集散落的金币，破解沿途的谜题，和朋友们一起寻找隐藏在森林深处的宝藏。')
        rows = [base, dict(base, en='https://example.org/RPG ' + base['en']),
                dict(base, en='This is an RPG. ' + base['en'])]
        with patch.object(study.model.core, 'encode', return_value=[study._read('holdout')[0][-1]] * 3):
            plain, linked, declared = study.model.replay(rows, None)
        self.assertEqual(plain, linked)
        self.assertNotEqual(plain['support'], declared['support'])

    def test_refitted_ablation_recovers_both_endpoints_and_keeps_unknowns(self):
        report = sensitivity.report()
        scores = study.measure(self.rows, study.assess(self.rows))
        for name, original in (('text', 'reverse'), ('all', 'supported')):
            stats = report['all'][name]
            self.assertEqual({k: stats[k] for k in scores[original]}, scores[original])
            for k in ('n', 'positives', 'unknown', 'tp', 'fp', 'flagged_unknown'):
                self.assertEqual(stats[k], sum(report[g][name][k] for g in ('original_rpg', 'original_other')))
        self.assertEqual(sensitivity.features((1, 5), (2, 3, 4, 5), 'support_only'), ((1,), (2, 3, 4, 5)))
        self.assertEqual(sensitivity.features((1, 5), (2, 3, 4, 5), 'catalog'), ((1, 5), (2, 3)))
        with patch.object(training, 'history', return_value=({123: ()}, [])), self.assertRaises(ValueError):
            sensitivity.refit({123: {}})
        sample = sensitivity.measure({1: .9, 2: .8, 3: .5}, [1, 2, 3], {1: None, 2: 1, 3: 0})
        self.assertEqual((sample['flagged_unknown'], sample['hits'], sample['fp'], sample['reviewed']), (1, 1, 1, 3))

    def test_score_and_bootstrap_boundaries(self):
        for v in (-1, 2, math.inf, math.nan, True):
            with self.assertRaises(ValueError):
                study.model.logit_input(v)
        for n in (-1, True, 0):
            with self.assertRaises(ValueError):
                study.queue(self.rows, 'reverse', n)
        with patch.dict(study.DIGESTS, holdout='0' * 64), self.assertRaises(ValueError):
            study.assess(self.rows)
        for label in ('????', 'AANN'):
            a = study.paired_ap(self.rows, dict.fromkeys(self.rows, label), draws=8)
            self.assertIsNone(a['ci95'])
            self.assertIsNone(a['delta'])
        marks = study.assess(self.rows)
        stats = study.measure(self.rows, marks)
        pair = study.paired_ap(self.rows, marks, draws=32)
        self.assertAlmostEqual(pair['delta'],
                               stats['reverse']['average_precision'] - stats['forward']['average_precision'])
        self.assertEqual(stats['reverse']['average_precision'], stats['calibrated']['average_precision'])
        self.assertEqual(pair, study.paired_ap(dict(reversed(self.rows.items())), marks, draws=32))


if __name__ == '__main__':
    unittest.main()
