"""Live sources must not turn malformed or duplicated rows into trusted playtime."""
import json
import unittest
from unittest.mock import Mock, patch

import test_collection_baseline as baseline
import test_steam_families as families
from steam_library_toolkit.cli import collect
from steam_library_toolkit.sources.client_diagnostics import playtime_payload
from steam_library_toolkit.storage.failures import diagnose


class PlaytimeSourceTests(unittest.TestCase):
    def owned(self, body, headers=None):
        response = Mock(status_code=200, headers=headers or {}, json=lambda: {'response': body})
        with patch.object(collect, 'get_response', return_value=response):
            return collect.get_owned_games('fixture-key', families.ACCOUNT)

    def test_owned_games_rejects_ambiguous_counts_and_failed_empty_responses(self):
        self.assertEqual(self.owned({'game_count': 0}), [])
        self.assertEqual(self.owned({'games': []}, {'x-eresult': '1'}), [])
        for body in ({'games': None, 'game_count': 0}, {'game_count': False},
                     {'games': [{'appid': 1}], 'game_count': True}, {'game_count': 0.0}):
            with self.subTest(body=body), self.assertRaises(ValueError):
                self.owned(body)
        with self.assertRaises(ValueError):
            self.owned({'game_count': 0}, {'x-eresult': '2'})

    def test_owned_games_rejects_duplicates_even_without_a_reported_count(self):
        games = [{'appid': 1, 'playtime_forever': 0}, {'appid': 1, 'playtime_forever': 20}]
        for counts in ({}, {'game_count': 1}, {'game_count': 2}):
            with self.subTest(counts=counts), self.assertRaises(ValueError):
                self.owned({'games': games, **counts})

    def test_client_and_api_duplicates_do_not_choose_the_first_observation(self):
        for source in ('web_api', 'client_last_played_times'):
            for first in (None, 0, 20):
                with self.subTest(source=source, first=first):
                    data = families.payload()
                    duplicates = [{'appid': 1, 'playtime_forever': first}, {'appid': 1, 'playtime_forever': 20}]
                    valid = [{'appid': 1, 'playtime_forever': 10}]
                    data['api']['records'] = duplicates if source == 'web_api' else valid
                    data['playtimes'] = valid if source == 'web_api' else duplicates
                    rows, audit = families.collected(data, strict_membership=True)
                    self.assertEqual(audit['status'], 'degraded')
                    self.assertEqual(audit['sources'][source]['state'], 'invalid')
                    self.assertEqual(audit['sources'][source]['count'], 0)
                    self.assertEqual(rows[0]['playtime_minutes'], 10)
                    self.assertNotIn(source, rows[0]['playtime']['evidence'])
                    with self.assertRaisesRegex(RuntimeError, 'STRICT_SOURCE_FAILED'):
                        families.collected(data, strict=True)

    def test_bridge_needs_an_explicit_successful_list(self):
        data = families.payload()
        for response in ({'state': 'complete'}, {'state': 'complete', 'records': None},
                         {'state': 'complete', 'records': [], 'error_code': 'HTTP_503'}):
            with self.subTest(response=response):
                _, audit = families.collected(dict(data, api=response))
                self.assertEqual(audit['sources']['web_api']['state'], 'invalid')
                self.assertIsNone(audit['difference_summary']['client_not_api']['count'])
        rows, audit = families.collected(dict(data, api={'state': 'complete', 'records': []}), strict=True)
        self.assertEqual(audit['sources']['web_api']['state'], 'complete')
        self.assertEqual(rows[0]['playtime']['state'], 'unknown')

    def test_duplicate_membership_cannot_confirm_a_live_collection(self):
        for source in ('client', 'family'):
            data = families.payload()
            data[source]['records'] *= 2
            with self.subTest(source=source), self.assertRaisesRegex(RuntimeError, 'STRICT_MEMBERSHIP_FAILED|FAMILY_SOURCE_FAILED'):
                families.collected(data, strict_membership=True)

    def test_playtime_success_requires_an_explicit_list_without_a_failure(self):
        self.assertEqual(playtime_payload({'playtime_status': 'ok', 'playtimes': []}),
                         {'state': 'complete', 'records': []})
        for body in ({'playtime_status': 'ok'}, {'playtime_status': 'ok', 'playtimes': None},
                     {'playtime_status': 'ok', 'playtimes': [], 'playtime_error_code': 'PLAYTIME_TIMEOUT'},
                     {'playtime_status': 'failed', 'playtimes': [{'appid': 1, 'playtime_forever': 60}]},
                     {'playtime_status': 'PRIVATE_STATUS'}):
            with self.subTest(body=body):
                self.assertEqual(playtime_payload(body),
                                 {'state': 'invalid', 'error_code': 'PLAYTIME_RESPONSE_INVALID'})

    def test_unrecognized_playtime_failures_and_legacy_helpers_expose_no_free_text(self):
        for extra in ({}, {'playtime_error_code': 'HTTP_401'}, {'playtime_error_code': 'PRIVATE_TOKEN'},
                      {'playtime_error_code': ['PRIVATE_TOKEN']}):
            with self.subTest(extra=extra):
                data = dict(families.payload(), playtime_status='failed', **extra)
                rows, audit = families.collected(data, strict_membership=True)
                source = audit['sources']['client_last_played_times']
                self.assertEqual(source['state'], 'unavailable')
                self.assertEqual(source['error_code'], 'PLAYTIME_UNAVAILABLE')
                self.assertEqual(rows[0]['playtime']['state'], 'known_zero')
                self.assertNotIn('PRIVATE_TOKEN', json.dumps(audit))

    def test_strict_playtime_failures_keep_previous_generation_and_only_known_diagnostics(self):
        case = baseline.CollectionBaselineTests()
        self.addCleanup(case.doCleanups)
        case.setUp()
        case.invoke(families.payload(), '--strict')
        before = case.pointer.read_bytes()
        for code in ('PLAYTIME_TIMEOUT', 'PLAYTIME_REQUEST_FAILED', 'PLAYTIME_RESPONSE_INVALID', 'PRIVATE_TOKEN'):
            with self.subTest(code=code):
                data = dict(families.payload(), playtime_status='failed', playtime_error_code=code)
                record = case.failed_attempt(data, '--strict')
                expected = 'PLAYTIME_UNAVAILABLE' if code == 'PRIVATE_TOKEN' else code
                self.assertEqual(record['error_code'], 'STRICT_SOURCE_FAILED')
                self.assertEqual(record['sources']['client_last_played_times']['error_code'], expected)
                self.assertEqual(diagnose(case.output, record['run_id'])['required_playtime_error'], expected)
                self.assertEqual(case.pointer.read_bytes(), before)
        # A simultaneous optional RPC failure cannot explain an unrelated publication failure.
        data = dict(baseline.interrupted_family(), playtime_status='failed', playtime_error_code='PLAYTIME_TIMEOUT')
        other = case.failed_attempt(data)
        self.assertNotIn('required_playtime_error', diagnose(case.output, other['run_id']))
