"""Synthetic bilingual contrasts for player activities, independent of library data."""
from unittest import TestCase

from research.scripts.activity_signals import ACTIVITY_CODES, extract


class ActivitySignalTests(TestCase):
    def check_pair(self, en, zh, *codes):
        for lang, text in (('en', en), ('zh', zh)):
            with self.subTest(lang=lang, text=text):
                self.assertEqual(extract(text, lang), list(codes))

    def test_racing_requires_a_competitive_goal(self):
        self.check_pair('Race against your rivals.', '与对手同场竞速。', 'race_goal')
        self.check_pair('Cross the finish line first!', '率先冲过终点！', 'race_goal')
        self.check_pair('Beat your best lap time.', '刷新个人最佳圈速。', 'race_goal')
        self.check_pair('Fight for pole position.', '争夺杆位。', 'race_goal')
        self.check_pair('Drive race cars around the circuit. Drift and cross the finish line.',
                        '驾驶赛车在赛道上漂移，冲过终点线。')
        self.check_pair('Race against time to save the city.', '争分夺秒拯救城市。')

    def test_operating_and_competing_are_independent(self):
        self.check_pair('Drive a truck and deliver heavy cargo.', '驾驶卡车运送货物。', 'operate')
        self.check_pair('Drive a train on schedule.', '按照时刻表驾驶列车。', 'operate')
        self.check_pair('Run a garage and repair cars.', '开一家店，维修汽车。', 'operate')
        self.check_pair('Coach your own football team.', '执教自己的足球队。', 'operate')
        self.check_pair('Play football and score goals.', '踢足球，带球过人并射门。', 'sport_play')
        self.check_pair('Manage a club and shoot hoops.', '经营俱乐部，还要投篮。', 'operate', 'sport_play')
        self.check_pair('Repair your car and win street races.', '修理汽车，赢得街头竞速赛。', 'operate', 'race_goal')

    def test_growth_does_not_substitute_for_role_choices(self):
        self.check_pair('Level up and collect rare loot. Unlock new abilities.',
                        '打怪升级并收集战利品。解锁新技能。', 'growth_only')
        self.check_pair('Recruit companions and assemble a party.', '招募同伴，组建冒险队伍。', 'role_play')
        self.check_pair('Your choices shape quest outcomes.', '你的抉择会改变支线任务的结局。', 'role_play')
        self.check_pair('Play as a knight and undertake dangerous quests.',
                        '扮演一位骑士，完成支线任务。', 'role_play')
        self.check_pair('Choose your character class, earn XP and allocate skill points.',
                        '选择初始职业，获得经验值，再分配属性点。', 'growth_only', 'role_play')
        self.check_pair('Play as a courier and complete tasks. Unlock achievements.', '扮演快递员，完成任务，解锁成就。')

    def test_tactical_control(self):
        self.check_pair('Command your troops and position units.', '指挥部队，部署作战单位。', 'tactics')
        self.check_pair('Control strategic resources.', '争夺战略资源。', 'tactics')
        self.check_pair('Plan ambushes.', '布置伏击。', 'tactics')
        self.check_pair('Manage your money. Collect resources.', '管理资金，收集材料。')

    def test_scope_and_contrasts(self):
        self.check_pair('You manage a club, not play soccer.', '你经营俱乐部，不亲自射门。', 'operate')
        self.check_pair('You don’t play tennis, but you manage a team.', '你不打网球，而是管理球队。', 'operate')
        self.check_pair('Transport passengers instead of racing against opponents.',
                        '运送乘客，无需与对手竞速。', 'operate')
        self.check_pair('No need to command troops or deploy units. Never level up.',
                        '无需指挥部队或部署单位。不能升级角色。')
        self.check_pair('Play as a knight who cannot complete quests.', '扮演骑士，无法完成支线任务。')

    def test_optional_and_observed_activities(self):
        self.check_pair('In an optional mini-game, shoot hoops. Watch drivers win races.',
                        '在可选小游戏中投篮。观看车手参加拉力赛。')
        self.check_pair('In an optional mini-game, you can race against friends.',
                        '在可选小游戏中，你可以与好友竞速。')
        self.check_pair('Play soccer in a cutscene. Command units as a side activity.',
                        '射门仅限过场动画。指挥部队属于可选活动。')

    def test_other_actors_and_targets(self):
        self.check_pair('Enemies command troops and deploy units. NPCs score goals.',
                        '敌人指挥部队、部署单位。NPC负责射门。')
        self.check_pair('Bots play soccer while you manage the team.', '电脑射门，而你管理球队。', 'operate')
        self.check_pair('Race against opponents and collect loot.', '与对手竞速，收集战利品。', 'growth_only', 'race_goal')
        self.check_pair('Defeat enemies and gain XP.', '击败敌人并获得经验。', 'growth_only')

    def test_topics_and_cosmetics(self):
        self.check_pair('Race cars, race drivers, football manager, skill trees, classes, units and loot. Play soccer manager. Level up system.',
                        '赛车、足球经理、技能树、职业、军事单位、掉落。射门动画、投篮系统、升级装备教程。')

    def test_contract(self):
        self.assertEqual(ACTIVITY_CODES, ('growth_only', 'operate', 'race_goal', 'role_play', 'sport_play', 'tactics'))
        self.check_pair(('Deploy units. Dribble past defenders. Choose a class. Race against rivals. '
                         'Repair cars. Level up. ') * 2,
                        '部署单位。投篮。选择职业。与车手竞速。修理汽车。升级装备。' * 2, *ACTIVITY_CODES)
        mixed = 'ＳＣＯＲＥ   ＧＯＡＬＳ！部署部队。'
        self.assertEqual(extract(mixed, 'en'), ['sport_play'])
        self.assertEqual(extract(mixed, 'zh'), ['tactics'])
        self.check_pair('', '')
        for text, lang in ((None, 'en'), ([], 'zh'), ('', 'fr'), ('', None)):
            with self.subTest(text=text, lang=lang), self.assertRaises(ValueError):
                extract(text, lang)
