import unittest

from research.scripts import action_outcomes, mechanism_evidence as lexical
from research.scripts import mechanism_patterns, play_relations, relation_policy, relation_review


class DirectedEvidenceTests(unittest.TestCase):
    def anchor(self, text, lang, kind, source, target, model=lexical):
        first, *others = model.evidence(text, lang)
        self.assertEqual(first['kind'], kind)
        self.assertEqual(text[slice(*first['source'])], source)
        self.assertEqual(text[slice(*first['target'])], target)
        self.assertTrue(text[slice(*first['connector'])])

    def test_coordinated_action_gets_the_goal(self):
        for sep in ('并', '并且', '然后', '随后'):
            text = '你培养英雄' + sep + '收集金币来提升分数。'
            self.assertIsNone(play_relations.extract(text, 'zh')['events'][0]['goal'])
            self.anchor(text, 'zh', 'G', '收集', '提升')
        row = relation_policy.analyze(dict(en='Gather coins and spend them to open an old treasure chest.',
                                           zh='你培养英雄并收集金币来提升分数。这座山谷里的宝藏正在等待每一个前来挑战的勇者。'))
        self.assertNotIn('effect', row['channels']['zh']['flags'])

    def test_complements_do_not_double_count(self):
        for text, lang in [('你培养英雄从而解开谜题。', 'zh'),
                           ('You train a hero allowing you to solve puzzles.', 'en')]:
            first = play_relations.extract(text, lang)['events'][0]
            self.assertIsNotNone(first['result'])
            self.assertIsNone(first['goal'])

    def test_reverse_and_forward(self):
        self.anchor('🛡️ You train a hero to solve puzzles.', 'en', 'G', 'train', 'solve')
        self.anchor('Defend the castle by training archers.', 'en', 'G', 'training', 'Defend')
        self.anchor('To survive, you craft tools.', 'en', 'G', 'craft', 'survive')
        self.anchor('为了击败对手，玩家收集卡牌。', 'zh', 'G', '收集', '击败')
        self.anchor('通过建造农场，你可以生产粮食。', 'zh', 'G', '建造', '生产')

    def test_not_an_edge(self):
        for lang, text in [('en', 'You cannot use tools to unlock weapons.'),
                           ('en', 'Enemies build camps to win.'), ('en', 'Gain access to research stations.'),
                           ('en', 'You draw cards. Then you attack enemies.'),
                           ('zh', '玩家收集金币，随后购买装备。'), ('zh', '敌人建造基地来阻止你获胜。'),
                           ('zh', '“你培养英雄来解开谜题。”')]:
            with self.subTest(text=text):
                for method in (lexical, mechanism_patterns, action_outcomes):
                    self.assertEqual(method.evidence(text, lang), [])

    def test_result_triggers(self):
        self.anchor('Once you win, you unlock the castle.', 'en', 'R', 'win', 'unlock', action_outcomes)
        self.anchor('你击败对手后，可以解锁天赋。', 'zh', 'R', '击败', '解锁', action_outcomes)
        self.assertFalse(action_outcomes.evidence('玩家没有完成任务就能解锁武器。', 'zh'))

    def test_slot_fallback_and_validation(self):
        self.anchor('You polish a key to open the door.', 'en', 'G', 'polish', 'open', mechanism_patterns)
        self.assertFalse(lexical.evidence('You polish a key to open the door.', 'en'))
        self.assertIsNone(lexical.analyze(dict(lang='zh', text='你培养英雄从而解开谜题。'))['suggestion'])
        for item in [None, dict(lang='en', text='x'*361), dict(lang='zh', text='  '),
                     dict(lang='de', text='text'), dict(lang='en', text='text', title='Game')]:
            with self.assertRaises(ValueError):
                lexical.analyze(item)

    def test_mask_number_without_ambiguous_whitespace(self):
        for token in ('AppID 12345', 'Steam ID64 : 12345', 'app id=  12345'):
            self.assertEqual(relation_review._visible_text(token), ' ' * len(token))
        self.assertEqual(relation_review._visible_text('AppID' + ' '*49000), 'AppID' + ' '*895)
