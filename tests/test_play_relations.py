
import unittest

from research.scripts import play_relations as facts, relation_policy as policy


class TestRelations(unittest.TestCase):
    def test_actor_and_coordinates(self):
        text = '🎲 You train a hero to survive. You allocate skill points granting new powers.'
        a, b = facts.extract(text, 'en')['events']
        self.assertEqual(a['actor'], 'player')
        self.assertEqual([text[slice(*a[k])] for k in ('action', 'object', 'goal')], ['train', 'hero', 'survive'])
        self.assertIsNone(a['result'])
        self.assertEqual(text[slice(*b['result'])], 'new powers')
        self.assertIsNone(b['goal'])
        text = '你分配属性点来提高攻击力。你训练英雄使你获得新的法术。'
        a, b = facts.extract(text, 'zh')['events']
        self.assertEqual([text[slice(*a[k])] for k in ('action', 'object', 'goal')], ['分配', '属性点', '提高攻击力'])
        self.assertEqual(text[slice(*b['result'])], '获得新的法术')

    def test_no_borrowed_purpose(self):
        events = facts.extract('Upgrade your hero and solve a puzzle to open gates.', 'en')['events']
        self.assertEqual(events[0]['actor'], 'implied')
        self.assertIsNone(events[0]['goal'])
        self.assertTrue(events[1]['goal'])

    def test_links_are_post_decision_only(self):
        pair = dict(en='You train a hero to solve puzzles. You craft weapons, allowing you to shoot enemies.',
                    zh='你培养英雄来解开谜题。你分配技能点，从而解锁技能。每次进入新的地牢，你都必须决定先培养哪位英雄。')
        result = policy.explain(pair)
        for lang, channel in result['channels'].items():
            goal, effect = channel.pop('links')
            self.assertEqual((goal['source'], goal['kind'], goal['targets']), (0, 'goal', [1]))
            self.assertEqual((effect['source'], effect['kind'], effect['targets']), (2, 'result', [3]))
            self.assertEqual(pair[lang][slice(*goal['phrase'])], 'solve puzzles' if lang == 'en' else '解开谜题')
        self.assertEqual(result, policy.analyze(pair))

    def test_subject_and_object_exclusions(self):
        for lang, example in [('en', 'Enemies upgrade heroes.'), ('en', 'You upgrade hero skins.'),
                              ('en', 'You never train a hero.'), ('zh', '你强化英雄的武器。'),
                              ('zh', '你不必升级角色。'), ('en', 'Choose skills for weapons.'),
                              ('en', '[quote]You upgrade your hero.[/quote]')]:
            with self.subTest(example=example):
                self.assertFalse(facts.extract(example, lang)['events'])

    def test_contexts_in_both_languages(self):
        for kind, en, zh in [
            ('survival', 'Gather resources', '收集资源'), ('cards', 'Build a deck', '构筑卡组'),
            ('shooting', 'Shoot enemies', '射击敌人'), ('strategy', 'Deploy troops', '部署部队'),
            ('management', 'Run a restaurant', '经营餐厅'), ('puzzle', 'Solve puzzles', '解开谜题'),
        ]:
            for lang, text in [('en', en), ('zh', zh)]:
                with self.subTest(text=text):
                    self.assertIn(kind, {e['mechanism'] for e in facts.extract(text, lang)['events']})
                    prefix = 'You train a hero' if lang == 'en' else '你培养英雄'
                    for separator, expected in [(' to ' if lang == 'en' else '以便', True),
                                                ('. You ' if lang == 'en' else '。你', False)]:
                        phrase = prefix + separator + text.lower()
                        events = facts.extract(phrase, lang)['events']
                        links = policy.relation_links.trace(phrase, lang, events)
                        self.assertEqual(bool(links), expected)
                        if expected:
                            self.assertEqual(links[0]['source'], 0)
                            self.assertIn(kind, {events[j]['mechanism'] for j in links[0]['targets']})

    def test_direction_and_negation(self):
        for lang, text in [('en', 'A shooter with RPG and strategy elements.'),
                           ('zh', '融入少量角色扮演元素。')]:
            found, = facts.extract(text, lang)['declarations']
            self.assertEqual(found['kind'], 'added')
            self.assertIn(text[slice(*found['mention'])], ('RPG', '角色扮演'))
        for lang, text in [('en', 'A non-RPG with no RPG elements.'), ('zh', '不含角色扮演元素。'),
                           ('en', 'An RPG with tower defense elements.'), ('en', 'An RPG maker.'),
                           ('zh', '这是一款加入了塔防元素的角色扮演游戏。')]:
            self.assertFalse(facts.extract(text, lang)['declarations'])

    def test_window_and_language_isolation(self):
        en = 'You collect cards.' * 50
        self.assertEqual(len(en), 900)
        first = policy.analyze(dict(en=en, zh='你经营一家餐厅，向顾客提供美味的食物。' * 3))
        other = policy.analyze(dict(en=en+' With RPG elements.', zh='这是一款角色扮演游戏。你能学习技能。' * 3))
        self.assertEqual(first['channels']['en'], other['channels']['en'])
        self.assertIsNone(other['suggestion'])
        with self.assertRaises(ValueError):
            policy.analyze(dict(en=en, zh='你经营餐厅。', title='RPG'))

    def test_no_promotion_from_gear(self):
        for flags in (['gear'], ['other', 'gear'], ['skill'], ['character']):
            self.assertEqual(policy.decide('N', 'N', flags)['relation'], 'N')
        row = policy.decide('N', 'N', ['character', 'other'])
        self.assertEqual((row['surface'], row['relation']), ('N', 'S'))
        self.assertIn('indirect_secondary', row['cautions'])

    def test_conflicts_stay_open(self):
        a = policy.decide('S', 'C', ['element', 'added', 'optional'])
        b = policy.decide('C', 'C', ['element', 'added', 'head'])
        self.assertEqual([a['relation'], b['relation']], ['S', 'C'])
        out = policy.reconcile({'en': a, 'zh': b})
        self.assertEqual(out['candidates'], ['C', 'S'])
        self.assertIsNone(out['suggestion'])
        for key in ('optional_path', 'language_disagreement', 'conflicting_declarations'):
            self.assertIn(key, out['review'])
        with self.assertRaises(ValueError):
            policy.reconcile({'en': a})

    def test_postposed_removal_needs_review(self):
        pair = dict(en='A shooter with all RPG elements removed. You shoot enemies.',
                    zh='这是一款加入过角色扮演元素但现已移除的射击游戏。你需要射击敌人来守住阵地。')
        result = policy.explain(pair)
        self.assertIn('possible_removal', result['review'])
        for channel in result['channels'].values():
            self.assertIn('possible_removal', channel['cautions'])

    def test_strict_evidence(self):
        for flags in (['effect'], ['added'], ['element', 'element'], ['head', 'added'], ['unknown']):
            with self.assertRaises(ValueError):
                policy.decide('S', 'C', flags)
        with self.assertRaises(ValueError):
            policy.decide('C', 'N', [])
