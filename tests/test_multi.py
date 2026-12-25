"""Offline checks for multi-class proposals, abstentions and paired accounting."""
from unittest import TestCase
from unittest.mock import patch

from research.scripts import benchmark_multi as bench
from research.scripts import multi_model as multi


RANKS = {'lex': 'PASRTMND', 'fp': 'PASRTMND'}


def inspect(text, **extra):
    entry = dict(tags=[122, 1774, 1, 2, 3], current='R', short_description=text)
    return bench.inspect_local({**entry, **extra})


class MultiModelTests(TestCase):
    def test_new_game_missing_ranks_uses_lightweight_model(self):
        sample = inspect('Solve puzzles with mirrors.')
        self.assertEqual(sample['mode'], 'profile')
        self.assertEqual(sample['lists']['expanded'], ['S', 'R', 'P'])
        self.assertNotIn('fp', sample['lists'])
        self.assertIsNone(sample['suggestion'])
        self.assertNotIn('short_description', sample['sources'])
        self.assertNotIn('lex', sample['contributions']['S'])

    def test_third_class_may_win_without_authorizing_a_change(self):
        sample = inspect('An environmental puzzle game. Solve puzzles using mirrors.', ranks=RANKS)
        self.assertEqual(sample['mode'], 'combined')
        self.assertEqual(sample['labels']['expanded'], 'P')
        self.assertIn(sample['labels']['pair'], ('S', 'R'))
        self.assertEqual(sample['labels']['guarded'], 'R')
        self.assertEqual(sample['reason'], 'narrow_gap')
        for code, terms in sample['contributions'].items():
            self.assertAlmostEqual(sum(terms.values()), sample['scores'][code], places=9)

    def test_control_paraphrases_and_negative_controls(self):
        for text in ('Your character automatically shoots.', 'Your character fires automatically.',
                     'Attacks are automated.', 'Auto-battle.', 'Your attack fires on its own.'):
            result = inspect('A shooter. ' + text)
            self.assertTrue(result['sources']['auto'], text)
            self.assertEqual(result['labels']['guarded'], 'R')
        for text in ('No auto-battle.', 'Use an automatic pistol.', 'Enemies fire automatically.'):
            self.assertNotIn('auto', multi.cues({'short_description': text}))
        self.assertEqual(multi.cues({'short_description': 'No puzzles, but use stealth.'}), ['A'])
        self.assertEqual(multi.cues({'short_description': 'Optional racing. Tower defense.'}), ['T'])

    def test_invalid_inputs_and_protection(self):
        for bad in (dict(appid=1), dict(title='x'), dict(ref='A'), dict(protected=1), dict(current='Z'),
                    dict(tags=[122, 1774, 2, 2, 1]), dict(genres='Casual'), dict(ranks={}),
                    dict(ranks={'lex': None, 'fp': 'PASRTMND'}), dict(ranks=dict(RANKS, fp='AAARTMND'))):
            with self.assertRaises(ValueError):
                inspect('A shooter.', **bad)
        for settings, reason in [({'protected': True}, 'protected'), ({'current': 'M'}, 'outside_pair'),
                                 ({'current': '-'}, 'outside_pair')]:
            row = inspect('A shooter.', **settings)
            self.assertFalse(row['eligible'])
            self.assertEqual(row['reason'], reason)
            self.assertEqual(set(row['labels'].values()), {row['current']})

    def test_same_budget_and_exact_ties(self):
        sample = inspect('A shooter.', ranks=dict(RANKS, fp='APSRMTND'))
        choices = sample['lists']
        self.assertEqual(choices['matched'], choices['agreed'])
        self.assertEqual(len(choices['agreed']), 2)
        self.assertEqual(choices['common'], ['S', 'R', 'A'])
        self.assertEqual(choices['lex'], ['S', 'R', 'P'])
        with patch.object(multi, 'scores', return_value=dict.fromkeys(multi.CLASSES, 0)):
            result = inspect('A shooter.', ranks=RANKS)
        self.assertEqual(result['reason'], 'tie')
        self.assertEqual(result['third_ties'], ['A', 'T', 'P', 'M', 'N', 'D'])
        for name in ('pair', 'expanded', 'gap', 'guarded'):
            self.assertEqual(result['labels'][name], 'R')
        self.assertEqual(result['gap'], 0)

    def test_equality_at_cutoff_and_missing_support(self):
        x = inspect('A shooter.')['sources']
        s = dict.fromkeys(multi.CLASSES, -1.0)
        s.update(P=1.0, S=0.5, R=0.0)
        with patch.object(multi, 'scores', return_value=s):
            state = multi.choose(x, {'weights': {}, 'cutoff': .5})
            self.assertEqual(state['reason'], 'narrow_gap')
            state = multi.choose(x, {'weights': {}, 'cutoff': .49})
            self.assertEqual(state['reason'], 'no_direct_support')
            self.assertEqual(state['labels']['gap'], 'P')
            self.assertEqual(state['labels']['guarded'], 'R')
            direct = multi.choose(dict(x, direct=['P']), {'weights': {}, 'cutoff': .49})
            self.assertEqual(direct['reason'], 'passes_screen')
            self.assertEqual(direct['labels']['guarded'], 'P')

    def test_fold_training_uses_old_games_only(self):
        data, seen = bench.development()
        for m in bench.MODES:
            trained = bench.fit()[0][m]
            self.assertEqual(trained['examples'], 157)
            self.assertEqual(trained['calibration'], 36)
            self.assertEqual(trained['order'], 34)
            self.assertEqual(trained, multi.train(dict(reversed(data[m].items()))))
        self.assertTrue(seen.isdisjoint(bench.predict()))
        with self.assertRaises(ValueError):
            multi.train(dict(list(data['profile'].items())[:5]))


class HoldoutTests(TestCase):
    def test_prediction_does_not_read_held_out_assessments(self):
        real = bench._read
        bench.fit.cache_clear()

        def no_refs(name):
            self.assertNotEqual(name, 'assessment')
            return real(name)

        with patch.object(bench, '_read', side_effect=no_refs):
            data = bench.predict()
            for m in bench.MODES:
                q = bench.review(data, m)
                self.assertEqual(q, bench.review(dict(reversed(data.items())), m))
                self.assertTrue(q)
                for entry in q:
                    self.assertFalse(data[entry['appid']]['related'])
                    self.assertIsNone(entry['suggestion'])
                    self.assertNotIn('ref', entry)
                for row in data.values():
                    self.assertNotIn('appid', row['items'][m])
                    self.assertIsNone(row['results'][m]['suggestion'])

    def test_tampering_wrong_ids_and_bad_reference(self):
        with patch.dict(bench.DIGESTS, holdout='broken'), self.assertRaises(ValueError):
            bench.predict()
        data = bench.predict()
        with self.assertRaises(ValueError):
            bench.assess(dict(reversed(data.items())))
        with patch.object(bench, '_read', return_value=[[i, 'RRR'] for i in data]), self.assertRaises(ValueError):
            bench.assess(data)
        with self.assertRaises(ValueError):
            bench.measure(data, {}, 'combined')

    def test_denominators_changes_and_list_sizes(self):
        report = bench.report()
        for panel in [*report['panels'].values(), *report['individual'].values()]:
            if not panel:
                continue
            for mode, row in panel.items():
                n = row['available']
                self.assertEqual(row['unknown'] + row['scored'], n)
                lists = row['lists']
                for key, values in lists.items():
                    self.assertEqual(values['hits'], lists['pair']['hits'] + values['recovered'] - values['displaced'])
                    if key not in ('agreed', 'matched', 'pair'):
                        self.assertEqual(values['slots'], n * 3)
                if mode == 'combined':
                    self.assertEqual(lists['agreed']['slots'], lists['matched']['slots'])
                ties = row['third_ties']
                self.assertLessEqual(ties['hits_min'], lists['expanded']['hits'])
                self.assertLessEqual(lists['expanded']['hits'], ties['hits_max'])
                self.assertLessEqual(lists['expanded']['eligible_hits'], row['eligible_known'])
                deferred = row['deferred']
                self.assertEqual(deferred['total'], sum(deferred[k] for k in (
                    'prevented_losses', 'missed_gains', 'unknown', 'other_wrong')))
                base = row['policies']['retain']['matched']
                for method in row['policies'].values():
                    self.assertEqual(method['matched'], base + method['gained'] - method['lost'])
                    self.assertEqual(method['changed'], sum(method[k] for k in (
                        'gained', 'lost', 'wrong_to_other_wrong', 'changed_unknown')))
                    self.assertLessEqual(method['changed'], row['eligible'])
                    self.assertEqual(method['net']['5'], method['gained'] - 5 * method['lost'])
                pair = row['policies']['pair']
                expanded = row['policies']['expanded']
                self.assertEqual(expanded['matched'] - pair['matched'], row['rerank']['gained'] - row['rerank']['lost'])
                self.assertEqual(expanded['changed'] - row['policies']['guarded']['changed'], row['deferred']['total'])

    def test_unknowns_do_not_score_or_erase_workload(self):
        rows = bench.predict()
        for mode in bench.MODES:
            counts = bench.measure(rows, dict.fromkeys(rows, '?'), mode)
            self.assertEqual(counts['scored'], 0)
            self.assertGreater(counts['review'], 0)
            self.assertEqual(counts['lists']['pair']['hits'], 0)
            for method in counts['policies'].values():
                self.assertIsNone(method['error_among_known_changes'])
                self.assertEqual(method['changed_unknown'], method['changed'])

    def test_held_out_reference_and_candidate_accounting(self):
        r = bench.report()
        self.assertEqual((r['available'], r['related']), (72, 3))
        self.assertEqual(r['agreement'], dict(agree=59, uncertain=8, disagree=2))
        self.assertIsNone(r['panels']['4231_S'])
        rows = bench.predict()
        for mode, expected in [('combined', (54, 3, 0, 40, 3, 20, 1)), ('profile', (53, 0, 1, 35, 3, 21, 1))]:
            panel = r['panels']['all'][mode]
            self.assertEqual(panel['lists']['pair']['hits'], 45)
            self.assertEqual((panel['lists']['expanded']['hits'],
                              panel['rerank']['gained'], panel['rerank']['lost'],
                              panel['policies']['expanded']['gained'], panel['policies']['expanded']['lost'],
                              panel['policies']['guarded']['gained'], panel['policies']['guarded']['lost']), expected)
            changes = bench.third_changes(rows, mode)
            self.assertEqual(len(changes), panel['rerank']['changed'])
            for change in changes:
                self.assertIsNone(change['suggestion'])
                self.assertNotIn('ref', change)
            for k in ('changed', 'gained', 'lost', 'lost_rpg', 'changed_unknown', 'wrong_to_other_wrong'):
                self.assertEqual(panel['sensitivity'][0][k], panel['policies']['expanded'][k])
                self.assertEqual(panel['sensitivity'][4][k], panel['policies']['gap'][k])
