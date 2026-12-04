import unittest

from steam_library_toolkit.classification.five import classify_one
from steam_library_toolkit.classification.overrides import read_rules
from steam_library_toolkit.classification.tables import classify_library
from steam_library_toolkit.paths import BUILTIN_RULES_FILE
from steam_library_toolkit.web.view_model import normalized_games
from tools.review_classification_sample import FIXTURES, evaluate


class ClassificationP2Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rules = read_rules(BUILTIN_RULES_FILE)
        cls.report = evaluate(FIXTURES['p2'])
        cls.by_id = {row['appid']: row for row in cls.report['results']}

    def test_appid_review_scope_and_frozen_outputs_for_both_views(self):
        self.assertEqual(self.report['samples'], 117)
        self.assertEqual(len(self.by_id), 117)
        self.assertEqual(self.report['evidence_status'], {'refreshed': 117})
        self.assertEqual(sum('sub' in row['reviewed_fields'] for row in self.by_id.values()), 19)
        for aid, row in self.by_id.items():
            with self.subTest(appid=aid):
                self.assertEqual(row['mismatches'], [])
                scope = set(row['reviewed_fields'])
                self.assertIn(scope, ({'main_category'}, {'main_category', 'sub'}))
                self.assertEqual(set(self.rules[str(aid)]), scope | {'reason', 'reference'})
                reviewed = [row['fields']['primary'], row['table_fields']['main_category']]
                if 'sub' in scope:
                    reviewed.append(row['fields']['sub'])
                for evidence in reviewed:
                    self.assertEqual(evidence['source'], 'appid_override')
                    self.assertEqual(evidence['state'], 'reviewed')
                    self.assertEqual(evidence['reference'], row['reference'])
                expected_fields = {'primary'} | (scope & {'sub'})
                self.assertEqual({k for k, v in row['fields'].items() if v['state'] == 'reviewed'}, expected_fields)
                self.assertNotEqual(row['table_fields']['tags']['state'], 'reviewed')

                other = {'appid': 4294967295, 'name': row['name'], 'genres': row['genres']}
                for result in (classify_one(other, self.rules), classify_library([other], self.rules)[0]):
                    fields = result['classification_evidence']['fields']
                    self.assertNotIn('reviewed', [field['state'] for field in fields.values()])

    def test_retired_names_do_not_leak_old_descriptions(self):
        for aid, retired_slogan in (
            (308600, '街头技巧球。'),
            (1714240, '类魂动作。'),
            (2139020, '幸存者类割草。'),
            (2310160, '多边形塔防。'),
            (2825530, '当房东监视房客。'),
            (2917350, '旋转英雄策略。'),
            (3010070, '只想回家。'),
        ):
            row = self.by_id[aid]
            with self.subTest(appid=aid):
                game = {'appid': aid, 'name': row['name'], 'genres': row['genres']}
                self.assertNotIn(retired_slogan, classify_one(game, self.rules)['analysis']['slogan'])
                self.assertEqual(row['fields']['slogan']['source'], 'template')
                self.assertNotIn('known_name', [field['source'] for field in row['fields'].values()])
                for genres, primary, state in (([], '其他', 'unknown'), (['Racing'], '体育/竞速', 'inferred')):
                    other = {'appid': 4294967295, 'name': row['name'], 'genres': genres}
                    five = classify_one(other, self.rules)
                    fields = five['classification_evidence']['fields']
                    self.assertEqual(five['analysis']['primary'], primary)
                    self.assertNotIn(retired_slogan, five['analysis']['slogan'])
                    self.assertEqual(fields['primary']['state'], state)
                    self.assertEqual(fields['slogan']['source'], 'template')
                    self.assertNotIn('known_name', [field['source'] for field in fields.values()])

    def test_picker_slogans_for_reviewed_subcategories(self):
        for row in self.by_id.values():
            if 'sub' not in row['reviewed_fields']:
                continue
            with self.subTest(appid=row['appid']):
                game = {key: row[key] for key in ('appid', 'name', 'genres')}
                shown = normalized_games([classify_one(game, self.rules)])[0]
                sub = row['expected']['sub']
                self.assertEqual(shown['analysis']['sub'], sub)
                field = shown['classification_evidence']['fields']['slogan']
                if field['source'] == 'known_name':
                    original = classify_one(game, {})
                    self.assertEqual(original['analysis']['sub'], sub)
                    self.assertEqual(shown['analysis']['slogan'], original['analysis']['slogan'])
                else:
                    self.assertEqual(field, {'source': 'template', 'state': 'generated'})
                    self.assertEqual(shown['analysis']['slogan'], f"《{row['name']}》的细分类为{sub}。")

    def test_resolved_genres_match_the_specific_game(self):
        for aid, primary, sub in (
            (244210, '体育/竞速', '拟真赛车'),
            (35140, '动作/冒险', '潜行格斗与侦探解谜'),
            (3010070, '独立/叙事', '分支视觉小说'),
            (1714240, '动作/冒险', '弹幕生存 Roguelike'),
            (555950, '射击 (FPS/TPS)', '第三人称射击'),
        ):
            with self.subTest(appid=aid):
                self.assertEqual(self.by_id[aid]['actual']['primary'], primary)
                self.assertEqual(self.by_id[aid]['actual']['sub'], sub)

    def test_primary_evidence_survives_public_and_historical_title_variants(self):
        for aid, saved_title in ((268500, 'XCOM 2'), (289070, "Sid Meier's Civilization VI")):
            row = self.by_id[aid]
            self.assertNotEqual(saved_title, row['name'])
            for name in (saved_title, row['name']):
                with self.subTest(appid=aid, name=name):
                    game = {'appid': aid, 'name': name, 'genres': row['genres']}
                    table = classify_library([game], self.rules)[0]
                    five = classify_one(game, self.rules)
                    self.assertEqual(table['main_category'], '策略')
                    self.assertEqual(five['analysis']['primary'], '策略/模拟')
                    self.assertEqual(table['classification_evidence']['fields']['main_category']['reference'],
                                     row['reference'])
                    self.assertEqual(five['classification_evidence']['fields']['primary']['reference'], row['reference'])
                    self.assertNotEqual(five['classification_evidence']['fields']['sub']['state'], 'reviewed')


if __name__ == '__main__':
    unittest.main()
