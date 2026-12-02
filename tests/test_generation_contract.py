import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from support import run_bundle
from steam_library_toolkit.storage.runs import publish_run, resolve_artifact, manifest_path, load_library
from steam_library_toolkit.cli.reclassify import reclassify
from steam_library_toolkit.cli.enrich import enrich
from steam_library_toolkit.web.server import PickerLibrary
from steam_library_toolkit.sources.observation import utc_timestamp


class GenerationContractTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / 'source.json'
        publish_run(self.source, *run_bundle('original'))
        self.pointer = manifest_path(self.source)
        self.directory = resolve_artifact(self.source).parent

    def alter(self, name, change, *, bind=True):
        path = self.directory / name
        value = json.loads(path.read_bytes())
        change(value)
        path.write_text(json.dumps(value), encoding='utf-8')
        manifest = json.loads(self.pointer.read_bytes())
        if bind:
            manifest['files'][name] = hashlib.sha256(path.read_bytes()).hexdigest()
        else:
            manifest['files'].pop(name)
        self.pointer.write_text(json.dumps(manifest), encoding='utf-8')

    def test_picker_requires_bound_audit_and_classified_payloads(self):
        for name, change in (
            ('steam_library.audit.json', lambda value: value.update(steam_id='76561198000000002')),
            ('steam_library_classified.json', lambda value: value[0].update(name='unbound')),
        ):
            with self.subTest(name=name):
                raw, manifest = (self.directory / name).read_bytes(), self.pointer.read_bytes()
                self.alter(name, change, bind=False)
                with self.assertRaisesRegex(ValueError, 'GENERATION_INVALID'):
                    PickerLibrary(self.source).read()
                (self.directory / name).write_bytes(raw)
                self.pointer.write_bytes(manifest)

    def test_mixed_run_is_rejected_by_read_and_rebuild_before_store_access(self):
        self.alter('steam_library.json', lambda value: value[0].update(run_id='foreign'))
        with patch('steam_library_toolkit.cli.enrich.cached_store_details') as store:
            for action in (lambda: load_library(self.source), lambda: PickerLibrary(self.source).read(),
                           lambda: reclassify(self.source, self.root / 'rebuilt.json'),
                           lambda: enrich(self.source, self.root / 'enriched.json')):
                with self.assertRaisesRegex(ValueError, 'GENERATION_MISMATCH'):
                    action()
            store.assert_not_called()

    def test_pointer_account_and_type_summary_are_checked(self):
        before = self.pointer.read_bytes()
        manifest = json.loads(before)
        manifest['steam_id'] = '76561198000000002'
        self.pointer.write_text(json.dumps(manifest), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'ACCOUNT_MISMATCH'):
            PickerLibrary(self.source).read()
        self.pointer.write_bytes(before)
        self.alter('steam_library.audit.json', lambda value: value['summary'].update(types={'game': 999}))
        with self.assertRaisesRegex(ValueError, 'SCHEMA_INVALID'):
            load_library(self.source)

    def test_invalid_generation_names_cannot_change_old_pointer_or_write_paths(self):
        before = {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        for run in ('../escaped', '..\\escaped', '/absolute', '', '.', 'with:colon', 'trailing.'):
            with self.subTest(run=run), self.assertRaisesRegex(ValueError, 'GENERATION_INVALID'):
                publish_run(self.source, *run_bundle(run))
        self.assertEqual(before, {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob('*') if p.is_file()})
        self.assertFalse((self.root / 'escaped').exists())
        self.assertEqual(load_library(self.source)[0]['run_id'], 'original')

    def test_datetime_utc_overflow_is_unavailable(self):
        for value in ('0001-01-01T00:00:00+14:00', '9999-12-31T23:59:59-14:00'):
            self.assertIsNone(utc_timestamp(value))
        self.assertEqual(utc_timestamp('2026-12-02T08:00:00+08:00'), '2026-12-02T00:00:00+00:00')
