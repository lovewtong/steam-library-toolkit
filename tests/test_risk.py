"""Offline loss, calibration, provenance and queue invariants for ID2-3.8."""
from copy import deepcopy
import math
from unittest import TestCase
from unittest.mock import patch

from research.scripts import benchmark_risk as bench
from research.scripts import cost_risk as risk
from research.scripts import narrative_review as narrative


def inspect(**extra):
    entry = dict(current='R', tags=[122, 1774, 1, 2, 3], short_description='Aim and shoot.')
    return risk.inspect_local({**entry, **extra})


class CalibrationTests(TestCase):
    def test_softmax_shift_invariance_and_limits(self):
        scores = dict.fromkeys(risk.CLASSES, -1000)
        scores['R'] = 1000
        self.assertEqual(risk.probabilities(scores, 20)['R'], 1)
        self.assertEqual(risk.probabilities(scores, 2), risk.probabilities(
            {k: v + 5000 for k, v in scores.items()}, 2))
        for invalid in (0, -1, math.inf, math.nan):
            with self.assertRaises(ValueError):
                risk.probabilities(scores, invalid)
        with self.assertRaises(ValueError):
            risk.probabilities(dict(scores, R=math.inf), 1)

    def test_inverse_temperature_closed_form(self):
        scores = dict.fromkeys(risk.CLASSES, 0)
        scores['A'] = 1
        # Half correct => exp(beta) / (7 + exp(beta)) = 1/2.
        self.assertAlmostEqual(risk.fit_beta([(scores, 'A'), (scores, 'R')]), math.log(7))
        self.assertEqual(risk.fit_beta([(scores, 'R')]), 0.05)
        self.assertEqual(risk.fit_beta([(scores, 'A')]), 20)
        with self.assertRaises(ValueError):
            risk.fit_beta([])

    def test_finite_sample_quantile_and_inclusive_ties(self):
        for n in (0, 1, 8):
            self.assertEqual(risk.quantile([0.1] * n)['q'], 1)
        self.assertEqual(risk.quantile([0.25] * 51 + [0.75] * 4), dict(n=55, order=51, q=0.25))
        p = dict.fromkeys(risk.CLASSES, 0)
        p.update(A=0.5, R=0.5)
        self.assertEqual(set(risk.prediction_set(p, 0.5)), {'A', 'R'})
        self.assertEqual(risk.prediction_set(p, 0.49), [])
        with self.assertRaises(ValueError):
            risk.quantile([math.nan])

    def test_cost_is_relative_to_retaining_the_current_class(self):
        self.assertAlmostEqual(risk.utility(.8, .1), .8 - .3 - .025 - .05)
        self.assertGreater(risk.utility(.7, .2, 1), risk.utility(.7, .2, 5))
        self.assertLess(risk.utility(.18, .01), 0)  # Losing a different wrong answer has a cost.

    def test_choices_require_more_than_identity_or_unrelated_activity(self):
        for text in ('Talk or forcefield.', 'The NPCs negotiate or fight.', 'Enemies talk or fight.', 'You cannot talk or fight.',
                     'NPC choices shape the ending.', 'The enemy decides the fate of the kingdom.',
                     'The NPCs decide the fate of the world.', 'Talkative friends or killers.',
                     'The trailer shows choices that affect the story.', 'Dialogue and combat.'):
            self.assertEqual(risk.role_cues(dict(short_description=text)), [])
            self.assertEqual(narrative.prompts(dict(short_description=text)), [])
        self.assertEqual(risk.role_cues(dict(short_description='Play as a pilot.')), ['identity'])
        self.assertEqual(risk.role_cues(dict(
            short_description='Your decisions shape the ending. Negotiate instead of fighting.',
            about_the_game='Finish the story without killing.')), ['outcome', 'alternative', 'peaceful'])
        self.assertEqual(narrative.prompts(dict(short_description='Try diplomacy or beat up the gang.')),
                         ['social_or_force'])
        self.assertEqual(narrative.prompts(dict(short_description='No branching storylines.')), [])

    def test_player_clause_after_enemy_and_inflected_diplomacy(self):
        self.assertEqual(risk.role_cues(dict(
            short_description='When the enemy attacks, your choices shape the ending.')), ['outcome'])
        for text in ('Try persuading the guards or fighting them.', 'Try negotiations or fighting.',
                     'When the enemy attacks, you can try diplomacy or fight.'):
            self.assertEqual(narrative.prompts(dict(short_description=text)), ['social_or_force'])

    def test_untrusted_local_inputs(self):
        for args in (dict(appid=20), dict(rating='R'), dict(current='ZZ'), dict(protected=1),
                     dict(ranks={'lex': 'PASRTMND'}), dict(tags=[122, 122, 1, 2, 3])):
            with self.assertRaises(ValueError):
                inspect(**args)
        for args in (dict(protected=True), dict(current='M'), dict(current='-')):
            r = inspect(**args)
            self.assertFalse(r['review'])
            self.assertFalse(r['eligible'])
            self.assertEqual(set(r['labels'].values()), {r['current']})
            self.assertIsNone(r['suggestion'])

    def test_ties_never_change_a_class(self):
        item = inspect()['sources']
        model = risk.fit()[0]['profile']
        with patch.object(risk.multi, 'scores', return_value=dict.fromkeys(risk.CLASSES, 1)):
            r = risk.decide(item, [], model)
        self.assertEqual(r['reason'], 'tie')
        for key in ('expanded', 'cost1', 'cost3', 'cost5', 'semantic', 'singleton'):
            self.assertEqual(r['labels'][key], 'R')

    def test_role_choice_blocks_supported_exit_but_identity_alone_does_not(self):
        item = dict(inspect()['sources'], auto=False, conflict=False, route=False)
        model = risk.fit()[0]['profile']
        scores = dict.fromkeys(risk.CLASSES, 0)
        scores['S'] = 10
        with patch.object(risk.multi, 'scores', return_value=scores):
            self.assertEqual(risk.decide(item, ['identity'], model)['labels']['singleton'], 'S')
            r = risk.decide(item, ['alternative'], model)
            self.assertEqual(r['labels']['screened'], 'S')
            self.assertEqual(r['labels']['semantic'], 'R')
            self.assertEqual(r['reason'], 'role_choices')


class RiskBenchmarkTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = bench.predict()

    def test_current_readings_are_not_used_by_prediction(self):
        risk.fit.cache_clear()
        original = bench._read
        with patch.object(bench, '_read', side_effect=lambda name: original(name) if name == 'holdout'
                          else self.fail('Evaluation labels leaked into inference')):
            self.assertEqual(bench.predict(), self.rows)
        models, seen = risk.fit()
        self.assertTrue(seen.isdisjoint(self.rows))
        for m in models.values():
            self.assertEqual(m['ranker']['examples'], 157)
            self.assertEqual(m['calibration']['n'], 55)
            self.assertEqual(m['calibration']['order'], 51)

    def test_invalid_or_reordered_answers_fail(self):
        marks = bench._read('assessment')
        for malformed in (marks[::-1], marks[:-1], [[marks[0][0], 'AAYZ'], *marks[1:]]):
            with patch.object(bench, '_read', return_value=malformed), self.assertRaises(ValueError):
                bench.assess(self.rows)

    def test_checkpoint_eligibility_is_revalidated_before_counting(self):
        i, row = next((i, r) for i, r in self.rows.items() if not r['related']
                      and not r['results']['combined']['eligible'])
        for prop in ('review', 'labels', 'eligible'):
            data = {i: deepcopy(row)}
            r = data[i]['results']['combined']
            if prop == 'labels':
                r[prop]['singleton'] = 'A'
            else:
                r[prop] = True
            with self.assertRaises(ValueError):
                bench.review(data, 'combined')
            with self.assertRaises(ValueError):
                bench.measure(data, {i: 'A'}, 'combined')

    def test_every_policy_is_paired_and_queues_are_blind(self):
        for mode in bench.MODES:
            for row in self.rows.values():
                r = row['results'][mode]
                self.assertIsNone(r['suggestion'])
                l = r['labels']
                if l['cost5'] != r['current']:
                    self.assertEqual(l['cost5'], l['cost3'])
                    self.assertEqual(l['cost3'], l['cost1'])
                if l['singleton'] != r['current']:
                    self.assertTrue(r['eligible'])
                    self.assertEqual(r['plausible'], [l['singleton']])
                    self.assertEqual(l['singleton'], l['semantic'])
            queue = bench.review(self.rows, mode)
            self.assertFalse(any('readings' in x or self.rows[x['appid']]['related'] for x in queue))
        first = bench.review(self.rows, 'combined')[0]
        self.assertTrue(first['third_winner'])
        self.assertEqual(first['labels']['singleton'], first['current'])

    def test_paired_accounting_and_unresolved_bounds(self):
        def row(old, new):
            return dict(current=old, labels={'demo': new}, third='T')
        rows = dict(a=row('R', 'S'), b=row('A', 'T'), c=row('A', 'S'), d=row('R', 'S'))
        s = bench.metrics(rows, dict(a='R', b='T', c='R', d='?'), 'demo')
        self.assertEqual((s['gained'], s['lost'], s['wrong_to_wrong'], s['changed_unknown']), (1, 1, 1, 1))
        self.assertEqual((s['net'], s['worst'], s['best']), (-2.4, -5.45, -1.45))
        self.assertEqual(bench.calibration({}, {}, 1), {'n': 0})

    def test_public_benchmark_denominators(self):
        data = bench.report()
        self.assertEqual((data['available'], data['related'], data['agreement']['agree']), (40, 4, 34))
        for result in data['panels']['all'].values():
            self.assertEqual((result['eligible'], result['known'], result['calibration']['n']), (35, 34, 33))
            base = result['policies']['retain']['matched']
            for s in result['policies'].values():
                self.assertEqual(s['matched'], base + s['gained'] - s['lost'])
                self.assertEqual(s['changes'], s['gained'] + s['lost'] + s['wrong_to_wrong'] + s['changed_unknown'])
        combo = data['panels']['all']['combined']
        self.assertEqual(combo['calibration']['singles'], 20)
        self.assertEqual(combo['policies']['singleton']['gained'], 16)
        self.assertEqual(combo['policies']['cost3']['lost_rpg'], 3)

    def test_exploratory_queue_is_separate_from_predictions(self):
        d = bench.narrative_report()
        self.assertEqual(d['narrative']['n'], 22)
        self.assertEqual(d['narrative']['extended']['fn'], 9)
        self.assertEqual(sum(x['third'] for x in d['retrospective']), 4)
        self.assertEqual({x['readings'] for x in d['retrospective'] if x['defer']}, {'RR', 'AA'})
        self.assertEqual(d['additional_deferrals']['combined'], [])
