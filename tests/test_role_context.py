"""Context-only comparison must not mutate the reference recovery study."""
from copy import deepcopy
import unittest
from unittest.mock import patch

from research.scripts import audit_role_context as audit


class ContextTests(unittest.TestCase):
    def test_award_is_not_a_declaration(self):
        for lang, title in [('en', 'Winner of the Best RPG award.'),
                            ('zh', '赢得最佳角色扮演游戏奖项。'), ('zh', '荣获 “Best RPG” 提名。')]:
            with self.subTest(title=title):
                self.assertEqual(audit.inspect_text(title, lang),
                                 dict(original=['explicit'], contextual=[], flags=['award']))
        for title in ('Winner of the Best RPG award. This is an RPG.',
                      'An award-winning studio brings you the best RPG.',
                      'This studio won a prize before making the best RPG.',
                      'This is an RPG and a Best RPG award winner.', 'Play the best RPG on the planet.'):
            self.assertIn('explicit', audit.inspect_text(title, 'en')['contextual'])

    def test_mixed_mechanics_preserve_other_statements_and_exclusions(self):
        for lang, title in [('en', 'A mixture of puzzles and fantasy RPG.'),
                            ('zh', '融合解密和对话的角色扮演游戏。')]:
            v = audit.inspect_text(title, lang)
            self.assertEqual(v, dict(original=['explicit'], contextual=['hybrid'], flags=['blend']))
        v = audit.inspect_text('An RPG, a blend of racing and fantasy RPG.', 'en')
        self.assertEqual(v['contextual'], ['explicit'])
        for title in ('Not a blend of puzzles and fantasy RPG.', 'RPG Maker', 'https://example.org/RPG'):
            self.assertEqual(audit.inspect_text(title, 'en')['contextual'], [])

    def test_review_preserves_source_and_protection(self):
        entry = dict(current='A', protected=True, genres=['Action'], tags=[19],
                     en='Winner of Best RPG award. Travel to the ends of the kingdom.',
                     zh='获得最佳角色扮演游戏奖项。在辽阔的王国中探索未知的地带，找出隐藏的秘密和古老的宝藏。')
        old = deepcopy(entry)
        features = [[[[0.] * 8, [0.] * 3] for _ in range(4)], dict(en=[], zh=[])]
        with patch.object(audit.recovery.core, 'encode', return_value=[features]):
            result, = audit.replay([entry], None)
        self.assertTrue(result['changed'])
        self.assertNotEqual(result['scores']['original'], result['scores']['contextual'])
        self.assertEqual(entry, old)
        self.assertFalse(result['eligible'])
        self.assertIsNone(result['suggestion'])
        self.assertNotIn('kingdom', str(result))


if __name__ == '__main__':
    unittest.main()
