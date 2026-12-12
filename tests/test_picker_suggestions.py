"""The browser and CLI must replay the same saved evidence, including after undo."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from support import run_bundle
from steam_library_toolkit.cli.review_classification import build_review
from steam_library_toolkit.sources.descriptions import parse_descriptions, record_descriptions
from steam_library_toolkit.storage.runs import manifest_path, publish_run, resolve_artifact
from steam_library_toolkit.web.server import PickerLibrary, create_server


class PickerSuggestionsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.target = Path(tmp.name) / 'games.json'
        self.pointer = manifest_path(self.target)
        self.library = PickerLibrary(self.target, edit=True)
        rows, audit = run_bundle('original', range(1, 7))
        metadata = audit['metadata'] = {}
        for row in rows:
            row['genres'] = ['Action', 'Casual']
            aid = row['appid']
            if aid != 6:
                entry = dict(state='success', source='store_api', identity_state='matched', cache_hit=False,
                             requested_appid=aid, returned_appid=aid, fetched_at=1000, read_at=1000)
                block = parse_descriptions({'short_description': 'UNEXPORTED puzzle game',
                                            'about_the_game': 'a puzzle game'})
                record_descriptions(aid, {'app_type': 'game', 'descriptions': block}, entry, metadata)
        records = metadata['description_evidence']
        records['2']['historical'] = True
        records['3']['rule_version'] = 'description-v1'
        records['4']['returned_appid'] = 1
        rules = {'5': {'main_category': 'RPG', 'reason': 'already checked'},
                 '1': {'developers': ['Studio'], 'reason': 'manufacturer only'}}
        publish_run(self.target, rows, audit, overrides=rules)

    def update_pointer(self, **updates):
        manifest = json.loads(self.pointer.read_bytes())
        self.pointer.write_text(json.dumps({**manifest, **updates}), encoding='utf-8')

    def rewrite(self, name, content):
        path = resolve_artifact(self.target, name)
        path.write_bytes(content)
        files = json.loads(self.pointer.read_bytes())['files']
        files[name] = hashlib.sha256(content).hexdigest()
        self.update_pointer(files=files)

    def previews(self):
        report = build_review(self.target, descriptions='full')[0]
        page = PickerLibrary(self.target).read()
        self.assertNotIn('editor', page['run'])
        self.assertEqual(page['run']['description_preview'], report['description_preview'])
        expected = {str(r['appid']): {**r['description_preview'], 'main_category': r['table']['main_category']}
                    for r in report['items']}
        actual = {g['appid']: g['description_preview'] for g in page['games'] if 'description_preview' in g}
        self.assertEqual(actual, expected)
        self.assertFalse(any('review_rule' in g for g in page['games']))
        return actual

    def test_offline_preview_never_exports_raw_text_or_frozen_rules(self):
        with patch('steam_library_toolkit.sources.store.get_response', side_effect=AssertionError):
            actual = self.previews()
        self.assertEqual({k: v['decision'] for k, v in actual.items()},
                         {'1': 'suggest', '2': 'historical', '3': 'version_mismatch',
                          '4': 'invalid', '6': 'unavailable'})
        self.assertEqual(actual['1']['confidence'], 'high')
        self.assertEqual(actual['1']['candidate'], '休闲/益智')
        self.assertNotIn('UNEXPORTED', json.dumps(PickerLibrary(self.target).read()))
        self.assertNotIn('applied_override', json.dumps(actual))

    def submit(self, **change):
        before = self.pointer.read_bytes()
        request = {'appid': '1', 'revision': self.library.read()['run']['editor']['revision'], **change}
        preview = self.library.editor.change(request)
        self.assertEqual(before, self.pointer.read_bytes())
        self.library.editor.change({**request, 'preview': preview['preview']}, apply=True)
        self.assertNotEqual(before, self.pointer.read_bytes())

    def test_adopt_and_keep_confirm_only_one_game_and_undo_restores_queue(self):
        original = self.previews()
        for key in ('candidate', 'main_category'):
            with self.subTest(choice=key):
                rule = {'main_category': original['1'][key], 'reason': 'verified', 'developers': ['Studio']}
                self.submit(action='edit', rule=rule)
                self.assertEqual(self.previews(), {k: v for k, v in original.items() if k != '1'})
                self.assertEqual(self.library.read()['run']['editor']['undo_appid'], '1')
                self.submit(action='undo')
                self.assertEqual(self.previews(), original)
                game = next(g for g in self.library.read()['games'] if g['appid'] == '1')
                self.assertEqual(game['review_rule'], {'developers': ['Studio'], 'reason': 'manufacturer only'})

    def test_legacy_artifacts_and_no_description_evidence(self):
        original = json.loads(self.pointer.read_bytes())['files']
        for name in ('classified.json', 'classification_overrides.json'):
            with self.subTest(missing=name):
                self.update_pointer(files={k: v for k, v in original.items() if k != name})
                page = self.library.read()
                self.assertEqual(len(page['games']), 6)
                self.assertNotIn('description_preview', page['run'])
                self.assertNotIn('editor', page['run'])
        self.update_pointer(files=original)
        publish_run(self.target, *run_bundle('fresh', range(1, 7)))
        run = self.library.read()['run']
        self.assertIn('editor', run)
        self.assertNotIn('description_preview', run)

    def reject_both(self):
        with self.assertRaises(ValueError):
            build_review(self.target, descriptions='full')
        with self.assertRaises(ValueError):
            self.library.read()

    def test_reject_duplicate_rule_keys_even_with_valid_hash(self):
        self.rewrite('classification_overrides.json', b'{"schema_version":1,"apps":{},"apps":{}}')
        self.reject_both()

    def test_reject_rebound_table_from_different_run(self):
        table = json.loads(resolve_artifact(self.target, 'classified.json').read_bytes())
        table[0]['run_id'] = 'another'
        self.rewrite('classified.json', json.dumps(table).encode())
        self.reject_both()

    def test_no_descriptions_does_not_bypass_review_input_checks(self):
        publish_run(self.target, *run_bundle('no-descriptions', range(1, 7)))
        table = json.loads(resolve_artifact(self.target, 'classified.json').read_bytes())
        table[0]['run_id'] = 'another'
        self.rewrite('classified.json', json.dumps(table).encode())
        self.reject_both()
        with self.assertRaisesRegex(ValueError, 'REVIEW_RUN_MISMATCH'):
            PickerLibrary(self.target).read()

    def test_reject_status_mismatch(self):
        self.update_pointer(library_status='suspicious_change')
        self.reject_both()

    def test_cancelled_library_request_closes_only_that_response(self):
        from unittest.mock import Mock
        with create_server(self.library, 0) as server:
            respond = server.RequestHandlerClass.respond
            handler = Mock(command='GET', close_connection=False)
            handler.wfile.write.side_effect = ConnectionAbortedError()
            respond(handler, 200, '{}')
            self.assertTrue(handler.close_connection)
            handler.wfile.write.side_effect = OSError('unexpected error')
            with self.assertRaises(OSError):
                respond(handler, 200, '{}')

    def test_missing_account_does_not_expose_suggestions_or_edits(self):
        name = 'steam_library.audit.json'
        audit = json.loads(resolve_artifact(self.target, name).read_bytes())
        self.rewrite(name, json.dumps({**audit, 'steam_id': None}).encode())
        self.update_pointer(steam_id=None)
        run = self.library.read()['run']
        self.assertNotIn('description_preview', run)
        self.assertNotIn('editor', run)
        with self.assertRaisesRegex(ValueError, 'UNVERIFIED_MEMBERSHIP'):
            build_review(self.target, descriptions='full')
