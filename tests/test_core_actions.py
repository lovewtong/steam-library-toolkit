"""Anonymous synthetic pairs only. No library, model, or network fixtures."""
import unittest

from research.scripts.core_actions import CODES, actions, player_clauses


class CoreActionsTests(unittest.TestCase):
    def test_contract(self):
        self.assertEqual(CODES, ('identity', 'specialize', 'consequence', 'command', 'reflex', 'manage'))
        self.assertEqual(actions('', 'zh'), [])
        for text, lang in ((None, 'zh'), ({'text': 'Choose a class'}, 'en'), (b'abc', 'en'),
                           ('Choose a class', 'fr'), ('', ['en']), ('', None)):
            with self.subTest(lang=lang), self.assertRaises(ValueError):
                actions(text, lang)
        self.assertEqual(actions('Choose a class.', 'zh'), [])
        self.assertEqual(actions('选择职业。', 'en'), [])

    def test_matched_pairs(self):
        for lang, code, claim, control in (
            ('en', 'identity', 'Play as a detective.', 'Play as a team.'),
            ('en', 'identity', 'Create your own character.', 'Create your own map.'),
            ('zh', 'identity', '你将扮演一位侦探。', '你将跟随一位侦探。'),
            ('zh', 'identity', '创建自己的角色。', '创建自己的地图。'),
            ('en', 'specialize', "Choose your character's class.", 'Choose a class of vehicle.'),
            ('en', 'specialize', 'Allocate skill points.', 'Earn skill points.'),
            ('zh', 'specialize', '选择初始职业。', '选择职业球队。'),
            ('zh', 'specialize', '组合不同的技能。', '解锁不同的技能。'),
            ('en', 'consequence', 'Your choices shape the story.', 'Your choices shape the interface.'),
            ('zh', 'consequence', '你的抉择将改变命运。', '你的抉择将改变颜色。'),
            ('en', 'command', 'Command your units.', 'Inspect your units.'),
            ('zh', 'command', '部署作战单位。', '查看作战单位。'),
            ('en', 'reflex', 'Dodge enemy attacks.', 'Study enemy attacks.'),
            ('zh', 'reflex', '闪避敌人的攻击。', '分析敌人的攻击。'),
            ('en', 'manage', 'Manage limited resources.', 'Collect limited resources.'),
            ('zh', 'manage', '经营一家商店。', '参观一家商店。'),
        ):
            with self.subTest(claim=claim):
                self.assertEqual(actions(claim, lang), [code])
                self.assertEqual(actions(control, lang), [])

    def test_subject_and_context(self):
        for lang, claim, prefixes in (
            ('en', 'choose a class and command units', ['Enemies can ', 'NPCs ', 'You cannot ', 'In the movie, you ']),
            ('en', 'dodge attacks and manage resources', ['Opponents can ', "You don't ", 'The actors ']),
            ('zh', '选择职业并指挥部队', ['我不', '你不再', '敌人可以', '怪物也会', '你无法', '在电影中，角色将']),
            ('zh', '闪避攻击并管理资源', ['对手能', '你无需', '演员会']),
        ):
            for prefix in prefixes:
                with self.subTest(prefix=prefix, claim=claim):
                    self.assertTrue(actions(claim, lang))
                    self.assertEqual(actions(prefix + claim, lang), [])
        self.assertEqual(actions('Enemies can choose a class, but you can run a farm.', 'en'), ['manage'])
        self.assertEqual(actions('不能管理资源，但可以部署部队。', 'zh'), ['command'])
        self.assertEqual(actions('Shoot enemies and assign attribute points.', 'en'), ['reflex', 'specialize'])
        self.assertEqual(actions('射击敌人并分配属性点。', 'zh'), ['reflex', 'specialize'])

    def test_other_subjects_do_not_pass_legacy_rules(self):
        for lang, text in (('en', 'NPCs can earn XP. NPCs can finish side quests.'),
                           ('en', 'Enemies may learn skills. Opponents recruit companions.'),
                           ('zh', '非玩家角色会赚取经验。怪物也能解决支线任务。')):
            with self.subTest(text=text):
                self.assertEqual(list(player_clauses(text, lang)), [])
        self.assertEqual(list(player_clauses('Shoot enemies and earn XP.', 'en')),
                         ['shoot enemies and earn xp'])
        self.assertEqual(list(player_clauses('击败敌人获得经验值。', 'zh')), ['击败敌人获得经验值'])

    def test_mixed_actions_stay_distinct(self):
        en = ('Take on the role of a scout. PICK your class, spend talent points, lead an army, '
              'parry blows and manage supplies. Your decisions have lasting consequences.')
        zh = '化身一名侦察兵。选择职业，分配属性点，率领一支军队，格挡攻击并管理物资。选择带来不同结局。'
        self.assertEqual(actions(en, 'en'), sorted(CODES))
        self.assertEqual(actions(zh, 'zh'), sorted(CODES))


if __name__ == '__main__':
    unittest.main()
