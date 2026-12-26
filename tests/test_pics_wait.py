"""Offline PICS wait policy, closed diagnostics and strict publication checks."""
import contextlib
import io
import json
import sys
import unittest
from unittest.mock import Mock, patch

import test_collection_baseline as baseline
import test_steam_auth as bridge
import test_steam_families as families
from steam_library_toolkit.cli import collect
from steam_library_toolkit.sources import auth
from steam_library_toolkit.storage.failures import diagnose
from steam_library_toolkit.storage.recovery import recovery_hint


class PicsWaitTests(unittest.TestCase):
    def setUp(self):
        self.case = baseline.CollectionBaselineTests()
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()

    def test_default_wait_depends_on_license_requirements_and_explicit_limit_wins(self):
        for flags, expected in (
            ((), None),
            (('--strict-membership', '--require-source', 'family_library'), None),
            (('--strict',), 110),
            (('--require-source', 'web_api', '--require-source', 'licenses'), 110),
            (('--allow-candidate-membership',), 110),
            (('--strict', '--pics-timeout', '1'), 1),
            (('--require-source', 'licenses', '--pics-timeout', '19'), 19),
            (('--pics-timeout', '110'), 110),
        ):
            with self.subTest(flags=flags):
                client = self.case.invoke(families.payload(), *flags)
                self.assertEqual(client.call_args.kwargs['pics_timeout'], expected)

    def test_budget_selection_does_not_consume_required_sources(self):
        data = dict(families.payload(), license_status='failed', license_error_code='PICS_CACHE_TIMEOUT')
        with self.assertRaisesRegex(RuntimeError, 'REQUIRED_SOURCE_FAILED.*PICS_CACHE_TIMEOUT'):
            families.collected(data, require_sources=iter(['family_library', 'licenses']))

    def test_invalid_wait_or_disabled_client_is_rejected_before_collection(self):
        for flags in (('0',), ('-1',), ('111',), ('2.5',), ('auto',),
                      ('5', '--source', 'api'), ('5', '--no-client'), ('5', '--owned-only'),
                      ('5', '--no-api', '--apps-file', str(self.case.output))):
            args = ['collect', '-o', str(self.case.output), '--no-store', '--pics-timeout', *flags]
            with self.subTest(flags=flags), patch.object(sys, 'argv', args), \
                    patch.object(collect, 'collect') as run, contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as stopped:
                    collect.main()
                self.assertEqual(stopped.exception.code, 2)
                run.assert_not_called()
        self.assertFalse(self.case.pointer.exists())

    def test_bridge_converts_seconds_to_milliseconds_and_ignores_private_progress(self):
        for seconds, expected in ((None, None), (1, 1000), (110, 110000)):
            with self.subTest(seconds=seconds), contextlib.ExitStack() as stack:
                stub = bridge.AuthenticationTests()
                stack.callback(stub.doCleanups)
                process = stub.bridge([
                    json.dumps({'event': 'progress', 'stage': 'PRIVATE_STAGE'}),
                    json.dumps({'event': 'progress', 'stage': 'reading_licenses', 'message': 'PRIVATE_MESSAGE'}),
                    json.dumps({'event': 'result', **families.payload()}),
                ])
                process.stdin = Mock()
                process.poll.return_value = 0
                progress = []
                auth.collect_client(local_session=True, pics_timeout=seconds, on_progress=progress.append)
                request = json.loads(process.stdin.write.call_args.args[0])
                self.assertEqual(request['pics_timeout_ms'], expected)
                for private in ('PRIVATE_', 'private-token', 'secret@', families.ACCOUNT):
                    self.assertNotIn(private, ''.join(progress))

    def test_auxiliary_failures_preserve_members_and_discard_unverified_license_rows(self):
        for status, code in (('failed', 'PICS_LIST_TIMEOUT'), ('failed', 'PICS_CACHE_TIMEOUT'),
                             ('failed', 'PICS_CACHE_INVALID'), ('partial', 'PICS_PACKAGES_INCOMPLETE')):
            with self.subTest(code=code):
                data = families.payload()
                data.update(license_status=status, license_error_code=code)
                # A stale conflicting record must not override the verified family observation.
                data['licenses'][0]['shared_only'] = True
                rows, report = families.collected(data, strict_membership=True, require_sources=['family_library'])
                self.assertEqual({r['appid']: r['ownership'] for r in rows},
                                 {1: 'account_license', **dict.fromkeys(families.REFS, 'shared')})
                self.assertTrue(all('licenses' not in r['sources'] for r in rows))
                self.assertEqual(report['status'], 'degraded')
                source = report['sources']['licenses']
                self.assertEqual(source['state'], 'partial' if status == 'partial' else 'unavailable')
                self.assertEqual(source['error_code'], code)
                self.assertIsNone(report['summary']['license_candidates'])

    def test_success_requires_explicit_list_and_no_contradictory_error(self):
        for invalid in ('missing', 'contradictory'):
            data = families.payload()
            if invalid == 'missing':
                del data['licenses']
            else:
                data['license_error_code'] = 'PICS_CACHE_TIMEOUT'
            with self.subTest(invalid=invalid):
                _, audit = families.collected(data)
                self.assertEqual(audit['sources']['licenses']['state'], 'invalid')
                with self.assertRaisesRegex(RuntimeError, 'REQUIRED_SOURCE_FAILED'):
                    families.collected(data, require_sources=['licenses'])
        _, audit = families.collected(dict(families.payload(), licenses=[]), strict=True)
        self.assertEqual(audit['sources']['licenses']['count'], 0)

    def test_metadata_gaps_do_not_invalidate_package_evidence(self):
        for value in (3, 0, -1, True, 999999, 'PRIVATE_VALUE'):
            data = dict(families.payload(), missing_appinfo=value)
            rows, report = families.collected(data, strict=True)
            source = report['sources']['licenses']
            self.assertEqual(source['state'], 'complete')
            self.assertEqual(source['completeness'].get('missing_appinfo'),
                             value if type(value) is int and 0 <= value <= source['count'] else None)
            self.assertTrue(all(r['app_type'] == 'game' for r in rows))
            self.assertNotIn('PRIVATE_', json.dumps(report))

    def test_legacy_helper_and_unknown_license_errors(self):
        _, report = families.collected(strict=True)
        self.assertEqual(report['status'], 'ok')
        self.assertFalse(report.get('client_timing'))
        for extra in ({}, {'license_error_code': 'PRIVATE_UNKNOWN'}, {'license_error_code': ['PRIVATE_BAD']}):
            with self.subTest(extra=extra):
                data = dict(families.payload(), license_status='failed', **extra)
                _, report = families.collected(data)
                self.assertEqual(report['sources']['licenses']['error_code'], 'PICS_UNAVAILABLE')
                self.assertNotIn('PRIVATE_', json.dumps(report))

    def test_published_timing_has_only_bounded_integer_durations_and_known_keys(self):
        timing = dict(pics_ms=0, web_sources_ms=420000, web_session_ms=13, playtime_ms=7,
                      authenticated_ms=11, pics_limit_ms=110000)
        self.case.invoke(dict(families.payload(), client_timing={**timing, 'PRIVATE_KEY': 15}))
        self.assertEqual(baseline.audit(self.case.output)['client_timing'], timing)
        for invalid in (False, True, -1, 420001, int(families.ACCOUNT), 3.0, '3', {}, None):
            with self.subTest(invalid=invalid):
                data = dict(families.payload(), client_timing={'pics_ms': invalid, 'web_sources_ms': 8})
                _, report = families.collected(data)
                self.assertEqual(report['client_timing'], {'web_sources_ms': 8})

    def test_strict_failure_keeps_pointer_and_only_safe_source_diagnostics(self):
        self.case.invoke(families.payload())
        before = self.case.pointer.read_bytes()
        for flags, failure in ((('--strict',), 'STRICT_SOURCE_FAILED'),
                               (('--require-source', 'licenses'), 'REQUIRED_SOURCE_FAILED')):
            with self.subTest(flags=flags):
                data = dict(families.payload(), license_status='failed', license_error_code='PICS_CACHE_TIMEOUT',
                            client_timing={'pics_ms': 110000, 'web_sources_ms': True, 'PRIVATE_KEY': 1,
                                           'playtime_ms': int(families.ACCOUNT), 'web_session_ms': 'PRIVATE_VALUE'})
                record = self.case.failed_attempt(data, *flags)
                self.assertEqual(record['error_code'], failure)
                self.assertEqual(record['sources']['licenses']['error_code'], 'PICS_CACHE_TIMEOUT')
                self.assertEqual(record['client_timing'], {'pics_ms': 110000})
                diagnostic = diagnose(self.case.output, record['run_id'])
                self.assertEqual(diagnostic['required_pics_error'], 'PICS_CACHE_TIMEOUT')
                self.assertIn('PICS 缓存', recovery_hint(diagnostic))
                self.assertNotIn('PRIVATE_', json.dumps(record) + self.case.temp_log.getvalue())
                self.assertEqual(self.case.pointer.read_bytes(), before)
