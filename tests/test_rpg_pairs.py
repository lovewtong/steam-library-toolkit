"""The search term, a repeated label or an upgrade alone cannot settle an RPG pair."""
import unittest

from research.scripts import benchmark_rpg_pairs as b, rpg_sample as sample


A, S, RPG = b.model.A, b.model.S, b.model.RPG
ACTION = [4231, 1646, 19, 21, 122]
SHOOTER = [4231, 1774, 19, 21, 122]


def example(text, tags=SHOOTER, zh=''):
    return dict(appid=1, state='available', genres=['RPG', 'Action'], tags=tags,
                hits=sample.prior.core.descriptions.extract_hits(text),
                roles=sample.gameplay_roles.signals(text), evidence=sample.action_evidence.signals(text, '', zh),
                puzzle=sample.puzzle_objectives.signals(text, '', zh),
                activity=sample.prior.activity_evidence.signals(text, '', zh))


class PairDrawTests(unittest.TestCase):
    def windows(self):
        return {str(n): [] for n in sample.WINDOWS}

    def test_exact_pairs_only(self):
        self.assertEqual(b.model.pair(ACTION), 'action_rpg')
        self.assertEqual(b.model.pair(SHOOTER), 'shooter_rpg')
        self.assertEqual(b.model.pair([1774, 1663, 3814, 4231, 19]), 'shooter_rpg')
        for invalid in ([4231, 19, 21, 122, 493], [4231, 1774, 1646, 122, 19],
                        [4231, 1664, 1774, 19, 21], [4434, 1646, 19, 21, 122], SHOOTER[:-1],
                        SHOOTER + [1646], SHOOTER[:-1] + [True], ACTION[:-1] + [1646]):
            with self.subTest(tags=invalid), self.assertRaises(ValueError):
                b.explain(example('', invalid))

    def test_unknowns_and_exclusions_claim_first_occurrence_before_filtering(self):
        windows = self.windows()
        windows['1300'] = [[1, SHOOTER], [2, ACTION], [3, []], [4, [4231, 1774, 1646, 122, 19]]]
        windows['7300'] = [[1, ACTION], [2, SHOOTER], [3, ACTION], [4, SHOOTER], [5, ACTION]]
        result, audit = sample.draw(dict(reversed(list(windows.items()))), {2})
        self.assertEqual(result, [('action_rpg', 7300, 5, ACTION), ('shooter_rpg', 1300, 1, SHOOTER)])
        self.assertEqual((audit['records'], audit['distinct'], audit['unseen']), (9, 5, 4))

    def test_independent_quotas_and_no_replacement(self):
        windows = self.windows()
        windows['1300'] = [[i, ACTION] for i in range(1, 40)] + [[40, SHOOTER]]
        selected, counts = sample.draw(windows, set())
        self.assertEqual(counts['eligible'], {'action_rpg': 39, 'shooter_rpg': 1})
        self.assertEqual(len(selected), 21)
        group, start, aid, _ = selected[0]
        missing = dict(group=group, window=start, appid=aid, state='age_screen')
        sample.verify(missing, selected[0])
        with self.assertRaises(ValueError):
            sample.verify(dict(missing, tags=ACTION), selected[0])
        windows['1300'].reverse()
        self.assertEqual(sample.draw(windows, set())[0], selected)

    def test_invalid_windows_and_ids_fail_closed(self):
        for entries in ([[False, SHOOTER]], [[1, SHOOTER + [23]]], [[1, [14, 14]]],
                        [[1, [True]]], [[1, [2**32]]], [[1, SHOOTER]] * 101, [None]):
            with self.assertRaises(ValueError):
                sample.draw({**self.windows(), '1300': entries}, set())
        with self.assertRaises(ValueError):
            sample.draw({}, set())


class PairDecisionTests(unittest.TestCase):
    def test_growth_and_translations_cannot_duplicate_a_build_decision(self):
        for text in ('Level up your character.', 'Choose your character class.',
                     'Allocate your skill points. Allocate your skill points.'):
            d = b.explain(example(text))
            self.assertIsNone(d['suggestion'])
            self.assertTrue(d['needs_review'])
        translated = b.explain(example('Allocate your skill points.', zh='在游戏中你可以分配你的技能点数来进行升级。'))
        self.assertEqual(translated['supporting_evidence']['build_decisions'], ['allocate_points'])
        self.assertIsNone(translated['suggestion'])
        d = b.explain(example('Allocate your skill points. Choose your character class.'))
        self.assertEqual(d['suggestion'], RPG)
        self.assertFalse(d['needs_review'])

    def test_shooter_and_action_can_distinguish_growth_from_core_combat(self):
        for text, tags, expected in [('A first-person shooter. Shoot enemies.', SHOOTER, S),
                                     ('A fighting game. Use attack buttons to perform attacks.', ACTION, A)]:
            d = b.explain(example(text + ' Level up your character.', tags))
            self.assertEqual((d['suggestion'], d['secondary']), (expected, RPG))
            self.assertEqual(d['choices']['selective'], expected)
            self.assertIsNone(d['review_hint'])
            self.assertIsNone(b.explain(example(text, tags))['secondary'])

    def test_inherited_conflict_can_veto_a_task_even_with_leveling(self):
        # An arcade style can reach the older multiple-category check while
        # a first-person description can return before it. Track this limit.
        d = b.explain(example('An arcade shooter. Shoot enemies. Level up your character.'))
        self.assertEqual(d['previous_route'], 'multiple_categories')
        self.assertEqual(d['reason'], 'prior_conflict')
        self.assertEqual(d['supporting_evidence']['candidates'], [S])
        self.assertIsNone(d['suggestion'])

    def test_compound_or_mechanic_is_not_its_own_frame(self):
        for text in ('This is an action RPG.', 'Aim and shoot.', 'Shoot enemies.'):
            d = b.explain(example(text))
            self.assertEqual(d['supporting_evidence']['frames'], [])
            self.assertIsNone(d['suggestion'])

    def test_prior_conflict_objective_and_unrelated_activity_are_protected(self):
        for extra, reason in [('Choose your class and level up.', 'prior_conflict'),
                              ('You must solve all puzzles.', 'protected_objective'),
                              ('A 3D platformer.', 'outside_pair')]:
            d = b.explain(example('An arcade shooter. Shoot enemies. ' + extra))
            self.assertEqual((d['reason'], d['suggestion'], d['secondary']), (reason, None, None))
            self.assertEqual(d['choices']['selective'], d['choices']['activity'])
            self.assertIsNone(d['review_hint'])
