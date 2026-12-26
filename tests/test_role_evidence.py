"""Synthetic sentences only. No library, classification or network fixtures."""
import unittest

from research.scripts.role_evidence import CODES, cues, strip_mentions


class RoleEvidenceTests(unittest.TestCase):
    def test_contract(self):
        self.assertEqual(CODES, {'explicit', 'hybrid', 'quest', 'party', 'build', 'growth', 'choice'})
        self.assertEqual(cues('', 'en'), [])
        self.assertEqual(cues('解锁技能，升级角色，选择职业，解锁更多技能。', 'zh'), ['build', 'growth'])
        with self.assertRaises(ValueError):
            cues('RPG', 'other')
        with self.assertRaises(ValueError):
            cues(None, 'en')

    def test_genre_spellings_and_mask_offsets(self):
        for label in (
            'RPG', 'RPGs', 'J-RPG', 'aRPG', 'MMORPG', 'MMO-RPG', 'SRPG', 'CRPG', 'TTRPG',
            'ＲＰＧ', 'Ｒ.Ｐ.Ｇ', 'R P G', 'roleplay', 'roleplaying', 'Role-playing games',
            'ROLE PLAYING GAME', 'Role‑Playing', '角色扮演', '角色扮演游戏', '角色扮演類遊戲',
        ):
            with self.subTest(label=label):
                source = f'【{label}】选择职业，组建队伍。①'
                self.assertEqual(cues(source, 'zh'), ['build', 'explicit', 'party'])
                masked = strip_mentions(source)
                self.assertEqual(masked, f'【{" " * len(label)}】选择职业，组建队伍。①')
                self.assertEqual(cues(masked, 'zh'), ['build', 'party'])
                self.assertEqual(strip_mentions(masked), masked)

    def test_mask_keeps_actions_and_does_not_join_fragments(self):
        source = 'A role-playing game (JRPG). Choose a class and recruit companions. 升RPG级。'
        masked = strip_mentions(source)
        self.assertEqual(len(source), len(masked))
        self.assertEqual(cues(source, 'en'), ['build', 'explicit', 'party'])
        self.assertEqual(cues(masked, 'en'), ['build', 'party'])
        self.assertIn('升   级。', masked)
        self.assertEqual(cues(masked, 'zh'), [])
        untouched = 'A roleplayer joins a party game. WarpGate. 扮演角色并选择路线。'
        self.assertEqual(strip_mentions(untouched), untouched)
        self.assertEqual(cues(untouched, 'en'), [])
        self.assertEqual(cues(untouched, 'zh'), [])

    def test_explicit_and_hybrid(self):
        for lang, text, expected in (
            ('en', 'A tactical RPG with 100+ side quests.', ['explicit', 'quest']),
            ('en', 'An action RPG with branching stories.', ['explicit', 'quest']),
            ('zh', '一款动作角色扮演游戏。', ['explicit']),
            ('en', 'A platformer with RPG elements.', ['hybrid']),
            ('en', 'An RPG / shooter hybrid.', ['hybrid']),
            ('en', 'A puzzle game with role-playing mechanics.', ['hybrid']),
            ('zh', '将角色扮演与策略相结合。', ['hybrid']),
            ('zh', '带有RPG元素，解锁技能。', ['growth', 'hybrid']),
            ('zh', '射击 + 角色扮演，招募伙伴。', ['hybrid', 'party']),
        ):
            with self.subTest(text=text):
                self.assertEqual(cues(text, lang), expected)
                self.assertEqual(cues(strip_mentions(text), lang),
                                 [code for code in expected if code not in {'explicit', 'hybrid'}])

    def test_non_claims(self):
        for text in (
            'Made with RPG Maker.', 'A tutorial for RPGMaker.', 'An RPG engine.',
            'Not an RPG.', 'A non-RPG.', 'This has no RPG elements.', 'Like a classic JRPG.',
            'Inspired by tabletop role-playing games.', 'RPG-like combat.', 'For RPG fans.',
            'Use a rocket launcher or an RPG launcher.', 'Role-play as a baker.',
            '用RPG制作大师开发。', '使用RPG Maker打造。', '不是角色扮演游戏。', '没有RPG要素。', '类似传统RPG。',
            '向经典角色扮演游戏致敬。', '像RPG一样。', '受角色扮演游戏启发。',
        ):
            with self.subTest(text=text):
                self.assertEqual(cues(text, 'en'), [])
                self.assertEqual(cues(text, 'zh'), [])

    def test_actions_are_separate(self):
        for code, english, chinese in (
            ('quest', 'Accept quests and complete side quests.', '接取任务，完成支线任务。'),
            ('party', 'Assemble your party and recruit companions.', '招募同伴，组建自己的冒险小队。'),
            ('build', 'Pick your class and allocate stat points.', '选择职业，分配属性点。'),
            ('growth', 'Level up and unlock new skills.', '获得经验值，升级角色并解锁新技能。'),
            ('choice', 'Your choices shape the story.', '你的抉择将改变故事走向。'),
            ('choice', 'Decisions have lasting consequences.', '选择会带来不同的结局。'),
        ):
            with self.subTest(code=code):
                self.assertEqual(cues(english, 'en'), [code])
                self.assertEqual(cues(chinese, 'zh'), [code])

    def test_false_friends_and_negation_scope(self):
        self.assertEqual(cues('No quests or classes, but you can level up.', 'en'), ['growth'])
        self.assertEqual(cues('无法选择职业，但是可以升级角色。', 'zh'), ['growth'])
        self.assertEqual(cues('Choose a car, build a base and join a party game.', 'en'), [])
        self.assertEqual(cues('Enemies level up as you progress.', 'en'), [])
        self.assertEqual(cues('击败敌人获得经验值。', 'zh'), ['growth'])
        self.assertEqual(cues('选择职业球队，与好友组队。升级武器并解锁车辆。', 'zh'), [])
        self.assertEqual(cues('Choose a path. Multiple endings. On a quest to survive.', 'en'), [])
        self.assertEqual(cues('作出选择。多种结局。扮演主角展开冒险。', 'zh'), [])


if __name__ == '__main__':
    unittest.main()
