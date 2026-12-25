"""Eight-class decisions must be blind, paired, aligned and read-only."""
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

from research.scripts import benchmark_general as bench, general_model as model


def signals(winner):
    return {k: [1 if c == winner else 0 for c in model.CLASSES] for k in model.SOURCES}


PARAMS = dict(beta=12, simple={'q': 0.92}, cumulative={'q': 0.9})


class GeneralModelTests(TestCase):
    def test_model_accepts_all_starting_classes(self):
        for old in model.CLASSES:
            for winner in model.CLASSES:
                r = model.decide(old, False, signals(winner), PARAMS)
                self.assertTrue(r['eligible'])
                self.assertEqual(r['labels']['cumulative'], winner)
                self.assertIsNone(r['suggestion'])

    def test_protected_and_unknown_are_immutable(self):
        for old, protected in [('D', True), ('-', True), ('-', False)]:
            r = model.decide(old, protected, signals('R'), PARAMS)
            self.assertFalse(r['eligible'])
            self.assertEqual(set(r['labels'].values()), {old})
            self.assertEqual(bench.review({1: dict(related=False, result=r)}), [])

    def test_role_vote_is_not_a_write(self):
        votes = signals('R')
        votes['nli'] = signals('P')['nli']
        r = model.decide('S', False, votes, PARAMS)
        self.assertEqual(r['labels']['cost'], 'R')
        self.assertEqual(r['labels']['nli_agreement'], 'S')
        self.assertIsNone(r['suggestion'])

    def test_ties_are_retained_in_sets_but_cannot_change_labels(self):
        r = model.decide('T', False, signals('?'), PARAMS)
        self.assertEqual(r['reason'], 'tied')
        self.assertEqual(set(r['labels'].values()), {'T'})
        self.assertEqual(set(r['sets']['cumulative']), set(model.CLASSES))
        self.assertEqual(model.ahead({'A': .5, 'P': .25, 'R': .25}, 'P'), .5)

    def test_equal_decimal_means_stay_tied(self):
        data = signals('A')
        for name in model.HEADS:
            data[name + '_lex'] = [.8, .6] + [0] * 6
            data[name + '_fp'] = [.1, .3] + [0] * 6
        r = model.decide('M', False, data, PARAMS)
        self.assertEqual(r['probabilities']['A'], r['probabilities']['S'])
        self.assertEqual(r['reason'], 'tied')
        for key in ('weighted', 'cost', 'simple', 'cumulative', 'nli_agreement'):
            self.assertEqual(r['labels'][key], 'M')

    def test_fit_disjointness_and_invalid_scores(self):
        sample = [1, 'S', [0] * 8]
        with self.assertRaises(ValueError):
            model.fit([sample], [sample])
        for bad in (True, 'A', 101, float('nan'), float('inf')):
            with self.assertRaises(ValueError):
                model.scores([bad] * 8)
        with self.assertRaises(ValueError):
            model.scores([0] * 7)
        with self.assertRaises(ValueError):
            model.decide('A', 1, signals('P'), PARAMS)
        with self.assertRaises(ValueError):
            model.decide('A', False, dict(signals('P'), title='leak'), PARAMS)

    def test_macro_score_includes_classes_with_no_predictions(self):
        s = bench.accuracy([('A', 'A'), ('D', 'A')])
        self.assertEqual(s['classes'], 2)
        self.assertEqual(s['macro_recall'], .5)
        self.assertAlmostEqual(s['macro_f1'], 1 / 3, places=5)
        self.assertIsNone(bench.accuracy([])['macro_f1'])


class GeneralBenchmarkTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = bench.predict()
        cls.refs = bench.assess(cls.rows)

    def test_predictions_never_read_assessment(self):
        bench.fit.cache_clear()
        original = bench._read
        with patch.object(bench, '_read', side_effect=lambda k: original(k) if k != 'assessment'
                          else self.fail('Holdout readings leaked')):
            rows = bench.predict()
            self.assertEqual(rows, self.rows)
            self.assertEqual(len(bench.review(rows, reverse=True)), 8)
        params, seen = bench.fit()
        self.assertEqual(params['train'], 854)
        self.assertEqual(params['simple']['n'], 163)
        self.assertTrue(seen.isdisjoint(rows))

    def test_wrong_ids_or_bad_review_codes(self):
        data = bench._read('assessment')
        for bad in (data[::-1], data[:-1], [[data[0][0], 'RRZY'], *data[1:]]):
            with patch.object(bench, '_read', return_value=bad), self.assertRaises(ValueError):
                bench.assess(self.rows)
        duplicate = bench._read('holdout')[:1] * 2
        with patch.object(bench, '_read', return_value=duplicate), self.assertRaises(ValueError):
            bench.predict()

    def test_reverse_queue_and_no_changes_to_protected_games(self):
        queue = bench.review(self.rows, reverse=True)
        for e in queue:
            self.assertNotEqual(e['current'], 'R')
            self.assertIn('R', e['choices'].values())
            self.assertIsNone(e['suggestion'])
            self.assertFalse(self.rows[e['appid']]['related'])
        locked = next(i for i, r in self.rows.items() if r['result']['protected'])
        sample = {locked: deepcopy(self.rows[locked])}
        sample[locked]['result']['labels']['weighted'] = 'R'
        with self.assertRaises(ValueError):
            bench.review(sample)
        with self.assertRaises(ValueError):
            bench.measure(sample, {locked: 'R'})

    def test_accounting(self):
        report = bench.report()
        for name, n, known in [('general', 61, 59), ('role', 46, 45), ('tail', 32, 25)]:
            v = report['panels'][name]['consensus']
            self.assertEqual((v['rows'], v['known']), (n, known))
            p = v['policies']
            for t in p.values():
                self.assertEqual(t['hits'], p['retain']['hits'] + t['gains'] - t['losses'])
                self.assertEqual(sum(c['n'] for c in t['by_class'].values()), known)
                rev = t['reverse']
                self.assertEqual(rev['known'], sum(rev[k] for k in ('tp', 'fp', 'tn', 'fn')))
                self.assertEqual(rev['known'] + rev['unresolved'], rev['eligible'])
        general = report['panels']['general']['consensus']['policies']
        self.assertEqual(general['weighted']['classes'], 8)
        self.assertEqual(general['weighted']['hits'], 44)
        self.assertEqual(general['cost']['losses'], 1)

    def test_stress_is_distinct_from_real_starting_labels(self):
        before = deepcopy(self.rows)
        report = bench.stress(self.rows, self.refs)
        self.assertEqual(before, self.rows)
        self.assertEqual(report['general']['A']['weighted']['known'], 58)
        self.assertEqual(report['role']['A']['cost']['tp'], 10)
        self.assertEqual(report['role']['S']['cost']['tp'], 12)

    def test_observed_reverse_case_and_pending_ambiguity(self):
        r = self.rows[324740]['result']
        self.assertEqual((r['current'], self.refs[324740][:2]), ('A', 'RR'))
        self.assertEqual(r['labels']['cost'], 'R')
        self.assertEqual(r['labels']['cumulative'], 'A')
        self.assertEqual(bench.consensus('AR'), '?')
        self.assertEqual(bench.consensus('A?'), '?')
        with self.assertRaises(ValueError):
            bench.measure(self.rows, {i: v[0] for i, v in self.refs.items()})
