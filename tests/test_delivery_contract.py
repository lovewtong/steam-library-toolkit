"""Release and flat-export contracts. Only temporary synthetic files are written."""
from contextlib import redirect_stderr
import io
import json
from pathlib import Path
import sys
import tempfile
import tomllib
import unittest
from unittest.mock import patch

from steam_library_toolkit.cli import classify_five, dispatch
from steam_library_toolkit.classification.tables import write_csv, write_md_table
from steam_library_toolkit.sources.reconcile import atomic_text


ROOT = Path(__file__).resolve().parents[1]


class DeliveryTests(unittest.TestCase):
    def test_standalone_entry_points_match_dispatch(self):
        scripts = tomllib.loads((ROOT / 'pyproject.toml').read_text(encoding='utf-8'))['project']['scripts']
        for name, module in dispatch.COMMANDS.items():
            self.assertEqual(scripts['steam-library-' + name], f'steam_library_toolkit.cli.{module}:main')

    def test_runtime_and_retired_locks_are_separate(self):
        retired = {'steam-categories', 'classic-level'}
        for folder in (ROOT, ROOT / 'legacy'):
            deps = json.loads((folder / 'package.json').read_bytes())['dependencies']
            packages = json.loads((folder / 'package-lock.json').read_bytes())['packages']
            self.assertEqual(deps, packages['']['dependencies'])
            if folder == ROOT:
                self.assertFalse(retired.intersection(deps))
                self.assertFalse(any(name.split('/')[-1] in retired | {'leveldown'} for name in packages))
            else:
                self.assertEqual(set(deps), retired)
            self.assertFalse(any(entry.get('link') for entry in packages.values()))


class FlatExports(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_interrupted_text_preserves_original_and_cleans_temporary(self):
        path = self.root / 'guide.md'
        path.write_bytes(b'prior')
        with self.assertRaises(KeyboardInterrupt), atomic_text(path) as stream:
            stream.write('partial')
            raise KeyboardInterrupt
        self.assertEqual(path.read_bytes(), b'prior')
        self.assertEqual(list(self.root.iterdir()), [path])

    def test_failed_replace_preserves_each_table(self):
        for writer, name in ((write_csv, 'table.csv'), (write_md_table, 'table.md')):
            path = self.root / name
            path.write_bytes(b'prior')
            with patch('os.replace', side_effect=OSError('locked')), self.assertRaises(OSError):
                writer([], path)
            self.assertEqual(path.read_bytes(), b'prior')
            self.assertFalse(list(self.root.glob('*.tmp')))
            writer([], path)
            self.assertTrue(path.read_bytes().startswith(b'\xef\xbb\xbfappid,' if name.endswith('csv') else b'# '))
            self.assertNotIn(b'\r\r\n', path.read_bytes())

    def test_json_export_fails_without_replacing_output(self):
        path = self.root / 'classified.json'
        path.write_bytes(b'prior')
        with (patch.object(sys, 'argv', ['classify-five', '--input', str(self.root / 'source.json'),
                                          '--output', str(path)]),
              patch('steam_library_toolkit.classification.selection.load_selected', return_value=([], [], {})),
              patch('os.replace', side_effect=OSError('busy')), redirect_stderr(io.StringIO()),
              self.assertRaises(SystemExit) as error):
            classify_five.main()
        self.assertEqual(error.exception.code, 1)
        self.assertEqual(path.read_bytes(), b'prior')
        self.assertEqual(list(self.root.iterdir()), [path])
