from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from steam_library_toolkit.cli.node_runtime import install_runtime, prepare
from steam_library_toolkit.storage.lock import file_lock


class RuntimeUpdateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.runtime = self.root / 'runtime'
        prepare(self.runtime)
        (self.runtime / 'node_modules').mkdir()
        (self.runtime / 'node_modules' / 'old.js').write_text('module.exports=42', encoding='utf-8')
        self.before = self.contents()

    def contents(self):
        return {p.relative_to(self.runtime): p.read_bytes() for p in self.runtime.rglob('*') if p.is_file()}

    def successful_process(self, argv, **kwargs):
        if argv[0] == 'synthetic-npm':
            root = Path(kwargs['cwd'])
            self.assertNotEqual(root, self.runtime)
            (root / 'node_modules').mkdir()
            (root / 'node_modules' / 'new.js').write_text('new runtime', encoding='utf-8')
        return subprocess.CompletedProcess(argv, 0)

    def test_failed_install_or_probe_preserves_existing_runtime(self):
        for return_codes in ([1], [0, 1]):
            with self.subTest(codes=return_codes), patch('shutil.which', return_value='synthetic-node'):
                results = [subprocess.CompletedProcess([], code) for code in return_codes]
                with patch('subprocess.run', side_effect=results):
                    if len(results) == 1:
                        self.assertEqual(install_runtime(self.runtime, 'synthetic-npm'), 1)
                    else:
                        with self.assertRaisesRegex(ValueError, 'module probe'):
                            install_runtime(self.runtime, 'synthetic-npm')
            self.assertEqual(self.contents(), self.before)
            self.assertFalse(list(self.root.glob('.*.runtime-stage-*')))

    def test_success_retains_rollback_directory(self):
        with patch('shutil.which', return_value='synthetic-node'), \
                patch('subprocess.run', side_effect=self.successful_process):
            self.assertEqual(install_runtime(self.runtime, 'synthetic-npm'), 0)
        self.assertTrue((self.runtime / 'node_modules/new.js').is_file())
        backups = list(self.root.glob('.*.runtime-backup-*'))
        self.assertEqual(len(backups), 1)
        self.assertEqual((backups[0] / 'node_modules/old.js').read_text(), 'module.exports=42')

    def test_failed_switch_restores_old_directory(self):
        original = Path.rename
        def rename(path, target):
            if '.runtime-stage-' in path.name:
                raise OSError('simulated switch failure')
            return original(path, target)
        with patch('shutil.which', return_value='synthetic-node'), \
                patch('subprocess.run', side_effect=self.successful_process), patch.object(Path, 'rename', rename):
            with self.assertRaisesRegex(OSError, 'switch failure'):
                install_runtime(self.runtime, 'synthetic-npm')
        self.assertEqual(self.contents(), self.before)
        self.assertFalse(list(self.root.glob('.*.runtime-stage-*')))

    def test_installation_lock_prevents_a_second_update(self):
        with file_lock(self.root / '.runtime.runtime-install.lock'), \
                patch('shutil.which', return_value='synthetic-node'), patch('subprocess.run') as process:
            with self.assertRaisesRegex(RuntimeError, 'OUTPUT_BUSY'):
                install_runtime(self.runtime, 'synthetic-npm')
            process.assert_not_called()
        self.assertEqual(self.contents(), self.before)

    def test_interruption_after_old_directory_move_restores_active_path(self):
        original = Path.rename
        def rename(path, target):
            result = original(path, target)
            if path == self.runtime:
                raise KeyboardInterrupt()
            return result
        with patch('shutil.which', return_value='synthetic-node'), \
                patch('subprocess.run', side_effect=self.successful_process), patch.object(Path, 'rename', rename):
            with self.assertRaises(KeyboardInterrupt):
                install_runtime(self.runtime, 'synthetic-npm')
        self.assertEqual(self.contents(), self.before)
        self.assertFalse(list(self.root.glob('.*.runtime-stage-*')))
