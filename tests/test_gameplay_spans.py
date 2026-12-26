"""Synthetic bilingual minimal pairs. No descriptions or external data required."""
import unittest

from research.scripts.gameplay_spans import CODES, extract


class GameplaySpansTests(unittest.TestCase):
    def check_hits(self, lang, text, *expected):
        hits = extract(text, lang)
        self.assertEqual([(code, text[a:b]) for code, a, b in hits], list(expected))
        self.assertEqual(len(hits), len({code for code, _, _ in hits}))
        last = 0
        for code, start, end in hits:
            self.assertIn(code, CODES)
            self.assertTrue(last <= start < end <= len(text))
            last = end

    def test_en_pairs(self):
        for code, yes, no in (
            ('B', 'Choose a class', 'Choose a class of vehicles'),
            ('B', 'Allocate skill points', 'Collect skill points'),
            ('B', 'Pick a talent tree', 'Inspect a talent tree'),
            ('L', 'Level up your hero', 'Level up your ship'),
            ('L', 'Earn XP', 'Earn money'),
            ('P', 'Recruit companions', 'Recruit soldiers'),
            ('P', 'Manage a party of heroes', 'Manage a party of players'),
            ('Q', 'Take on side quests', 'Take on quests'),
            ('Q', 'Choices affect relationships', 'Choices affect scores'),
            ('E', 'Learn new skills', 'Read about skills'),
            ('E', 'Equip your hero with a sword', 'Find a sword'),
            ('E', 'Upgrade weapons', 'Upgrade weapons on your ship'),
        ):
            with self.subTest(yes=yes, no=no):
                self.check_hits('en', yes, (code, yes))
                self.check_hits('en', no)

    def test_zh_pairs(self):
        for code, yes, no in (
            ('B', '选择职业', '选择职业生涯'),
            ('B', '分配属性点', '获得属性点'),
            ('B', '搭配战斗流派', '介绍战斗流派'),
            ('L', '培养角色', '培养士兵'),
            ('L', '获得经验值', '获得金币'),
            ('P', '招募同伴', '招募玩家'),
            ('P', '管理一支英雄小队', '管理一支军队'),
            ('Q', '推进主线任务', '推进任务'),
            ('Q', '选择将改变剧情', '选择将改变颜色'),
            ('E', '解锁新的能力', '展示新的能力'),
            ('E', '为英雄配备武器', '找到武器'),
            ('E', '升级装备', '升级装备工厂'),
        ):
            with self.subTest(yes=yes, no=no):
                self.check_hits('zh', yes, (code, yes))
                self.check_hits('zh', no)

    def test_original_indices_and_deduplication(self):
        prefix = '🪄İß e\u0301 [url]Gain XP[/url]\r\n'
        first = 'ＧＡＩＮ　 ＸＰ'
        text = prefix + first + '! Gain XP, then learn skills.'
        self.assertEqual(extract(text, 'en'), [
            ('L', len(prefix), len(prefix + first)),
            ('E', text.index('learn'), len(text) - 1),
        ])
        self.check_hits('zh', '🧙先招募伙伴，分配技能点、升级角色、完成支线任务，学习技能并招募同伴。',
                        ('P', '招募伙伴'), ('B', '分配技能点'), ('L', '升级角色'),
                        ('Q', '完成支线任务'), ('E', '学习技能'))

    def test_negation_subject_and_scope(self):
        self.check_hits('en', "Choose your class but don't recruit companions or gain XP. "
                        "Enemies upgrade weapons, while you can accept story missions.",
                        ('B', 'Choose your class'), ('Q', 'accept story missions'))
        self.check_hits('zh', '无法升级角色、招募同伴，但能学习技能。敌人可以选择职业，玩家可以接取支线任务。',
                        ('E', '学习技能'), ('Q', '接取支线任务'))
        self.check_hits('en', 'NPCs gain XP. Defeat enemies to gain experience.', ('L', 'gain experience'))
        self.check_hits('zh', 'NPC升级角色。击败敌人获得经验值。', ('L', '获得经验值'))

    def test_references_and_non_player_objects(self):
        self.check_hits('en', '“Recruit companions.” [Gain XP](https://example.invalid) '
                        'A mod editor lets you choose a class. Fire guns. Upgrade your base.')
        self.check_hits('zh', '“选择职业”。[url=x]接取支线任务[/url]。制作工具让你招募同伴。'
                        'https://example.invalid/升级装备。升级坦克的武器。开枪射击。')
        self.check_hits('en', 'Upgrade your hero’s weapons.', ('E', 'Upgrade your hero’s weapons'))
        self.check_hits('zh', '升级角色的装备。', ('E', '升级角色的装备'))

    def test_surrounding_link_text_and_mixed_actions(self):
        self.check_hits('zh', 'https://example.invalid/?q=招募同伴，接取主线任务。', ('Q', '接取主线任务'))
        self.check_hits('en', 'Choose a class, level up your hero, recruit companions, '
                        'take on side quests and unlock abilities.', ('B', 'Choose a class'),
                        ('L', 'level up your hero'), ('P', 'recruit companions'),
                        ('Q', 'take on side quests'), ('E', 'unlock abilities'))

    def test_contract(self):
        self.assertEqual(CODES, ('B', 'L', 'P', 'Q', 'E'))
        for text, lang in ((None, 'en'), ({'zh': ''}, 'zh'), ('', 'fr'), ('', [])):
            with self.assertRaises(ValueError):
                extract(text, lang)
        for text, lang in (('', 'en'), ('RPG', 'en'), ('角色扮演', 'zh'),
                           ('学习技能', 'en'), ('Gain XP', 'zh')):
            self.assertEqual(extract(text, lang), [])


if __name__ == '__main__':
    unittest.main()
