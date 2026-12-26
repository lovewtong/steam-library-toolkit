"""Synthetic scope contrasts. No game identifiers or reference panels."""
import unittest

from research.scripts import local_scope as scope


def span(source, words):
    start = source.index(words)
    return [start, start + len(words)]


def assess(text, action, outcome, lang='zh', kind='R'):
    return scope.judge(text, lang, [kind, span(text, action), span(text, outcome)])


class LocalScope(unittest.TestCase):
    def test_windows_retain_condition_and_character_offsets(self):
        for text, lang, local in (
            ('🧭。不能钓鱼，但你带回珍珠后，商店会开门，故事继续。', 'zh', '你带回珍珠后，商店会开门'),
            ('😃 Watch the tide. If you fix the pier, the store opens, the ship returns.', 'en',
             'If you fix the pier, the store opens'),
            ('你不能交易，并且你可以点火来驱散寒气。', 'zh', '你可以点火来驱散寒气'),
            ('You may not fight but you mine coal to heat the inn.', 'en', 'you mine coal to heat the inn'),
        ):
            with self.subTest(text=text):
                intervals = scope.windows(text, lang)
                self.assertIn(span(text, local), intervals)
                self.assertEqual(intervals, sorted(intervals))
                self.assertEqual(len(set(map(tuple, intervals))), len(intervals))
                self.assertTrue(all(0 <= i < j <= len(text) for i, j in intervals))
                self.assertFalse(any('。' in text[i:j] for i, j in intervals))

    def test_unrelated_denials_are_local_in_both_directions(self):
        for text, action, target, lang in (
            ('不能搭桥。你用火把来照明。不允许潜水。', '用', '照明', 'zh'),
            ('水位可能上涨，但你采矿来锻造护甲。', '采矿', '锻造', 'zh'),
            ('你栽种果树后，产量翻倍，敌人无法穿越树林。', '栽种', '翻倍', 'zh'),
            ('The map may disappear, but you build a sail to escape.', 'build', 'escape', 'en'),
            ('The tank empties after you turn the valve. You never fight.', 'turn', 'empties', 'en'),
            ('You save ore to build a boat, but the soundtrack was removed.', 'save', 'build', 'en'),
            ('Victory is unlikely. You forge blades to destroy shields.', 'forge', 'destroy', 'en'),
        ):
            with self.subTest(text=text):
                result = assess(text, action, target, lang)
                self.assertEqual(result['status'], 'allow')
                local = text[slice(*result['scope'])]
                self.assertIn(action, local)
                self.assertIn(target, local)

    def test_negated_predicate_and_negative_adjective_are_different(self):
        for sentence, expected in (
            ('刻下符号会造成不稳定的力场。', 'allow'),
            ('刻下符号不会造成不稳定的力场。', 'block'),
            ('不要刻下符号来造成风暴。', 'block'),
            ('不刻下符号就能造成风暴。', 'block'),
            ('刻下符号不会再造成风暴。', 'block'),
        ):
            with self.subTest(sentence=sentence):
                self.assertEqual(assess(sentence, '刻下', '造成')['status'], expected)
        for text in ('Hitting the bell cannot summon help.', 'Do not hit the bell to summon help.',
                     "If you hit the bell, it won’t summon help."):
            self.assertIn('negated', assess(text.lower(), 'hit', 'summon', 'en')['reasons'])

    def test_clipping_cannot_hide_global_qualifiers(self):
        for text, a, b, lang, reason in (
            ('你转动拉杆后，水位会下降吗？', '转动', '下降', 'zh', 'question'),
            ('你转动拉杆后，水位有几率下降。', '转动', '下降', 'zh', 'modal'),
            ('你转动拉杆后，水位会下降，除非暴雨来袭。', '转动', '下降', 'zh', 'exception'),
            ('若你没有护符，转动拉杆会触发陷阱。', '转动', '触发', 'zh', 'exception'),
            ('你转动拉杆，然后下降到地下。', '转动', '下降', 'zh', 'coordination'),
            ('If you repair the lift, the crates might drop.', 'repair', 'drop', 'en', 'modal'),
            ('Will the crates drop when you repair the lift?', 'repair', 'drop', 'en', 'question'),
            ('You gather salt to cure fish, but only if it is sunny.', 'gather', 'cure', 'en', 'exception'),
            ('The trailer says you gather salt to cure fish.', 'gather', 'cure', 'en', 'attribution'),
        ):
            with self.subTest(text=text):
                result = assess(text, a, b, lang)
                self.assertEqual(result['status'], 'uncertain')
                self.assertIn(reason, result['reasons'])

    def test_retractions_and_non_player_sources(self):
        for text, a, b, lang, reason in (
            ('闪避会恢复体力，但这一机制已经被删除。', '闪避', '恢复', 'zh', 'retracted'),
            ('闪避会恢复体力。这项规则已被取消。', '闪避', '恢复', 'zh', 'retracted'),
            ('敌人收集徽章来升级装备。', '收集', '升级', 'zh', 'non_player'),
            ('你搭好桥后，闸门会自动关闭。', '搭好', '自动', 'zh', 'non_predicate'),
            ('You are attacked to delay reinforcements.', 'attacked', 'delay', 'en', 'non_player'),
            ('The boss can collect taxes to upgrade armor.', 'collect', 'upgrade', 'en', 'non_player'),
            ('You harvest fruit to restore energy, but the effect was removed.',
             'harvest', 'restore', 'en', 'retracted'),
            ('You gather clay. A guard earns money.', 'gather', 'earns', 'en', 'cross_sentence'),
        ):
            with self.subTest(text=text):
                result = assess(text, a, b, lang)
                self.assertEqual(result['status'], 'block')
                self.assertIn(reason, result['reasons'])

    def test_reverse_goal_and_local_modifiers(self):
        result = assess('To climb the tower, you build a ladder.', 'build', 'climb', 'en', 'G')
        self.assertEqual(result['status'], 'allow')
        for text, a, b, lang, reason in (
            ('Tap the stone and collect a coin.', 'Tap', 'collect', 'en', 'coordination'),
            ('你被击败后，敌人获得徽章。', '击败', '获得', 'zh', 'non_player'),
            ('你按下按钮后，水位下降。除非水坝已关闭。', '按下', '下降', 'zh', 'exception'),
            ('You hammer iron to forge swords. However, this rule was removed.',
             'hammer', 'forge', 'en', 'retracted'),
            ('也许，你铸造工具来挖矿。', '铸造', '挖矿', 'zh', 'modal'),
        ):
            with self.subTest(text=text):
                self.assertIn(reason, assess(text, a, b, lang)['reasons'])

    def test_retraction_after_an_intro_must_still_refer_back(self):
        intro = 'You collect gems to unlock the vault. '
        for tail, status in [
            ('Unfortunately, this feature is disabled.', 'block'),
            ('Sadly, that mechanic was removed.', 'block'),
            ('Unfortunately, the soundtrack was removed.', 'allow'),
            ('Currently, this rule may be disabled.', 'uncertain'),
            ('In fact, this rule was not removed.', 'uncertain'),
        ]:
            self.assertEqual(assess(intro + tail, 'collect', 'unlock', 'en', 'G')['status'], status)
        self.assertIn('retracted', assess('你收集金币后，闸门解锁。很遗憾，此规则已移除。', '收集', '解锁')['reasons'])

    def test_invalid_offsets_and_inputs_fail_closed(self):
        for text, lang in [(None, 'zh'), (' ', 'en'), ('long' * 100, 'en'), ('游戏', 'xx')]:
            with self.assertRaises(ValueError):
                scope.windows(text, lang)
        for claim in ([], ['N'], ['R', [0, 0], [4, 5]], ['G', [0, 2], [1, 3]],
                      ['R', [True, 2], [4, 5]], ['R', [-1, 2], [4, 5]], ['R', [0, 2], [4, 20]]):
            with self.assertRaises(ValueError):
                scope.judge('采集药草来疗伤', 'zh', claim)
