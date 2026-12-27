"""End-to-end stability windows with only local, synthetic collection artifacts."""
from contextlib import redirect_stdout
from datetime import datetime, timezone
from io import StringIO
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import uuid

from steam_library_toolkit.cli import history
from steam_library_toolkit.storage import runs, stability
import test_history_changes as fixtures
from test_derived_corrections import correct


class StabilityTests(unittest.TestCase):
    def setUp(self):
        case = fixtures.HistoryChangesTests()
        self.addCleanup(case.doCleanups)
        case.setUp()
        self.output, self.publish = case.output, case.publish
        self.pointer = runs.manifest_path(self.output)
        # library_target resolves the parent (e.g. /var -> /private/var on macOS).
        # Match that path when simulating a linked root, attempt or file.
        self.root = case.root.resolve() / '.games.failed-runs'

    def cli(self, *flags):
        args = ['history', 'stability', '--input', str(self.pointer), *flags]
        out = StringIO()
        with patch.object(sys, 'argv', args), redirect_stdout(out):
            history.main()
        for value in ('PRIVATE', 'run_id', 'appid', self.output.parent.name, fixtures.ACCOUNT, *map(str, fixtures.REFS)):
            self.assertNotIn(value, out.getvalue())
        return out.getvalue() if '--summary' in flags else json.loads(out.getvalue())

    def publish_failure(self, **changes):
        before = self.pointer.read_bytes()
        existing = set(self.root.glob('*/diagnostic.json'))
        data = dict(fixtures.observation(), license_status='failed', license_error_code='PICS_CACHE_TIMEOUT')
        self.publish(data, '--strict', fails=True)
        self.assertEqual(self.pointer.read_bytes(), before)
        path, = set(self.root.glob('*/diagnostic.json')) - existing
        if changes:
            self.change(path, **changes)
        return path

    @staticmethod
    def change(path, **values):
        info = json.loads(path.read_bytes())
        path.write_text(json.dumps({**info, **values}), encoding='utf-8')

    def test_disabled_api_recovery_and_missing_members_are_separate(self):
        old = fixtures.observation()
        old['api']['records'].append({'appid': fixtures.REFS[-1], 'playtime_forever': 9})
        self.publish(old)
        # This synthetic library swaps one of three members.
        self.publish(fixtures.observation(extra=700), '--no-api', '--max-unexplained-removal-ratio', '0.4')
        self.publish(fixtures.observation(extra=700))
        latest, middle, oldest = self.cli('--appid', '1')['samples']
        self.assertEqual([item['app_playtime']['minutes'] for item in (latest, middle, oldest)], [0, None, 0])
        self.assertEqual(middle['app_playtime']['reason'], 'incomplete_lookup')
        self.assertIsNone(oldest['playtime_changes'])
        self.assertEqual(latest['playtime_changes']['unknown_to_known'], 1)
        diff = middle['playtime_changes']
        self.assertEqual(diff['known_to_unknown'], 1)
        self.assertEqual(diff['newly_observed'], 1)
        self.assertEqual(diff['not_observed_now'], 1)
        self.assertEqual(diff['known_now_absent'], 1)
        self.assertEqual(sum(diff.values()) - diff['known_now_absent'], 4)
        self.assertEqual(self.cli('--appid', str(fixtures.REFS[-1]))['samples'][0]['app_playtime']['state'], 'absent')
        self.assertIn('个人来源未全部可用', self.cli('--summary', '--appid', '1'))
        self.assertNotIn('app_playtime', self.cli()['samples'][0])

    def test_conflict_and_declining_minutes_are_not_silently_smoothed(self):
        data = fixtures.observation()
        data['api']['records'][0]['playtime_forever'] = 30
        self.publish(data)
        self.publish(fixtures.observation())
        data['playtimes'] = [{'appid': 1, 'playtime_forever': 20}]
        self.publish(data)
        latest, middle, _ = self.cli('--appid', '1')['samples']
        self.assertEqual(middle['playtime_changes']['decreased'], 1)
        self.assertEqual(latest['playtime_changes']['not_comparable'], 1)
        self.assertEqual(latest['app_playtime']['values'], {'web_api': 30, 'client_last_played_times': 20})
        self.assertIn('来源冲突', self.cli('--appid', '1', '--summary'))
        for value in (False, 0, -1, '7', 0x100000000):
            with self.assertRaises(ValueError):
                stability.stability(self.output, appid=value)

    def test_verified_timeout_and_recovery(self):
        self.publish(fixtures.observation())
        before = self.pointer.read_bytes()
        data = dict(fixtures.observation(), playtime_status='failed', playtime_error_code='PLAYTIME_TIMEOUT')
        self.publish(data, '--strict', fails=True)
        self.assertEqual(before, self.pointer.read_bytes())
        self.publish(fixtures.observation())
        report = self.cli()
        self.assertEqual(report['diagnostics']['playtime_errors'], {'PLAYTIME_TIMEOUT': 1})
        self.assertEqual(report['latest_recovery_at'], report['samples'][0]['collected_at'])
        self.assertIn('PLAYTIME_TIMEOUT 1 次', self.cli('--summary'))

    def test_mixed_publications_between_utc_days_and_recovery(self):
        def publish(day, data):
            stamp = f'2024-01-{day:02d}T18:30:00-07:00'
            with patch.object(fixtures, 'utc_now', return_value=stamp), \
                    patch('steam_library_toolkit.sources.reconcile.utc_now', return_value=stamp):
                self.publish(data)
        publish(1, dict(fixtures.observation(), client_timing={'pics_ms': 0}))
        first = self.publish_failure(started_at='2024-01-02T08:00:00Z', finished_at='2024-01-02T08:30:00Z')
        os.utime(first, (1, 1))
        publish(2, dict(fixtures.observation(), license_status='failed'))
        self.assertIsNone(self.cli()['latest_recovery_at'])
        self.publish_failure(started_at='2024-01-04T01:00:00Z', finished_at='2024-01-04T02:30:00Z')
        data = fixtures.observation()
        data['playtimes'] = [{'appid': fixtures.REFS[0], 'playtime_forever': 19}]
        publish(4, data)
        before = self.pointer.read_bytes()
        report = self.cli()
        self.assertEqual(before, self.pointer.read_bytes())
        self.assertEqual((report['utc_dates'], report['span_days']), (3, 3))
        self.assertEqual(report['published'], {'ok': 2, 'degraded': 1})
        self.assertEqual(report['latest_recovery_at'], '2024-01-05T01:30:00+00:00')
        self.assertEqual(report['diagnostics'], {'state': 'scanned', 'matched': 2,
                                                 'errors': {'STRICT_SOURCE_FAILED': 2},
                                                 'pics_errors': {'PICS_CACHE_TIMEOUT': 2}, 'playtime_errors': {}})
        latest, middle, oldest = report['samples']
        self.assertEqual([s['matched_failures_after'] for s in report['samples']], [0, 1, 1])
        self.assertEqual(latest['unknown_delta'], -1)
        self.assertEqual(latest['playtime']['known_nonzero'], 1)
        self.assertEqual(oldest['playtime']['known_zero'], 1)
        self.assertIsNone(oldest['unknown_delta'])
        self.assertIsNone(middle['pics']['wait_ms'])
        self.assertEqual(oldest['pics']['wait_ms'], 0)
        self.assertIn('首尾相隔 3 天', self.cli('--summary'))
        self.assertIn('PICS_CACHE_TIMEOUT 2 次', self.cli('--summary'))
        self.assertIsNone(self.cli('--limit', '1')['latest_recovery_at'])

    def test_first_normal_publication_after_latest_failure_can_follow_a_degraded_one(self):
        self.publish(fixtures.observation())
        self.publish_failure()
        self.publish(dict(fixtures.observation(), license_status='failed'))
        self.publish(fixtures.observation())
        self.publish(fixtures.observation())
        report = self.cli()
        self.assertEqual(report['latest_recovery_at'], report['samples'][1]['collected_at'])
        # The failure lies before this narrower window.
        self.assertIsNone(self.cli('--limit', '3')['latest_recovery_at'])
        self.publish_failure()
        self.assertIsNone(self.cli()['latest_recovery_at'])
        self.publish(dict(fixtures.observation(), license_status='failed'))
        self.assertIsNone(self.cli()['latest_recovery_at'])
        self.publish(fixtures.observation())
        report = self.cli()
        self.assertEqual(report['latest_recovery_at'], report['samples'][0]['collected_at'])

    def test_future_collection_cannot_extend_history_or_count_as_recovery(self):
        self.publish(fixtures.observation())
        self.publish_failure()
        self.publish(fixtures.observation())
        with patch.object(stability, 'utc_now', return_value='2000-01-01T00:00:00Z'), \
                patch.object(stability, '_scan', side_effect=AssertionError('unverified time window')):
            report = self.cli('--appid', '1')
        self.assertEqual((report['state'], report['reason']), ('unavailable', 'clock_unverified'))
        self.assertEqual(report['samples'], [])
        self.assertIsNone(report['span_days'])
        self.assertIsNone(report['utc_dates'])
        self.assertIsNone(report['latest_recovery_at'])
        self.assertIsNone(report['diagnostics']['matched'])

    def test_only_valid_failure_source_projections_count_toward_recovery(self):
        self.publish(fixtures.observation())
        path = self.publish_failure()
        sources = json.loads(path.read_bytes())['sources']
        self.publish(fixtures.observation())
        client = sources['client_library']
        invalid = [{}, {**sources, 'PRIVATE': client},
                   {key: value for key, value in sources.items() if key != 'family_library'}]
        for fields in ({'state': 'PRIVATE'}, {'error_code': 'PRIVATE'}, {'error_code': 'HTTP_500'},
                       {'count': True}, {'count': -1}, {'count': 2**32}, {'note': 'PRIVATE'}):
            invalid.append(dict(sources, client_library={**client, **fields}))
        for index, values in enumerate(invalid):
            with self.subTest(index=index):
                self.change(path, sources=values)
                report = self.cli()
                self.assertEqual(report['diagnostics']['state'], 'partial')
                self.assertIsNone(report['diagnostics']['matched'])
                self.assertIsNone(report['latest_recovery_at'])
        self.change(path, sources=sources, required_pics_error='PICS_LIST_TIMEOUT')
        self.assertIsNone(self.cli()['diagnostics']['matched'])
        self.change(path, required_pics_error='PICS_CACHE_TIMEOUT')
        self.assertEqual(self.cli()['diagnostics']['matched'], 1)

    def test_unverified_attempts_and_impossible_windows_do_not_count(self):
        self.publish(fixtures.observation())
        cases = (
            {'association': 'unauthenticated'}, {'association': 'account_conflict'}, {'steam_id': fixtures.ACCOUNT},
            {'start_run_id': uuid.uuid4().hex}, {'requested_membership': 'client_snapshot'},
            {'publication_target': 'candidates'}, {'sources': {'web_api': {'state': 'account_mismatch'}}},
            {'finished_at': '1991-01-01T00:00:01Z'}, {'error_code': 'PRIVATE'},
            {'started_at': '1999-01-01T00:00:01Z'}, {'finished_at': '9999-01-01T00:00:00Z'},
        )
        for changes in cases:
            self.publish_failure(**changes)
        late = self.publish_failure()
        self.publish(fixtures.observation())
        self.change(late, finished_at=datetime.now(timezone.utc).isoformat())
        report = self.cli()
        self.assertEqual(report['diagnostics']['state'], 'partial')
        self.assertIsNone(report['diagnostics']['matched'])
        self.assertIsNone(report['latest_recovery_at'])
        self.assertTrue(all(s['matched_failures_after'] is None for s in report['samples']))

    def test_failures_after_browser_edit_anchored_to_exact_original_once(self):
        self.publish(fixtures.observation())
        correct(self.output, 1, '策略')
        edit, _ = runs.read_generation(self.output)
        self.publish_failure()
        self.publish_failure()
        correct(self.output, 1)
        self.publish(fixtures.observation())
        report = self.cli()
        self.assertEqual(report['sample_count'], 2)
        self.assertEqual(report['diagnostics']['matched'], 2)
        self.assertEqual(report['latest_recovery_at'], report['samples'][0]['collected_at'])
        with patch.object(stability, 'MAX_EDIT_BYTES', 1):
            self.assertIsNone(self.cli()['diagnostics']['matched'])
        self.change(edit / 'steam_library.audit.json', steam_id=fixtures.OTHER)
        self.assertIsNone(self.cli()['diagnostics']['matched'])

    def test_limit_links_and_corruption_never_inflate_failure_totals(self):
        self.publish(fixtures.observation())
        self.assertEqual(self.cli()['diagnostics']['state'], 'missing')
        self.assertFalse(self.root.exists())
        path = self.publish_failure()
        for linked in (self.root, path.parent, path):
            with self.subTest(link=linked.name), patch.object(Path, 'is_junction', lambda p: p == linked):
                diagnostics = self.cli()['diagnostics']
                self.assertEqual(diagnostics['state'], 'unavailable' if linked == self.root else 'partial')
                self.assertIsNone(diagnostics['matched'])
        (self.output.parent / 'alias.json').hardlink_to(path)
        self.publish_failure().write_bytes(b'{' + b' ' * 65536)
        self.publish_failure().write_bytes(b'PRIVATE')
        self.publish_failure()
        report = self.cli()
        self.assertEqual(report['diagnostics']['state'], 'partial')
        self.assertEqual(report['diagnostics']['matched'], 1)
        with patch.object(stability, 'MAX_DIAGNOSTICS', 3), \
                patch.object(stability.failures, '_record', side_effect=AssertionError('unbounded scan')):
            limited = self.cli()
        self.assertEqual(limited['diagnostics']['state'], 'limit_exceeded')
        self.assertIsNone(limited['diagnostics']['matched'])
        self.assertEqual(limited['sample_count'], 1)

    def test_pointer_change_during_diagnostic_scan_and_truncated_history(self):
        self.assertEqual(self.cli()['state'], 'unavailable')
        self.publish(fixtures.observation())
        old, _ = runs.read_generation(self.output)
        self.publish(fixtures.observation())
        self.publish_failure()
        (old / 'classified.json').unlink()
        self.assertEqual(self.cli()['state'], 'truncated')
        raw = self.pointer.read_bytes()
        read = stability.failures._record

        def move(*args):
            self.pointer.write_bytes(raw + b' ')
            return read(*args)

        with patch.object(stability.failures, '_record', side_effect=move):
            result = self.cli()
        self.assertEqual((result['reason'], result['sample_count']), ('pointer_changed', 0))
        self.assertIsNone(result['diagnostics']['matched'])
        with self.assertRaises(ValueError):
            stability.stability(self.output, limit=21)
