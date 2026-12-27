"""Browser diagnostics use only attributable attempts on the active collection."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import uuid

from steam_library_toolkit.storage.collection import _local_origin
from steam_library_toolkit.storage.failures import diagnose, latest_failure
from steam_library_toolkit.storage.runs import read_generation
from steam_library_toolkit.storage.stability import stability
from test_collection_baseline import interrupted_family
from test_derived_corrections import correct
from test_steam_families import ACCOUNT, payload


class LatestFailureTests(unittest.TestCase):
    def setUp(self):
        self.output = Path(self.enterContext(tempfile.TemporaryDirectory())) / 'games.json'
        self.root = self.output.parent / '.games.failed-runs'
        self.origin = uuid.uuid4().hex
        self.audit = {'run_id': self.origin, 'steam_id': ACCOUNT, 'membership': 'accessible_snapshot',
                      'collection_baseline': {'run_id': self.origin, 'generated_at': '2020-01-01T00:00:00Z'}}

    def record(self, **updates):
        key = uuid.uuid4().hex
        report = dict(schema_version=2, association='matched', status='failed',
                      run_id=key, start_run_id=self.origin, baseline_run_id=self.origin,
                      requested_membership='accessible_snapshot', publication_target='not_reached',
                      started_at='2020-01-01T00:01:00Z', finished_at='2020-01-01T00:02:00Z',
                      stage='family', error_code='FAMILY_SOURCE_FAILED',
                      sources={'client_library': {'state': 'complete', 'count': 1, 'error_code': None},
                               'family_library': {'state': 'partial', 'count': 0, 'error_code': 'FAMILY_LIST_CHANGED'}})
        report.update(updates)
        path = self.root / key / 'diagnostic.json'
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(report), encoding='utf-8')
        return path

    def latest(self):
        return latest_failure(self.output, self.audit, self.origin)

    def test_time_order_and_projection_ignore_mtime_and_raw_fields(self):
        self.assertIsNone(self.latest())
        self.assertFalse(self.root.exists())
        path = self.record(finished_at='2020-01-01T08:02:00.001+08:00', error_code='HTTP_503',
                           producer={'note': 'PRIVATE'})
        self.record(finished_at='2020-01-01T00:03:00Z', sources={'family_library': {'note': ACCOUNT}})
        os.utime(path, (1, 1))
        self.record()
        self.record(finished_at='2020-01-01T00:05:00Z', association='unauthenticated')
        with patch('steam_library_toolkit.storage.failures._current') as read:
            self.assertEqual(self.latest(), {'finished_at': '2020-01-01T00:02:00.001000+00:00',
                                             'error_code': 'HTTP_503', 'stage': 'family'})
            read.assert_not_called()
        self.assertIsNone(latest_failure(self.output, self.audit, None))
        self.assertIsNone(latest_failure(self.output, self.audit, uuid.uuid4().hex))

    def test_different_outcomes_at_same_instant_are_ambiguous(self):
        self.record()
        self.record(error_code='HTTP_429')
        self.assertIsNone(self.latest())
        self.record(finished_at='2020-01-01T00:02:01Z', error_code='HTTP_503')
        self.assertEqual(self.latest()['error_code'], 'HTTP_503')

    def test_untrustworthy_times_are_excluded(self):
        for change in ({'finished_at': None}, {'finished_at': 'not-a-time'},
                       {'finished_at': '2020-01-01T00:02:00'}, {'started_at': '2020-01-01T00:05:00Z'},
                       {'started_at': '2019-12-31T23:59:59Z'}, {'finished_at': '9999-12-31T00:00:00Z'},
                       {'started_at': '2020-01-01T00:00:00Z', 'finished_at': '2020-01-01T00:00:00Z'}):
            self.record(**change)
        self.assertIsNone(self.latest())

    def test_unconfirmed_foreign_and_conflicting_records_do_not_count(self):
        for change in ({'run_id': uuid.uuid4().hex}, {'schema_version': 1}, {'status': 'ok'},
                       {'association': 'unauthenticated'}, {'association': 'account_conflict'},
                       {'publication_target': 'candidates'}, {'publication_target': 'requested_candidates'},
                       {'requested_membership': 'client_snapshot'}, {'stage': 'sources'}, {'stage': 'PRIVATE'},
                       {'error_code': 'PRIVATE'}, {'error_code': 'ACCOUNT_MISMATCH'}, {'steam_id': ACCOUNT},
                       {'sources': {'web_api': {'state': 'account_mismatch'}}},
                       {'start_run_id': uuid.uuid4().hex}, {'baseline_run_id': uuid.uuid4().hex}):
            self.record(**change)
        self.assertIsNone(self.latest())

    def test_bad_paths_invalid_json_duplicate_keys_and_large_files_are_skipped(self):
        bad = self.record()
        bad.parent.rename(self.root / 'fake')
        self.record().write_bytes(b'{' * 256)
        self.record().write_bytes(b'[' * 4000 + b']' * 4000)
        duplicate = self.record()
        duplicate.write_bytes(b'{"association":"unauthenticated",' + duplicate.read_bytes()[1:])
        oversized = self.record()
        oversized.write_bytes(oversized.read_bytes() + b' ' * 65536)
        linked = self.record()
        (self.output.parent / 'alias.json').hardlink_to(linked)
        self.assertIsNone(self.latest())
        self.record()
        self.assertEqual(self.latest()['stage'], 'family')

    def test_root_directory_and_file_links_are_never_accepted(self):
        path = self.record()
        for linked in (self.root, path.parent, path):
            for check in ('is_symlink', 'is_junction'):
                with self.subTest(linked=linked, check=check), patch.object(Path, check, lambda p: p == linked):
                    self.assertIsNone(self.latest())

    def test_bad_evidence_cannot_be_linked_by_any_reader(self):
        from test_history_changes import HistoryChangesTests
        case = HistoryChangesTests()
        self.addCleanup(case.doCleanups)
        case.setUp()
        case.publish(payload())
        case.publish(interrupted_family(), fails=True)
        diagnostic, = case.root.glob('.games.failed-runs/*/diagnostic.json')
        original = json.loads(diagnostic.read_bytes())
        directory, data = read_generation(case.output)
        audit = data['steam_library.audit.json']
        active = _local_origin(directory, audit)
        before = case.output.read_bytes()
        sources = original['sources']
        missing_family = {key: v for key, v in sources.items() if key != 'family_library'}
        for change in (
                {'sources': {}}, {'sources': missing_family},
                {'sources': {**sources, 'client_last_played_times': {
                    'state': 'unavailable', 'count': 1, 'error_code': None}}},
                {'sources': {**sources, 'client_library': {**sources['client_library'], 'count': True}}},
                {'sources': {**sources, 'family_library': {**sources['family_library'], 'error_code': 'PRIVATE'}}},
                {'started_at': '2000-01-01T00:00:00Z'}, {'finished_at': '9999-01-01T00:00:00Z'},
                {'required_pics_error': 'PICS_CACHE_TIMEOUT'}):
            with self.subTest(change=change):
                diagnostic.write_text(json.dumps({**original, **change}), encoding='utf-8')
                report = diagnose(case.output, diagnostic.parent.name)
                self.assertEqual((report['association'], report['relation'], report['evidence']),
                                 ('unverified', 'unknown', 'invalid'))
                self.assertNotIn('baseline_run_id', report)
                self.assertIsNone(latest_failure(case.output, audit, active))
                self.assertIsNone(stability(case.output)['diagnostics']['matched'])
        diagnostic.write_text(json.dumps(original), encoding='utf-8')
        self.assertEqual(diagnose(case.output, diagnostic.parent.name)['association'], 'matched')
        self.assertEqual(latest_failure(case.output, audit, active)['error_code'], 'FAMILY_SOURCE_FAILED')
        self.assertEqual(stability(case.output)['diagnostics']['matched'], 1)
        self.assertEqual(case.output.read_bytes(), before)

    def test_real_failure_survives_browser_undo_but_not_broken_history_or_recollection(self):
        # Use the synthetic helper and the same real collection CLI as the change tests.
        from test_history_changes import HistoryChangesTests
        case = HistoryChangesTests()
        self.addCleanup(case.doCleanups)
        case.setUp()
        case.publish(payload())
        correct(case.output, 1, '策略')
        edit, _ = read_generation(case.output)
        case.publish(interrupted_family(), fails=True)
        diagnostic, = case.root.glob('.games.failed-runs/*/diagnostic.json')
        correct(case.output, 1)

        def current_failure():
            directory, files = read_generation(case.output)
            audit = files['steam_library.audit.json']
            return latest_failure(case.output, audit, _local_origin(directory, audit))

        self.assertEqual(current_failure()['error_code'], 'FAMILY_SOURCE_FAILED')
        report = diagnose(case.output, diagnostic.parent.name)
        self.assertEqual(report['relation'], 'same_baseline')
        # A matching collection alone cannot place a failure before its starting browser edit.
        raw = diagnostic.read_bytes()
        invalid = dict(json.loads(raw), started_at=report['collected_at'])
        diagnostic.write_text(json.dumps(invalid), encoding='utf-8')
        self.assertIsNone(current_failure())
        self.assertEqual(diagnose(case.output, diagnostic.parent.name)['relation'], 'unknown')
        self.assertIsNone(stability(case.output)['diagnostics']['matched'])
        diagnostic.write_bytes(raw)
        path = edit / 'steam_library.audit.json'
        original = path.read_bytes()
        for change in ({'steam_id': '76561198000000002'}, {'operation': 'metadata_enrichment'},
                       {'publication': {'kind': 'candidates'}}):
            path.write_text(json.dumps({**json.loads(original), **change}), encoding='utf-8')
            self.assertIsNone(current_failure())
        path.write_bytes(original)
        case.publish(payload())
        self.assertIsNone(current_failure())
