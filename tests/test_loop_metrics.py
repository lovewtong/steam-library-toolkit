import unittest

from research.scripts import loop_metrics


def _game(en, zh):
    """Each triple contains declaration, mechanics and loops in order."""
    return {lang: dict(zip(('declaration', 'mechanics', 'loops'), triple))
            for lang, triple in [('en', en), ('zh', zh)]}


class LoopMetricsTests(unittest.TestCase):
    def test_pooled_and_language_confusion_and_restricted_scores(self):
        predictions = {1: _game('SCC', 'CSS'), 2: _game('NNC', 'SNN'),
                       3: _game('SCN', 'SSN'), 4: _game('CCC', 'CCC'),
                       5: _game('CCC', 'CCC')}
        votes = {1: dict(en='CC', zh='SS'), 2: dict(en='NN', zh='SS'),
                 3: dict(en='CC', zh='NN'), 4: dict(en='CS', zh='?C'),
                 5: dict(en='??', zh='N?')}
        report = loop_metrics.report(predictions, votes, 100)
        pooled = report['pooled']
        self.assertEqual((pooled['total'], pooled['scored'], pooled['unresolved']), (10, 6, 4))
        self.assertEqual(pooled['counts'], dict(C=2, S=2, N=2))
        self.assertEqual(report['en']['counts'], dict(C=2, S=0, N=1))
        self.assertEqual(report['zh']['counts'], dict(C=0, S=2, N=1))
        self.assertEqual(report['bootstrap']['games'], 3)
        self.assertEqual(report['en']['methods']['loops']['macro_f1'], .25)
        loops = pooled['methods']['loops']
        self.assertEqual(loops['confusion'], {
            'C': dict(C=1, S=0, N=1), 'S': dict(C=0, S=1, N=1), 'N': dict(C=1, S=0, N=1)})
        self.assertEqual(loops['core'], dict(tp=1, fp=1, fn=1, precision=.5, recall=.5, f1=.5))
        self.assertAlmostEqual(loops['macro_f1'], (.5 + 2 / 3 + .4) / 3)
        restricted = loops['c_vs_s']
        self.assertEqual((restricted['n'], restricted['correct'], restricted['accuracy']), (4, 2, .5))
        self.assertEqual(restricted['core']['precision'], 1)
        self.assertEqual(restricted['core']['recall'], .5)
        self.assertAlmostEqual(restricted['macro_f1'], 2 / 3)

    def test_unresolved_channels_are_never_negatives(self):
        r = loop_metrics.report({1: _game('CCC', 'NNN')}, {1: dict(en='??', zh='NS')})
        self.assertEqual(r['pooled']['unresolved'], 2)
        self.assertEqual(r['pooled']['counts'], dict(C=0, S=0, N=0))
        for method in r['pooled']['methods'].values():
            self.assertIsNone(method['macro_f1'])
            self.assertIsNone(method['core']['precision'])
            self.assertEqual(method['core']['fp'], 0)
        self.assertIsNone(r['bootstrap']['vs_declaration']['ci95'])
        self.assertFalse(r['primary_passed'])

    def test_paired_bootstrap_keeps_languages_together(self):
        # Reversing the languages leaves the same contingency table in each
        # game. Resampling individual channels would widen both intervals.
        predictions = {1: _game('SCC', 'CCN'), 2: _game('CCN', 'SCC')}
        votes = {1: dict(en='CC', zh='SS'), 2: dict(en='SS', zh='CC')}
        b = loop_metrics.report(predictions, votes)['bootstrap']
        self.assertEqual((b['draws'], b['seed'], b['games']), (5000, 322, 2))
        self.assertEqual(b['vs_declaration'], dict(delta=1, ci95=[1, 1]))
        delta = 1 - 2 / 3
        self.assertEqual(b['vs_mechanics'], dict(delta=delta, ci95=[delta, delta]))

    def test_pass_requires_support_precision_and_positive_lower_bound(self):
        predictions = {i: _game('CSC', 'SSC') for i in range(1, 6)}
        votes = {i: dict(en='CC', zh='CC') for i in predictions}
        good = loop_metrics.report(predictions, votes, 500)
        self.assertEqual(good['pooled']['core_games'], 5)
        self.assertTrue(good['primary_passed'])
        votes[1]['zh'] = '?C'
        self.assertFalse(loop_metrics.report(predictions, votes, 500)['primary_passed'])
        votes[1]['zh'] = 'CC'
        votes[6] = dict(en='SS', zh='??')
        predictions[6] = _game('SSC', 'CCC')
        less_precise = loop_metrics.report(predictions, votes)
        self.assertGreater(less_precise['bootstrap']['vs_declaration']['ci95'][0], 0)
        self.assertFalse(less_precise['primary_passed'])
        predictions = {i: _game('CSC', 'CSC') for i in votes}
        predictions[1] = _game('CSC', 'SSC')
        uncertain = loop_metrics.report(predictions, votes, 500)
        self.assertGreater(uncertain['bootstrap']['vs_declaration']['delta'], 0)
        self.assertEqual(uncertain['bootstrap']['vs_declaration']['ci95'][0], 0)
        self.assertFalse(uncertain['primary_passed'])
        self.assertEqual(uncertain, loop_metrics.report(dict(reversed(predictions.items())), votes, 500))

    def test_reject_malformed_or_unpaired_inputs_even_if_unresolved(self):
        p = {1: _game('CSN', 'NSC')}
        v = {1: dict(en='??', zh='SS')}
        for predictions, votes in [
                ({}, {}), (p, {}), ({True: p[1]}, v), (p, {1.0: v[1]}),
                ({0: p[1]}, {0: v[1]}), (p, {2: v[1]}), (p, {1: dict(en='CC')}),
                ({1: dict(p[1], fr={})}, v), ({1: _game('CS', 'NSC')}, v),
                ({1: _game('CS?', 'NSC')}, v), (p, {1: dict(v[1], en='C')}),
                (p, {1: dict(v[1], en='AA')}), (p, {1: dict(v[1], en=None)})]:
            with self.subTest(predictions=predictions, votes=votes), self.assertRaises(ValueError):
                loop_metrics.report(predictions, votes)
        for draws in [0, -1, 2.5, True]:
            with self.subTest(draws=draws), self.assertRaises(ValueError):
                loop_metrics.report(p, v, draws)
