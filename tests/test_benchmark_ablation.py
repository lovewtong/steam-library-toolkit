"""Controlled evidence removal, tag order and prior protection."""
from copy import deepcopy
import unittest

from research.scripts import benchmark_ablation as b


A, P, N, S = b.actions.A, b.actions.P, b.actions.N, b.actions.S


def predict(tags, text='', zh='', genre='Action', roles=None, hits=None):
    evidence = b.actions.signals(text, '', zh, '')
    return b.decide([genre], tags, hits or [], roles or [], evidence)


class AblationTests(unittest.TestCase):
    def test_removals_rerun_decisions_on_the_remaining_evidence(self):
        tags = [1664, 3799, 19, 21, 492]
        # One action conflicts with a phrase. Removing one releases the other.
        d = predict(tags, 'Solve pixel puzzles.', '玩家可以亲自探索这款游戏的多线剧情。')
        c = d['choices']
        self.assertEqual((c['full'], c['without_action'], c['without_phrase']), (A, N, P))
        self.assertEqual((c['without_en'], c['without_zh']), (N, P))
        self.assertTrue(all(c[k] == A for k in ('guarded', 'first', 'majority', 'fallback_only')))
        # Duplicate information across locales means neither language alone is necessary.
        same = predict(tags, 'Solve pixel puzzles.', '欢迎来到这个世界，破解重重烧脑谜题。')['choices']
        self.assertEqual((same['full'], same['without_en'], same['without_zh']), (P, P, P))
        self.assertEqual(same['without_action'], A)

    def test_actions_survive_phrase_guard_and_rpg_is_protected_only_on_weak_evidence(self):
        tags = [3799, 1664, 19, 21, 492]
        phrase = predict(tags, 'A deduction game')['choices']
        self.assertEqual((phrase['full'], phrase['guarded'], phrase['fallback_only']), (P, A, P))
        priority = [1664, 3799, 19, 21, 492]
        self.assertEqual(predict(priority, 'A deduction game')['choices']['guarded'], P)
        rpg = predict(priority, 'A deduction game', genre='RPG')['choices']
        self.assertEqual((rpg['guard_only'], rpg['guarded'], rpg['full']), ('RPG', 'RPG', P))
        action = predict(tags, 'Solve pixel puzzles.', genre='RPG')['choices']
        self.assertEqual((action['guarded'], action['guard_only']), (P, P))
        extra = predict([1664, 3799, 1774, 19, 21], 'A deduction game')
        self.assertEqual((extra['choices']['guarded'], extra['reason']), (A, 'weak_phrase'))

    def test_fallback_requires_first_two_and_majority_of_distinct_recognized_tags(self):
        leading = [19, 1774, 1646, 1663, 492]
        d = predict(leading)
        self.assertEqual((d['reason'], d['matches'][0]['rank']), ('leading_majority', 2))
        self.assertEqual((d['choices']['guarded'], d['choices']['guard_only']), (S, A))
        self.assertEqual(predict(leading, genre='RPG')['choices']['guarded'], 'RPG')
        for tags in ([19, 21, 1774, 1646, 1663], [1774, 1646, 19, 21, 492],
                     [1646, 1774, 1663, 19, 21], [1774, 1663, 1646, 3799, 3814]):
            self.assertEqual(predict(tags)['choices']['guarded'], A)
        split = predict([1646, 1774, 1663, 19, 21])['choices']
        self.assertEqual((split['first'], split['majority']), (A, S))
        tie = predict([1774, 1646, 1663, 1625, 21])['choices']
        self.assertEqual((tie['first'], tie['majority']), (S, A))
        for bad in ([1774, 1646, 1774, 21, 492], [1774, 1646, 19, 21, 492, 1663]):
            with self.assertRaises(ValueError):
                predict(bad)

    def test_fallback_never_reopens_a_protected_or_unsupported_case(self):
        tags = [1774, 1663, 1646, 19, 21]
        for params in ({'text': 'Solve pixel puzzles.'},
                       {'roles': b.actions.roles.signals('Shooting is optional.')},
                       {'hits': b.core.descriptions.extract_hits('A visual novel', '')}):
            with self.subTest(params=params):
                c = predict(tags, **params)['choices']
                self.assertEqual(len({c[k] for k in ('first', 'majority', 'guarded', 'full')}), 1)
                self.assertEqual(c['full'], A)

    def test_scoring_counts_unrated_changes_and_misses_separately(self):
        row = dict(state='available', genres=['Action'], tags=[1774, 1663, 1646, 19, 21], roles=[],
                   hits=[], evidence=b.actions.signals(), secondary=[None, None])
        items = [dict(row, appid=i, labels=v) for i, v in enumerate(
            ([S, S], [A, A], [P, P], [A, S], [None, None]), 1)]
        items.append(dict(appid=6, state='no_english'))
        original = deepcopy(items)
        g = b.evaluate(items)
        self.assertEqual(items, original)
        self.assertEqual((g['selected'], g['available'], g['scored']), (6, 5, 3))
        delta = g['policies']['guarded']['vs_full']
        self.assertEqual([delta[k] for k in ('assigned', 'changed', 'improved', 'regressed',
                                              'different_miss', 'unscored')], [5, 3, 1, 1, 1, 2])
        with self.assertRaises(ValueError):
            b.evaluate(items * 2)
