"""Synthetic inputs only; no store, account, or classification fixtures."""
import json
import unittest

from steam_library_toolkit.classification.descriptions import (
    MAX_HITS_PER_FIELD, RULE_VERSION, decide, extract_hits, has_description_phrase,
    is_mechanic, is_weak, perspective, suggest,
)


class DescriptionRuleTests(unittest.TestCase):
    def test_bilingual_phrases_target_table_categories(self):
        self.assertEqual(RULE_VERSION, 'description-v3')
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

    def assert_replay(self, hits):
        for hit in hits:
            self.assertLessEqual(len(hit['term']), 64)
            self.assertIn(hit, extract_hits(**{hit['field']: hit['term']}))

    def test_bilingual_specific_genres(self):
        for category, examples in {
            '动作/冒险': ('precision platformer', '2.5D platformer', '3D platform game', 'platforming game',
                        'side-scrolling platformer', '平台跳跃', '平臺跳躍', '平台动作游戏', 'beat ‘em up',
                        'in this platformer', 'a challenging platformer', '平台合作游戏', '2D arcade adventure'),
            '独立/其他': ('Galgame', 'GAL-GAME', '一款gal game'),
            '模拟经营': ('养成游戏', '经营类游戏', '恋爱养成', '模擬經營', '经营养成', 'shop management game',
                        'dating simulator', 'raising sim'),
            '策略': ('auto-battler', 'auto battler', 'autobattler', 'auto chess', '自走棋'),
            'RPG': ('ＡＲＰＧ', '战术 RPG', '戰棋RPG', '策略类RPG', 'tactical RPG', 'strategy-RPG', 'turn-based RPG',
                    '校园 RPG', '武俠RPG遊戲', '武侠题材RPG游戏'),
        }.items():
            for phrase in examples:
                with self.subTest(phrase=phrase):
                    result = suggest('其他', phrase, phrase)
                    self.assertEqual(result['candidate'], category)
                    self.assertEqual(len(result['hits']), 2)
                    self.assert_replay(result['hits'])
        self.assertEqual(suggest('其他', 'a puzzle platformer')['candidate'], '休闲/益智')
        self.assertEqual(suggest('其他', '经营游戏', '战术RPG')['decision'], 'conflict')

    def test_management_sim_phrase_has_bounded_gap_and_canonical_term(self):
        hits = extract_hits('管理一家虚构商店的模拟游戏', '管理小島的模擬遊戲')
        self.assertEqual([h['term'] for h in hits], ['管理模拟', '管理模拟'])
        self.assert_replay(hits)
        for text in ('飞行模拟游戏', '模拟游戏', '管理团队。经营你的模拟游戏', '管理资源并非真正的模拟游戏',
                     '管理' + '店' * 13 + '的模拟游戏', '一个管理小镇的模拟游戏元素'):
            self.assertEqual(extract_hits(text), [])

    def test_generic_actions_negations_and_side_activities_do_not_nominate(self):
        for phrase in ('action, adventure, RPG', 'cross-platform game', 'side-scrolling', '角色养成系统',
                       '动作，冒险，经营，养成，射击，战术，跳跃', 'barpg auto-battler2 _galgame',
                       'not an ‘auto battler’', 'isn‘t a tactical RPG', '并非一款平台跳跃游戏',
                       '自走棋元素', 'Galgame-inspired', '养成游戏小游戏', 'auto battler side quest',
                       '侧视射击小游戏', 'a top-down shooter minigame', 'bonus mode: tactical RPG',
                       'elements of an auto battler', 'not a challenging platformer', '平台合作', 'arcade adventure'):
            with self.subTest(phrase=phrase):
                self.assertEqual(extract_hits(phrase), [])
        self.assertEqual(suggest('其他', '不是自走棋，而是平台跳跃游戏')['candidate'], '动作/冒险')
        self.assertEqual(suggest('其他', 'Not an ARPG but an auto-battler')['candidate'], '策略')

    def test_optional_modes_do_not_nominate_a_genre_or_hide_a_separate_claim(self):
        for phrase in ('An optional top-down shooter mode', 'a bonus first-person shooter mode',
                       'An optional top-down shooter game mode', 'optional mode: a top-down shooter',
                       'optional game mode: an arena shooter', 'bonus mode features a tactical shooter',
                       '可选模式中的俯视射击', '可選模式裡的側視射擊',
                       'optional mode: third-person shooter', 'a top-down shooter as an optional mode',
                       'a top-down shooter is only an optional mode',
                       '可选的俯视射击模式', '可選的側視射擊模式', '可选模式：第一人称射击', '战术射击仅为可选模式'):
            with self.subTest(phrase=phrase):
                result = suggest('动作/冒险', phrase, phrase, genres=['Action'])
                self.assertEqual(result['decision'], 'no_signal')
                self.assertEqual(result['hits'], [])
        for short, long, view in (
                ('A top-down shooter with an optional co-op mode', '俯视射击游戏提供可选的合作模式', '俯视'),
                ('Optional mode: a puzzle game. A top-down shooter.', '可选模式中的解谜游戏。俯视射击。', '俯视'),
                ('An optional top-down shooter mode. A tactical shooter.', '可选的俯视射击模式。主打战术射击。', '未知')):
            with self.subTest(short=short):
                result = suggest('动作/冒险', short, long, genres=['Action'])
                self.assertEqual((result['candidate'], result['confidence']), ('射击', 'high'))
                self.assertEqual(perspective(result['hits']), view)

    def test_perspective_uses_explicit_shooter_terms_only(self):
        for expected, examples in {
            '未知': ('', 'FPS', 'TPS', 'tactical shooter', '第一人称镜头', 'top-down camera', 'isometric RPG',
                    'not a first-person shooter', 'third-person shooter minigame', '双摇杆射击'),
            '第一人称': ('第一人称射击', 'first-person tactical shooter', 'hero shooter. First person shooter.'),
            '第三人称': ('第三人稱射擊', 'third person shooter', '第三人称战术射击'),
            '俯视': ('俯视角射击', '俯瞰视角射击', '俯视双摇杆射击', 'top-down twin-stick shooter', 'overhead shooter'),
            '侧视': ('横版射击', '側視角射擊', '横向卷轴射击', 'side view shooter', 'side‑scrolling shooter'),
            '多视角': ('第一人称和第三人称射击', 'first- and third-person shooter',
                      'third-person shooter / top down shooter', '侧视射击，俯视射击'),
        }.items():
            for phrase in examples:
                with self.subTest(phrase=phrase):
                    hits = extract_hits(phrase)
                    self.assertEqual(perspective(hits), expected)
                    self.assertLessEqual(len(hits), 1)
                    self.assert_replay(hits)
        self.assertEqual(perspective(extract_hits('第一人称射击', 'third-person shooter')), '多视角')
        self.assertEqual(perspective(extract_hits('TPS', 'top down shooter')), '俯视')
        self.assertEqual(perspective(extract_hits('top-down shooter', '俯视射击')), '俯视')

    def test_two_connected_actions_are_bounded_replayable_evidence(self):
        for category, genre, short, long in (
                ('策略', 'Strategy', 'Build defensive towers to fend off waves of enemies.', '放置防御塔，击退一波又一波的敌人'),
                ('模拟经营', 'Simulation', 'Grow crops and tend farm animals.', '种植农作物、饲养家畜')):
            result = suggest('其他', short, long, genres=[genre])
            self.assertEqual(result['candidate'], category)
            self.assertEqual(result['confidence'], 'medium')
            self.assertTrue(all(is_mechanic(hit['term']) for hit in result['hits']))
            self.assert_replay(result['hits'])
            self.assertTrue(has_description_phrase(short))
            self.assertEqual(suggest('其他', '', long, name=short)['decision'], 'guarded')
        pair = 'plant crops and raise livestock'
        self.assertEqual(extract_hits(pair + '. A farming sim.')[0]['term'], 'farming sim')
        self.assertEqual(suggest('其他', pair, 'farming sim', genres=['Simulation'])['confidence'], 'medium')
        self.assertEqual(suggest('其他', pair, '自走棋')['decision'], 'conflict')

    def test_bounded_action_pairs_only_supply_reviewable_evidence(self):
        from steam_library_toolkit.classification.mechanics import PAIRS
        for category, pairs in PAIRS.items():
            for term, _ in pairs:
                with self.subTest(term=term):
                    result = suggest('其他', term, term, genres=['Strategy', 'Action', 'RPG', 'Casual'])
                    self.assertEqual({h['category'] for h in result['hits']}, {category})
                    self.assertTrue(all(is_mechanic(h['term']) for h in result['hits']))
                    self.assertNotEqual(result['confidence'], 'high')
                    self.assert_replay(result['hits'])
        for text in ('设定价格，招聘店员并控制成本', 'Manage your budget and hire new employees'):
            self.assertEqual(suggest('策略', text)['candidate'], '模拟经营')
        for text in ('AIM but never shoot', 'slide tiles. Match the pattern', '不要选择职业并分配属性',
                     '瞄准后无需开枪', '赛道上的动画', 'hire staff for a mini-game and set prices',
                     'not a game where you command troops and capture territory'):
            self.assertEqual(extract_hits(text), [], text)
        self.assertEqual(extract_hits('parry', 'counterattack'), [])
        self.assertEqual(suggest('动作/冒险', 'Aim the PRIVATE OBJECT and shoot')['hits'][0]['term'], 'aim and shoot')

    def test_single_or_incidental_actions_are_not_evidence(self):
        for short, long in (('Build towers', 'repel waves of enemies'), ('种植作物', '饲养牲畜'),
                            ('plant crops. And raise livestock', ''), ('建造防御塔。抵御多波敌人', ''),
                            ('Plant crops and never raise livestock', ''), ('种植作物但不必饲养牲畜', ''),
                            ('No need to build towers and repel waves of enemies', ''), ('无需种植作物并饲养牲畜', ''),
                            ('In a mini-game, plant crops and raise livestock.', ''), ('支线任务中可以种植作物并饲养牲畜', ''),
                            ('Plant crops and raise livestock in a side quest.', ''), ('建造防御塔抵御多波敌人小游戏', '')):
            with self.subTest(short=short, long=long):
                self.assertEqual(extract_hits(short, long), [])

    def test_high_confidence_needs_two_explicit_fields(self):
        for main, genre in (('动作/冒险', '动作'), ('策略', 'Action')):
            result = suggest(main, 'tactical shooter', '第三人称射击', genres=[genre])
            self.assertEqual(result['support'], ['short_description', 'about_the_game', 'action_genre'])
            self.assertEqual(result['confidence'], 'high' if main == '动作/冒险' else 'medium')
        for word in ('fps', 'tps'):
            self.assertTrue(is_weak(word))
            result = suggest('动作/冒险', word, 'hero shooter', genres=['Action', 'Shooter'])
            self.assertNotIn('action_genre', result['support'])
            self.assertEqual(result['confidence'], 'medium')
            self.assertEqual(suggest('动作/冒险', '战术射击', word, genres=['Action'])['confidence'], 'medium')
        self.assertEqual(suggest('RPG', 'RTS', '自走棋', genres=['Strategy'])['confidence'], 'medium')

    def test_incidental_shooting_does_not_displace_another_genre(self):
        for phrase in ('融入俯视角射击的塔防Roguelike游戏', '辅以第一人称射击的塔防 roguelite'):
            result = suggest('策略', phrase, phrase, genres=['策略', '动作'])
            self.assertEqual(result['decision'], 'unchanged')
            self.assertEqual({h['category'] for h in result['hits']}, {'策略'})
            self.assert_replay(result['hits'])
        self.assertEqual(suggest('策略', '融入了战术射击', 'a top-down shooter',
                                 genres=['Action', 'Strategy'])['decision'], 'guarded')
        for phrase in ('组队RPG、卡牌构筑', 'a party-based RPG with deckbuilding'):
            self.assertEqual(suggest('RPG', phrase, phrase, genres=['RPG', 'Strategy'])['decision'], 'conflict')

    def test_repeated_generic_or_style_terms_do_not_promote_a_suggestion(self):
        for base, short, long in [('动作/冒险', '射击游戏', '射擊遊戲'), ('RPG', 'souls-like', '魂类游戏')]:
            result = suggest(base, short, long, genres=['Action'])
            self.assertEqual(result['decision'], 'suggest')
            self.assertEqual(result['confidence'], 'medium')
        self.assertEqual(suggest('动作/冒险', '射击游戏', '俯视角射击', genres=['Action'])['confidence'], 'high')

    def test_looting_phrase_is_weak_under_both_quote_styles(self):
        for phrase in ("shoot 'n' loot", 'shoot ‘n’ loot', 'shoot ’n’ loot', 'shoot n loot'):
            with self.subTest(phrase=phrase):
                result = suggest('RPG', phrase, genres=['Action'])
                self.assertEqual(result['decision'], 'guarded')
                self.assertTrue(is_weak(result['hits'][0]['term']))
                self.assert_replay(result['hits'])
                self.assertEqual(extract_hits(phrase + '. Hero shooter.')[0]['term'], 'hero shooter')
                self.assertEqual(suggest('动作/冒险', phrase, '射击游戏', genres=['Shooter'])['confidence'], 'medium')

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
        self.assertEqual(MAX_HITS_PER_FIELD, 8)
        text = ('private: THIRD PERSON custom secret shooter. ' * 1000 +
                'puzzle game, visual novel, sports game, tycoon, deckbuilding, JRPG.')
        hits = extract_hits(text, text)
        self.assertEqual(len(hits), 14)
        for hit in hits:
            self.assertEqual(set(hit), {'field', 'category', 'term'})
            self.assertIn(hit['term'], {'third-person shooter', 'puzzle game', 'visual novel',
                                        'sports game', 'tycoon', 'deckbuilding', 'jrpg'})
            self.assertIn(hit, extract_hits(**{hit['field']: hit['term']}))
