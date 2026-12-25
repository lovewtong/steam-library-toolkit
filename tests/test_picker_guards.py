"""Synthetic picker runs. Verify every artifact and never cache a prior response."""
from collections import Counter
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import hmac
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from support import run_bundle
from steam_library_toolkit.cli import picker
from steam_library_toolkit.storage.runs import manifest_path, publish_run, read_generation
from steam_library_toolkit.web.review import ReviewConflict
from steam_library_toolkit.web.server import PickerLibrary, create_server


class PickerGuardTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.source = self.root / 'fixture.json'
        publish_run(self.source, *run_bundle('first'), overrides={})
        self.pointer = manifest_path(self.source)
        self.manifest = json.loads(self.pointer.read_bytes())
        self.directory = self.root / self.manifest['path']

    def cli(self, *args):
        argv = ['picker', '--input', str(self.source), *map(str, args)]
        with patch('sys.argv', argv), patch.object(picker, 'ROOT', self.root), redirect_stdout(io.StringIO()):
            picker.main()

    def test_one_read_per_manifest_entry_and_pointer_rechecked(self):
        reads = Counter()
        original = Path.read_bytes

        def record(path):
            if path == self.pointer or path.parent == self.directory:
                reads[path.name] += 1
            return original(path)

        with patch.object(Path, 'read_bytes', record):
            PickerLibrary(self.source).read()
        self.assertEqual(reads, {**dict.fromkeys(self.manifest['files'], 1), self.pointer.name: 2})

    def test_summary_and_render_reject_unrequested_corruption_and_mixed_tables(self):
        library = PickerLibrary(self.source)
        self.assertEqual(library.read(summary_only=True)['run']['run_id'], 'first')
        extra = self.directory / 'summary.json'
        original = extra.read_bytes()
        extra.write_bytes(original + b' ')
        for summary in (True, False):
            with self.assertRaisesRegex(ValueError, 'GENERATION_INVALID'):
                library.read(summary_only=summary)
        extra.write_bytes(original)
        table = self.directory / 'classified.json'
        rows = json.loads(table.read_bytes())
        rows[0]['run_id'] = 'different'
        table.write_bytes(json.dumps(rows).encode())
        self.manifest['files'][table.name] = hashlib.sha256(table.read_bytes()).hexdigest()
        self.pointer.write_bytes(json.dumps(self.manifest).encode())
        for summary in (True, False):
            with self.assertRaisesRegex(ValueError, 'REVIEW_RUN_MISMATCH'):
                library.read(summary_only=summary)

    def test_optional_artifacts_are_bound_and_manifest_paths_must_be_local(self):
        (self.directory / 'unbound.json').write_text('[]', encoding='utf-8')
        _, data = read_generation(self.source, optional=('unbound.json',))
        self.assertNotIn('unbound.json', data)
        with self.assertRaisesRegex(ValueError, 'GENERATION_INVALID'):
            read_generation(self.source, 'unbound.json')
        self.manifest['files']['../outside'] = 'invalid'
        self.pointer.write_bytes(json.dumps(self.manifest).encode())
        with self.assertRaisesRegex(ValueError, 'GENERATION_INVALID'):
            read_generation(self.source)

    def test_editor_rejects_bad_json_types_non_ascii_and_mismatched_signatures(self):
        library = PickerLibrary(self.source, edit=True)
        request = {'action': 'edit', 'appid': '1', 'revision': library.read()['run']['editor']['revision'],
                   'rule': {'main_category': '策略', 'reason': 'fixture'}}
        before = self.pointer.read_bytes()
        with patch.object(hmac, 'compare_digest', wraps=hmac.compare_digest) as compare:
            preview = library.editor.change(request)['preview']
            compare.assert_called_with(request['revision'], request['revision'])
            for invalid in (None, True, 1, {}, [], '错误', '0' * 64):
                with self.subTest(invalid=invalid):
                    with self.assertRaisesRegex(ReviewConflict, '运行已更换'):
                        library.editor.change({**request, 'revision': invalid})
                    with self.assertRaisesRegex(ReviewConflict, '先预览'):
                        library.editor.change({**request, 'preview': invalid}, apply=True)
            compare.assert_called_with(preview, '0' * 64)
        self.assertEqual(self.pointer.read_bytes(), before)

    def test_editor_binds_preview_to_the_pointer_it_loaded(self):
        editor = PickerLibrary(self.source, edit=True).editor
        before = self.pointer.read_bytes()

        def switch(*args, **kwargs):
            self.pointer.write_bytes(before + b' ')
            return read_generation(*args, **kwargs)

        with patch('steam_library_toolkit.web.review.read_generation', side_effect=switch):
            with self.assertRaisesRegex(ValueError, 'GENERATION_MISMATCH'):
                editor.change({})

    def test_serve_validates_before_binding_without_filtering_or_reading_appinfo(self):
        flags = ['--serve', '--no-browser', '--appinfo', self.root / 'missing.vdf']
        with patch('steam_library_toolkit.web.server.create_server') as create, \
                patch.object(picker, 'filter_games') as filtered, \
                patch('steam_library_toolkit.web.server._attach_suggestions') as attach, \
                redirect_stderr(io.StringIO()) as error:
            self.cli(*flags)
            self.assertIn('--appinfo', error.getvalue())
            filtered.assert_not_called()
            attach.assert_not_called()
            library = create.call_args.args[0]
            publish_run(self.source, *run_bundle('next'), overrides={})
            self.assertEqual(library.read()['run']['run_id'], 'next')
            attach.assert_called_once()
            (self.root / '.fixture.runs' / 'next' / 'classified.md').write_bytes(b'bad')
            with self.assertRaises(SystemExit):
                self.cli(*flags)
            create.assert_called_once()

    def test_active_choice_uses_only_the_selected_page_for_run_information(self):
        first, second = PickerLibrary(self.source), PickerLibrary(self.source)
        with create_server(first, 0, extra_libraries=[second]) as server, \
                patch.object(first, 'read', wraps=first.read) as read:
            handler = Mock(path='/api/libraries?active=0')
            server.RequestHandlerClass.do_GET(handler)
            choices = json.loads(handler.respond.call_args.args[1])
            self.assertEqual(choices[0], {'id': '0', 'name': self.source.name})
            self.assertEqual(choices[1]['run_id'], 'first')
            read.assert_not_called()
            handler.path = '/api/libraries'
            server.RequestHandlerClass.do_GET(handler)
            self.assertEqual(json.loads(handler.respond.call_args.args[1])[0]['run_id'], 'first')
            read.assert_called_once()

    def test_custom_guide_output_requires_export_and_rejects_source_aliases(self):
        target = self.root / 'chosen.md'
        self.cli('--export-collections', '--guide-output', target)
        self.assertIn('AppID: 1', target.read_text(encoding='utf-8'))
        self.assertFalse((self.root / 'steam_collections_guide.md').exists())
        before = self.pointer.read_bytes()
        with redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                self.cli('--guide-output', target)
            for path in (self.pointer, self.source, self.directory / 'summary.json'):
                with self.assertRaises(SystemExit):
                    self.cli('--export-collections', '--guide-output', path)
        self.assertEqual(self.pointer.read_bytes(), before)
        self.assertEqual(read_generation(self.source)[0], self.directory)

    def test_guide_cannot_turn_missing_library_sidecars_into_directories(self):
        self.source = self.root / 'plain.json'
        self.source.write_text('[{"appid": 1, "name": "Fixture", "app_type": "game"}]', encoding='utf-8')
        before = PickerLibrary(self.source).read()
        for sidecar in (manifest_path(self.source), self.source.with_suffix('.audit.json')):
            with self.subTest(name=sidecar.name), redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):
                    self.cli('--export-collections', '--guide-output', sidecar / 'guide.md')
                self.assertFalse(sidecar.exists())
                self.assertEqual(PickerLibrary(self.source).read(), before)

    def test_guide_cannot_replace_or_occupy_collection_locks(self):
        from steam_library_toolkit.storage.lock import collection_lock

        locks = [self.source.with_suffix(s) for s in ('.collect.lock', '.candidates.collect.lock')]
        with redirect_stderr(io.StringIO()):
            for path in locks:
                self.assertFalse(path.exists())
                with self.assertRaises(SystemExit):
                    self.cli('--export-collections', '--guide-output', path / 'guide.md')
                self.assertFalse(path.exists())
            with collection_lock(self.source):
                for path in locks:
                    prior = path.stat()
                    with self.assertRaises(SystemExit):
                        self.cli('--export-collections', '--guide-output', path)
                    self.assertEqual(path.stat().st_ino, prior.st_ino)

    def test_guide_protects_additional_inputs_and_aliases(self):
        other = self.root / 'second.json'
        publish_run(other, *run_bundle('other'), overrides={})
        original = other.read_bytes()
        flags = ['--serve', '--also-input', other, '--export-collections', '--guide-output']
        with redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                self.cli(*flags, other)
            link = self.root / 'link.md'
            try:
                link.symlink_to(other)
            except OSError:
                pass  # Windows can require elevated privileges for symlinks.
            else:
                with self.assertRaises(SystemExit):
                    self.cli(*flags, link)
                self.assertTrue(link.is_symlink())
            alias = self.root / 'alias.md'
            alias.hardlink_to(other)
            with self.assertRaises(SystemExit):
                self.cli(*flags, alias)
            self.assertTrue(alias.samefile(other))
        self.assertEqual(other.read_bytes(), original)
