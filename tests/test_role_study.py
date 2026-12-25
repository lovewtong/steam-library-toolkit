"""Workflow boundaries for ID2-3.15 public replay and anonymous review."""
import unittest
from unittest.mock import patch

from research.scripts import benchmark_role_evidence as study, role_feedback, role_metrics


class RoleStudyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = study.predict()

    def test_readers_cannot_influence_ranking_or_feedback(self):
        original = study._read

        def only_inputs(part):
            self.assertIn(part, ('sampling', 'holdout'))
            return original(part)

        with patch.object(study, '_read', side_effect=only_inputs), patch.object(
                study.history, 'historical', side_effect=AssertionError):
            rows = study.predict()
            for view in study.VIEWS:
                ordered = study.queue(rows, view, 30)
                self.assertEqual(ordered, sorted(ordered, key=lambda x: (-x['score'], x['appid'])))
                for item in ordered:
                    self.assertIsNone(item['suggestion'])
                    self.assertTrue(rows[item['appid']]['result']['eligible'])
                    self.assertFalse(rows[item['appid']]['related'])
                    if view != 'uncertain':
                        self.assertEqual(item['current'] == 'R', view == 'removal')
            report = role_feedback.compare(rows, self.responses())
            self.assertEqual((report['primary_answered'], report['disagreements']), (0, []))

    def test_frozen_314_baseline_and_hidden_evidence(self):
        params = study.model.base.parameters()
        for scenario in study.model.SCENARIOS:
            rows = study.predict(scenario)
            for i, row in rows.items():
                r = row['result']
                obs = r['sources']
                if scenario == 'no_tags':
                    self.assertFalse(row['tags'])
                if scenario in ('both', 'lexical'):
                    self.assertNotIn('R', obs['weights'])
                    self.assertFalse(set(row['tags']) & study.model.base.ROLE_TAGS)
                if scenario in ('genre', 'both', 'lexical'):
                    self.assertNotIn('R', obs['specific'])
                    if r['eligible']:
                        self.assertNotEqual(r['current'], 'R')
                if scenario == 'lexical':
                    self.assertFalse(set(r['cues']) & {'explicit', 'hybrid'})
                if scenario == 'natural':
                    self.assertEqual(r['current'], self.rows[i]['result']['current'])
                old = study.model.base.forecast('adaptive', r['current'], row['evidence'], obs, params)
                self.assertEqual(old, r['forecasts']['adaptive'])

    def test_mask_does_not_change_a_locked_class_or_promote_other_tags(self):
        raw = [123456789, 'general', 2023, ['RPG', 'Action'], [122, 1774], True, False,
               [[[0.] * 8] * 4, {'en': [], 'zh': []}], None]
        row = study.replay([raw], study.model.parameters(), 'both')[raw[0]]
        self.assertEqual(row['tags'], [1774])
        self.assertEqual(row['tag_ranks'], [2])
        self.assertEqual(row['result']['sources']['weights'], {'S': 0.9})
        self.assertEqual(set(row['result']['labels'].values()), {'R'})
        self.assertTrue(row['result']['protected'])

    def test_intervention_and_reference_integrity(self):
        with self.assertRaises(ValueError):
            study.predict('random')
        with patch.dict(study.DIGESTS, holdout='0' * 64), self.assertRaises(ValueError):
            study.assess(self.rows)
        with patch.object(study, '_read', return_value=[[1, 'AAYY'], [1, 'RRYY']]), self.assertRaises(ValueError):
            study.assess({1: {}})
        with patch.object(study, '_read', return_value=[study.prior._read('sampling')[0]]), self.assertRaises(ValueError):
            study.sampling({})
        for value in (0, -5, True, '5'):
            with self.assertRaises(ValueError):
                study.queue(self.rows, budget=value)

    def test_unresolved_queries_consume_budget(self):
        labels = dict.fromkeys(self.rows, '????')
        values = study.yields(self.rows, labels)
        for view in study.VIEWS:
            for n, row in values[view].items():
                self.assertEqual(row['reviewed'], len(study.queue(self.rows, view, int(n))))
                self.assertEqual(row['main_unknown'], row['reviewed'])
                self.assertEqual(row['secondary_unknown'], row['reviewed'])
                self.assertEqual(row['any_role'], 0)

    def test_metrics_count_games_and_never_synthetic_copies(self):
        report = study.report()
        main = report['main']
        self.assertEqual(sum(g['sampled'] for g in report['sampling'].values()), 240)
        self.assertEqual(main['n'], sum(not r['related'] for r in self.rows.values()))
        self.assertEqual(main['known'], sum(g['known'] for g in report['groups'].values()))
        self.assertEqual(main['n'], report['stress']['no_tags']['n'])
        self.assertEqual(len({report['stress'][k]['n'] for k in ('genre', 'both', 'lexical')}), 1)
        for stats in main['policies'].values():
            self.assertEqual(stats['hits'], main['policies']['retain']['hits'] + stats['gains'] - stats['losses'])
        a, b = (main['policies'][k] for k in ('adaptive', 'robust'))
        self.assertEqual(report['paired']['utility_delta'], b['utility'] - a['utility'])
        self.assertEqual(report['paired']['hit_delta'], b['hits'] - a['hits'])
        targets = [role_metrics.targets(m) for i, m in study.assess(self.rows).items()
                   if not self.rows[i]['related']]
        for task in ('main', 'secondary', 'any_role'):
            self.assertEqual(main['roles'][task]['positives'], sum(t[task] == 1 for t in targets))

    def responses(self):
        key, order = role_feedback.panel(self.rows)
        return dict(key=key, version=1, rows=[dict(id=k, main='', rpg='') for k in order])

    def test_user_feedback_is_separate_partial_and_bound_to_the_panel(self):
        data = self.responses()
        data['rows'][0].update(main='R', rpg='N')
        data['rows'][1].update(main='?', rpg='Y')
        data['rows'].reverse()
        result = role_feedback.compare(self.rows, data)
        self.assertEqual(result['primary_answered'], 1)
        self.assertIn('inconsistent_answers', result['disagreements'][0]['reasons'])
        self.assertEqual(result['disagreements'][0]['id'], 'G001')
        for changes in (dict(key='wrong'), dict(version=True), dict(rows=data['rows'][:-1]),
                        dict(rows=data['rows'] + [data['rows'][0]]), dict(other=True)):
            with self.assertRaises(ValueError):
                role_feedback.compare(self.rows, dict(data, **changes))
