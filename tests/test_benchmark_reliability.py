"""End-to-end invariants for the source reliability study."""
import unittest
from unittest.mock import patch

from research.scripts import benchmark_reliability as bench, diagnose_role_ranking as diagnostic


class ReliabilityStudy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = bench.predict()

    def test_assessment_never_enters_prediction_explanation_or_budget(self):
        original = bench._read

        def only_inputs(part):
            self.assertIn(part, ('sampling', 'holdout'))
            return original(part)

        with patch.object(bench, '_read', side_effect=only_inputs), patch.object(
                bench.old, 'assess', side_effect=AssertionError):
            rows = bench.predict()
            queue = bench.queue(rows, 'role', 30)
            self.assertEqual(len(queue), 30)
            for item in queue:
                self.assertIsNone(item['suggestion'])
                self.assertEqual(item['score'], item['probabilities']['R'])
                self.assertNotEqual(item['current'], 'R')
                self.assertEqual(bench.explain(rows, item['appid'])['simulation'], item['after'])

    def test_protected_unknown_and_related_stay_out_of_every_queue(self):
        first, second, third = list(self.rows)[:3]
        locked = dict(self.rows[first]['result'], protected=True, eligible=False,
                      labels=dict.fromkeys(bench.KEYS, 'R'), current='R')
        rows = {first: dict(related=False, result=locked),
                second: dict(self.rows[second], related=True),
                third: dict(related=False, result=dict(locked, current='-', protected=False,
                                                       labels=dict.fromkeys(bench.KEYS, '-')))}
        for view in ('changes', 'errors', 'role', 'role_loss'):
            self.assertEqual(bench.queue(rows, view), [])
        for budget in (0, True, -1, '5'):
            with self.assertRaises(ValueError):
                bench.queue(rows, budget=budget)

    def test_historical_rank_ties_locked_rows_and_empty_recall(self):
        def example(truth, current='A', eligible=True):
            x = [(4.0 if c == 'R' else 0.0,) for c in bench.CODES]
            return {'refit': x}, truth, current, eligible

        fold = {20: example('R'), 5: example('A'), 1: example('R', 'R'), 2: example('R', '-', False)}
        stats = diagnostic.evaluate(fold, {'refit': [1]}, 'refit')
        self.assertEqual(stats, dict(n=2, positives=1, ranks=[2], recovered=1, false_positives=1, recall=1))
        del fold[20]
        self.assertIsNone(diagnostic.evaluate(fold, {'refit': [1]}, 'refit')['recall'])

    def test_budget_uses_no_truth_and_counts_unresolved_in_the_denominator(self):
        for view in ('errors', 'role', 'role_loss'):
            refs = dict.fromkeys(self.rows, '?')
            scores = bench.review_yield(self.rows, refs, view)
            for model in scores:
                queue = bench.queue(self.rows, view, 50, model)
                for item in queue:
                    self.assertEqual(item['source'], model)
                    self.assertEqual(bench.model.gate(item['probabilities'], item['current'], True)[1],
                                     item['reason'])
                self.assertEqual(scores[model]['50'], dict(reviewed=len(queue), found=0, unresolved=len(queue)))
                self.assertEqual(queue, sorted(queue, key=lambda r: (-r['score'], r['appid'])))

    def test_mask_preserves_original_ranks_and_drops_entire_hybrids(self):
        tags = [122, 1774, 4231, 21725, 1664]
        obs = bench.model.observe([], tags, hide_role_tags=True)
        self.assertEqual(obs['weights'], {'S': 0.9, 'P': 0.6})
        self.assertEqual(obs['observed'], 2)
        genres = [' 角色扮演', 'rpg', 'JRPG', 'Adventure']
        self.assertEqual(bench.mask_sources(genres, tags, 'both')[0], ['Adventure'])
        self.assertEqual(bench.mask_sources(genres, tags, 'no_tags'), (genres, []))
        with self.assertRaises(ValueError):
            bench.mask_sources(genres, tags, 'remove')

    def test_mask_recomputes_original_and_removes_tag_channel_only_when_requested(self):
        one, both = bench.predict('genre'), bench.predict('both')
        shifted = 0
        for i, row in self.rows.items():
            original = row['result']
            new = both[i]['result']
            self.assertFalse(set(both[i]['tags']).intersection(bench.model.ROLE_TAGS))
            self.assertNotIn('R', new['observation']['weights'])
            self.assertNotIn('R', new['observation']['specific'])
            self.assertEqual(one[i]['result']['current'], new['current'])
            self.assertEqual(one[i]['result']['forecasts']['joint'], new['forecasts']['joint'])
            if original['eligible'] and original['current'] == 'R':
                shifted += new['current'] != 'R'
        self.assertGreater(shifted, 0)

    def test_control_replays_frozen_confidence_actions_exactly(self):
        for row in self.rows.values():
            r = row['result']
            control = bench.model.previous.decide(r['current'], r['protected'], row['evidence'], row['signs'],
                                                   bench.model.cal.parameters())
            for k in ('confident', 'supported', 'selective'):
                self.assertEqual(r['labels'][k], control['labels'][k])
            self.assertEqual(r['forecasts']['joint'], control['forecasts']['joint'])
            self.assertIsNone(r['suggestion'])

    def test_panel_conservation_and_paired_identities(self):
        result = bench.report()
        self.assertEqual(sum(group['sampled'] for group in result['sampling'].values()), 240)
        main = result['main']
        self.assertEqual(main['n'], sum(not r['related'] for r in self.rows.values()))
        self.assertEqual(main['known'], sum(result['groups'][g]['known'] for g in bench.old.GROUPS))
        scores = main['policies']
        for name, paired in result['paired'].items():
            for metric in ('hits', 'utility'):
                delta = 'hit_delta' if metric == 'hits' else 'utility_delta'
                self.assertEqual(scores['adaptive'][metric] - scores[name][metric], paired[delta])
        for vals in scores.values():
            self.assertEqual(vals['hits'], scores['retain']['hits'] + vals['gains'] - vals['losses'])
        self.assertEqual(result['sources']['all']['n'], result['paired']['confident']['n'])
        self.assertEqual(result['stress']['genre']['n'], result['stress']['both']['n'])

    def test_malformed_history_and_wrong_assessment_rejected(self):
        with patch.object(bench, '_read', return_value=[[1, 'XXXX']]), self.assertRaises(ValueError):
            bench.assess({1: {}})
        prior = bench.old._read('sampling')[0]
        with patch.object(bench, '_read', return_value=[prior]), self.assertRaises(ValueError):
            bench.sampling({})
        with patch.dict(bench.DIGESTS, holdout='0' * 64), self.assertRaises(ValueError):
            bench.assess(self.rows)
