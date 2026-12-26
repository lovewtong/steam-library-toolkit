"""Regression tests for independent axes, preference fitting and review-only queues."""
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

from research.scripts import benchmark_priority as b


model = b.model
text = model.text
TAGS = [122, 1774, 1, 2, 3]
RANKS = {'lex': 'ASRTPMND', 'fp': 'SRATPMND'}


def detect(sentence):
    return b.build_choices.detect({'short_description': sentence})['status']


class PriorityTests(TestCase):
    def test_multiple_dimensions_and_duplicate_sentences(self):
        result = text.profile({'short_description': 'Top-down shooter. Level up and loot.',
                               'about_the_game': 'Top-down shooter. Choose a class. Optional melee minigame.'})
        self.assertEqual(set(result['observed']), {'shoot', 'top_down', 'growth', 'gear', 'choice'})
        self.assertEqual(len([e for e in result['evidence'] if e['signal'] == 'shoot']), 1)
        self.assertEqual(result['evidence'][-1]['state'], 'limited_context')
        self.assertNotIn('text', result['evidence'][0])

    def test_negation_and_frame_rates(self):
        self.assertNotIn('shoot', text.profile({'short_description': '60 FPS. High FPS.'})['observed'])
        self.assertIn('shoot', text.profile({'short_description': 'A fast FPS.'})['observed'])
        signals = model.observations({'about_the_game': 'A shooter. No shooting in this mode.'})
        self.assertEqual(signals['mixed'], ['shoot'])
        self.assertEqual(model.features(TAGS, signals)[1]['activity'], 0)
        self.assertFalse(model.observations({})['observed'])

    def test_choices_and_rejected_contexts(self):
        for example in ('Before each battle, choose up to four perks.', 'Choose a class.',
                        'You can allocate points to skills.', 'Set up your skill tree.',
                        'Several classes to choose from.', 'Players can customize attributes.'):
            self.assertEqual(detect(example), 'explicit', example)
        for example in ('Enemies choose a class.', 'You cannot choose a class.', 'No player can pick skills.',
                        'Customize your appearance.', 'Your class is assigned automatically.',
                        'Optional tutorial. The system chooses a class.', 'Gain experience points and buy gear.',
                        'Pick an outfit with perks.', 'Other players choose a class.', 'Equip different armor.'):
            self.assertNotEqual(detect(example), 'explicit', example)
        self.assertEqual(detect('A deep skill tree.'), 'hint')
        self.assertEqual(detect('Choose a class. Other players choose a class.'), 'mixed')

    def test_long_description_is_split_without_splicing(self):
        s = ' ' * 843 + 'Choose ' + 'omitted ' * 20 + 'a class.' + ' ' * 352
        self.assertEqual([len(t) for _, t in text.fragments('', s)], [0, 850, 360])
        self.assertNotEqual(b.build_choices.detect({'about_the_game': s})['status'], 'explicit')

    def test_tags_and_rank_order(self):
        self.assertEqual(model.pair(TAGS), ('S', -1))
        self.assertEqual(model.pair([1646, 4231, 122, 3, 4]), ('A', 1))
        for tags in ([True, 122, 1774, 2, 3], [122, 1774, 1646, 4, 5],
                     TAGS[:4], [122, 122, 1774, 3, 4], [1, 2, 3, 4, 5]):
            with self.assertRaises(ValueError):
                model.pair(tags)
        for ranks in ({'lex': None, 'fp': RANKS['fp']}, {'lex': 'SSSSSSSS', 'fp': RANKS['fp']},
                      dict(RANKS, label='S')):
            with self.assertRaises(ValueError):
                model.features(TAGS, model.observations({}), ranks)

    def test_ridge_intercept_regularization_and_invalid_labels(self):
        single = model.ridge([({'x': 3}, 1)] * 3, ('x',))
        self.assertAlmostEqual(single['bias'], 1)
        self.assertAlmostEqual(single['x'], 0)
        two = model.ridge([({'x': -1}, -1), ({'x': 1}, 1)], ('x',))
        self.assertAlmostEqual(two['x'], 2 / (2 + model.ALPHA))
        self.assertAlmostEqual(two['bias'], 0)
        for x, y in ((0, True), (1, 0), (float('nan'), 1)):
            with self.assertRaises(ValueError):
                model.ridge([({'x': x}, y)], ('x',))

    def test_profile_input_rejects_identity_and_no_frozen_scores(self):
        for extra in ({'appid': 1}, {'name': 'X'}, {'primary': 'R'}, {'fp': 'SRATPMND'},
                      {'short_description': False}, {'genres': []}):
            with self.assertRaises(ValueError):
                b.inspect_local(dict(extra, tags=TAGS))
        result = b.inspect_local({'tags': TAGS, 'short_description': 'Top-down shooting game.'})
        self.assertEqual(set(result['trials']), {'order', 'text', 'profile'})
        self.assertIsNone(result['suggestion'])
        for key, breakdown in result['contributions'].items():
            self.assertAlmostEqual(sum(breakdown.values()), result['scores'][key])

    def test_protection_and_no_rating_lookup(self):
        models, _ = b.fit()
        protected = model.inspect(TAGS, model.observations({}), models, RANKS, protected=True)
        self.assertEqual(protected['priority'], {})
        self.assertEqual(b.queue({1: protected}, 'shuffle')[0], [])
        with patch.object(b, 'ratings', side_effect=AssertionError):
            self.assertEqual(len(b.benchmark(review='strict')), 22)
            self.assertEqual(len(b.benchmark(table_review='strict')), 20)
            self.assertNotIn('ref', b.benchmark(appid=492860))
        with patch.dict(b.DIGESTS, probe='bad'), self.assertRaisesRegex(ValueError, 'digest'):
            b.benchmark()

    def test_ranking_is_blind_and_unknowns_consume_budget(self):
        rows = {i: {'protected': False, 'priority': {'combined': 0}, 'trials': {'order': 'R', 'combined': 'S'}}
                for i in range(1, 5)}
        ids = b.queue(rows, 'combined')[0]
        refs = dict(zip(ids, ('?NNN', 'SYNN', 'RNNN', 'AYNN'), strict=True))
        original = deepcopy(rows)
        result = b.audit_queue(rows, refs, 'combined', 2)
        self.assertEqual((result['unknown'], result['mismatches'], result['missed']), (1, 1, 1))
        self.assertEqual((result['tie_count'], result['expected_with_uniform_ties']), (4, 1))
        self.assertEqual(b.queue(dict(reversed(list(rows.items()))), 'combined')[0], ids)
        self.assertEqual(rows, original)

    def test_table_respects_class_direction_manual_protection_and_unrelated_categories(self):
        rows = {i: {'pair': ['S', 'R'], 'scores': {'combined': 1}, 'protected': False} for i in range(1, 6)}
        rows[5]['protected'] = True
        current = {1: 'S', 2: 'R', 3: 'A', 4: 'R', 5: 'R'}
        self.assertEqual(b.priority_table.eligible(rows, current, {4}, 'combined', b.tie), [2, 1])
        with patch('steam_library_toolkit.classification.overrides.load_overrides', side_effect=AssertionError):
            _, protected = b.priority_table.baseline({1: {}}, [[1, ['RPG'], True]], model.review.CATEGORIES)
            self.assertEqual(protected, {1})

    def test_unseen_cohorts_and_tradeoffs(self):
        report = b.benchmark()
        self.assertEqual((report['trained'], report['sampled']), (185, 81))
        for key, values in {
            'original': (7, 7, 6, 3, 5), 'generic': (47, 38, 30, 10, 28),
            'followup': (24, 18, 17, 10, 14), 'strict': (22, 16, 15, 8, 12),
        }.items():
            group = report['panels'][key]
            trials = group['trials']
            self.assertEqual((group['available'], group['scored'], group['in_pair'],
                              trials['order']['matched'], trials['combined']['matched']), values)
            for row in trials.values():
                self.assertEqual(row['matched'], values[3] + row['gained'] - row['lost'])
        strict = report['panels']['strict']
        self.assertEqual(strict['evidence']['explicit'], dict(tp=0, fp=0, fn=4, tn=11, unknown=7))
        self.assertEqual(strict['budgets']['10']['combined']['corrected_by_combined'], 7)
        table = report['table']['strict']
        self.assertEqual((table['matched'], table['combined']['matched_if_applied']), (5, 11))
        self.assertEqual((table['combined']['10']['gained'], table['combined']['10']['lost']), (8, 1))
        self.assertEqual(table['combined']['lost'], 3)
