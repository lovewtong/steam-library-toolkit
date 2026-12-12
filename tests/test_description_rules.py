"""Synthetic inputs only; no store, account, or classification fixtures."""
import json
import unittest

from steam_library_toolkit.classification.descriptions import RULE_VERSION, decide, extract_hits, suggest


class DescriptionRuleTests(unittest.TestCase):
    def test_bilingual_phrases_target_table_categories(self):
        self.assertEqual(RULE_VERSION, 'description-v1')
        phrases = {
            '射击': ('first person shooter', 'third-person tactical shooter', 'co-op shooter',
                   'FPS', '一款FPS游戏', 'TPS', '第一人称射击', '战术射击'),
            '策略': ('real-time strategy', 'turn based tactics', 'tower defense', 'tower defence',
                   'card game', 'card battler', '4X strategy', 'RTS', '即时战略', '回合制策略',
                   '塔防游戏', '卡牌游戏', '卡牌对战'),
            '休闲/益智': ('puzzle platformer', 'logic puzzles', 'match-3', '三消游戏', '平台解谜'),
            '模拟经营': ('city-building', 'colony management', 'life sim', '模拟经营', '农场模拟'),
            '体育/竞速': ('racing simulator', 'sports game', '竞速游戏', '体育游戏'),
            '独立/其他': ('interactive fiction', 'visual novel', '交互式小说', '互动电影'),
            'RPG': ('JRPG', 'action-RPG', 'role-playing game', '动作类RPG', '角色扮演游戏'),
        }
        for category, examples in phrases.items():
            for text in examples:
                with self.subTest(text=text):
                    result = suggest('动作/冒险', text)
                    self.assertEqual(result['decision'], 'suggest')
                    self.assertEqual(result['candidate'], category)
                    self.assertEqual(result['confidence'], 'medium')

    def test_deck_building_is_strategy_evidence_only(self):
        for phrase in ('Deckbuilding', 'deck builder', 'deck-building', '卡组构筑', '牌组构筑'):
            with self.subTest(phrase=phrase):
                self.assertEqual(suggest('其他', phrase), {
                    'decision': 'suggest', 'candidate': '策略', 'confidence': 'medium',
                    'hits': [{'field': 'short_description', 'category': '策略', 'term': phrase.lower()}],
                })

    def test_no_partial_tokens_or_cross_field_matches(self):
        for short, about in (('', ''), ('tower', 'defense'), ('puzzle', 'game'), ('塔防', '游戏'),
                             ('卡牌', '对战'), ('arts sfps tps2 _rts games puzzle gameplay', ''),
                             ('discard game, trading cards, deck of cards, driving, story', '')):
            with self.subTest(short=short, about=about):
                self.assertEqual(suggest('动作/冒险', short, about), {
                    'decision': 'no_signal', 'candidate': None, 'confidence': 'none', 'hits': [],
                })

    def test_performance_language_is_not_a_shooter(self):
        for phrase in ('60 FPS', '120fps', '144+ FPS', '60帧 FPS', '稳定在60 帧/秒（FPS）',
                       '帧率 (FPS)', 'FPS（每秒帧数）', '提升 FPS', 'FPS 提升', 'FPS上限',
                       'FPS：120', 'FPS up to 60', 'FPS boost', 'show FPS', 'high FPS',
                       'uncapped FPS', 'frames per second (FPS)', 'FPS counter'):
            with self.subTest(phrase=phrase):
                self.assertEqual(extract_hits(phrase), [])
                self.assertEqual(suggest('动作/冒险', '塔防游戏', phrase)['candidate'], '策略')
        self.assertEqual(suggest('动作/冒险', '60 FPS support. A tactical shooter.')['candidate'], '射击')

    def test_short_first_and_fallback(self):
        short = 'A puzzle game with logic puzzles.'
        about = '挑战逻辑谜题。'
        hits = extract_hits(short, about)
        self.assertEqual(hits, [
            {'field': 'short_description', 'category': '休闲/益智', 'term': 'puzzle game'},
            {'field': 'about_the_game', 'category': '休闲/益智', 'term': '逻辑谜题'},
        ])
        self.assertEqual(suggest('其他', short, about), decide('其他', json.loads(json.dumps(hits))))
        self.assertEqual(decide('其他', hits)['confidence'], 'medium')
        self.assertEqual(suggest('其他', 'Find your path.', about)['confidence'], 'low')

    def test_non_suggestions_have_no_target_or_confidence(self):
        for expected, main, short, about, reviewed in (
                ('conflict', '策略', '塔防游戏', 'city builder', False),
                ('conflict', '动作/冒险', 'puzzle game and tactical shooter', '', False),
                ('conflict', '动作/冒险', '', 'first-person puzzle game shooter', False),
                ('guarded', '其他', 'tactical shooter', '', False),
                ('guarded', 'RPG', '', '合作射击', False),
                ('unchanged', '射击', 'hero shooter', '', False),
                ('unchanged', '策略', '', '塔防策略', False),
                ('reviewed', '动作/冒险', 'tactical shooter', '', True),
                ('reviewed', '其他', 'puzzle game', 'visual novel', True),
                ('reviewed', '其他', '', '', True)):
            with self.subTest(expected=expected, short=short, about=about):
                result = suggest(main, short, about, reviewed=reviewed)
                self.assertEqual(result['decision'], expected)
                self.assertIsNone(result['candidate'])
                self.assertEqual(result['confidence'], 'none')
                self.assertEqual(result['hits'], extract_hits(short, about))

    def test_only_bounded_vocabulary_phrases_are_recorded(self):
        text = ('private: THIRD PERSON custom secret shooter. ' * 1000 +
                'puzzle game, visual novel, sports game, tycoon, deckbuilding, JRPG.')
        hits = extract_hits(text, text)
        self.assertEqual(len(hits), 14)
        for hit in hits:
            self.assertEqual(set(hit), {'field', 'category', 'term'})
            self.assertIn(hit['term'], {'third-person shooter', 'puzzle game', 'visual novel',
                                        'sports game', 'tycoon', 'deckbuilding', 'jrpg'})
            self.assertIn(hit, extract_hits(**{hit['field']: hit['term']}))
