"""Synthetic action and counterexample pairs, independent of any game library."""
from unittest import TestCase

from research.scripts.play_evidence import CUES, cues


class PlayEvidenceTests(TestCase):
    def test_actions_in_each_language(self):
        examples = {
            'play_ball': ('Pass the ball and score goals.', '带球过人，传球或射门。'),
            'drive_race': ('Take the wheel on the racing circuit.', '驾驶赛车，在赛道上超车。'),
            'manage_team': ('Coach your own football team.', '执教一支职业球队。'),
            'recruit': ('Negotiate transfers and sign new players.', '招募球员，签下明星车手。'),
            'budget': ('Balance your club’s transfer budget.', '管理球队的转会预算。'),
            'melee': ('Swing your sword and parry enemy attacks.', '挥剑，格挡敌人的攻击。'),
            'traverse': ('Jump between platforms and sneak past guards.', '在平台之间跳跃，再潜行绕过守卫。'),
            'aim': ('Aim your rifle at enemies.', '手动瞄准目标。'),
            'fire': ('Shoot enemies with your pistol.', '向敌人开火。'),
            'barrage': ('Dodge waves of enemy bullets.', '闪避敌人密集的弹幕。'),
            'build': ('Choose a class and invest skill points.', '选择初始职业并分配技能点。'),
            'quest_choice': ('Your choices affect quest outcomes.', '你的选择将影响任务结局。'),
            'grow': ('Level up your hero.', '战斗后提升角色等级。'),
        }
        self.assertEqual(tuple(examples), CUES)
        for lang, sentences in zip(('en', 'zh'), zip(*examples.values())):
            for key, text in zip(examples, sentences):
                with self.subTest(lang=lang, key=key):
                    self.assertEqual(cues(text, lang), [key])
            reverse = '\n'.join(reversed(sentences))
            self.assertEqual(cues(reverse + '\n' + reverse, lang), list(CUES))

    def test_subject_is_distinct_from_target(self):
        self.assertEqual(cues('Enemies aim and fire. NPCs dodge waves of bullets.', 'en'), [])
        self.assertEqual(cues('敌人会挥剑，瞄准并开火。NPC负责管理车队、招募车手。', 'zh'), [])
        self.assertEqual(cues('Aim at enemies and fire while bots jump over gaps.', 'en'), ['aim', 'fire'])
        self.assertEqual(cues('敌人射门，而你管理球队。瞄准敌人并开火。', 'zh'), ['manage_team', 'aim', 'fire'])

    def test_scope_and_incidental_actions(self):
        self.assertEqual(cues('You don’t manage a team, but you shoot hoops. '
                              'In an optional mini-game, aim and fire. Watch drivers race against rivals. '
                              'You cannot allocate skill points; you can swing your sword.', 'en'),
                         ['play_ball', 'melee'])
        self.assertEqual(cues('无需驾驶赛车，而是经营车队。仅在小游戏中射门。预告片中挥剑。'
                              '不能瞄准或开火；你仍可在平台间跳跃。', 'zh'), ['manage_team', 'traverse'])

    def test_topics_and_gear_do_not_establish_actions(self):
        self.assertEqual(cues('Football manager. Race cars and a transfer market. Drift racing. A melee combat game. '
                              'Sniper, guns, bullet hell. Skill trees, quests and loot. Upgrade your gear. '
                              'Drive a delivery truck. Build your base. Aim to win.', 'en'), [])
        self.assertEqual(cues('篮球经理，球队管理，赛车竞速。射门动画、开火音效、瞄准系统、弹幕射击游戏。'
                              '近战武器、技能树、职业、任务、升级和掉落。升级装备，驾驶卡车运送货物。', 'zh'), [])
        self.assertEqual(cues('Level up your hero and collect loot.', 'en'), ['grow'])
        self.assertEqual(cues('培养英雄，获取装备。', 'zh'), ['grow'])
        self.assertEqual(cues('Aim and shoot hoops.', 'en'), ['play_ball'])

    def test_active_skill_and_class_builds(self):
        for en, zh in (
            ('Craft unique skills.', '根据偏好量身定制技能。'),
            ('Customize your skills.', '自由搭配角色技能。'),
            ('Choose from three distinct classes.', '在三种职业中选择。'),
        ):
            with self.subTest(en=en, zh=zh):
                self.assertEqual(cues(en, 'en'), ['build'])
                self.assertEqual(cues(zh, 'zh'), ['build'])
        self.assertEqual(cues('Skill customization system. Unlock unique skills. Choose a classmate.', 'en'), [])
        self.assertEqual(cues('技能定制系统。自定义技能界面。解锁技能。选择职业球队。', 'zh'), [])

    def test_finances_are_distinct_from_coaching(self):
        self.assertEqual(cues("Manage your team's budget.", 'en'), ['budget'])
        self.assertEqual(cues('管理俱乐部财务。', 'zh'), ['budget'])
        self.assertEqual(cues('Manage your racing team and sign drivers.', 'en'), ['manage_team', 'recruit'])
        self.assertEqual(cues('经营赛车俱乐部，签下车手。', 'zh'), ['manage_team', 'recruit'])

    def test_language_and_validation(self):
        self.assertEqual(cues('射门！ ＡＩＭ  and  FIRE!', 'en'), ['aim', 'fire'])
        self.assertEqual(cues('射门！ ＡＩＭ  and  FIRE!', 'zh'), ['play_ball'])
        self.assertEqual(cues('', 'zh'), [])
        for text, lang in ((None, 'zh'), (['fire'], 'en'), ('', 'fr'), ('', None)):
            with self.subTest(text=text, lang=lang), self.assertRaises(ValueError):
                cues(text, lang)
