import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from support import run_bundle
from steam_library_toolkit.cli.history import copy_run, prune
from steam_library_toolkit.storage.runs import manifest_path, publish_run, read_generation


class RunHistoryTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / 'games.json'
        publish_run(self.source, *run_bundle('first'))
        self.archive = copy_run(self.source, self.root / 'backup')

    def test_restore_and_prune_roundtrip(self):
        restored = copy_run(self.archive, self.root / 'restored')
        self.assertEqual(restored.read_bytes(), self.archive.read_bytes())
        original, _ = read_generation(self.source)
        copy, _ = read_generation(restored)
        self.assertEqual({p.name: p.read_bytes() for p in original.iterdir()},
                         {p.name: p.read_bytes() for p in copy.iterdir()})
        with self.assertRaisesRegex(ValueError, 'current'):
            prune(self.source, self.archive, True)
        publish_run(self.source, *run_bundle('second'))
        current = manifest_path(self.source).read_bytes()
        self.assertEqual(prune(self.source, self.archive), 'first')
        self.assertTrue(original.exists())
        prune(self.source, self.archive, True)
        self.assertFalse(original.exists())
        self.assertEqual(manifest_path(self.source).read_bytes(), current)
        self.assertEqual(read_generation(self.archive)[0].name, 'first')

    def test_refuse_referenced_and_modified_generations(self):
        first, _ = read_generation(self.source)
        rows, audit = run_bundle('second')
        audit['parent_run'] = {'run_id': 'first'}
        publish_run(self.source, rows, audit)
        with self.assertRaisesRegex(ValueError, 'depends'):
            prune(self.source, self.archive, True)
        (first / 'classified.md').write_bytes(b'x')
        with self.assertRaisesRegex(ValueError, 'checksum'):
            prune(self.source, self.archive, True)
        self.assertTrue(first.exists())

    def test_restore_rejects_altered_backup_and_existing_destination(self):
        with self.assertRaises(FileExistsError):
            copy_run(self.archive, self.root)
        data = json.loads(self.archive.read_bytes())
        file = self.archive.parent / data['path'] / 'classified.csv'
        file.write_bytes(b'corrupted')
        dest = self.root / 'recovery'
        with self.assertRaisesRegex(ValueError, 'checksum'):
            copy_run(self.archive, dest)
        self.assertFalse(dest.exists())

    def test_retry_after_copy_or_pointer_failure(self):
        from unittest.mock import patch
        import shutil
        for failure in ('copy', 'pointer'):
            dest = self.root / ('recovery-' + failure)
            failure_point = (patch.object(shutil, 'copyfileobj', side_effect=OSError('copy failed'))
                             if failure == 'copy' else patch('steam_library_toolkit.cli.history.publish_new_pointer',
                                                             side_effect=OSError('publish failed')))
            with failure_point, self.assertRaises(OSError):
                copy_run(self.archive, dest)
            self.assertFalse(dest.exists())
            self.assertTrue(copy_run(self.archive, dest).is_file())

    def test_pointer_created_during_restore_is_never_replaced(self):
        from unittest.mock import patch
        from steam_library_toolkit.cli.history import publish_new_pointer
        destination = self.root / 'contended-recovery'
        def contender(pending, pointer):
            pointer.write_bytes(b'other publisher')
            publish_new_pointer(pending, pointer)
        with patch('steam_library_toolkit.cli.history.publish_new_pointer', contender), self.assertRaises(FileExistsError):
            copy_run(self.archive, destination)
        self.assertEqual((destination / 'games.current.json').read_bytes(), b'other publisher')
        self.assertEqual(len(list(destination.iterdir())), 1)

    def test_foreign_account_hardlinked_backup_and_extra_files(self):
        import hashlib
        first, _ = read_generation(self.source)
        saved, _ = read_generation(self.archive)
        rows,audit = run_bundle('second')
        audit['steam_id'] = '76561198000000002'
        publish_run(self.source, rows, audit)
        with self.assertRaisesRegex(ValueError, 'foreign'):
            prune(self.source, self.archive, True)
        publish_run(self.source, *run_bundle('third'))
        filename = 'classified.md'
        (saved / filename).unlink()
        (saved / filename).hardlink_to(first / filename)
        with self.assertRaisesRegex(ValueError, 'identities'):
            prune(self.source,self.archive,True)
        keep = (first / filename).read_bytes()
        (saved / filename).unlink()
        (saved / filename).write_bytes(keep)
        (first / 'private-note').write_text('keep', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'File list'):
            prune(self.source,self.archive,True)
        (saved / 'private-note').write_bytes(b'keep')
        manifest = json.loads(self.archive.read_bytes())
        manifest['files']['private-note'] = hashlib.sha256(b'keep').hexdigest()
        self.archive.write_text(json.dumps(manifest),encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'Unexpected file'):
            prune(self.source,self.archive,True)
        self.assertTrue((first / 'private-note').exists())

    def test_unexpected_file_during_retirement_is_preserved(self):
        from unittest.mock import patch
        first, _ = read_generation(self.source)
        publish_run(self.source, *run_bundle('second'))
        rename = Path.rename
        def race(path, dest):
            if path == first:
                (path / 'new-note').write_text('keep',encoding='utf-8')
            return rename(path,dest)
        with patch.object(Path, 'rename', race), self.assertRaisesRegex(ValueError, 'File list'):
            prune(self.source,self.archive,True)
        self.assertEqual((first / 'new-note').read_text(encoding='utf-8'),'keep')
