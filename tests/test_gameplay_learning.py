"""Acceptance checks for the experimental heads and replay with the standard project dependencies."""
from collections import Counter
from importlib.util import find_spec
import unittest
from unittest.mock import patch

from research.scripts import benchmark_learning as bench, gameplay_learning as learn, learning_review as review


class LearningTests(unittest.TestCase):
    def test_training_cohort(self):
        members = learn.cohort()
        self.assertEqual(Counter(y for y, _ in members.values()),
                         dict(A=251, S=149, R=100, T=132, P=252, M=119, N=126, D=56))
        self.assertEqual(sum(clean for _, clean in members.values()), 213)
        self.assertTrue(members.keys() <= bench.history())
        self.assertTrue(members.keys().isdisjoint(i for i, *_ in bench._read('sampling')))

    def test_rank_rejects_bad_data_and_abstains_on_ties(self):
        self.assertEqual(review.rank([0] * 8)['top'], '?')
        for malformed in ([0] * 7, [True] * 8, [float('nan')] * 8, [float('inf')] * 8, ['0'] * 8):
            with self.assertRaises(ValueError):
                review.rank(malformed)
        _, evidence, logits = bench._read('challenge')[0][0]
        with self.assertRaises(ValueError):
            review.decide('P', False, evidence, dict(logits, extra=[]))

    def test_reconciliation(self):
        result = dict(current='A', eligible=True, labels={'selective': 'S'}, votes={'R': 2}, actions=['R'])
        ranks = {k: dict(top='R', gap=0.5) for k in learn.HEADS}
        self.assertEqual(review.reconcile(result, ranks), ('R', 'supported'))
        self.assertEqual(review.reconcile(dict(result, votes={'R': 1}), ranks), ('S', 'weak_role'))
        self.assertEqual(review.reconcile(dict(result, actions=[]), ranks), ('S', 'weak_role'))
        self.assertEqual(review.reconcile(dict(result, labels={'selective': 'R'}), ranks), ('R', 'agreement'))
        ranks['expanded']['top'] = 'S'
        self.assertEqual(review.reconcile(result, ranks), ('S', 'split_heads'))
        for r in ranks.values():
            r.update(top='A', gap=0.499)
        self.assertEqual(review.reconcile(result, ranks), ('S', 'small_gap'))
        ranks['hard']['gap'] = 0.5
        self.assertEqual(review.reconcile(result, ranks), ('A', 'restore_table'))
        self.assertEqual(review.reconcile(dict(result, labels={'selective': 'R'}), ranks), ('R', 'protect_role'))
        self.assertEqual(review.reconcile(dict(result, current='P'), ranks), ('S', 'no_view'))

    def test_predictions_do_not_read_grades_or_refit(self):
        read = bench._read

        def no_grades(name):
            self.assertNotEqual(name, 'assessment')
            return read(name)

        with patch.object(bench, '_read', side_effect=no_grades), patch.object(
                learn, 'cohort', side_effect=AssertionError):
            rows = bench.predict()
            queue = bench.queue(rows)
        self.assertTrue(queue)
        for item in queue:
            self.assertIsNone(item['suggestion'])
            self.assertFalse(rows[item['appid']]['related'])
        for row in rows.values():
            r = row['result']
            old = bench.old.play_review.decide(r['current'], r['protected'], row['evidence'])
            self.assertEqual(old['labels']['selective'], r['labels']['selective'])
            for current, locked in [(c, True) for c in learn.CLASSES] + [('-', False), ('-', True)]:
                safe = review.decide(current, locked, row['evidence'], row['logits'])
                self.assertEqual(set(safe['labels'].values()), {current})
                self.assertIsNone(safe['suggestion'])
                self.assertFalse(bench.queue({1: dict(row, result=safe)}))

    def test_public_panel(self):
        report = bench.report()
        summary = bench.report(True)['groups']['panel']
        self.assertEqual((summary['total'], summary['eligible'], summary['known']), (69, 68, 60))
        self.assertEqual(summary['policies'], dict(retain=31, vote=45, selective=45, original=33,
                                                   expanded=36, random=36, hard=36, screened=44))
        self.assertEqual(summary['hard_vs_random'],
                         dict(gains=0, losses=0, wrong_to_wrong=0, unknown=1, lost_rpg=0))
        policies = report['groups']['panel']['policies']
        self.assertEqual(policies['hard']['vs_selective'],
                         dict(gains=1, losses=10, wrong_to_wrong=5, unknown=3, lost_rpg=1))
        self.assertEqual(policies['hard']['reverse']['fp'], 4)
        self.assertEqual(policies['screened']['vs_selective']['losses'], 1)
        self.assertEqual(report['review'], 26)
        split = report['coverage']['abstained']
        self.assertEqual(split['raw']['vote']['abstained'], 19)
        self.assertEqual(split['policies']['retain'], 14)
        self.assertEqual(split['raw']['hard']['hits'], 6)
        self.assertEqual(report['coverage']['voted']['known'], 41)

    def test_alignment_and_reused_id(self):
        grades = bench._read('assessment')
        with patch.object(bench, '_read', return_value=grades + grades[:1]):
            with self.assertRaises(ValueError):
                bench.assess({i: {} for i, _ in grades})
        rows = bench.predict()
        sample = bench._read('sampling')
        missing = next(item for item in sample if item[0] not in rows)
        missing[0] = next(iter(bench.history()))
        with patch.object(bench, '_read', return_value=sample):
            with self.assertRaisesRegex(ValueError, 'Invalid or reused sample'):
                bench.sampling(rows)

    def test_comparisons(self):
        sample = {1: dict(labels=dict(selective='D', hard='A')),
                  2: dict(labels=dict(selective='R', hard='S')),
                  3: dict(labels=dict(selective='D', hard='A')),
                  4: dict(labels=dict(selective='R', hard='T'))}
        counts = bench.differences(sample, {1: 'A', 2: 'R', 3: 'T', 4: '?'}, 'hard')
        self.assertEqual(counts, dict(gains=1, losses=1, wrong_to_wrong=1, unknown=1, lost_rpg=1))

    def test_challenge(self):
        result = bench.challenge()['all']
        self.assertEqual(result['hard'], dict(items=32, hits=16, both=3, abstained=0))
        self.assertEqual(result['pair_hard']['hits'], 20)
        self.assertEqual(result['random']['hits'], 17)
        self.assertEqual(result['vote']['abstained'], 12)

    def test_wrong_weights_rejected_before_loading(self):
        with self.assertRaises(ValueError):
            review.evaluate({}, None, bench.old.local.MANIFEST)


@unittest.skipUnless(find_spec('numpy'), 'Optional NumPy training tests')
class TrainingTests(unittest.TestCase):
    def test_mining(self):
        import numpy as np

        labels = np.array(list(learn.CLASSES) * 3)
        x = learn.normalized(np.random.default_rng(31).normal(size=(24, 10)), np.zeros(10))
        clean = (labels != 'R') & (np.arange(len(x)) >= 8)
        for a, b, src, dst in learn.contrasts(x, labels, clean, 'hard'):
            axis = learn.CLASSES[a] + learn.CLASSES[b]
            if 'R' in axis:
                self.assertTrue(clean[src if axis[1] == 'R' else dst].all())
            allowed = (labels == axis[1]) & (clean if axis[0] == 'R' else True)
            for i, j in zip(src, dst, strict=True):
                self.assertEqual(labels[i] + labels[j], axis)
                self.assertAlmostEqual(x[i] @ x[j], (x[allowed] @ x[i]).max())

    def test_training_repeatability(self):
        import numpy as np

        x = np.random.default_rng(312).normal(size=(24, 10))
        labels = [(c, c != 'R') for c in learn.CLASSES * 3]
        a = learn.fit(x, labels, 'random')
        np.testing.assert_array_equal(a, learn.fit(x, labels, 'random'))
        self.assertFalse(np.allclose(a, learn.fit(x, labels, 'hard')))
        with self.assertRaises(ValueError):
            learn.fit(x, [(c, True) for c, _ in labels])
        with self.assertRaises(ValueError):
            learn.fit(np.zeros_like(x), labels)
