"""Counterfactual checks for deciding what a player can choose."""
import unittest
from unittest.mock import patch

from research.scripts import character_choices as choices


def parse(s, lang='en', n=900):
    return choices.extract(choices.prior.spans.mask_quoted(s).translate(choices._FOLD), lang, n)


class Actions(unittest.TestCase):
    def test_actor_survives_conjunction(self):
        for lang, negative, positive in (
            ('en', 'The AI can recruit companions, then choose a class.',
             'The AI recruits companions, then you choose a class.'),
            ('zh', '敌人升级武器，随后选择职业。', '敌人升级武器，随后你选择职业。'),
            ('zh', 'AI选择天赋。', '玩家选择天赋。'),
            ('en', 'The boss will allocate stat points.', 'Players can allocate stat points.'),
        ):
            with self.subTest(negative=negative):
                self.assertFalse(parse(negative, lang)['hits'])
                self.assertEqual(parse(negative, lang)['rejected'][0]['reason'], 'non_player')
                self.assertEqual(parse(positive, lang)['hits'][0]['actor'], 'player')

    def test_short_window_must_not_complete_partial_target(self):
        for lang, stem, suffix in [('en', 'Choose a class', ' of weapons.'), ('zh', '选择职业', '生涯。')]:
            text = stem.rjust(900) + suffix
            short = parse(text, lang)
            self.assertFalse(short['hits'])
            self.assertEqual(short['rejected'][0]['reason'], 'boundary')
            self.assertEqual(parse(text, lang, 3600)['rejected'][0]['reason'], 'object')
            self.assertTrue(parse(stem, lang)['hits'])

    def test_distinguish_role_from_team_equipment_or_identity(self):
        for text in ('Choose a class of weapons.', 'Choose a class of vehicles.',
                     'Play as a rogue.', 'Build a deck and mix talents.',
                     'Pick a hero for your squad.', 'Each member has a skill tree.',
                     'Never choose a class, then allocate skill points.',
                     'A tutorial on how to select a class.', '“Choose your class.”',
                     '[Allocate stat points](https://example.invalid)'):
            self.assertFalse(parse(text)['hits'], text)
        for text in ('选择职业联赛', '升级并选择武器。', '切换职业赛车。', '挑选一名英雄加入小队。',
                     '组建小队，组合卡牌。', '角色可以获得经验，自动升级。', '每位猎人都有技能树。',
                     '不能选择职业，随后分配属性点。', '《选择职业》', '武器可选择天赋。'):
            self.assertFalse(parse(text, 'zh')['hits'], text)

    def test_offsets_survive_unicode_and_inverse_order(self):
        for text, lang, action, target, kind in (
            ('🧭 角色有多种職業供你自由選擇。', 'zh', '選擇', '職業', 'class'),
            ('[quote]旧作[/quote] 玩家决定角色成长路线。', 'zh', '决定', '成长路线', 'branch'),
            ('Three classes to choose from.', 'en', 'choose from', 'classes', 'class'),
            ('You can create your own character build.', 'en', 'create', 'character build', 'build'),
            ('Choose a path through the skill tree.', 'en', 'Choose', 'skill tree', 'branch'),
            ('Give chase. Distribute your points across attributes.', 'en', 'Distribute', 'attributes', 'points'),
        ):
            with self.subTest(text=text):
                item, = parse(text, lang)['hits']
                self.assertEqual(item['kind'], kind)
                self.assertEqual(text[slice(*item['action'])], action)
                self.assertEqual(text[slice(*item['target'])], target)

    def test_inputs_are_isolated(self):
        entry = dict(en='Choose your class. Search for a hidden passage under the palace.',
                     zh='你来到了这座神秘的古城，探索地下的秘密通道，搜集隐藏的物品，最终找到回家的道路。')
        with patch.object(choices.prior.runtime, 'load_components', side_effect=AssertionError):
            result = choices.analyze(entry)
        self.assertIsNone(result['suggestion'])
        self.assertIsNone(result['channels']['en']['semantic'])
        self.assertNotIn('palace', str(result))
        self.assertTrue(result['channels']['en']['prefix']['hits'])
        self.assertFalse(result['channels']['zh']['prefix']['hits'])
        with self.assertRaises(ValueError):
            choices.analyze(dict(entry, appid=1))

    def test_fallback_has_no_verified_role(self):
        entry = dict(en='Explore the ruins of a remote palace. Enemies fight, then combine skills.',
                     zh='你来到了遥远的城市，在古老的宫殿里发现许多文物。调查遗迹，寻找王朝消亡的线索。')
        record = choices.analyze(entry)['channels']['en']
        self.assertTrue(record['guarded_union'])
        self.assertTrue(record['unchecked_baseline'])
        self.assertFalse(record['review']['checks'])
        self.assertFalse(record['prefix']['hits'])

    def test_prototypes_are_never_action_evidence(self):
        class Vector:
            def __init__(self, word):
                self.positive = 'class' in word.lower()

            def __matmul__(self, other):
                return .9 if self.positive == other.positive else .6

        rank = choices.semantic_ranker(Vector)
        text = 'The class has not been revealed yet.'
        self.assertTrue(rank(text, 'en')['candidate'])
        self.assertFalse(parse(text)['hits'])
        self.assertIsNone(rank('Explore mountains.', 'en'))
