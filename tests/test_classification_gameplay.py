"""Regression tests for platform features, title fragments and AppID evidence."""
import json
import unittest

from steam_library_toolkit.classification.five import classify_one, sub_from_name_and_genres
from steam_library_toolkit.classification.overrides import unique_object
from steam_library_toolkit.classification.tables import TAG_RULES, classify_library, match_tags
from steam_library_toolkit.paths import RESOURCES


class GameplayRulesTests(unittest.TestCase):
    def test_platform_features_cannot_supply_gameplay(self):
        game = {'name': 'Fixture', 'categories': [
            'Steam 集换式卡牌', 'Steam Trading Cards', 'Steam 回合通知', 'Steam Turn Notifications',
            'Steam Deck', 'Single-player', 'Online Co-op', 'RTS', 'Card Game', 'Visual Novel',
        ], 'is_controller': True, 'is_multiplayer': True}
        self.assertEqual(match_tags(game), ['单人', '多人', '合作', '手柄'])
        self.assertEqual(match_tags({'categories': ['单人', '在线合作']}), ['单人', '合作'])

    def test_non_gameplay_cards_and_substrings(self):
        for name in ('Steam 集换式卡牌', 'Steam Trading Cards', 'Steam Deck', 'Graphics Card',
                     'Discard', 'Deckard', 'Cardpocalypse', 'Flashcards', 'Tarot Cards', 'On Deck',
                     'A Tower', 'Turn', 'Return to Earth', 'Risk of Rain Returns', 'Tracing',
                     'History', 'Rogue Agent', 'Beyond: Two Souls', 'OPUS：灵魂之桥', '灵魂石幸存者',
                     '灵魂系统', '灵魂系列', '灵魂系谱', 'Dice Deckbuilder'):
            with self.subTest(name=name):
                self.assertEqual(match_tags({'name': name}), [])
                self.assertEqual(sub_from_name_and_genres(name, []), '多种元素')
        genres = ['Steam 集换式卡牌', 'Steam Trading Cards', '回合通知', '银河', '恶魔城']
        self.assertEqual(match_tags({'genres': genres}), [])
        self.assertEqual(sub_from_name_and_genres('', genres), '多种元素')
        self.assertNotIn('卡牌', match_tags({'genres': ['Deckbuilding', 'Dice', '牌组构筑']}))
        self.assertEqual(sub_from_name_and_genres('', ['Survival Horror']), '多种元素')
        self.assertEqual(sub_from_name_and_genres('', ['Open World Survival Craft']), '生存建造')

    def test_no_terms_across_fields(self):
        game = {'name': 'Card', 'genres': ['Game', 'Turn', 'Based', 'Tower', 'Defense',
                                            'Real Time', 'Strategy', 'Visual', 'Novel']}
        self.assertEqual(match_tags(game), [])
        self.assertEqual(sub_from_name_and_genres(game['name'], game['genres']), '多种元素')

    def test_rts_requires_a_whole_token_or_phrase(self):
        for name in ('Forts', 'Frail Hearts', 'Hearts of Iron IV', 'Just Deserts', 'POSTAL 4: No Regerts',
                     'Wrestledunk Sports', 'RTS2', 'aRTS', 'RTSplus', 'éRTS'):
            self.assertNotIn('即时战略', match_tags({'name': name}), name)
        for text in ('A (rTs) Game', 'ＲＴＳ™', 'Real‑Time Strategy', 'Real  Time Strategy', '即时战略游戏'):
            self.assertIn('即时战略', match_tags({'name': text}), text)
            self.assertIn('即时战略', match_tags({'genres': [text]}), text)

    def test_unambiguous_gameplay_survives(self):
        for name, tag, sub in (
            ('Turn-Based Tactics', '回合制', '回合策略/战术'),
            ('回合制策略', '回合制', '回合策略/战术'),
            ('Rogue-lite', 'Roguelike', '肉鸽'),
            ('Roguelike', 'Roguelike', '肉鸽'),
            ('KARDS - 二战卡牌游戏', '卡牌', '卡牌'),
            ('Trading Card Game', '卡牌', '卡牌'),
            ('Card Battler', '卡牌', '卡牌'),
            ('卡牌构筑', '卡牌', '卡牌'),
        ):
            with self.subTest(name=name):
                self.assertIn(tag, match_tags({'name': name, 'categories': ['Steam Trading Cards']}))
                self.assertEqual(sub_from_name_and_genres(name, []), sub)
        for genre in ('卡牌', 'Card', 'Cards'):
            self.assertIn('卡牌', match_tags({'genres': [genre]}))
            self.assertEqual(sub_from_name_and_genres('', [genre]), '卡牌')
        for title, sub in (('DARK SOULS™ III', '类魂'), ('魂系动作', '类魂'), ('类魂游戏', '类魂'),
                           ('Souls-like', '类魂'), ('Tower Defence', '塔防'), ('银河恶魔城', '银河恶魔城')):
            self.assertEqual(sub_from_name_and_genres(title, []), sub, title)

    def test_unknown_sub_is_not_asserted(self):
        for appid, name in ((742250, 'OPUS：灵魂之桥'), (2066020, '灵魂石幸存者'),
                            (1337520, 'Risk of Rain Returns')):
            game = classify_one({'appid': appid, 'name': name, 'genres': ['Action']}, {})
            self.assertEqual(game['analysis']['sub'], '多种元素')
            self.assertEqual(game['classification_evidence']['fields']['sub']['state'], 'unknown')

    def test_tag_evidence_is_scoped_and_does_not_review_primary(self):
        game = {'appid': 646570, 'name': 'Slay the Spire', 'genres': ['Strategy'],
                'categories': ['Steam 集换式卡牌', 'Steam Trading Cards']}
        self.assertEqual(match_tags(game), ['卡牌'])
        self.assertEqual(match_tags(dict(game, appid=1)), [])
        self.assertEqual(match_tags(dict(game, categories=[])), ['卡牌'])
        self.assertEqual(match_tags(dict(game, appid='0646570')), [])
        record = classify_library([game], {})[0]
        fields = record['classification_evidence']['fields']
        self.assertEqual(fields['main_category']['state'], 'inferred')
        self.assertEqual(fields['tags']['state'], 'inferred')
        fact = fields['tags']['appid_evidence']
        self.assertEqual(fact['tag'], '卡牌')
        self.assertIn('/646570/', fact['reference'])
        self.assertEqual(match_tags({'appid': 410900, 'name': 'Forts'}), ['即时战略'])
        self.assertEqual(match_tags({'appid': 289070, 'name': 'Civilization VI'}), ['回合制'])

    def test_specific_sub_does_not_override_explicit_corrections(self):
        game = {'appid': '904400', 'name': 'Cardpocalypse', 'genres': ['RPG']}
        result = classify_one(game, {})
        self.assertEqual(result['analysis']['sub'], '卡牌')
        self.assertEqual(result['classification_evidence']['fields']['sub']['source'], 'appid_gameplay')
        rule = {'main_category': '策略', 'reason': 'fixture', 'sub': '自定'}
        result = classify_one(game, {'904400': rule})
        self.assertEqual(result['analysis']['sub'], '自定')
        self.assertEqual(result['classification_evidence']['fields']['sub']['state'], 'reviewed')
        self.assertEqual(classify_one(dict(game, genres=[]), {})['analysis']['sub'], '待核对')

    def test_same_title_fragments_can_have_different_mechanics(self):
        for appid, name, expected in (
            (346110, 'ARK: Survival Evolved', '生存建造'),
            (407530, 'ARK: Survival Of The Fittest', '生存竞技'),
            (2943780, 'Chamber Survival', '密室逃脱'),
        ):
            game = {'appid': appid, 'name': name, 'genres': ['Adventure']}
            self.assertEqual(classify_one(game, {})['analysis']['sub'], expected)
            self.assertEqual(classify_one(dict(game, appid=1), {})['analysis']['sub'], '多种元素')
        for appid in (904400, 2870340, 3481320, 2379780, 2113040):
            self.assertIn('卡牌', match_tags({'appid': appid, 'categories': []}))
        for appid in (1755830, 2427700, 2917350):
            game = {'appid': appid, 'genres': ['Deckbuilder'], 'categories': ['Steam Trading Cards']}
            self.assertNotIn('卡牌', match_tags(game))

    def test_bundled_gameplay_facts(self):
        facts = json.loads((RESOURCES / 'rules/gameplay_evidence.json').read_bytes(),
                           object_pairs_hook=unique_object)
        valid_tags = {r['tag'] for r in TAG_RULES if 'keywords' in r or r.get('condition') == 'card_play'}
        for appid, fact in facts.items():
            with self.subTest(appid=appid):
                self.assertEqual(str(int(appid)), appid)
                self.assertTrue(0 < int(appid) <= 0xffffffff)
                self.assertFalse(set(fact) - {'tag', 'reason', 'reference', 'sub'})
                self.assertTrue({'tag', 'sub'} & set(fact))
                if 'tag' in fact:
                    self.assertIn(fact['tag'], valid_tags)
                self.assertTrue(fact['reason'].strip())
                if 'sub' in fact:
                    self.assertTrue(fact['sub'].strip())
                if 'reference' in fact:
                    self.assertTrue(fact['reference'].startswith('https://'))
                self.assertEqual(match_tags({'appid': int(appid)}), [fact['tag']] if 'tag' in fact else [])
