"""Name heuristics must use the same primary vocabulary as the table and picker."""
import ast
import inspect
import unittest

from steam_library_toolkit.classification import five
from steam_library_toolkit.classification.overrides import MAIN_TO_PRIMARY
from steam_library_toolkit.classification.pipeline import classify_run
from steam_library_toolkit.web.view_model import normalized_games


class PrimaryContractTests(unittest.TestCase):
    def test_known_names_are_unique_before_dict_construction(self):
        # Python silently discards an earlier duplicate when building a dict.
        tree = ast.parse(inspect.getsource(five))
        known = next(node.value for node in tree.body if isinstance(node, ast.Assign)
                     and any(isinstance(t, ast.Name) and t.id == 'KNOWN' for t in node.targets))
        seen = set()
        for key in known.keys:
            name = five.normalize_name(ast.literal_eval(key))
            self.assertNotIn(name, seen, f'Duplicate name rule at line {key.lineno}: {name}')
            seen.add(name)

    def test_every_name_rule_uses_a_supported_picker_primary(self):
        for name, rule in five.KNOWN.items():
            with self.subTest(name=name):
                self.assertIn(rule['primary'], MAIN_TO_PRIMARY.values())

    def test_adventure_title_matches_table_and_picker_without_appid_rules(self):
        cases = [
            ('Kona', '叙事冒险'),
            ('Deliver Us The Moon', '科幻叙事'),
            ('Ad Infinitum', '恐怖生存'),
            ('The Bookwalker', '叙事解谜'),
            ('Bramble: The Mountain King', '叙事平台'),
            ('Between Horizons', '科幻叙事'),
            ('On Your Tail', '侦探'),
        ]
        rows = [{'appid': i, 'name': name, 'genres': ['Adventure'], 'run_id': 'synthetic'}
                for i, (name, _) in enumerate(cases, start=1)]
        table, games = classify_run(rows, {}, {})
        for (name, sub), tab, game in zip(cases, table, normalized_games(games), strict=True):
            with self.subTest(name=name):
                self.assertEqual(tab['main_category'], '动作/冒险')
                self.assertEqual(game['analysis']['primary'], MAIN_TO_PRIMARY[tab['main_category']])
                self.assertEqual(game['analysis']['sub'], sub)
                self.assertEqual(game['classification_evidence']['fields']['primary'],
                                 {'source': 'known_name', 'state': 'inferred'})

    def test_specific_title_details(self):
        bg3 = five.classify_one({'appid': 1, 'name': "Baldur's Gate 3"}, {})['analysis']
        self.assertEqual(bg3['sub'], 'CRPG')
        self.assertEqual(bg3['slogan'], '掷骰子谈恋爱打怪三不误。')
        chicory = five.classify_one({'appid': 2, 'name': 'Chicory: A Colorful Tale'}, {})['analysis']
        self.assertEqual(chicory['vibe'], '治愈')


if __name__ == '__main__':
    unittest.main()
