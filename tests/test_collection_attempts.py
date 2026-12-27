"""Exercise collection attempts before authentication and after the pointer commit."""
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from io import StringIO
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import test_collection_baseline as fixture
from steam_library_toolkit.cli import history
from steam_library_toolkit.sources.reconcile import atomic_json
from steam_library_toolkit.storage import attempts as log
from steam_library_toolkit.storage.lock import collection_lock
from steam_library_toolkit.storage.output_paths import validate_output_paths
from steam_library_toolkit.storage.stability import stability


class AttemptTests(unittest.TestCase):
    def setUp(self):
        case = fixture.CollectionBaselineTests()
        self.addCleanup(case.doCleanups)
        case.setUp()
        self.case = case
        self.output = case.output
        self.pointer = case.pointer
        self.folder = log.directory(self.output)
        self.invoke = case.invoke

    def cli(self, *flags):
        out = StringIO()
        args = ['history', 'attempts', '--input', str(self.pointer), *flags]
        with patch.object(sys, 'argv', args), redirect_stdout(out):
            history.main()
        text = out.getvalue()
        for sensitive in ('PRIVATE', fixture.ACCOUNT, 'steam_id', str(self.output), 'token', 'producer'):
            self.assertNotIn(sensitive, text)
        return text if '--summary' in flags else json.loads(text)

    def test_first_failure_is_visible_without_a_library_or_verified_account(self):
        self.assertEqual(self.cli()['state'], 'missing')
        self.assertFalse(self.folder.exists())
        failure = self.case.failed_attempt(RuntimeError('PRIVATE_TOKEN'), '--strict-membership')
        self.assertFalse(self.pointer.exists())
        item, = self.cli()['samples']
        self.assertEqual(item['outcome'], 'failed')
        self.assertEqual(item['run_id'], failure['run_id'])
        self.assertEqual(item['error_code'], failure['error_code'])
        self.assertEqual(self.cli()['by_scope']['accessible_snapshot']['current_rate'], 0)
        self.assertNotIn('PRIVATE', next(self.folder.glob('*.json')).read_text(encoding='utf8'))

    def test_success_degradation_strict_failure_lock_cancel_and_recovery(self):
        self.invoke(fixture.payload())
        data = dict(fixture.payload(), playtime_status='failed', playtime_error_code='PLAYTIME_TIMEOUT')
        self.invoke(data, '--strict-membership')
        before = self.pointer.read_bytes()
        self.case.failed_attempt(data, '--strict')
        self.case.failed_attempt(KeyboardInterrupt(), exit_code=130)
        with collection_lock(self.output):
            self.invoke(fixture.payload(), exit_code=1)
        self.assertEqual(before, self.pointer.read_bytes())
        self.invoke(fixture.payload(), '--strict')
        report = self.cli('--limit', '1', '--days', '7')
        self.assertEqual(report['state'], 'scanned')
        self.assertEqual(report['counts'], dict(ok=2, degraded=1, failed=1, candidate=0, busy=1, cancelled=1, unfinished=0))
        self.assertEqual(report['by_scope']['accessible_snapshot'], dict(eligible=4, current=3, current_rate=.75))
        self.assertEqual(len(report['samples']), 1)
        self.assertEqual(report['samples'][0]['run_id'], fixture.audit(self.output)['run_id'])
        self.assertIn('3/4', self.cli('--summary'))
        self.assertEqual(report['errors']['STRICT_SOURCE_FAILED'], 1)

    def test_before_publication_unknown_outcome_has_no_rate(self):
        self.invoke(fixture.payload())
        def check_inflight(*args, **kwargs):
            result = self.cli()
            self.assertEqual(result['counts']['unfinished'], 1)
            self.assertIsNone(result['by_scope']['accessible_snapshot']['current_rate'])
            self.assertFalse(result['errors'])
            return fixture.payload()
        self.invoke(check_inflight)
        self.assertEqual(self.cli()['counts']['ok'], 2)

    def test_candidate_export_does_not_count_as_a_current_library(self):
        data = fixture.payload()
        data['client'] = {'state': 'partial'}
        self.invoke(data)
        report = self.cli()
        self.assertEqual(report['counts']['candidate'], 1)
        self.assertEqual(report['by_scope']['accessible_snapshot']['current_rate'], 0)
        self.assertFalse(self.pointer.exists())
        self.assertEqual(report['samples'][0]['target'], 'candidates')
        row = report['samples'][0]
        for name in ('client_last_played_times', 'family_library'):
            atomic_json(self.folder / (row['run_id'] + '.json'), dict(row, sources={name: 'complete'}))
            self.assertEqual(self.cli()['invalid'], 1)

    def test_wrong_source_cannot_leave_lock_files_in_history(self):
        from steam_library_toolkit.cli.enrich import enrich
        from steam_library_toolkit.cli.reclassify import reclassify
        self.invoke(fixture.payload())
        source, = self.folder.iterdir()
        other = self.output.with_name('other.json')
        for action in (enrich, reclassify):
            with self.subTest(action=action.__name__), self.assertRaisesRegex(ValueError, 'OUTPUT_CONFLICT'):
                action(source, other)
            self.assertFalse(other.with_suffix('.collect.lock').exists())
        self.assertEqual(list(self.folder.iterdir()), [source])
        self.assertEqual(self.cli()['state'], 'scanned')

    def test_interruption_and_export_failure_after_commit_are_published(self):
        for error in (KeyboardInterrupt(), OSError('PRIVATE')):
            def after(path, value):
                if path == self.output:
                    raise error
                atomic_json(path, value)
            with patch('steam_library_toolkit.storage.runs.atomic_json', side_effect=after):
                self.invoke(fixture.payload(), exit_code=130 if isinstance(error, KeyboardInterrupt) else 0)
            row = self.cli()['samples'][0]
            self.assertTrue(row['post_publish_issue'])
            self.assertEqual(row['outcome'], 'ok')
            self.assertEqual(row['run_id'], fixture.audit(self.output)['run_id'])

    def test_failed_final_record_is_not_claimed_as_failure_or_success(self):
        def write(path, value):
            if value['outcome'] != 'unfinished':
                raise OSError('PRIVATE')
            atomic_json(path, value)
        with patch.object(log, 'atomic_json', side_effect=write):
            self.invoke(fixture.payload())
        self.assertTrue(self.pointer.exists())
        self.assertIn('未能完整保存', self.case.temp_log.getvalue())
        self.assertEqual(self.cli()['counts']['unfinished'], 1)
        self.assertIn('不计算', self.cli('--summary'))

    def test_calendar_window_filters_by_start_and_empty_is_not_a_success_rate(self):
        self.invoke(fixture.payload())
        path, = self.folder.glob('*.json')
        row = json.loads(path.read_bytes())
        earlier = datetime.now(timezone.utc) - timedelta(days=10)
        row.update(started_at=earlier.isoformat(), finished_at=(earlier + timedelta(seconds=1)).isoformat())
        atomic_json(path, row)
        self.assertFalse(self.cli('--days', '7')['by_scope'])
        self.assertEqual(self.cli('--days', '30')['counts']['ok'], 1)
        for value in (True, -1, 0, 366):
            with self.assertRaises(ValueError):
                log.attempts(self.output, days=value)

    def test_tampered_counters_links_and_oversized_documents_are_not_trusted(self):
        self.invoke(fixture.payload())
        self.invoke(fixture.payload())
        path = next(self.folder.glob('*.json'))
        original = json.loads(path.read_bytes())
        for change in ({'duration_ms': False}, {'sources': {}}, {'scope': 'client_snapshot'},
                       {'outcome': 'busy', 'error_code': 'OUTPUT_BUSY'}, {'run_id': 'PRIVATE'},
                       {'error_code': 'PRIVATE'}, {'account': 'PRIVATE'}, {'outcome': 'candidate'},
                       {'finished_at': '2999-01-01T00:00:00+00:00'}, {'version': True}):
            with self.subTest(change=change):
                atomic_json(path, {**original, **change})
                report = self.cli()
                self.assertEqual(report['invalid'], 1)
                self.assertEqual(report['counts']['ok'], 1)
                self.assertIsNone(report['by_scope']['accessible_snapshot']['current_rate'])
        path.write_bytes(b' ' * (log.MAX_BYTES + 1))
        self.assertEqual(self.cli()['state'], 'partial')
        atomic_json(path, original)
        (self.output.parent / 'alias').hardlink_to(path)
        self.assertEqual(self.cli()['invalid'], 1)
        with patch.object(log, 'MAX_FILES', 1), patch.object(log, '_read_file', side_effect=AssertionError()):
            self.assertEqual(self.cli()['state'], 'limit_exceeded')

    def test_linked_log_is_not_followed_or_required_for_publication(self):
        root = self.folder.resolve()
        with patch.object(Path, 'is_junction', lambda p: p == root):
            self.invoke(fixture.payload())
            self.assertEqual(self.cli()['state'], 'unavailable')
        self.assertTrue(self.pointer.exists())
        self.assertFalse(self.folder.exists())
        with self.assertRaisesRegex(ValueError, 'OUTPUT_CONFLICT'):
            validate_output_paths([root / 'log.json'])

    def test_controlled_cache_cannot_pollute_attempts(self):
        from steam_library_toolkit.cli import collect, enrich
        for path in (self.folder, self.folder / 'child'):
            with patch.object(collect, 'load_config', side_effect=AssertionError('late check')):
                with self.assertRaisesRegex(ValueError, 'OUTPUT_CONFLICT'):
                    collect.collect(cache_dir=path)
            with self.assertRaisesRegex(ValueError, 'OUTPUT_CONFLICT'):
                enrich.enrich(self.output, self.output.with_name('other.json'), cache_dir=path)
            args = ['collect', '--local-session', '--cache-dir', str(path), '-o', str(self.output)]
            with patch.object(sys, 'argv', args), patch.object(collect, 'collect_client') as client, \
                    redirect_stderr(StringIO()), self.assertRaises(SystemExit) as ex:
                collect.main()
            self.assertEqual(ex.exception.code, 2)
            client.assert_not_called()
        self.assertFalse(self.folder.exists())

    def test_untrusted_timestamps_and_mismatched_scopes_do_not_inflate_counts(self):
        self.invoke(fixture.payload(), '--no-family')
        path, = self.folder.glob('*.json')
        row = json.loads(path.read_bytes())
        self.assertEqual(self.cli()['by_scope']['client_snapshot']['current_rate'], 1)
        for fields in ({'scope': 'accessible_snapshot'}, {'started_at': 'not-a-date'},
                       {'duration_ms': -1}, {'sources': {'web_api': 'complete'}},
                       {'finished_at': '2021-01-01T00:00:00+00:00'}):
            atomic_json(path, {**row, **fields})
            self.assertEqual(self.cli()['state'], 'partial')
            self.assertFalse(self.cli()['samples'])

    def test_candidate_only_inputs_have_a_separate_scope(self):
        raw = self.output.with_name('input.txt')
        raw.write_text('123 Example\n', encoding='utf8')
        from steam_library_toolkit.cli import collect
        args = ['collect', '--no-store', '--no-client', '--no-api', '--apps-file', str(raw), '-o', str(self.output)]
        with patch.object(sys, 'argv', args), redirect_stdout(StringIO()):
            collect.main()
        report = self.cli()
        self.assertEqual(report['counts']['candidate'], 1)
        self.assertIsNone(report['by_scope']['candidate_sources']['current_rate'])

    def test_abrupt_exit_keeps_incomplete_evidence_and_releases_lock(self):
        import os
        import subprocess
        # A real subprocess exits inside the monitored region without running finally blocks.
        command = """
import os, sys
from pathlib import Path
from steam_library_toolkit.storage.attempts import record_attempt
from steam_library_toolkit.storage.collection import CollectionAttempt
from steam_library_toolkit.storage.lock import collection_lock
out = Path(sys.argv[1])
attempt = CollectionAttempt(out, 'accessible_snapshot')
with record_attempt(attempt, {}), collection_lock(out), attempt.monitor():
    os._exit(71)
"""
        source = str(Path(log.__file__).resolve().parents[2])
        child = subprocess.run([sys.executable, '-B', '-c', command, str(self.output)],
                               env={**os.environ, 'PYTHONPATH': source}, cwd=self.output.parent,
                               capture_output=True, timeout=30)
        self.assertEqual(child.returncode, 71, child.stderr)
        self.assertFalse(self.pointer.exists())
        self.invoke(fixture.payload())
        report = self.cli()
        self.assertEqual(report['counts']['unfinished'], 1)
        self.assertEqual(report['counts']['failed'], 0)
        self.assertEqual(report['counts']['ok'], 1)
        self.assertIsNone(report['by_scope']['accessible_snapshot']['current_rate'])
        self.assertFalse(report['errors'])

    def test_clocks_and_error_codes_are_consistent_with_diagnostics(self):
        with patch('steam_library_toolkit.cli.collect.collect',
                   side_effect=ValueError('GENERATION_MISMATCH：PRIVATE')):
            failure = self.case.failed_attempt(fixture.payload())
        row, = self.cli()['samples']
        self.assertEqual(row['error_code'], 'GENERATION_MISMATCH')
        self.assertEqual(row['error_code'], failure['error_code'])
        self.assertEqual(row['run_id'], failure['run_id'])
        self.assertGreaterEqual(row['duration_ms'], 0)

    def test_gap_does_not_resurrect_an_app_or_a_conflicted_zero(self):
        data = fixture.payload()
        data['playtimes'] = [{'appid': 1, 'playtime_forever': 60}]
        self.invoke(data)
        self.invoke(fixture.payload(), '--no-api')
        self.assertIsNone(stability(self.output, appid=1)['last_known_playtime'])
        self.assertIsNone(stability(self.output, appid=900)['last_known_playtime'])

    def test_previous_zero_is_context_only_and_requires_a_contiguous_member(self):
        self.invoke(fixture.payload())
        self.invoke(fixture.payload(), '--no-api')
        result = stability(self.output, appid=1)
        item = result['last_known_playtime']
        self.assertEqual((item['source'], item['minutes']), ('web_api', 0))
        latest = result['samples'][0]
        self.assertEqual(latest['app_playtime']['state'], 'unknown')
        self.assertIsNone(latest['app_playtime']['minutes'])
        self.assertEqual(set(latest['alerts']), {'source_coverage_changed', 'playtime_lost'})
        self.assertIn('未回填', '\n'.join(history.stability_summary(result)))
        self.assertIsNone(stability(self.output, appid=1, limit=1)['last_known_playtime'])
        self.invoke(fixture.payload())
        self.assertIsNone(stability(self.output, appid=1)['last_known_playtime'])
