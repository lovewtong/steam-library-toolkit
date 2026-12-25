"""Synthetic regression examples for the offline result-only experiment."""
import unittest

from research.scripts.result_frames import frames


class ResultFramesTests(unittest.TestCase):
    def check_pair(self, text, lang, source, target, cue, actor=None, recipient=None):
        rows = frames(text, lang)
        self.assertEqual(len(rows), 1, (text, rows))
        row, = rows
        self.assertEqual(row['kind'], 'R')
        for field, value in (('source', source), ('target', target), ('connector', cue),
                             ('actor_span', actor), ('target_actor_span', recipient)):
            self.assertEqual(text[slice(*row[field])] if row[field] else None, value, (text, row))
        spans = sorted(v for v in row.values() if isinstance(v, list))
        for (_, end), (start, _) in zip(spans, spans[1:]):
            self.assertLessEqual(end, start, (text, row))
        return row

    def test_unknown_action_and_world_in_both_orders(self):
        for text, cue in [
            ('Whenever you carefully varnish the mast, the sails will shimmer.', 'Whenever'),
            ('  ⚓. the sails will shimmer once you varnish the mast!', 'once'),
            ('If you varnish the mast the sails will shimmer.', 'If'),
        ]:
            with self.subTest(text=text):
                row = self.check_pair(text, 'en', 'varnish', 'shimmer', cue, 'you', 'the sails')
                self.assertEqual(row['target_actor'], 'world')
                self.assertEqual(text[slice(*row['object'])], 'the mast')

    def test_passive_capability_and_indirect_actor(self):
        self.check_pair('As you gather herbs, your powers grow.',
                        'en', 'gather', 'grow', 'As', 'you', 'your powers')
        self.check_pair('If you sing, immediately gain strength.',
                        'en', 'sing', 'gain', 'If', 'you')
        self.check_pair('After rewinding the dial, a path is illuminated.',
                        'en', 'rewinding', 'illuminated', 'After', None, 'a path')
        self.check_pair('You can levitate when you whistle.',
                        'en', 'whistle', 'levitate', 'when', 'you', 'You')
        self.check_pair('You smelt the ore, allowing players to gild the cogs.',
                        'en', 'smelt', 'gild', 'allowing', 'You', 'players')
        self.check_pair('Your decisions will influence the local dialect.',
                        'en', 'decisions', 'influence', 'will', 'Your')
        self.check_pair('Each time your character blinks, the glacier recedes.',
                        'en', 'blinks', 'recedes', 'Each time', 'your character', 'the glacier')

    def test_zh_modal_and_open_world(self):
        for text, cue in [
            ('🎲。 每当你轻轻地敲击铜钟时，远处的浮桥就会升起。', '每当'),
            ('若你敲击铜钟，远处的浮桥将自动升起。', '若'),
            ('你敲击铜钟后远处的浮桥会升起！', '后'),
        ]:
            with self.subTest(text=text):
                row = self.check_pair(text, 'zh', '敲击', '升起', cue, '你', '远处的浮桥')
                self.assertEqual(row['target_actor'], 'world')
                self.assertEqual(text[slice(*row['object'])], '铜钟')

    def test_zh_causative_implicit_and_reversed(self):
        self.check_pair('探索地牢将会获得财富。', 'zh', '探索', '获得', '将会')
        self.check_pair('你每次完成挑战后会获得新奖励。', 'zh', '完成', '获得', '后', '你')
        self.check_pair('按下开关即可驾驶气球。', 'zh', '按下', '驾驶', '即可')
        self.check_pair('当玩家合成宝石，系统发放勋章。', 'zh', '合成', '发放', '当', '玩家', '系统')
        self.check_pair('击碎雕像会使湖水变得清澈。', 'zh', '击碎', '变得', '使', None, '湖水')
        self.check_pair('你的选择将会改变周围的景色。', 'zh', '选择', '改变', '将会', '你')
        self.check_pair('潮位上升取决于你启动水泵。', 'zh', '启动', '上升', '取决于', '你', '潮位')
        self.check_pair('一旦你完成仪式，能量立即恢复。', 'zh', '完成', '恢复', '一旦', '你', '能量')

    def test_reject_unsupported_inferences(self):
        for lang, examples in (
            ('en', [
                'When enemies sing, your score increases.',
                'When you are caught, an alarm is triggered.',
                'If you have no coins, a light appears.',
                'When you fail to jump, you lose a life.',
                "The gate won't open when you whistle.",
                'If you whistle, you might gain points.',
                'You collect amber to unlock a new room.',
                'By moving the mast you can reach the exit.',
                'After you jump, then you open the gate.',
                'After you jump, visit the gate.',
                'When you jump and land, the gate opens.',
                'If you jump, does the gate open?',
                'If you jump, the statue will remain silent.',
                'The gate opens while you whistle.',
                'When you unlock the chest, the guide will slowly walk away.',
            ]),
            ('zh', [
                '当敌人进攻时，护盾会消失。',
                '你被击倒后，敌人会得分。',
                '若你不拉动开关，水位会下降。',
                '当你没有装备时，护盾会消失。',
                '按下开关后，闸门不会打开。',
                '如果你拧开阀门，水位可能下降。',
                '通过按下开关来解锁房间。',
                '你使用卷轴来获得力量。',
                '你打开箱子，然后获得符文。',
                '当你开门并点灯时，系统会发放奖品。',
                '你按下开关后再去收集矿石。',
                '当你敲钟，队友开始移动。',
                '你能使用能量，探索未知领域。',
                '你按下开关后，闸门会打开吗？',
            ])):
            for text in examples:
                with self.subTest(text=text):
                    self.assertEqual(frames(text, lang), [])

    def test_input_and_independent_clauses(self):
        for item, lang in (('', 'en'), (None, 'zh'), ('a' * 361, 'en'), ('x', 'xx')):
            with self.assertRaises(ValueError):
                frames(item, lang)
        text = 'You gain heat when you sing. If you sing, the sky darkens.'
        self.assertEqual([text[slice(*r['target'])] for r in frames(text, 'en')], ['gain', 'darkens'])


if __name__ == '__main__':
    unittest.main()
