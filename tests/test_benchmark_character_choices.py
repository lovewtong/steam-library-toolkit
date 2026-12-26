"""Inputs, outcomes, reading coverage and paired comparisons stay separate."""
import unittest
from unittest.mock import patch

from research.scripts import benchmark_character_choices as bench, choice_context, character_choices as choices


class BenchmarkTests(unittest.TestCase):
    def test_explain_without_answers_or_future_panels(self):
        read = bench._read
        for replication in (False, True):
            def only_inputs(k, rep=False):
                self.assertIn(k, ('sampling', 'inputs'))
                self.assertTrue(replication or not rep)
                return read(k, rep)

            with patch.object(bench, '_read', side_effect=only_inputs):
                rows = bench.predict(replication)
            self.assertTrue(all(v['suggestion'] is None for v in rows.values()))
        first = {i for i, _, _ in read('sampling')}
        self.assertTrue(first.isdisjoint(i for i, _, _ in read('sampling', True)))

    def test_primary_replay(self):
        initial = bench.report()
        self.assertEqual(initial['n'], 87)
        self.assertFalse(initial['criteria_met'])
        self.assertEqual(initial['ratings']['YY'], 21)
        self.assertEqual(initial['ratings']['NN'], 130)
        self.assertEqual(initial['positives'], 15)
        self.assertEqual(initial['game_hits']['roles'], 7)
        self.assertEqual(initial['scores']['roles']['tp'], 10)
        self.assertEqual(initial['scores']['roles']['pending_hits'], 1)
        self.assertLess(initial['paired']['ci95'][0], 0)

    def test_criteria_and_denominators(self):
        for replication, method in ((False, 'roles'), (True, 'guarded_union')):
            result = bench.report(replication)
            self.assertEqual(result['candidate'], method)
            scores = result['scores']
            self.assertAlmostEqual(result['paired']['delta'], scores[method]['f1'] - scores['baseline']['f1'])
            for k, score in scores.items():
                keys = ('tp', 'fp', 'fn', 'tn', 'pending_hits', 'pending_misses')
                self.assertEqual(sum(score[key] for key in keys), result['n'] * 2)
                self.assertEqual(score['tp'] + score['fn'], result['ratings']['YY'])
                self.assertEqual(score['fp'] + score['tn'], result['ratings']['NN'])
                for key in keys:
                    for group in ('languages', 'strata'):
                        self.assertEqual(score[key], sum(s[k][key] for s in result[group].values()))
                self.assertLessEqual(score['f1_bounds'][0], score['f1'])
                self.assertGreaterEqual(score['f1_bounds'][1], score['f1'])

    def test_agreement_and_uncertainty(self):
        for v in ('??', 'YN', 'NY', '?N', 'Y?', 'N?', '?Y'):
            self.assertEqual(bench._vote(v), '?')
        self.assertIsNone(bench.paired({}, {}, 10)['ci95'])
        with self.assertRaises(ValueError):
            bench.paired({}, {}, True)
        blank = bench.scores({}, {})['roles']
        self.assertIsNone(blank['precision'])
        self.assertIsNone(blank['f1'])
        self.assertEqual(bench._stats(4, 0, 0, 1, 1, 1)['f1_bounds'], [.8, 1.])

    def test_degraded_scores_preserve_decision_near_cutoff(self):
        def flags(scores):
            return bench._channel([[], [], [], [], False, scores, []])['flags']
        for val in (True, False):
            self.assertEqual(flags([.9, .86, .04, val])['semantic'], val)
        for scores in ([.9, .7, .2, False], [.9, .9, .1, True], [.6, .5, .1, True],
                       [.9, .7, .2, 1], [float('nan'), .7, .2, True]):
            with self.assertRaises(ValueError):
                flags(scores)
        row = bench._channel([['broad'], [], ['boundary'], [], True, None, []])
        self.assertTrue(row['flags']['baseline'])
        self.assertFalse(row['flags']['guarded_union'])

    def test_sample_and_rating_integrity(self):
        rows = bench.predict()
        with self.assertRaises(ValueError):
            bench.assess(rows, True)
        with patch.dict(bench.PINS, inputs='unexpected'), self.assertRaises(ValueError):
            bench.predict()
        original = bench._read
        vals = original('inputs')
        with patch.object(bench, '_read', side_effect=lambda key, rep=False:
                          vals + vals[:1] if key == 'inputs' else original(key, rep)), self.assertRaises(ValueError):
            bench.predict()


class ReviewCautions(unittest.TestCase):
    def test_recipient_and_automatic_context(self):
        for lang, s, reason in (
            ('en', 'Distribute skill points among stats and tower skills.', 'non_character_target'),
            ('zh', '为防御塔分配技能点。', 'non_character_target'),
            ('en', 'Your character will automatically choose a class.', 'automatic_or_random'),
            ('zh', '系统随机分配属性点。', 'automatic_or_random'),
            ('en', 'Choose a class of spaceships.', 'non_character_target'),
            ('en', 'Choose a class. Then upgrade your towers.', None),
            ('zh', '先打造武器，随后选择职业。', None),
        ):
            with self.subTest(text=s):
                t = choices.prior.spans.mask_quoted(s)
                hits = choices.extract(t, lang)['hits']
                self.assertTrue(hits)
                c = choice_context.review(t, lang, hits)
                self.assertEqual(c['unflagged'], reason is None)
                if reason:
                    self.assertIn(reason, c['checks'][0]['flags'])
                self.assertEqual(hits, choices.extract(t, lang)['hits'])
                self.assertNotIn(s, str(c))

    def test_do_not_apply_one_warning_to_every_action(self):
        t = 'Automatically choose a class. Later you can allocate skill points.'
        hits = choices.extract(t, 'en')['hits']
        verdict = choice_context.review(t, 'en', hits)
        self.assertTrue(verdict['unflagged'])
        self.assertEqual([i['flags'] for i in verdict['checks']], [['automatic_or_random'], []])
