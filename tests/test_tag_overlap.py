"""Exercise tag families, uncertain suggestions and blinded, paired scoring."""
import unittest

from research.scripts import benchmark_overlap as bench


model = bench.model
A, P, S, RPG = model.A, model.P, model.S, model.RPG


def example(aid, tags, genres=('Action',), text=''):
    actions = model.previous.actions
    return dict(appid=aid, state='available', tags=tags, genres=list(genres),
                hits=bench.prior.core.descriptions.extract_hits(text, ''),
                roles=actions.roles.signals(text), evidence=actions.signals(text),
                puzzle=model.previous.signals(text), labels=[None, None], secondary=[None, None])


class TagOverlapTests(unittest.TestCase):
    def test_platformer_uses_each_family_once_and_preserves_provenance(self):
        for tags in ([5537, 3877, 1664, 19, 21], [1664, 5537, 1625, 19, 21]):
            d = bench.explain(example(1, tags))
            self.assertEqual(d['raw_counts'], {A: 1, P: 2})
            self.assertEqual(d['votes'], {A: 1, P: 1})
            self.assertEqual(d['choices']['combined'], P)
            self.assertEqual(d['choices']['cautious'], A)
            self.assertEqual(d['secondary'], P)
            self.assertIsNone(d['winner'])
            self.assertTrue(all(x['standalone'] and 5537 in x['tags'] for x in d['families']))

    def test_shooter_synonyms_do_not_become_independent_families(self):
        d = bench.explain(example(2, [1774, 3814, 1663, 1625, 21]))
        self.assertEqual(d['votes'], {A: 1, S: 1})
        self.assertEqual(d['families'][0]['tags'], [1774, 3814, 1663])
        self.assertEqual(d['choices']['combined'], S)
        self.assertEqual((d['choices']['cautious'], d['secondary']), (A, S))
        absent = bench.explain(example(3, [1774, 3814, 5900, 19, 21]))
        self.assertEqual(absent['secondary_reason'], 'primary_unrepresented')
        self.assertIsNone(absent['secondary'])

    def test_action_rpg_requires_two_independent_families_and_genre_support(self):
        both = ('RPG', 'Action')
        d = bench.explain(example(4, [4231, 1646, 1625, 19, 21], genres=both))
        self.assertEqual(d['reason'], 'supported_change')
        self.assertEqual((d['choices']['objective'], d['choices']['cautious'], d['secondary']), (RPG, A, RPG))
        for tags, genres in (([4231, 1625, 19, 21, 492], both), ([4231, 1646, 1625, 19, 21], [RPG])):
            d = bench.explain(example(4, tags, genres))
            self.assertEqual(d['choices']['collapsed'], A)
            self.assertEqual(d['choices']['cautious'], RPG)
            self.assertEqual(d['reason'], 'insufficient_support')
        sole = bench.explain(example(4, [4231, 1646, 19, 21, 492]))
        self.assertEqual(sole['secondary_reason'], 'compound_only')
        self.assertIsNone(sole['secondary'])

    def test_protected_goals_and_prior_evidence_cannot_be_outvoted(self):
        tags = [3799, 11014, 1664, 19, 21]
        for text, reason in [('Report anomalies.', 'keep_objective'),
                             ('Report anomalies. Your decisions change the ending.', 'keep_objective'),
                             ('Solve puzzles.', 'keep_prior'), ('An arcade shooter.', 'keep_prior')]:
            with self.subTest(text=text):
                d = bench.explain(example(5, tags, text=text))
                self.assertEqual(d['reason'], reason)
                self.assertEqual(d['choices']['cautious'], d['choices']['objective'])
                self.assertIsNone(d['secondary'])
        multi = bench.explain(example(5, [5537, 1664, 1625, 1774, 19]))
        self.assertEqual(multi['secondary_reason'], 'multiple_alternatives')
        self.assertIsNone(multi['secondary'])
        with self.assertRaises(ValueError):
            bench.explain(example(5, [1664, 1664, 1625, 1774, 19]))

    def test_player_task_outside_narrative_pair_blocks_tag_fallback(self):
        q = example(6, [5537, 1646, 1625, 19, 21], ['RPG', 'Action'], 'Report anomalies.')
        d = bench.explain(q)
        self.assertEqual((d['reason'], d['choices']['cautious'], d['secondary']), ('keep_objective', RPG, None))

    def test_secondary_matches_do_not_inflate_primary_scores(self):
        rows = []
        for i, (primary, secondary) in enumerate([
                ([A, A], [P, P]), ([P, P], [A, A]), ([S, S], [P, P]), ([A, A], [P, S]),
                ([A, S], [P, P]), ([None, None], [None, None])], 1):
            row = example(i, [5537, 3877, 1664, 19, 21])
            rows.append(dict(row, labels=primary, secondary=secondary))
        rows.append(dict(appid=7, state='no_english'))
        g = bench.evaluate(rows)
        self.assertEqual(g['scored'], 4)
        self.assertEqual(g['secondary'], dict(references=3, suggestions=6, primary_scored=4, scored=3, unscored=3,
                                               matches=2, both_correct=1, reversed_pairs=1, actually_primary=1))
        policy = g['policies']['cautious']
        self.assertEqual(policy['correct'], 2)
        self.assertEqual([policy['vs_combined'][k] for k in
                          ('improved', 'regressed', 'different_miss', 'unscored')], [2, 1, 1, 2])
        common = bench.evaluate(rows, ratings={1: [P, P], 2: [P, S], 5: [A, A]})
        self.assertEqual((common['paired'], common['different_references']), (1, [1]))
        self.assertEqual(common['zh']['cautious']['correct'], 0)
        self.assertEqual(common['en']['cautious']['correct'], 1)
        self.assertEqual(common['zh']['cautious']['vs_combined']['assigned'], 1)
        with self.assertRaises(ValueError):
            bench.evaluate(rows * 2)
        self.assertIsNone(bench.evaluate([])['policies']['cautious']['vs_full']['exact_p'])
