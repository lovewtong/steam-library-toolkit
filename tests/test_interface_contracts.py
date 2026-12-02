"""CLI and literal-output regressions using isolated, synthetic local libraries."""
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from steam_library_toolkit.classification.selection import validate_classification_input
from steam_library_toolkit.classification.tables import classify_library, write_md_table
from steam_library_toolkit.classification.text import markdown_text


class InterfaceContracts(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / 'legacy.json'
        self.environment = {**os.environ, 'STEAM_LIBRARY_HOME': str(self.root),
                            'PYTHONIOENCODING': 'utf-8', 'PYTHONDONTWRITEBYTECODE': '1'}

    def write(self, rows):
        self.source.write_text(json.dumps(rows, ensure_ascii=False), encoding='utf-8')

    def cli(self, command, *args):
        return subprocess.run([sys.executable, '-B', '-m', 'steam_library_toolkit', command,
                               '--input', str(self.source), *args], cwd=self.root, env=self.environment,
                              text=True, encoding='utf-8', capture_output=True, timeout=20)

    def test_malformed_legacy_fields_fail_cleanly_before_any_export(self):
        for mutation in ({'genres': [None]}, {'genres': {'bad': 'Action'}}, {'categories': 'Single-player'},
                         {'name': None}, {'name': 42}, {'membership': None},
                         {'playtime_minutes': 'bad'}, {'playtime_evidence': {'rtime_last_played': {'value': 10**100}}}):
            self.write([{'appid': 1, 'name': 'Fixture', 'app_type': 'game', **mutation}])
            before = self.source.read_bytes()
            for command in ('classify', 'classify-five', 'picker'):
                with self.subTest(mutation=mutation, command=command):
                    result = self.cli(command, *(['--list'] if command == 'picker' else []))
                    self.assertEqual(result.returncode, 1, result.stdout)
                    self.assertIn('CLASSIFICATION_INPUT_INVALID', result.stderr)
                    self.assertNotIn('Traceback', result.stderr)
                    self.assertEqual(self.source.read_bytes(), before)
                    self.assertEqual({p.name for p in self.root.iterdir()}, {'legacy.json'})

    def test_missing_optional_fields_null_lists_and_unknown_times_remain_usable(self):
        rows = [{'appid': 1, 'app_type': 'game'},
                {'appid': 2, 'name': '', 'app_type': 'game', 'genres': None, 'categories': None,
                 'playtime_minutes': None, 'is_controller': None, 'is_multiplayer': None}]
        before = deepcopy(rows)
        self.assertIs(validate_classification_input(rows), rows)
        self.assertEqual(rows, before)
        self.write(rows)
        for command in ('classify', 'classify-five', 'picker'):
            with self.subTest(command=command):
                result = self.cli(command, *(['--list'] if command == 'picker' else []))
                self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(self.source.read_bytes()), before)
        self.write([])
        self.assertEqual(self.cli('picker', '--list').returncode, 0)

    def test_launcher_reports_failure_and_success_without_launching_steam(self):
        self.write([{'appid': 1, 'name': 'Fixture', 'app_type': 'game'}])
        for platform, failed in (('win32', True), ('linux', True), ('win32', False), ('linux', False)):
            with self.subTest(platform=platform, failed=failed):
                code = '''
import sys
from unittest.mock import patch
from steam_library_toolkit.cli import picker
platform, failed, source = sys.argv[1], sys.argv[2] == 'True', sys.argv[3]
sys.argv = ['steam-library picker', '--input', source, '--open', '0']
with patch.object(picker.sys, 'platform', platform), \\
     patch.object(picker.os, 'startfile', create=True, side_effect=OSError('synthetic failure') if failed else None), \\
     patch.object(picker.webbrowser, 'open', return_value=not failed):
    picker.main()
'''
                result = subprocess.run([sys.executable, '-B', '-c', code, platform, str(failed), str(self.source)],
                                        cwd=self.root, env=self.environment, capture_output=True,
                                        text=True, encoding='utf-8', timeout=20)
                self.assertEqual(result.returncode, 1 if failed else 0, result.stderr)
                self.assertNotIn('Traceback', result.stderr)
                if failed:
                    self.assertIn('打开失败', result.stderr)
                    self.assertIn('steam://rungameid/1', result.stderr)

    def test_markdown_table_and_collection_names_remain_literal_single_lines(self):
        name = 'Fixture\r\n| **bold** [click](https://example.invalid) <img src="x"> `code`'
        rows = [{'appid': 1, 'name': name, 'app_type': 'game', 'genres': ['Action'],
                 'developers': ['A|B\n<script>'], 'publishers': ['[Publisher](https://example.invalid)']}]
        self.write(rows)
        for command, args in (('classify', []), ('picker', ['--export-collections'])):
            result = self.cli(command, *args)
            self.assertEqual(result.returncode, 0, result.stderr)
        table = (self.root / 'game_library_classified.md').read_text(encoding='utf-8')
        guide = (self.root / 'steam_collections_guide.md').read_text(encoding='utf-8')
        for markdown in (table, guide):
            self.assertIn(markdown_text(name), markdown)
            self.assertNotIn('<img', markdown)
            self.assertNotIn('**bold**', markdown)
            self.assertNotIn('[click](https:', markdown)
            self.assertNotIn('Fixture\n', markdown)
        table_rows = [line for line in table.splitlines() if line.startswith('|')]
        self.assertEqual(len(table_rows), 3)
        self.assertEqual(table_rows[0].count('|'), table_rows[2].count('|'))
        self.assertEqual(json.loads(self.source.read_bytes()), rows)

    def test_markdown_metadata_and_group_labels_cannot_break_structure(self):
        self.assertEqual(markdown_text('license_file 2024-01-02'), 'license_file 2024-01-02')
        self.assertEqual(markdown_text('__emphasis__'), '\\_\\_emphasis\\_\\_')
        self.assertEqual(markdown_text('1. item'), '1\\. item')
        self.assertEqual(markdown_text('- item'), '\\- item')
        local_rules = {'schema_version': 1, 'apps': {'1': {'main_category': '其他',
            'vibe': 'Line\n## Fake <img>', 'reason': 'Synthetic correction'}}}
        (self.root / 'classification_overrides.local.json').write_text(json.dumps(local_rules), encoding='utf-8')
        self.write([{'appid': 1, 'name': 'Fixture', 'app_type': 'game'}])
        result = self.cli('picker', '--export-collections')
        self.assertEqual(result.returncode, 0, result.stderr)
        guide = (self.root / 'steam_collections_guide.md').read_text(encoding='utf-8')
        self.assertNotIn('\n## Fake', guide)
        self.assertIn(markdown_text('Line\n## Fake <img>'), guide)
        classified = classify_library([{'appid': 1, 'name': 'Fixture'}], {})
        path = self.root / 'marker.md'
        write_md_table(classified, path, run_id='known-run')
        self.assertIn('<!-- run_id: known-run -->', path.read_text(encoding='utf-8'))
        write_md_table(classified, path, run_id='bad -->\n<img>')
        marker = path.read_text(encoding='utf-8').splitlines()[1]
        self.assertEqual(marker.count('-->'), 1)
        self.assertNotIn('<img>', marker)


if __name__ == '__main__':
    unittest.main()
