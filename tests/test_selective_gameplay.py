"""Leakage, alignment and decision boundaries in the read-only confidence study."""
from copy import deepcopy
import math
import unittest
from unittest.mock import patch

from research.scripts import benchmark_confidence as bench, gameplay_calibration as cal, gameplay_entailment as nli
from research.scripts import selective_gameplay as model


def decide(current='A', games='SSSS', signals=(), protected=False):
    evidence = deepcopy(bench._read('challenge')[0][0][1])
    for (lang, name), c in zip(cal.VIEW_KEYS, games, strict=True):
        evidence[lang]['cues'] = []
        evidence[lang][name]['scores'] = [float(k == c) for k in cal.CLASSES]
    return model.decide(current, protected, evidence, {'en': sorted(signals), 'zh': []}, cal.parameters())


class ConfidenceTests(unittest.TestCase):
    def test_historical_calibration_separated(self):
        folds = cal.historical()
        self.assertEqual([len(row) for row in folds], [96, 72, 34, 60])
        ids = set().union(*folds)
        self.assertEqual(len(ids), 262)
        self.assertTrue(ids.isdisjoint(i for i, *_ in bench._read('sampling')))
        frozen, replay = cal.parameters(), cal.reproduce()
        for key in ('temperature', 'joint'):
            for a, b in zip(frozen[key], replay[key], strict=True):
                self.assertAlmostEqual(a, b, places=7)
        self.assertAlmostEqual(frozen['cutoff'], replay['cutoff'], places=9)
        held = folds[-1]
        self.assertEqual(sum(y in cal.prediction_set(cal.probabilities(x, replay['joint']), replay['cutoff'])
                             for x, y in held.values()), 55)

    def test_no_implicit_vote_from_tie_or_unknown_table(self):
        x = cal.features([[1] * 8] * 4, '-')
        self.assertEqual(x, [(1., 0., 0.)] * 8)
        self.assertEqual(cal.probabilities(x, [1, 1, 1]), dict.fromkeys(cal.CLASSES, 0.125))
        with self.assertRaises(ValueError):
            cal.features([[math.nan] * 8] * 4, 'R')
        with self.assertRaises(ValueError):
            cal.features([[1] * 8] * 3, '-')
        self.assertEqual(decide(games='????')['reason'], 'uncertain_table')

    def test_conformal_rank_and_inclusive_boundary(self):
        self.assertEqual(cal.quantile([0.3]), 1.)
        self.assertEqual(cal.quantile([i / 20 for i in range(19)]), 17 / 20)
        self.assertEqual(cal.prediction_set(dict.fromkeys(cal.CLASSES, 0.125), 0.875), list(cal.CLASSES))
        with self.assertRaises(ValueError):
            cal.quantile([])

    def test_activity_gate_and_role_queue_both_directions(self):
        shallow = decide(games='RRRR', signals=['growth_only'])
        self.assertEqual(shallow['labels']['confident'], 'R')
        self.assertEqual(shallow['labels']['supported'], 'A')
        self.assertIn('growth_alone', shallow['support']['conflicts'])
        self.assertIn('role', model.review_flags(shallow))
        strong = decide(games='RRRR', signals=['role_play'])
        self.assertEqual(strong['labels']['supported'], 'R')
        original = decide(current='R', games='AAAA')
        self.assertIn('role_loss', model.review_flags(original))
        self.assertEqual(original['labels']['supported'], 'A')
        conflict = decide(current='R', games='AAAA', signals=['role_play'])
        self.assertEqual(conflict['labels']['supported'], 'R')
        self.assertIn('role_loss', model.review_flags(conflict))
        self.assertIn('role_loop_present', conflict['support']['conflicts'])

    def test_competition_requires_more_than_driving(self):
        sim = decide(current='M', games='DDDD', signals=['operate'])
        self.assertEqual(sim['candidate'], 'D')
        self.assertIn('no_competition', sim['support']['conflicts'])
        self.assertEqual(sim['action'], 'abstain')
        self.assertEqual(decide(current='M', games='DDDD', signals=['race_goal'])['action'], 'simulate')
        self.assertEqual(decide(current='T', games='RRRR', signals=['role_play', 'tactics'])['action'],
                         'abstain')

    def test_splits_and_threshold_boundaries(self):
        result = decide(current='T', games='RRAS', signals=['role_play'])
        self.assertIn('insufficient_views', result['support']['conflicts'])
        result = decide(current='T', games='RASR', signals=['role_play'])
        self.assertTrue(result['support']['both_languages_and_encoders'])
        self.assertEqual(result['action'], 'simulate')
        for prob, old, reason in ((0.599, 0.1, 'low_confidence'), (0.60, 0.30, 'insufficient_advantage'),
                                  (0.60, 0.29, 'accepted')):
            self.assertEqual(model._gate('R', result, dict(R=prob, T=old), result['support'], 2), reason)

    def test_bad_signals_rejected(self):
        ev = bench._read('challenge')[0][0][1]
        for signs in ({}, {'en': ['operate']}, {'zh': [], 'en': ['race_goal'] * 2},
                      {'zh': ['bad'], 'en': []}):
            with self.assertRaises(ValueError):
                model.decide('D', False, ev, signs, cal.parameters())

    def test_english_evidence_cannot_nominate_a_new_class(self):
        scores = dict.fromkeys(cal.CLASSES, 0.)
        scores.update(A=0.6, S=0.4, R=0.95)
        r = decide()
        self.assertEqual(nli.check(r, scores)['veto'], 'A')
        scores.update(A=0.4, S=0.6)
        self.assertEqual(nli.check(r, scores)['confirm'], 'S')
        self.assertEqual(nli.check(decide(protected=True), scores)['veto'], 'A')
        with self.assertRaises(ValueError):
            nli.check(r, dict(scores, S=True))

    def test_risk_counts_unresolved_and_wrong_to_wrong_separately(self):
        batch = {i: {'current': 'D', 'eligible': True} for i in range(4)}
        result = bench.change_risk(batch, dict(enumerate('ADN?')), dict.fromkeys(batch, 'A'))
        self.assertEqual(result['eligible'], 3)
        self.assertEqual(result['changed'], 3)
        self.assertEqual(result['wrong_to_wrong'], 1)
        self.assertEqual(result['losses'], 1)
        self.assertEqual(result['unknown'], 1)
        self.assertAlmostEqual(result['risk'], 2 / 3)
        self.assertIsNone(bench.change_risk({}, {}, {})['risk'])

    def test_prediction_is_blind_and_all_locks_hold(self):
        reader = bench._read

        def read(part):
            self.assertIn(part, ('sampling', 'holdout'))
            return reader(part)

        params = cal.parameters()
        with patch.object(bench, '_read', side_effect=read), patch.object(
                cal, 'historical', side_effect=AssertionError):
            rows = bench.predict()
            self.assertTrue(bench.queue(rows))
            self.assertEqual(rows.keys(), bench.predict(hide_role=True).keys())
        for row in rows.values():
            r = row['result']
            accepted = [v == 'accepted' for v in r['reasons_by_cost'].values()]
            self.assertEqual(accepted, sorted(accepted, reverse=True))
            self.assertIsNone(r['suggestion'])
            for current, locked in [(c, True) for c in cal.CLASSES] + [('-', False), ('-', True)]:
                safe = model.decide(current, locked, row['evidence'], row['signs'], params)
                self.assertEqual(set(safe['labels'].values()), {current})
                self.assertEqual(safe['action'], 'locked')
                self.assertFalse(model.review_flags(safe))

    def test_assessment_integrity(self):
        rows = bench.predict()
        grades = bench._read('assessment')
        for faulty in (grades[:-1], grades + grades[:1], [*grades[:-1], (grades[-1][0], 'XXNY')]):
            with patch.object(bench, '_read', return_value=faulty):
                with self.assertRaises(ValueError):
                    bench.assess(rows)
        sampling = bench._read('sampling')
        missing = next(r for r in sampling if r[0] not in rows)
        missing[0] = next(iter(bench.prior.history()))
        with patch.object(bench, '_read', return_value=sampling):
            with self.assertRaisesRegex(ValueError, 'reused game'):
                bench.sampling(rows)

    def test_synthetic_panel(self):
        counts = bench.challenge()['all']
        self.assertEqual(counts['items'], 48)
        self.assertEqual(counts['voted'], 21)
        self.assertEqual(counts['top'], 24)
        self.assertEqual(counts['both'], 3)
        self.assertEqual(counts['covered'], 38)

    def test_supplementary_policy_only_removes_switches(self):
        result = bench.entailment_report()
        original = bench.report()['groups']['panel']['policies']['supported']
        self.assertEqual(result['supported']['hits'], original['hits'])
        for key in ('gains', 'losses', 'wrong_to_wrong', 'unknown'):
            self.assertLessEqual(result['confirm'][key], result['veto'][key])
            self.assertLessEqual(result['veto'][key], original[key])

    def test_panel_arithmetic(self):
        report = bench.report()
        parts = report['groups']
        main = parts['panel']
        self.assertEqual(sum(v['sampled'] for v in report['sampling'].values()), 208)
        for k in ('total', 'known'):
            self.assertEqual(sum(parts[g][k] for g in bench.GROUPS), main[k])
            self.assertEqual(parts['split'][k] + parts['voted'][k], main[k])
        self.assertEqual(main['costs']['2'], main['policies']['supported']['switches'])
        for key, item in main['policies'].items():
            self.assertEqual(item['hits'], main['policies']['retain']['hits'] + item['gains'] - item['losses'])
            self.assertEqual(item['switches']['changed'], item['gains'] + item['losses'] + item['wrong_to_wrong'])
        for stats in main['calibration'].values():
            self.assertEqual(sum(k['n'] for k in stats['bins']), main['known'])
            self.assertEqual(stats['risk_curve'][0]['accepted'], main['known'])

    def test_rank_excludes_ineligible_rows_and_never_reads_grades(self):
        reader = bench._read

        def no_assessment(part):
            self.assertNotEqual(part, 'assessment')
            return reader(part)

        with patch.object(bench, '_read', side_effect=no_assessment):
            rows = bench.predict()
            ranked = bench.role_ranking(rows, 200)
        self.assertEqual(len(ranked), 134)
        self.assertEqual(bench.role_ranking(rows, 5), ranked[:5])
        self.assertTrue(all(v['current'] not in ('R', '-') and v['suggestion'] is None for v in ranked))
        self.assertEqual([r['score'] for r in ranked], sorted((r['score'] for r in ranked), reverse=True))
        with self.assertRaises(ValueError):
            bench.role_ranking(rows, 0)

    def test_frozen_results(self):
        panel = bench.report()['groups']['panel']
        self.assertEqual((panel['total'], panel['known'], panel['sets']['covered']), (169, 142, 133))
        self.assertEqual({k: (v['hits'], v['losses']) for k, v in panel['policies'].items()},
                         dict(retain=(79, 0), vote=(98, 11), selective=(97, 12), pooled=(94, 26),
                              joint=(100, 15), confident=(102, 7), supported=(97, 4), singleton=(88, 1)))
        reverse = panel['policies']['supported']['reverse']
        self.assertEqual((reverse['tp'], reverse['fn'], reverse['fp']), (0, 2, 0))
        self.assertAlmostEqual(panel['calibration']['joint']['brier'], 0.40847, places=5)
