import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from steam_library_toolkit.cli.enrich import enrich
from steam_library_toolkit.cli.reclassify import reclassify
from steam_library_toolkit.sources.reconcile import SourceResult, reconcile
from steam_library_toolkit.storage.output_paths import validate_output_paths
from steam_library_toolkit.storage.runs import load_library, manifest_path, publish_run, resolve_artifact


def bundle(run):
    rows, audit = reconcile([SourceResult('client_library',
        [{'appid': 10, 'name': 'Synthetic game', 'app_type': 'game'}],
        steam_id='76561198000000001', completeness={'verified': True})])
    audit.update(run_id=run, producer={'git_commit': 'fixture', 'dirty': False})
    for row in rows:
        row['run_id'] = run
    return rows, audit


class OutputProtectionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / 'library.json'
        publish_run(self.source, *bundle('original'))
        self.artifact = resolve_artifact(self.source)
        self.original = self.snapshot()

    def snapshot(self):
        return {p.relative_to(self.root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in self.root.rglob('*') if p.is_file()}

    def assert_source_unchanged(self):
        self.assertEqual(self.snapshot(), self.original)
        self.assertEqual([row['appid'] for row in load_library(self.source)], [10])

    def test_rebuild_and_enrich_reject_all_source_generation_outputs_before_work(self):
        for operation in (reclassify, enrich):
            for output in (self.source, manifest_path(self.source), self.artifact,
                           self.artifact.with_name('classified.csv'),
                           self.artifact.parent.parent / 'new.json'):
                with self.subTest(operation=operation.__name__, output=output.name):
                    with patch('steam_library_toolkit.cli.enrich.cached_store_details') as fetch:
                        with self.assertRaisesRegex(ValueError, 'OUTPUT_CONFLICT'):
                            operation(self.source, output)
                        fetch.assert_not_called()
                    self.assert_source_unchanged()

    def test_flat_classification_cli_rejects_source_and_pointer_and_output_aliases(self):
        repo = Path(__file__).resolve().parents[1]
        commands = [
            ['classify_steam_games.py', '-o', str(manifest_path(self.source))],
            ['classify_steam_games.py', '-o', str(self.artifact)],
            ['classify_games.py', '--csv', str(manifest_path(self.source)), '--md', str(self.root / 'out.md')],
            ['classify_games.py', '--csv', str(self.root / 'same'), '--md', str(self.root / 'same')],
            ['classify_games.py', '--csv', str(self.root / 'out.csv'), '--md', str(self.source)],
        ]
        for command in commands:
            with self.subTest(command=command):
                result = subprocess.run([sys.executable, *command, '--input', str(self.source)],
                    cwd=repo, env={**os.environ, 'STEAM_LIBRARY_HOME': str(self.root),
                                   'PYTHONIOENCODING': 'utf-8'},
                    capture_output=True, encoding='utf-8', timeout=20)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn('OUTPUT_CONFLICT', result.stderr)
                self.assert_source_unchanged()

    def test_publication_rejects_export_collisions_before_pointer_switch(self):
        for kwargs in ({'audit_export': manifest_path(self.source)},
                       {'snapshot_export': self.source},
                       {'audit_export': self.artifact},
                       {'audit_export': self.root / 'same.json', 'snapshot_export': self.root / 'same.json'}):
            with self.subTest(kwargs=kwargs):
                with self.assertRaisesRegex(ValueError, 'OUTPUT_CONFLICT'):
                    publish_run(self.source, *bundle('replacement'), **kwargs)
                self.assert_source_unchanged()

    def test_source_aliases_and_reserved_configuration_are_rejected(self):
        alias = self.root / 'alias.json'
        os.link(self.source, alias)
        with self.assertRaisesRegex(ValueError, 'OUTPUT_CONFLICT'):
            validate_output_paths([alias], sources=[self.source])
        alias.unlink()
        os.link(self.artifact, alias)
        with self.assertRaisesRegex(ValueError, 'OUTPUT_CONFLICT'):
            validate_output_paths([alias], sources=[self.source])
        for name in ('config_local.json', 'classification_overrides.local.json'):
            with patch('steam_library_toolkit.paths.ROOT', self.root), \
                    patch('steam_library_toolkit.paths.CONFIG_PATH', self.root / 'config_local.json'):
                with self.assertRaisesRegex(ValueError, 'OUTPUT_CONFLICT'):
                    validate_output_paths([self.root / name])
        alias.unlink()
        self.assert_source_unchanged()

    def test_symlink_to_generation_is_rejected(self):
        alias = self.root / 'linked'
        try:
            alias.symlink_to(self.artifact.parent, target_is_directory=True)
        except OSError:
            self.skipTest('Creating symlinks requires privileges on this platform')
        try:
            with self.assertRaisesRegex(ValueError, 'OUTPUT_CONFLICT'):
                reclassify(self.source, alias / 'steam_library.json')
        finally:
            alias.unlink()
        self.assert_source_unchanged()

    def test_hard_link_to_historical_generation_and_case_variant_pointer_are_rejected(self):
        publish_run(self.source, *bundle('next'))
        alias = self.root / 'old-copy.json'
        os.link(self.artifact, alias)
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, 'OUTPUT_CONFLICT'):
            validate_output_paths([alias], sources=[self.source])
        with self.assertRaisesRegex(ValueError, 'OUTPUT_CONFLICT'):
            validate_output_paths([self.root / 'unrelated.CURRENT.JSON'])
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(load_library(self.source)[0]['run_id'], 'next')

    def test_collect_rejects_paths_before_authentication_or_failure_diagnostic(self):
        from steam_library_toolkit.cli import collect
        argv = ['steam_collect.py', '--local-session', '--no-store', '-o', str(self.artifact)]
        with patch.object(sys, 'argv', argv), patch.object(collect, 'collect') as fetch:
            with self.assertRaises(SystemExit) as caught:
                collect.main()
            self.assertEqual(caught.exception.code, 2)
            fetch.assert_not_called()
        self.assert_source_unchanged()

    def test_independent_rebuild_and_normal_republication_remain_supported(self):
        output = self.root / 'reclassified.json'
        reclassify(self.source, output)
        self.assertEqual([row['appid'] for row in load_library(output)], [10])
        publish_run(self.source, *bundle('second'))
        self.assertEqual(load_library(self.source)[0]['run_id'], 'second')
        self.assertTrue(self.artifact.exists())


if __name__ == '__main__':
    unittest.main()
