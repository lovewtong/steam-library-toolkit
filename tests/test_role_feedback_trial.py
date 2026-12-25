"""Verify the cost and information boundaries of the single-round historical trial."""
import hashlib
from unittest import TestCase
from unittest.mock import patch

from research.scripts import role_feedback_trial as trial


class FeedbackTrialTests(TestCase):
    def test_fixed_budget_and_ties_are_independent_of_input_order(self):
        scores = {i: .5 for i in range(60, 0, -1)}
        scores[1] = 0.
        scores[60] = 1.
        queues = trial._queries(scores)
        self.assertEqual(queues, trial._queries(dict(sorted(scores.items()))))
        self.assertEqual(queues['uncertain'], list(range(2, 22)))
        self.assertEqual(queues['highest'], [60, *range(2, 21)])
        expected = sorted(scores, key=lambda i: hashlib.sha256(f'315:{i}'.encode()).digest())
        self.assertEqual(queues['hash'], expected[:20])

    def test_frozen_queues_independent_refits_and_unseen_test(self):
        # Ratings are absent altogether from the pool until the reviewer is called.
        pool = {i: dict(i=i, protected=i == 125, current='-' if i == 124 else 'R')
                for i in range(100, 126)}
        answers = {100: 'AAYY', 101: 'RRYY', 102: 'AA??', 103: 'ASYY', 123: 'AAYY'}
        folds = [{1: dict(i=1, marks='AAYY')}, {2: dict(i=2, marks='AANN')},
                 {3: dict(i=3, marks='TTNN'), 4: dict(i=4, marks='RRYN')},
                 {i: r for i, r in pool.items() if i < 112}, {i: r for i, r in pool.items() if i >= 112},
                 {200: dict(i=200, marks='SSYY'), 201: dict(i=201, marks='SSNN'),
                  202: dict(i=202, marks='SSYN'), 203: dict(i=203, marks='RRNN')}]
        fits, scored, selections = [], [], []
        conditional = trial.training.conditional_label

        def label(marks):
            if marks.startswith('SS') or marks == 'RRNN':
                self.assertEqual(len(fits), 4)
            return conditional(marks)

        def variants(row):
            for view in range(4):
                yield dict(secondary=(row['i'], view))

        def fit(examples):
            fits.append(examples)
            return len(fits)

        def probability(x, params):
            i, view = x
            self.assertEqual(view, 0)
            if i >= 200:
                self.assertEqual(len(fits), 4)
                return .75 if i == 200 else .25
            self.assertEqual(params, 1)
            scored.append(i)
            return .5 + (i - 100) / 64

        def review(selected):
            self.assertEqual(scored, list(range(100, 124)))
            self.assertEqual(len(selected), 20)
            selections.append(list(selected))
            return trial._labels({i: dict(marks=answers.get(i, 'AANN')) for i in selected})

        with (patch.object(trial.training, 'variants', variants),
              patch.object(trial.training, 'conditional_label', label),
              patch.object(trial.training, 'fit_binary', fit),
              patch.object(trial.training.model, 'side_probability', probability)):
            report = trial._trial(folds, review)
        self.assertEqual(selections[:2], [list(range(100, 120)), list(range(123, 103, -1))])
        self.assertEqual((report['pool_n'], report['test_n'], report['test_positives']), (24, 2, 1))
        for examples, selection in zip(fits, [[], *selections], strict=True):
            expected = [1, 2, 3] + [i for i in selection if i not in (101, 102, 103)]
            self.assertEqual(examples, [((i, v), int(i in (1, 100, 123))) for i in expected for v in range(4)])
        for result in report['strategies'].values():
            self.assertEqual((result['average_precision'], result['brier']), (1, .0625))
        self.assertEqual(report['strategies']['uncertain']['added'], 17)

    def test_reused_id_or_extra_fold_is_rejected(self):
        for folds in [[{1: {}}] + [{}] * 4 + [{1: {}}], [{}] * 7]:
            with self.assertRaises(ValueError):
                trial._trial(folds, trial._labels)

    def test_history_only_without_full_history_coefficients(self):
        with patch.object(trial.training.model, 'parameters', side_effect=AssertionError):
            report = trial.report()
        self.assertEqual(report['source'], 'historical_ai')
        self.assertEqual((report['initial_n'], report['initial_positives'], report['pool_n']), (152, 14, 235))
        self.assertEqual((report['test_n'], report['test_positives']), (123, 6))
        for name, expected in dict(baseline=(0, 0, 0), uncertain=(20, 10, 2),
                                   highest=(20, 3, 2), hash=(20, 9, 0)).items():
            result = report['strategies'][name]
            self.assertEqual((result['reviewed'], result['added'], result['added_positives']), expected)
