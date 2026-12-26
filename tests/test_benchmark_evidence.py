from copy import deepcopy
import json
from unittest import TestCase, mock

from research.scripts import benchmark_evidence as bench
from research.scripts import evidence_metrics as metrics
from research.scripts import evidence_review, inspect_evidence
from research.scripts import action_conditions


class EvidenceStudyTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.results = bench.report()

    def test_exact_replay(self):
        r = self.results
        self.assertEqual((r['overall']['total'], r['overall']['unresolved'], r['positive_games']), (164, 7, 42))
        self.assertEqual(r['overall']['counts'], dict(G=42, R=15, N=100))
        for m, n, tp in [('trace', 0, 0), ('lexicon', 22, 11), ('patterns', 44, 15)]:
            method = r['overall']['methods'][m]
            self.assertEqual((method['predicted'], method['hits']), (n, tp))
            self.assertEqual(method['by_type']['R'], 0)
            self.assertAlmostEqual(method['f1'], 2*tp/(n+57))
        self.assertIsNone(r['overall']['methods']['trace']['precision'])
        self.assertFalse(r['production_enabled'])
        self.assertFalse(any(all(gate.values()) for gate in r['gates'].values()))
        json.dumps(r, allow_nan=False)

    def test_synthetic_challenges_stay_separate(self):
        first, second = self.results['contrasts'].values()
        self.assertEqual((first['lexicon']['complete'], first['lexicon']['total']), (0, 36))
        self.assertEqual((second['patterns']['complete'], second['patterns']['total']), (7, 24))
        self.assertEqual(second['patterns']['negative_hits'], 1)

    def test_two_outcome_panels(self):
        one = self.results['outcome_trial']
        two = self.results['confirmation']
        self.assertEqual((one['overall']['positives'], one['overall']['unresolved']), (13, 5))
        self.assertIsNone(one['overall']['methods']['outcomes']['precision'])
        self.assertEqual((two['overall']['positives'], two['overall']['unresolved']), (8, 11))
        self.assertEqual(two['overall']['reference_counts'], {'G': 21, 'N': 80, 'R': 8})
        self.assertEqual(two['overall']['counts']['non_result'], 101)
        self.assertEqual(two['overall']['methods']['outcomes']['hits'], 2)
        self.assertEqual(two['overall']['methods']['outcomes']['false_on_negative'], 10)
        self.assertEqual(two['languages']['zh']['methods']['outcomes']['hits'], 0)
        self.assertLess(two['paired']['ci95'][0], 0.)
        self.assertFalse(all(two['gate'].values()))

    def test_distinguish_type_direction_and_overlaps(self):
        a = ['G', [1, 4], [6, 8]]
        for b in (['R', [1, 4], [6, 8]], ['G', [6, 8], [1, 4]], ['G', [0, 1], [6, 7]]):
            self.assertFalse(metrics.agrees(a, b))
        self.assertTrue(metrics.agrees(a, ['G', [3, 5], [7, 8]]))
        row = dict(size=10, tested=['G', [1, 2], [6, 7]])
        result = metrics.assess(row, [a, ['G', [3, 5], [7, 8]]], ('tested',))
        self.assertEqual(result['truth'], 'G')
        self.assertFalse(result['hits']['tested'])
        disputed = metrics.assess(row, [a, ['G', [6, 8], [1, 4]]], ('tested',))
        self.assertIsNone(disputed['truth'])

    def test_reject_invalid_offsets_or_guesses(self):
        for edge in ([], ['?'], ['N', [0, 1]], ['G', [True, 1], [3, 5]], ['G', [-1, 1], [3, 5]],
                     ['R', [1, 2], [2, 2]], ['G', [1, 3], [2, 4]], ['G', [1, 3], [3, 6]]):
            with self.assertRaises(ValueError):
                metrics.validate(edge, 5)

    def test_first_phase_does_not_read_new_labels(self):
        original = bench._read
        with mock.patch.object(bench, '_read', wraps=original) as read:
            predictions = bench.predict()
        self.assertEqual(len(predictions), 164)
        self.assertEqual([call.args[0] for call in read.call_args_list], ['sample', 'inputs', 'patterns'])
        for key in ('sample', 'inputs', 'patterns', 'ratings', 'outcomes', 'adjudication'):
            values = original(key)
            values[-1] = values[0]
            with mock.patch.object(bench, '_read', side_effect=lambda name: values if name == key else original(name)):
                with self.subTest(key=key), self.assertRaises(ValueError):
                    if key in ('outcomes', 'adjudication'):
                        bench.outcome_trial(key == 'adjudication')
                    else:
                        bench.assess(bench.predict())

    def test_reversed_result_and_punctuation(self):
        text = 'You unlock new maps as you complete a chapter.'
        link, = action_conditions.evidence(text, 'en')
        self.assertEqual(text[slice(*link['source'])], 'complete')
        self.assertEqual(text[slice(*link['target'])], 'unlock')
        self.assertFalse(action_conditions.evidence('You will not unlock maps when you finish a battle.', 'en'))

    def test_offline_marks_are_validated_before_comparison(self):
        snippets = [dict(lang='zh', text='你培养英雄来解开谜题。')]
        page = evidence_review.deck(snippets)
        marks = dict(page, rows=[dict(index=0, value='G', source=[1, 3], target=[6, 8], note='local only')])
        a = inspect_evidence.inspect(snippets)
        b = inspect_evidence.inspect(snippets, marks)
        self.assertEqual(a['rows'][0]['lexical'], b['rows'][0]['lexical'])
        self.assertTrue(b['rows'][0]['matches']['lexical'])
        self.assertIsNone(b['rows'][0]['matches']['conditions'])
        self.assertIsNone(b['rows'][0]['suggestion'])
        self.assertNotIn('local only', json.dumps(b))
        bad = deepcopy(marks)
        bad['digest'] = 'wrong'
        with self.assertRaises(ValueError):
            inspect_evidence.inspect(snippets, bad)
