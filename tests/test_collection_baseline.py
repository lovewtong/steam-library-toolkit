"""Offline collection/derivation/diagnostic scenarios with synthetic Steam results."""
import contextlib
from copy import deepcopy
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import uuid

from steam_library_toolkit.cli import collect, history
from steam_library_toolkit.cli.enrich import enrich
from steam_library_toolkit.cli.reclassify import reclassify
from steam_library_toolkit.sources.reconcile import atomic_json, utc_now
from steam_library_toolkit.storage.failures import diagnose
from steam_library_toolkit.storage.lock import collection_lock
from steam_library_toolkit.storage.runs import manifest_path, publish_run, read_generation, save_failed_run
from steam_library_toolkit.storage.schema import validate_artifacts
from test_derived_corrections import correct
from test_steam_families import ACCOUNT, collected, payload


def interrupted_family():
    data = payload()
    data['family'] = {'state': 'partial', 'error_code': 'FAMILY_LIST_CHANGED'}
    return data


def audit(output):
    return read_generation(output)[1]['steam_library.audit.json']


class CollectionBaselineTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.output = Path(temp.name) / 'games.json'
        self.pointer = manifest_path(self.output)
        self.meta = self.enterContext(patch('steam_library_toolkit.storage.runs.new_run_metadata',
            side_effect=lambda: {'run_id': uuid.uuid4().hex, 'started_at': utc_now(), 'producer': {}}))
        self.enterContext(patch('steam_library_toolkit.cli.collect.load_config', return_value={}))
        self.enterContext(patch('steam_library_toolkit.cli.collect.get_owned_games', side_effect=ValueError))

    def invoke(self, data, *args, output=None, exit_code=0):
        output = output or self.output
        self.temp_log = io.StringIO()
        argv = ['collect', '-o', str(output), '--no-store', '--local-session', *args]
        with patch.object(sys, 'argv', argv), patch.object(collect, 'collect_client',
                side_effect=data if callable(data) or isinstance(data, BaseException) else [data]) as client, \
                contextlib.redirect_stdout(self.temp_log), contextlib.redirect_stderr(self.temp_log):
            if exit_code:
                with self.assertRaises(SystemExit) as stopped:
                    collect.main()
                self.assertEqual(stopped.exception.code, exit_code, self.temp_log.getvalue())
            else:
                collect.main()
        return client

    def failed_attempt(self, data=None, *args, output=None, exit_code=1):
        output = output or self.output
        folder = output.parent / ('.' + output.stem + '.failed-runs')
        before = set(folder.glob('*/diagnostic.json'))
        self.invoke(data if data is not None else interrupted_family(), *args, output=output, exit_code=exit_code)
        path, = set(folder.glob('*/diagnostic.json')) - before
        raw = path.read_text(encoding='utf-8')
        record = json.loads(raw)
        self.assertEqual(path.parent.name, record['run_id'])
        for private in (ACCOUNT, 'PRIVATE_TOKEN', 'steam_id', 'evidence_sha256', str(output), 'Family Game'):
            self.assertNotIn(private, raw)
        return record

    def test_family_failure_across_edit_undo_and_new_collection(self):
        self.invoke(payload())
        base = audit(self.output)
        origin = base['run_id']
        self.assertEqual(base['collection_baseline']['run_id'], origin)
        before = self.pointer.read_bytes()
        failure = self.failed_attempt()
        self.assertEqual(before, self.pointer.read_bytes())
        self.assertEqual(self.meta.call_count, 2)
        self.assertEqual((failure['stage'], failure['association'], failure['error_code']),
                         ('family', 'matched', 'FAMILY_SOURCE_FAILED'))
        self.assertEqual(failure['sources']['family_library']['error_code'], 'FAMILY_LIST_CHANGED')
        self.assertEqual(failure['start_run_id'], failure['baseline_run_id'])
        correct(self.output, 1, '策略')
        edited = audit(self.output)
        self.assertNotEqual(edited['run_id'], origin)
        another = self.failed_attempt()
        self.assertEqual(another['start_run_id'], edited['run_id'])
        self.assertEqual(another['baseline_run_id'], origin)
        correct(self.output, 1)
        for record in (failure, another):
            result = diagnose(self.output, record['run_id'])
            self.assertEqual(result['relation'], 'same_baseline')
            self.assertEqual(result['collected_at'], base['generated_at'])
            self.assertTrue(result['run_changed'])
        self.invoke(payload())
        self.assertNotEqual(audit(self.output)['collection_baseline']['run_id'], origin)
        self.assertEqual(diagnose(self.output, failure['run_id'])['relation'], 'different_baseline')

    def test_unconfirmed_and_foreign_accounts_never_inherit_an_association(self):
        self.invoke(payload())
        before = self.pointer.read_bytes()
        wrong = interrupted_family()
        wrong['steam_id'] = '76561198000000002'
        mismatch = interrupted_family()
        mismatch['family'] = {'state': 'account_mismatch'}
        for data, flags, reason in ((OSError(), ('--account', ACCOUNT), 'unauthenticated'),
                                    (wrong, (), 'account_conflict'), (mismatch, (), 'account_conflict'),
                                    (payload(), ('--no-family',), 'scope_changed')):
            record = self.failed_attempt(data, *flags)
            self.assertEqual(record['association'], reason)
            self.assertNotIn('baseline_run_id', record)
            self.assertNotIn('start_run_id', record)
            self.assertEqual(diagnose(self.output, record['run_id'])['relation'], 'unknown')
            self.assertEqual(self.pointer.read_bytes(), before)

    def test_candidate_and_legacy_runs_never_supply_a_baseline(self):
        self.assertEqual(self.failed_attempt()['association'], 'no_current')
        data = payload()
        data['client'] = {'state': 'partial'}
        self.invoke(data)
        candidate = self.output.with_suffix('.candidates.json')
        self.assertFalse(self.pointer.exists())
        self.assertNotIn('collection_baseline', audit(candidate))
        self.assertEqual(self.failed_attempt(output=candidate)['association'], 'no_baseline')
        publish_run(self.output, *collected())
        self.assertEqual(self.failed_attempt()['association'], 'no_baseline')
        correct(self.output, 1, '策略')
        self.assertNotIn('collection_baseline', audit(self.output))

    def test_automatic_fallback_cannot_replace_a_verified_library_at_the_candidate_path(self):
        self.invoke(payload())
        target = self.output.with_suffix('.candidates.json')
        self.invoke(payload(), output=target)
        before = [p.read_bytes() for p in (self.pointer, manifest_path(target), target)]
        candidate = payload()
        candidate['client'] = {'state': 'partial'}
        record = self.failed_attempt(candidate)
        self.assertEqual(record['error_code'], 'CANDIDATE_TARGET_CONFLICT')
        self.assertEqual(record['publication_target'], 'candidates')
        self.assertEqual(diagnose(self.output, record['run_id'])['publication_target'], 'candidates')
        self.assertEqual([p.read_bytes() for p in (self.pointer, manifest_path(target), target)], before)
        self.invoke(candidate, '--allow-candidates', output=target)
        self.assertNotIn('collection_baseline', audit(target))
        self.invoke(candidate)
        self.assertEqual(audit(target)['membership'], 'candidate_union')
        self.assertEqual(self.pointer.read_bytes(), before[0])

    def test_anonymous_text_import_does_not_replace_another_anonymous_candidate(self):
        apps = self.output.with_name('apps.txt')
        target = self.output.with_suffix('.candidates.json')
        argv = ['collect', '--apps-file', str(apps), '--no-api', '--no-store', '-o', str(self.output)]
        with patch.object(sys, 'argv', argv), contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            apps.write_text('10 First', encoding='utf-8')
            collect.main()
            before = manifest_path(target).read_bytes()
            apps.write_text('20 Second', encoding='utf-8')
            with self.assertRaises(SystemExit) as stopped:
                collect.main()
        self.assertEqual(stopped.exception.code, 1)
        self.assertEqual(manifest_path(target).read_bytes(), before)
        self.assertEqual(json.loads(target.read_bytes())[0]['appid'], 10)
        path, = self.output.parent.glob('.games.failed-runs/*/diagnostic.json')
        self.assertEqual(json.loads(path.read_bytes())['error_code'], 'CANDIDATE_TARGET_CONFLICT')

    def test_no_family_scope_and_strict_failure(self):
        self.invoke(payload(), '--no-family')
        data = payload()
        data['api'] = {'state': 'unavailable', 'error_code': 'HTTP_503'}
        record = self.failed_attempt(data, '--no-family', '--strict')
        self.assertEqual(record['requested_membership'], 'client_snapshot')
        self.assertEqual(record['association'], 'matched')
        self.assertEqual(record['stage'], 'membership')
        self.assertEqual(record['error_code'], 'STRICT_SOURCE_FAILED')
        self.assertEqual(self.failed_attempt()['association'], 'scope_changed')

    def test_derivatives_and_single_generation_restore_do_not_certify_an_absent_origin(self):
        self.invoke(payload())
        base = audit(self.output)['collection_baseline']
        other = self.output.with_name('other.json')
        self.invoke(payload(), output=other)
        with patch('steam_library_toolkit.cli.enrich.cached_store_details', return_value=None):
            enrich(self.output, other)
        rebuilt = self.output.with_name('rebuilt.json')
        reclassify(other, rebuilt)
        for target in (other, rebuilt):
            self.assertEqual(audit(target)['collection_baseline'], base)
            self.assertEqual(self.failed_attempt(output=target)['association'], 'inherited')
        correct(self.output, 1, '策略')
        saved = history.copy_run(self.output, self.output.parent / 'backup')
        restored = history.copy_run(saved, self.output.parent / 'restore')
        target = restored.with_name('games.json')
        self.assertEqual(audit(target)['collection_baseline']['run_id'], base['run_id'])
        self.assertEqual(self.failed_attempt(output=target)['association'], 'inherited')

    def test_failure_rechecks_the_origin_after_an_edit(self):
        self.invoke(payload())
        directory, _ = read_generation(self.output)
        record = self.failed_attempt()
        correct(self.output, 1, '策略')
        (directory / 'steam_library.audit.json').write_bytes(b'{}')
        self.assertEqual(diagnose(self.output, record['run_id'])['relation'], 'unknown')
        self.assertEqual(self.failed_attempt()['association'], 'inherited')

    def test_invalid_flat_audit_is_not_a_current_or_a_reason_to_overwrite(self):
        self.output.write_bytes(b'[]')
        self.output.with_suffix('.audit.json').write_bytes(b'[]')
        report = self.failed_attempt(payload())
        self.assertEqual((report['error_code'], report['association']), ('GENERATION_INVALID', 'no_current'))
        self.assertEqual(self.output.read_bytes(), b'[]')
        self.assertFalse(self.pointer.exists())

    def test_corrupt_current_fails_before_authentication_or_rebinding(self):
        self.invoke(payload())
        directory, _ = read_generation(self.output)
        (directory / 'classified.csv').write_bytes(b'bad')
        before = self.pointer.read_bytes()
        self.invoke(payload(), exit_code=1).assert_not_called()
        self.assertEqual(before, self.pointer.read_bytes())
        path, = self.output.parent.glob('.games.failed-runs/*/diagnostic.json')
        record = json.loads(path.read_bytes())
        self.assertEqual((record['stage'], record['association']), ('baseline', 'unverified'))

    def test_lock_contention_does_not_read_current(self):
        self.invoke(payload())
        with collection_lock(self.output), patch('steam_library_toolkit.storage.runs.read_generation') as read:
            record = self.failed_attempt()
            read.assert_not_called()
        self.assertEqual((record['stage'], record['error_code'], record['association']),
                         ('lock', 'OUTPUT_BUSY', 'unverified'))

    def test_pointer_changed_during_attempt_is_never_attributed(self):
        self.invoke(payload())
        first = self.pointer.read_bytes()
        self.invoke(payload())

        def replace(*args, **kwargs):
            self.pointer.write_bytes(first)
            return interrupted_family()

        record = self.failed_attempt(replace)
        self.assertEqual(record['association'], 'pointer_changed')
        self.assertNotIn('baseline_run_id', record)
        self.assertEqual(self.pointer.read_bytes(), first)

    def test_cancel_before_and_after_the_commit_point(self):
        self.invoke(payload())
        first = self.pointer.read_bytes()
        record = self.failed_attempt(KeyboardInterrupt(), exit_code=130)
        self.assertEqual(record['error_code'], 'COLLECTION_INTERRUPTED')
        self.assertEqual(self.pointer.read_bytes(), first)

        def interrupt_export(path, value):
            if path == self.output:
                raise KeyboardInterrupt()
            atomic_json(path, value)

        with patch('steam_library_toolkit.storage.runs.atomic_json', side_effect=interrupt_export):
            self.invoke(payload(), exit_code=130)
        self.assertIn('已发布', self.temp_log.getvalue())
        self.assertNotEqual(self.pointer.read_bytes(), first)
        self.assertEqual(len(list(self.output.parent.glob('.games.failed-runs/*/diagnostic.json'))), 1)

    def test_published_then_interrupted_on_unlock_does_not_write_a_failure(self):
        @contextlib.contextmanager
        def interrupt_unlock(*args):
            yield
            raise KeyboardInterrupt()

        with patch('steam_library_toolkit.storage.lock.collection_lock', interrupt_unlock):
            self.invoke(payload(), exit_code=130)
        self.assertIn('已发布', self.temp_log.getvalue())
        self.assertTrue(self.pointer.exists())
        self.assertFalse((self.output.parent / '.games.failed-runs').exists())

    def test_candidate_interrupted_at_commit_is_not_a_failed_collection(self):
        data = payload()
        data['client'] = {'state': 'partial'}
        candidate = self.output.with_suffix('.candidates.json')

        def interrupt(path, value):
            atomic_json(path, value)
            if path == manifest_path(candidate):
                raise KeyboardInterrupt()

        with patch('steam_library_toolkit.storage.runs.atomic_json', side_effect=interrupt):
            self.invoke(data, exit_code=130)
        self.assertIn('已发布', self.temp_log.getvalue())
        self.assertNotIn('collection_baseline', audit(candidate))
        self.assertFalse(self.pointer.exists())
        self.assertFalse((self.output.parent / '.games.failed-runs').exists())

    def test_unrelated_candidate_never_masks_a_real_pointer_failure(self):
        self.invoke(payload())
        first = self.pointer.read_bytes()
        manifest_path(self.output.with_suffix('.candidates.json')).write_bytes(b'[]')

        def disk_full(path, value):
            if path == self.pointer:
                raise OSError('disk full')
            atomic_json(path, value)

        with patch('steam_library_toolkit.storage.runs.atomic_json', side_effect=disk_full):
            record = self.failed_attempt(payload())
        self.assertEqual((record['stage'], record['association']), ('publish', 'matched'))
        self.assertEqual(self.pointer.read_bytes(), first)

    def test_suspicious_removal_keeps_the_published_origin(self):
        self.invoke(payload())
        original = audit(self.output)['run_id']
        data = payload()
        data['family']['records'] = []
        data['family']['completeness'].update(family_state='not_member', returned_apps=0, eligible_games=0)
        record = self.failed_attempt(data)
        self.assertEqual((record['error_code'], record['stage']), ('SUSPICIOUS_REMOVAL', 'comparison'))
        self.assertEqual(record['baseline_run_id'], original)
        self.assertEqual(audit(self.output)['run_id'], original)

    def test_diagnostic_contradictions_and_missing_start_are_not_confirmation(self):
        self.invoke(payload())
        record = self.failed_attempt()
        path = self.output.parent / '.games.failed-runs' / record['run_id'] / 'diagnostic.json'
        for change in ({'start_run_id': uuid.uuid4().hex}, {'stage': 'sources'},
                       {'error_code': 'ACCOUNT_MISMATCH'}, {'requested_membership': 'client_snapshot'}):
            atomic_json(path, {**record, **change})
            self.assertEqual(diagnose(self.output, record['run_id'])['relation'], 'unknown')

    def test_derived_id_must_be_a_uuid_and_cannot_become_a_diagnostic_identity(self):
        self.invoke(payload())
        correct(self.output, 1, '策略')
        _, files = read_generation(self.output)
        rows, report = files['steam_library.json'], files['steam_library.audit.json']
        report['run_id'] = 'USER_' + ACCOUNT
        for row in rows:
            row['run_id'] = report['run_id']
        with self.assertRaisesRegex(ValueError, 'SCHEMA_INVALID'):
            validate_artifacts(rows, report)

    def test_baseline_semantics_are_checked_even_for_complete_client_lists(self):
        self.invoke(payload(), '--no-family')
        _, data = read_generation(self.output)
        rows, saved = data['steam_library.json'], data['steam_library.audit.json']
        for key, value in [('run_id', uuid.uuid4().hex), ('generated_at', '2026-01-01'), ('extra', 'x'),
                           ('membership', 'accessible_snapshot'), ('evidence_sha256', '0' * 64)]:
            report = deepcopy(saved)
            report['collection_baseline'][key] = value
            with self.assertRaisesRegex(ValueError, 'SCHEMA_INVALID'):
                validate_artifacts(rows, report)
        for key, value in [('count', 1.0), ('fetched_at', '2026-01-01')]:
            report = deepcopy(saved)
            report['sources']['client_library'][key] = value
            with self.assertRaisesRegex(ValueError, 'SCHEMA_INVALID'):
                validate_artifacts(rows, report)
        rows[0]['appid'] += 1
        with self.assertRaisesRegex(ValueError, 'SCHEMA_INVALID'):
            validate_artifacts(rows, saved)

    def test_exact_codes_only_and_legacy_diagnostics_are_unlinked(self):
        secret = 'USER_' + ACCOUNT
        path = save_failed_run(self.output, {'sources': {
            'family_library': {'error_code': secret, 'count': int(ACCOUNT)},
            'client_library': {'error_code': 'HTTP_503', 'state': 'unavailable'}}}, 'PRIVATE_TOKEN_123')
        raw = path.read_bytes()
        self.assertNotIn(ACCOUNT.encode(), raw)
        self.assertNotIn(b'PRIVATE_TOKEN', raw)
        self.assertIn(b'HTTP_503', raw)
        record = json.loads(raw)
        record.update(schema_version=1, association='matched', error_code=secret)
        atomic_json(path, record)
        self.assertEqual(diagnose(self.output, path.parent.name)['relation'], 'unknown')
        with self.assertRaises(ValueError):
            diagnose(self.output, '../another')

    def test_typo_in_diagnose_never_creates_locks_or_directories(self):
        bad = self.output.parent / 'missing' / 'games.json'
        with patch.object(sys, 'argv', ['history', 'diagnose', '--input', str(bad), '--attempt', 'oops']), \
                self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            history.main()
        self.assertFalse(bad.parent.exists())

    def test_history_diagnose_is_explicit_read_only_and_does_not_echo_account(self):
        self.invoke(payload())
        failure = self.failed_attempt()
        before = self.pointer.read_bytes()
        out = io.StringIO()
        with patch.object(sys, 'argv', ['history', 'diagnose', '--input', str(self.pointer),
                                       '--attempt', failure['run_id']]), contextlib.redirect_stdout(out):
            history.main()
        self.assertEqual(json.loads(out.getvalue())['relation'], 'same_baseline')
        self.assertNotIn(ACCOUNT, out.getvalue())
        self.assertEqual(self.pointer.read_bytes(), before)
