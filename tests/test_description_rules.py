"""Synthetic inputs only; no store, account, or classification fixtures."""
import json
import unittest

from steam_library_toolkit.classification.descriptions import RULE_VERSION, decide, extract_hits, suggest


class DescriptionRuleTests(unittest.TestCase):
    def test_bilingual_phrases_target_table_categories(self):
        self.assertEqual(RULE_VERSION, 'description-v2')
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
                    'support': ['short_description'],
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
                       'uncapped FPS', 'frames per second (FPS)', 'FPS counter', 'FPS unlocker',
                       'adjustable FPS', 'variable FPS', 'FPS可调', 'FPS解锁', 'FPS monitor',
                       '支持FPS counter显示', 'FPS settings菜单', '支持adjustable FPS'):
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
        self.assertEqual(suggest('其他', 'Find your path.', about)['decision'], 'guarded')
        self.assertEqual(suggest('其他', 'Find your path.', about, genres=['Casual'])['confidence'], 'low')

    def test_local_exclusions_do_not_erase_later_genres(self):
        for text in ('Not a puzzle game', 'no tactical shooter', 'non-FPS', 'isn’t a visual novel',
                     'without tower defense', '这并不是一款解谜游戏', '並非視覺小說', '不含卡牌对战',
                     'not a tactical shooter or a puzzle game',
                     '英雄射击元素', 'a tactical shooter minigame', 'city building elements',
                     '融入战术射击游戏元素', '带有即时战略游戏的元素', 'visual novel game elements'):
            with self.subTest(text=text):
                self.assertEqual(extract_hits(text), [])
        for text in ('Not a puzzle game but a tactical shooter', '不是解谜游戏，而是战术射击',
                     'FPS unlocker. A tactical shooter', 'not just a tactical shooter',
                     '没有解谜游戏，但有第一人称射击', 'visual novel elements. A hero shooter.'):
            with self.subTest(text=text):
                self.assertEqual(suggest('动作/冒险', text)['candidate'], '射击')

    def test_action_terms_and_traditional_variants(self):
        for text in ('Action‑Adventure', 'soulslike', '探索生存', '横版动作', '動作冒險'):
            self.assertEqual(suggest('RPG', text)['candidate'], '动作/冒险')
        for text in ('解謎遊戲', '拼圖游戲', 'match three', 'jigsaw puzzle'):
            self.assertEqual(suggest('其他', text)['candidate'], '休闲/益智')
        self.assertEqual(suggest('RPG', '横板动作角色扮演游戏')['decision'], 'conflict')

    def test_corroboration_cannot_nominate_or_outvote_a_conflict(self):
        context = dict(name='A Puzzle Game', genres=['Casual'], tags=['回合制'])
        self.assertEqual(suggest('RPG', '', '', **context)['decision'], 'no_signal')
        self.assertEqual(suggest('RPG', 'puzzle game', 'visual novel', **context)['decision'], 'conflict')
        self.assertEqual(suggest('RPG', 'puzzle game', '逻辑谜题', reviewed=True, **context)['decision'], 'reviewed')
        result = suggest('RPG', 'puzzle game', '逻辑谜题', **context)
        self.assertEqual(result['confidence'], 'high')
        self.assertEqual(result['support'], ['short_description', 'about_the_game', 'genre', 'title'])
        self.assertEqual(suggest('RPG', 'puzzle game', '逻辑谜题')['confidence'], 'medium')
        self.assertEqual(suggest('RPG', '', 'visual novel', genres=['Indie'])['decision'], 'guarded')
        tagged = suggest('RPG', '', 'tower defense', tags=['回合制'])
        self.assertEqual(tagged['confidence'], 'low')
        self.assertEqual(tagged['support'], ['about_the_game', 'tag:回合制'])
        for malformed in ({'tags': {'卡牌': False}}, {'genres': {'Strategy': False}},
                          {'genres': ['Strategy', None]}, {'name': ['tower defense']}):
            self.assertEqual(suggest('RPG', '', 'tower defense', **malformed)['decision'], 'guarded')
        self.assertEqual(suggest('RPG', '', 'RTS', tags=['即时战略'])['decision'], 'guarded')
        self.assertEqual(suggest('RPG', 'RTS', 'RTS', genres=['Strategy'])['confidence'], 'medium')
        self.assertEqual(suggest('RPG', '', 'tower defense', tags=['Steam Trading Cards'])['decision'], 'guarded')

    def test_cross_genre_shooter_must_have_action_and_explicit_short_phrase(self):
        for text, long, genres in [('FPS', '', ['动作']), ('', 'hero shooter', ['Action']),
                                   ('合作射击', '', ['Action RPG'])]:
            self.assertEqual(suggest('RPG', text, long, genres=genres)['decision'], 'guarded')
        result = suggest('策略', '第一人称射击', genres=['策略', '动作'])
        self.assertEqual(result['candidate'], '射击')
        self.assertEqual(result['support'], ['short_description', 'action_genre'])

    def test_explicit_phrases_take_precedence_over_weak_terms_in_either_order(self):
        for text in ('FPS: a tactical shooter', 'tactical shooter (FPS)'):
            self.assertEqual(suggest('RPG', text, genres=['Action'])['candidate'], '射击')
        for text in ('RTS: real-time strategy', 'real-time strategy (RTS)'):
            self.assertEqual(suggest('RPG', '', text, genres=['Strategy'])['candidate'], '策略')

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
