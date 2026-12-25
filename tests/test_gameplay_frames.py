"""Original contrast sentences for local predicate and argument boundaries."""
import unittest

from research.scripts.gameplay_frames import frames


def words(text, frame, *fields):
    return [text[slice(*frame[k])] if frame[k] else None for k in fields]


class GameplayFramesTests(unittest.TestCase):
    def test_world_changes_are_not_player_actions(self):
        for text, lang, expected in (
            ('你收集十枚金币后，关卡会自动解锁。', 'zh', ['你', '收集', '十枚金币', '关卡', '解锁', None]),
            ('当玩家击败对手时，城门立即打开。', 'zh', ['玩家', '击败', '对手', '城门', '打开', None]),
            ('When you finish a quest, the door automatically unlocks.', 'en',
             ['you', 'finish', 'a quest', 'the door', 'unlocks', None]),
            ('Your health increases after you eat fruit.', 'en',
             ['you', 'eat', 'fruit', 'Your health', 'increases', None]),
        ):
            with self.subTest(text=text):
                item, = frames(text, lang)
                self.assertEqual((item['kind'], item['actor'], item['target_actor']), ('R', 'player', 'world'))
                self.assertEqual(words(text, item, 'actor_span', 'source', 'object', 'target_actor_span',
                                       'target', 'target_object'), expected)

    def test_player_receiving_something_is_not_a_world_subject(self):
        for text, lang, expected in (
            ('你击败对手之后，玩家获得奖励。', 'zh', ['击败', '对手', '玩家', '获得', '奖励']),
            ('收集钥匙后，你可以解锁地图。', 'zh', ['收集', '钥匙', '你', '解锁', '地图']),
            ('If you eat a berry, you gain health.', 'en', ['eat', 'a berry', 'you', 'gain', 'health']),
            ('You complete a trial, allowing you to enter the palace.', 'en',
             ['complete', 'a trial', 'you', 'enter', 'the palace']),
        ):
            with self.subTest(text=text):
                item, = frames(text, lang)
                self.assertEqual((item['kind'], item['target_actor']), ('R', 'player'))
                self.assertEqual(words(text, item, 'source', 'object', 'target_actor_span',
                                       'target', 'target_object'), expected)

    def test_goals_keep_direction_even_if_the_goal_is_mentioned_first(self):
        for text, lang, expected in (
            ('为了阻挡敌人，你建造炮塔。', 'zh', ['建造', '炮塔', '阻挡', '敌人']),
            ('你通过采集资源来修复城堡。', 'zh', ['采集', '资源', '修复', '城堡']),
            ('To guard the tower, train archers.', 'en', ['train', 'archers', 'guard', 'the tower']),
            ('Repair the castle by gathering wood.', 'en', ['gathering', 'wood', 'Repair', 'the castle']),
            ('By forging a blade, you defeat a monster.', 'en', ['forging', 'a blade', 'defeat', 'a monster']),
            ('Collect wood to craft arrows.', 'en', ['Collect', 'wood', 'craft', 'arrows']),
        ):
            with self.subTest(text=text):
                item, = frames(text, lang)
                self.assertEqual(item['kind'], 'G')
                self.assertEqual(words(text, item, 'source', 'object', 'target', 'target_object'), expected)
                self.assertLess(*item['connector'])

    def test_nearest_coordinated_action_inherits_the_player(self):
        for text, lang, expected in (
            ('你种植作物并训练骑兵来抵御进攻。', 'zh', ['你', '训练', '骑兵', '抵御']),
            ('You trade loot and hire knights to defend your base.', 'en', ['You', 'hire', 'knights', 'defend']),
        ):
            item, = frames(text, lang)
            self.assertEqual(words(text, item, 'actor_span', 'source', 'object', 'target'), expected)
            self.assertEqual(item['actor'], 'player')

    def test_abstain_when_negated_uncertain_or_no_player(self):
        for lang, snippets in {
            'zh': [
                '敌人击败玩家后，城门自动打开。', '你击败敌人后，城门不会打开。',
                '你被击败后，关卡会重置。', '你收集金币，然后进入洞穴。', '你收集金币后，关卡会解锁吗？',
                '你收集金币后，关卡可能解锁。', '你建造城堡，敌人发动攻击来摧毁城堡。',
                '宣传片中你收集金币来提升分数。',
            ],
            'en': [
                'When the boss destroys a tower, you receive a prize.',
                'After you finish the race, the door will not open.',
                'If you solve it, the door might unlock.', 'You explore islands and fight monsters.',
                'Watch a trailer to unlock a skill.', 'Monsters hunt you to gain strength.',
                'Collect wood after you draw a card.', 'You are attacked to protect the city.',
            ],
        }.items():
            for text in snippets:
                with self.subTest(text=text):
                    self.assertEqual(frames(text, lang), [])

    def test_first_cue_and_global_codepoint_positions(self):
        text = '🐉。采矿来建造基地，从而获得奖励。击败魔王即可进入大门。'
        first, second = frames(text, 'zh')
        self.assertEqual(words(text, first, 'source', 'target', 'connector'), ['采矿', '建造', '来'])
        self.assertEqual(words(text, second, 'source', 'target', 'connector'), ['击败', '进入', '即可'])
        self.assertEqual(first['actor'], 'implied_player')
        self.assertIsNone(first['actor_span'])

    def test_bad_input(self):
        for text, lang in ((None, 'en'), (' ', 'en'), ('一句话', 'fr'), ('a' * 361, 'zh')):
            with self.assertRaises(ValueError):
                frames(text, lang)
