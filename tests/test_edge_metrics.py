"""Synthetic tests for complete sentence readings. No private examples or model dependencies."""
from copy import deepcopy
import json
from random import Random
import unittest

from research.scripts import edge_metrics as metrics


METHODS = ('old', 'new')
S = [0, 2, 'S', 2, 4]
A = [4, 6, 'A', 7, 9]
D = [2, 4, 'D', 4, 6]
P = [7, 9, 'P', 0, 2]


def vote(*edges, pick=('N',)):
    return dict(pick=list(pick) if pick is not None else None, edges=list(edges))


def sample(game, truth, old, new, second=None):
    return dict(game=game, size=10, votes=[truth, truth if second is None else second],
                predictions=dict(old=old, new=new))


class Validation(unittest.TestCase):
    def test_canonical_order_symmetry_only_for_parallel_and_independent_copy(self):
        original = deepcopy(vote(P, [7, 9, 'A', 4, 6], S, pick=[0, 2]))
        before = deepcopy(original)
        result = metrics.validate_vote(original, 9)
        self.assertEqual(result, vote(S, A, P, pick=[0, 2]))
        result['edges'][2][0] = result['pick'][0] = 99
        self.assertEqual(original, before)
        for kind in metrics.KINDS:
            reverse = vote([8, 9, kind, 1, 2])
            self.assertEqual(metrics.validate_vote(reverse, 9) == reverse, kind != 'A')
        self.assertEqual(metrics.validate_vote(vote(), 1, prediction=True), vote())
        self.assertEqual(metrics.validate_vote(vote(pick=[0, 360]), 360)['pick'], [0, 360])

    def test_missing_and_unknown_fields_are_readings_only(self):
        for field in ('pick', 'edges'):
            for value in (None, ['?']):
                item = dict(vote(), **{field: value})
                self.assertEqual(metrics.validate_vote(item, 10), item)
                with self.assertRaises(ValueError):
                    metrics.validate_vote(item, 10, prediction=True)

    def test_malformed_and_duplicate_pairs(self):
        bad = [None, [], {}, dict(vote(), extra=True), dict(edges=[]), dict(pick=['N']),
               vote(S, S), vote(S, [2, 4, 'T', 0, 2]), vote(S, [0, 2, 'A', 2, 4]),
               vote(A, [7, 9, 'A', 4, 6]), vote(tuple(S))]
        bad += [dict(vote(), pick=p) for p in
                (True, 'N', [], [''], ['n'], (0, 2), [False, 2], [1, 1], [-1, 2], [0, 11], [0., 2])]
        bad += [dict(vote(), edges=e) for e in
                ('?', ['N'], (), [S, '?'], [1], [S[:4]], [[0, 1, 'S', 0, 1]], [[0, 2, 'S', 1, 4]],
                 [[1, 4, 'R', 0, 2]], [[False, 1, 'S', 3, 4]], [[0, 1, 'S', 4, 11]], [[0, 1, 'S', 5, 5]])]
        bad += [vote([0, 1, kind, 2, 3]) for kind in ('', 'SA', 'X', '?', ['A'], False, None)]
        for item in bad:
            with self.subTest(item=item), self.assertRaises(ValueError):
                metrics.validate_vote(item, 10)
        for size in (True, 0, 361, 2., '1'):
            with self.assertRaises(ValueError):
                metrics.validate_vote(vote(), size)

    def test_reject_invalid_rows_even_if_unresolved(self):
        row = sample(1, dict(edges=None, pick=None), vote(), vote())
        for item in (None, {}, dict(row, game=True), dict(row, game=0), dict(row, votes=[vote()]),
                     dict(row, votes=(vote(), vote())), dict(row, predictions={'new': vote()}),
                     dict(row, predictions=dict(row['predictions'], extra=vote())),
                     dict(row, predictions=dict(old=vote(), new=vote(pick=['?'])))):
            with self.assertRaises(ValueError):
                metrics.summarize([item], METHODS)
        for methods in ([], 'ab', {'old', 'new'}, ['old', 'old'], [1], [[]], [' ']):
            with self.assertRaises(ValueError):
                metrics.summarize([], methods)
        for options in (dict(draws=True), dict(draws=0), dict(draws=1.), dict(seed=False)):
            with self.assertRaises(ValueError):
                metrics.summarize([], METHODS, **options)


class EdgeMetrics(unittest.TestCase):
    def test_strict_set_agreement_shared_recall_and_independent_pick(self):
        rows = [
            sample(1, vote(S, A), vote(A), vote(S, A), vote([7, 9, 'A', 4, 6], S, pick=None)),
            sample(2, vote(S, D), vote(), vote(D), vote(D, P)),
            sample(3, vote(S), vote(), vote(S), vote([2, 4, 'S', 0, 2])),
            sample(4, vote(), vote(), vote(S, D)),
            sample(5, vote('?'), vote(), vote(S)),
            sample(6, dict(pick=['N'], edges=None), vote(), vote(S), vote()),
            sample(7, dict(pick=['N'], edges=None), vote(), vote(S)),
        ]
        before = deepcopy(rows)
        report = metrics.summarize(rows, METHODS, draws=10)
        self.assertEqual(rows, before)
        self.assertEqual(json.loads(json.dumps(report, allow_nan=False)), report)
        self.assertEqual(report['pick']['known'], 6)
        e = report['edges']
        self.assertEqual((e['known'], e['positives'], e['negatives'], e['unresolved']), (2, 1, 1, 5))
        self.assertEqual((e['disagreement'], e['unknown'], e['single'], e['missing']), (2, 1, 1, 1))
        self.assertEqual(e['shared_support'], 3)
        self.assertEqual(e['methods']['old']['shared_recall'], 1/3)
        score = e['methods']['new']
        self.assertEqual((score['shared_hits'], score['shared_recall'], score['unverified']), (3, 1, 5))
        self.assertEqual((score['tp'], score['fp'], score['fn'], score['support']), (2, 2, 0, 2))
        self.assertEqual((score['precision'], score['recall'], score['f1']), (.5, 1, 2/3))
        self.assertEqual((score['false_on_negative'], score['false_edges_on_negative']), (1, 2))

    def test_false_negatives_partition_and_micro_counts(self):
        rows = [
            sample(1, vote(S, A, D, P), vote(), vote([2, 4, 'S', 0, 2], A, [4, 6, 'T', 2, 4])),
            sample(2, vote(S), vote(), vote([0, 1, 'S', 2, 4])),
        ]
        score = metrics.summarize(rows, METHODS, draws=10)['edges']['methods']['new']
        self.assertEqual((score['tp'], score['fp'], score['fn'], score['f1']), (1, 3, 4, 2/9))
        for key in ('wrong_type', 'reversed', 'missing_endpoint', 'missing_link'):
            self.assertEqual(score[key], 1)
        kinds = score['by_type']
        self.assertEqual(set(kinds), set('SADRPT'))
        self.assertEqual((kinds['S']['fn'], kinds['D']['fn'], kinds['T']['fp'], kinds['A']['tp']), (2, 1, 1, 1))
        self.assertIsNone(kinds['R']['f1'])
        self.assertIsNone(kinds['T']['recall'])
        self.assertIsNone(kinds['D']['precision'])

    def test_first_pick_exactness_and_diagnostics(self):
        truth = vote('?', pick=[0, 2])
        rows = [sample(1, truth, vote(), vote(pick=p)) for p in ([0, 2], [1, 2], [2, 4], ['N'])]
        rows += [sample(2, vote(pick=p), vote(), vote(pick=[0, 2])) for p in (['N'], ['?'], None)]
        report = metrics.summarize(rows, METHODS, draws=30)
        panel = report['pick']
        self.assertEqual((panel['positives'], panel['negatives'], panel['unresolved']), (4, 1, 2))
        self.assertEqual(report['edges']['known'], 3)
        score = panel['methods']['new']
        for key in ('hits', 'boundary_errors', 'different', 'false_on_negative'):
            self.assertEqual(score[key], 1)
        self.assertEqual((score['predicted'], score['unverified'], score['f1']), (4, 2, .25))
        self.assertEqual(panel['paired']['methods']['new']['delta'], .25)

    def test_paired_resamples_games_with_all_sentences_and_one_common_draw_set(self):
        rows = [sample(10, vote(S), vote(S), vote()), sample(10, vote(D, A), vote(), vote(D, A)),
                sample(20, vote(), vote(), vote(S)), sample(30, vote('?'), vote(), vote(S))]
        panel = metrics.summarize(rows, METHODS)['edges']
        paired = panel['paired']
        self.assertEqual((paired['games'], paired['positive_games'], paired['seed'], paired['draws']),
                         (2, 1, 332, 5000))
        delta = paired['methods']['new']
        self.assertAlmostEqual(delta['delta'], 4/6 - 2/4)
        rng = Random(332)
        valid = sum(10 in rng.choices([10, 20], k=2) for _ in range(5000))
        self.assertEqual(delta['valid_draws'], valid)
        self.assertEqual(delta['ci95'], [4/6 - 2/4, 4/5 - 2/4])
        self.assertEqual(panel, metrics.summarize(rows[::-1], METHODS)['edges'])
        for row in rows:
            row['predictions']['same'] = row['predictions']['old']
        results = metrics.summarize(rows, [*METHODS, 'same'])['edges']['paired']['methods']
        self.assertEqual(results['new'], delta)
        self.assertEqual(results['same'], dict(delta=0., ci95=[0., 0.], valid_draws=valid))

    def test_seeded_percentiles_against_expanded_sentence_samples(self):
        rows = [sample(i, vote(S, D), vote(S) if i % 2 else vote(), vote(D, A) if i < 7 else vote())
                for i in range(1, 10)]
        rows.extend([sample(2, vote(), vote(S), vote()), sample(4, vote(A), vote(A), vote())])
        stats = metrics.summarize(rows, METHODS, draws=400, seed=17)['edges']['paired']['methods']['new']

        def f1(sentences, name):
            hits = denominator = 0
            for row in sentences:
                truth = row['votes'][0]['edges']
                prediction = row['predictions'][name]['edges']
                hits += sum(edge in truth for edge in prediction)
                denominator += len(truth) + len(prediction)
            return 2 * hits / denominator

        rng, deltas = Random(17), []
        for _ in range(400):
            drawn = rng.choices(range(1, 10), k=9)
            sentences = [row for game in drawn for row in rows if row['game'] == game]
            deltas.append(f1(sentences, 'new') - f1(sentences, 'old'))
        deltas.sort()
        self.assertEqual(stats['ci95'], [deltas[9], deltas[389]])
        self.assertEqual(stats['valid_draws'], 400)

    def test_no_positive_or_no_data(self):
        for rows in ([], [sample(1, vote(), vote(), vote(S))]):
            panel = metrics.summarize(rows, METHODS)['edges']
            self.assertIsNone(panel['methods']['old']['f1'])
            self.assertIsNone(panel['methods']['new']['recall'])
            self.assertEqual(panel['methods']['new']['f1'], 0. if rows else None)
            self.assertEqual(panel['paired']['methods']['new'], dict(delta=None, ci95=None, valid_draws=0))
