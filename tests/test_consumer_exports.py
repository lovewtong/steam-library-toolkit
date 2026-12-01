"""Exercise consumer exports with synthetic runs; no Steam or real user files."""
from copy import deepcopy
import csv
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from steam_library_toolkit.classification.tables import classify_library, write_csv
from steam_library_toolkit.storage.runs import publish_run, load_library
from support import ACCOUNT, ROOT, run_bundle


class PickerExportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / 'input' / 'library.json'
        self.output_home = self.root / 'output'
        self.output_home.mkdir()
        rows, audit = run_bundle('consumer-export', (1, 2, 3))
        audit['generated_at'] = '2026-11-01T00:00:00Z'
        for row, name, genres, at in zip(rows, ('Alpha', 'Beta', 'Gamma'),
                                         (['Strategy'], ['Action'], []),
                                         ('2025-02-01T00:00:00Z', '2026-03-01T00:00:00Z', None)):
            row.update(name=name, genres=genres, first_seen_at=at,
                       first_seen_evidence={'state': 'observed', 'source': 'client_library',
                                            'steam_id': ACCOUNT, 'run_id': 'consumer-export'}
                       if at else {'state': 'unknown'})
        with patch('steam_library_toolkit.classification.overrides.load_overrides', return_value={}):
            publish_run(self.source, rows, audit)
        self.original = {p.relative_to(self.source.parent): p.read_bytes()
                         for p in self.source.parent.rglob('*') if p.is_file()}

    def cli(self, *flags):
        result = subprocess.run([sys.executable, '-B', '-X', 'utf8', str(ROOT / 'steam_picker.py'),
                                 '--input', str(self.source), *flags],
                                cwd=self.output_home,
                                env={**os.environ, 'STEAM_LIBRARY_HOME': str(self.output_home),
                                     'PYTHONDONTWRITEBYTECODE': '1'},
                                capture_output=True, text=True, encoding='utf-8', timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_filtered_list_and_markdown_export_select_the_same_games(self):
        cases = [
            ([], {1, 2, 3}),
            (['--name', 'Alpha'], {1}),
            (['--primary', '策略'], {1}),
            (['--intensity', '高'], {2}),
            (['--intensity', '未知'], {3}),
            (['--first-seen-year', '2025'], {1}),
            (['--first-seen-month', '03'], {2}),
            (['--first-seen-year', 'unknown'], {3}),
            (['--name', 'Alpha', '--primary', '策略', '--first-seen-year', '2025',
              '--first-seen-month', '02'], {1}),
            (['--name', 'Alpha', '--first-seen-month', '03'], set()),
        ]
        names = {1: 'Alpha', 2: 'Beta', 3: 'Gamma'}
        for flags, expected in cases:
            with self.subTest(flags=flags):
                listing = self.cli(*flags, '--list')
                listed_names = set(re.findall(r'^  \[\d+\] (\w+) \|', listing, re.MULTILINE))
                self.assertEqual(listed_names, {names[i] for i in expected})
                self.cli(*flags, '--export-collections')
                markdown = (self.output_home / 'steam_collections_guide.md').read_text(encoding='utf-8')
                exported_ids = {int(i) for i in re.findall(r'AppID: (\d+)', markdown)}
                self.assertEqual(exported_ids, expected)
                metadata = json.loads(markdown.split('```json\n', 1)[1].split('\n```', 1)[0])
                self.assertEqual(metadata['selected_appids'], sorted(expected))
                self.assertEqual(metadata['run_id'], 'consumer-export')
                self.assertEqual(metadata['observed_at'], '2026-11-01T00:00:00Z')
                self.assertEqual(metadata['membership'], 'client_snapshot')
                self.assertEqual(bool(metadata['filters']), bool(flags))
                if not expected:
                    self.assertIn('没有匹配的游戏', markdown)
                    self.assertNotIn('### 收藏名', markdown)
        self.assertEqual(self.original, {p.relative_to(self.source.parent): p.read_bytes()
                                         for p in self.source.parent.rglob('*') if p.is_file()})
        self.assertEqual(len(load_library(self.source)), 3)


class CsvTextSafetyTests(unittest.TestCase):
    def export(self, classified):
        with tempfile.TemporaryDirectory() as name:
            path = Path(name) / 'classified.csv'
            write_csv(classified, path)
            with path.open(encoding='utf-8-sig', newline='') as stream:
                return list(csv.DictReader(stream))

    def test_formula_prefixes_are_quoted_only_in_csv_and_numeric_columns_stay_numeric(self):
        names = ['=1+1', '+SUM(A1:A2)', '-1+2', '@SUM(A1:A2)', '  =1+1',
                 '\tAlpha', '\rAlpha', '\nAlpha', ' \t\r=1+1']
        games = [{'appid': i + 1, 'name': name, 'genres': [], 'playtime_minutes': 12}
                 for i, name in enumerate(names)]
        classified = classify_library(games, {})
        before = deepcopy(classified)
        exported = self.export(classified)
        self.assertEqual([row['name'] for row in exported], ["'" + name for name in names])
        self.assertEqual([row['playtime_minutes'] for row in exported], ['12'] * len(names))
        self.assertEqual([row['appid'] for row in exported], [str(i + 1) for i in range(len(names))])
        self.assertEqual(classified, before)
        self.assertEqual([g['name'] for g in games], names)

    def test_ordinary_text_and_embedded_delimiters_keep_their_exact_values(self):
        names = ['Alpha', '  Alpha', "'=1+1", '名称：测试', 'A, B; "C"', 'A\nB', 'A=1', '']
        classified = classify_library([{'appid': i + 1, 'name': name, 'playtime_minutes': None}
                                       for i, name in enumerate(names)], {})
        exported = self.export(classified)
        self.assertEqual([row['name'] for row in exported], names)
        self.assertTrue(all(row['playtime_minutes'] == '' for row in exported))

    def test_other_text_columns_receive_the_same_protection(self):
        classified = classify_library([{'appid': 1, 'name': 'Alpha', 'playtime_minutes': None}], {})
        classified[0].update(main_category='=CATEGORY()', tags=['@tag'],
                             membership_source=' +source', developers=['=Developer'])
        exported = self.export(classified)[0]
        self.assertEqual(exported['main_category'], "'=CATEGORY()")
        self.assertEqual(exported['tags'], "'@tag")
        self.assertEqual(exported['membership_source'], "' +source")
        self.assertEqual(json.loads(exported['developers']), ['=Developer'])


if __name__ == '__main__':
    unittest.main()
