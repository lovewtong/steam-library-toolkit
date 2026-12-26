"""Reconcile scores without confusing algebraic consistency and better classification."""
from copy import deepcopy
from itertools import product
from unittest import TestCase
from unittest.mock import patch

from research.scripts import benchmark_role_priority as study, role_feedback


model = study.model


class ProjectionTests(TestCase):
    def test_nearest_point_certificates(self):
        vertices = [(0, 0, 0), (1, 1, 0), (1, 0, 1)]
        for p in product((0, .01, .2, .5, .8, .99, 1.), repeat=3):
            v = model.project(dict(zip(model.TASKS, p)))
            q = [v[k] for k in model.TASKS]
            self.assertTrue(all(0 <= s <= 1 for s in q))
            self.assertAlmostEqual(q[0], q[1] + q[2])
            for t in vertices:
                # The projection inequality at all vertices implies it on the entire triangle.
                self.assertLessEqual(sum((x-y)*(z-y) for x, y, z in zip(p, q, t)), 1e-12)
            for k, value in model.project(v).items():
                self.assertAlmostEqual(value, v[k])

    def test_invalid_score_rejected(self):
        for p in (True, -.1, 1.1, float('nan'), float('inf'), '0.5', None):
            with self.assertRaises(ValueError):
                model.project(dict(any_role=p, main=.1, secondary=.2))
        with self.assertRaises(ValueError):
            model.project(dict(main=.2, secondary=.4))

    def test_protected_unknown_and_related_are_excluded_even_with_support(self):
        ctx = model.inspect(dict(en='An RPG.', zh='角色扮演游戏。'))
        params = model.recovery.parameters()
        for current, locked, related in [('A', True, False), ('-', False, False),
                                         ('R', False, False), ('T', False, True)]:
            fields = (current, locked, ['Action'], [122], [1, 0])
            row = model.evaluate(((0.,)*17, ['point_allocation'], fields), ctx, params, related=related)
            self.assertFalse(row['eligible'])
            self.assertEqual(row['status'], 'excluded')
            self.assertIsNone(row['suggestion'])

    def test_two_languages_are_one_family(self):
        ctx = model.inspect(dict(en='A fantasy RPG.', zh='奇幻角色扮演游戏。'))
        params = model.recovery.parameters()
        fields = ('A', False, ['Action'], [19], [1, 0])
        with patch.object(model.recovery.previous, 'score', return_value=.95):
            for codes, expected in [([], 'single_or_no_family'), (['vehicle_upgrade'], 'single_or_no_family'),
                                    (['point_allocation'], 'priority')]:
                row = model.evaluate(((0.,)*17, codes, fields), ctx, params)
                self.assertEqual(row['status'], expected)
            with self.assertRaises(ValueError):
                model.evaluate(((0.,)*17, [], fields), model.inspect(dict(en='Racing', zh='赛车')), params)
            with self.assertRaises(ValueError):
                model.evaluate(((0.,)*17, [], fields), dict(ctx, zh=dict(ctx['zh'], flags=['bad'])), params)

    def test_unknowns_have_no_point_cost_and_sharp_bounds(self):
        def row(p, selected):
            return dict(eligible=True, current='A', group=0, status='priority' if selected else 'below_cutoff',
                        scores=dict(paired=dict(any_role=p)))
        rows = {1: row(.9, False), 2: row(.1, True), 3: row(.9, True)}
        truths = {i: dict(any_role=None) for i in rows}
        comp = study.compare_cost(rows, truths, draws=5)
        self.assertEqual(comp['all_bounds'], [-4, 4])
        self.assertIsNone(comp['delta'])
        self.assertIsNone(comp['ci95'])
        truths[1]['any_role'] = 0
        comp = study.compare_cost(rows, truths, draws=5)
        self.assertEqual(comp['all_bounds'], [-4, 0])
        self.assertEqual(comp['total_delta'], -3)
        self.assertEqual(comp['draws'], 5)
        for bad in (False, 0, -1, 1.2):
            with self.assertRaises(ValueError):
                study.compare_cost(rows, truths, cost=bad)

    def test_joint_score_uses_complete_consistent_labels_only(self):
        out = study.joint({}, {})
        self.assertIsNone(out['scores']['projected']['brier'])
        marks = ['RRYY', 'RRNN', 'AA??', 'AAYY']
        scores = {k: dict(any_role=.7, main=.4, secondary=.3) for k in model.METHODS}
        out = study.joint({i: dict(scores=scores) for i in range(4)},
                          {i: study.metrics.targets(m) for i, m in enumerate(marks)})
        self.assertEqual((out['n'], out['conflict'], out['incomplete']), (2, 1, 1))


class PriorityPanelTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = study.predict()

    def test_replay_without_assessments(self):
        read = study._read

        def read_input(k):
            self.assertNotEqual(k, 'assessment')
            return read(k)

        with patch.object(study, '_read', side_effect=read_input):
            rows = study.predict()
            self.assertEqual(rows, self.rows)
            items = study.queue(rows, len(rows))
        self.assertEqual({q['appid'] for q in items}, {i for i, r in rows.items() if r['status'] == 'priority'})
        for q in items:
            r = rows[q['appid']]
            self.assertTrue(q['score'] >= .5 and sum(q['support'].values()) >= 2)
            self.assertTrue(r['eligible'] and not r['protected'] and not r['related'])
            self.assertNotIn(r['current'], ('R', '-'))
            self.assertIsNone(q['suggestion'])
        all_items = study.queue(rows, len(rows), include_deferred=True)
        self.assertEqual({q['appid'] for q in all_items}, {i for i, r in rows.items() if r['eligible']})
        self.assertEqual(all_items[:len(items)], items)
        self.assertTrue(all(q['status'] != 'priority' for q in all_items[len(items):]))
        for budget in (0, True, -1):
            with self.assertRaises(ValueError):
                study.queue(rows, budget)

    def test_new_exclusions_override_stale_priority(self):
        row = deepcopy(next(v for v in self.rows.values() if v['status'] == 'priority'))
        rows = {i: dict(row, **fields) for i, fields in enumerate(
            [{}, {'related': True}, {'protected': True}, {'current': '-'}, {'current': 'R'}])}
        self.assertEqual([v['appid'] for v in study.queue(rows, include_deferred=True)], [0])
        self.assertEqual(study.measure(rows, {0: 'AAYY'}, draws=2)['n'], 1)
        self.assertEqual(list(role_feedback.panel(rows, study='319')[1].values()), [0])

    def test_original_scores_and_context_changes(self):
        inputs = study._read('holdout')
        params, older = model.recovery.parameters(), model.recovery.previous.parameters()
        for i, _, _, _, item, _ in inputs:
            source = model.recovery.predict(model.recovery.unpack(item), params, older)['views']['natural']
            row = self.rows[i]
            for key in ('observed', 'paired'):
                self.assertEqual(row['scores'][key], source['scores'][key])
            if not row['changed']:
                self.assertEqual(row['scores']['paired'], row['scores']['contextual'])

    def test_cost_and_counts_reconcile_without_relabeling_unknowns(self):
        marks = study.assess(self.rows)
        result = study.measure(self.rows, marks, draws=50)
        self.assertEqual(result, study.measure(dict(reversed(self.rows.items())), marks, draws=50))
        decisions = result['decisions']
        self.assertEqual(result['delta']['total_delta'],
                         decisions['priority']['costs']['3'] - decisions['paired']['costs']['3'])
        self.assertEqual(sum(result['reasons'].values()), result['n'])
        self.assertEqual(result['joint']['scores']['projected']['incoherent'], 0)
        for k, v in decisions.items():
            self.assertEqual(v['selected'], v['tp'] + v['fp'] + v['unresolved'])
            self.assertEqual(v['tp'] + v['missed'], result['tasks']['any_role']['paired']['positives'])
        with patch.dict(study.DIGESTS, holdout='wrong'), self.assertRaises(ValueError):
            study.assess(self.rows)
        with patch.dict(study.DIGESTS, sampling='wrong'), self.assertRaises(ValueError):
            study.predict()

    def test_feedback_distinguishes_absent_and_explicitly_undecided(self):
        for batch, rows in [('318', study.prior.predict()), ('319', self.rows)]:
            key, mapping = role_feedback.panel(rows, study=batch)
            answers = [dict(id=k, main='', rpg='') for k in mapping]
            answers[0].update(main='?', rpg='?')
            answers[1].update(main='R', rpg='N')
            answers[2].update(main='A', rpg='?')
            response = dict(key=key, version=1, rows=answers)
            saved = deepcopy(response)
            with patch.object(study, 'assess', side_effect=AssertionError):
                result = role_feedback.compare(rows, response, study=batch)
            self.assertEqual(response, saved)
            self.assertEqual(result['fields']['main'], dict(blank=len(mapping)-3, undecided=1, marked=2))
            self.assertEqual(result['fields']['rpg'], dict(blank=len(mapping)-3, undecided=2, marked=1))
            self.assertEqual(result['tasks']['main']['answered'], 1)
            self.assertEqual(result['tasks']['any_role']['answered'], 0)
            self.assertEqual(result['disagreements'][0]['reasons'], ['inconsistent_answers'])
            with self.assertRaises(ValueError):
                role_feedback.compare(rows, dict(response, key='x'*64), study=batch)
