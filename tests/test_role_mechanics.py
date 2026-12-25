"""Synthetic masked prose. No model, game data or network required."""
import unittest

from research.scripts.role_mechanics import CODES, extract


PAIRS = (
    ('character_growth', 'Level up your hero.', '提升你的角色等级。'),
    ('point_allocation', "Allocate your hero's skill points.", '自由分配属性点。'),
    ('quest_progress', 'Complete optional side quests.', '完成支线任务。'),
    ('companion_recruitment', 'Recruit new companions.', '招募新的同伴。'),
    ('story_choice', 'Your choices change the story.', '你的抉择会改变剧情。'),
    ('equipment_upgrade', "Upgrade your hero's weapons.", '升级英雄的武器。'),
    ('vehicle_upgrade', 'Upgrade your spaceship.', '改装你的飞船。'),
    ('facility_upgrade', 'Expand your factory.', '扩建你的工厂。'),
    ('unit_growth', 'Train your soldiers.', '训练你的士兵。'),
    ('social_deduction', 'Vote out the impostor.', '投票淘汰内鬼。'),
)


def observe(en='', zh=''):
    return extract({'en': en, 'zh': zh})


class RoleMechanicsTests(unittest.TestCase):
    def test_matched_pairs_and_collapsing_translations(self):
        self.assertEqual(CODES, tuple(k for k, _, _ in PAIRS))
        self.assertEqual(len(CODES), len(set(CODES)))
        for key, en, zh in PAIRS:
            with self.subTest(key=key):
                self.assertEqual(observe(en=en), [key])
                self.assertEqual(observe(zh=zh), [key])
                self.assertEqual(observe(en.upper() * 2, zh * 2), [key])
        self.assertEqual(observe(' '.join(t[1] for t in PAIRS), ''.join(t[2] for t in PAIRS)), sorted(CODES))

    def test_negation_and_nonplayer_subjects(self):
        for key, en, zh in PAIRS:
            with self.subTest(key=key):
                for prefix in ('NPCs may ', 'Enemies can ', 'You cannot ', 'Never ', 'In the movie, '):
                    self.assertEqual(observe(en=prefix + en), [])
                for prefix in ('NPC 也能', '非玩家角色会', '敌方可以', '你无法', '你不', '电影中'):
                    self.assertEqual(observe(zh=prefix + zh), [])
        self.assertEqual(observe('Upgrade your car while NPCs expand the factory.',
                                 '改装汽车，敌方会训练士兵。'), ['vehicle_upgrade'])
        self.assertEqual(observe('You cannot upgrade vehicles but you can spend talent points.',
                                 '不能改装赛车，但可以分配技能点。'), ['point_allocation'])
        self.assertEqual(observe('Defeat enemies and upgrade your sword.', '击败敌人后强化武器。'),
                         ['equipment_upgrade'])

    def test_action_object_contrasts(self):
        for en, zh in (
            ('Play as a hero. Hidden roles. New companions.', '扮演英雄。隐藏身份。新的伙伴。'),
            ('Gain XP. Earn skill points. Level up.', '获得经验值。获得技能点。等级提升。'),
            ('Complete the tutorial. Count the quests.', '完成教程。查看支线任务。'),
            ('Your decisions affect the interface.', '你的选择会改变界面。'),
            ('Find clues and vote for a leader.', '寻找线索并投票选出队长。'),
            ('Discover your hidden role.', '发现自己的真实身份。'),
            ('Upgrade your character model.', '升级角色模型。'),
            ('Improve your base stats. Upgrade unit tests.', '提升基础属性。升级单位测试。'),
            ('Upgrade your account.', '升级你的账号。'),
        ):
            with self.subTest(en=en):
                self.assertEqual(observe(en, zh), [])
        self.assertEqual(observe('Your hero gains experience. Discover other players’ hidden roles.',
                                 '英雄获得经验。推断其他玩家的真实身份。'),
                         ['character_growth', 'social_deduction'])
        self.assertEqual(observe('Upgrade weapons.', '角色升级武器。'), ['equipment_upgrade'])

    def test_shooting_an_enemy_keeps_the_players_next_action(self):
        self.assertEqual(observe(zh='射击敌人并培养角色。'), ['character_growth'])
        self.assertEqual(observe(zh='射杀敌人升级武器。'), ['equipment_upgrade'])

    def test_contract(self):
        for invalid in (None, '', {}, {'en': ''}, {'en': '', 'zh': None}, {'en': '', 'zh': '', 'label': 1}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                extract(invalid)
        self.assertEqual(observe(), [])
        self.assertEqual(observe('skill ' * 150, '人物' * 450), [])


if __name__ == '__main__':
    unittest.main()
