"""The picker must not expose raw local history or mix two selected generations."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import http.client
import json
import threading
import unittest
from unittest.mock import patch
import uuid

import test_history_changes as fixture
from steam_library_toolkit.paths import RESOURCES
from steam_library_toolkit.storage.attempts import directory
from steam_library_toolkit.storage.runs import manifest_path, publish_run
from steam_library_toolkit.web import health
from steam_library_toolkit.web.server import PickerLibrary, create_server


class PickerHealthTests(unittest.TestCase):
    def setUp(self):
        case = fixture.HistoryChangesTests()
        self.addCleanup(case.doCleanups)
        case.setUp()
        self.output, self.other = case.output, case.root / 'other.json'
        self.publish = case.publish
        self.pointer = manifest_path(self.output)
        server = create_server(PickerLibrary(self.output), 0,
                               extra_libraries=[PickerLibrary(manifest_path(self.other), allow_candidates=True)])
        self.port = server.server_port
        thread = threading.Thread(target=server.serve_forever, args=(.01,), daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

    def request(self, path, status=200, *, headers=None, method='GET'):
        with closing(http.client.HTTPConnection('127.0.0.1', self.port, timeout=10)) as conn:
            conn.request(method, path, headers=headers or {})
            response = conn.getresponse()
            body = response.read()
            self.assertEqual(response.status, status, path)
            self.assertEqual(response.getheader('Cache-Control'), 'no-store')
            self.assertIn("script-src 'self'", response.getheader('Content-Security-Policy'))
            return response, body

    def route(self, view='history', *, other=False):
        pointer = manifest_path(self.other) if other else self.pointer
        run = json.loads(pointer.read_bytes())['run_id']
        return f'/api/health?library={int(other)}&run_id={run}&view={view}'

    def get(self, path, status=200, **options):
        _, raw = self.request(path, status, **options)
        body = raw.decode('utf-8')
        for private in (fixture.ACCOUNT, fixture.OTHER, self.output.parent.name, 'PRIVATE', '812345678',
                        '923456789', '"steam_id"', '"run_id"', '"appid"', '"values"', '"evidence"', '"producer"'):
            self.assertNotIn(private, body)
        self.assertNotRegex(body, '[0-9a-f]{32}')
        return json.loads(body)

    def test_history_separates_prior_zero_from_missing_and_uses_the_selected_library(self):
        self.publish(fixture.observation())
        self.publish(fixture.observation(), '--no-api')
        self.publish(dict(fixture.observation(), steam_id=fixture.OTHER), output=self.other)
        before = self.pointer.read_bytes()
        result = self.get(self.route())
        self.assertEqual((result['state'], result['sample_count']), ('available', 2))
        self.assertEqual(result['diagnostics'], {'state': 'missing', 'matched': None})
        self.assertNotIn('last_known_playtime', result)
        newest, oldest = result['samples']
        self.assertNotIn('app_playtime', newest)
        self.assertIn('playtime_lost', newest['alerts'])
        self.assertEqual(newest['playtime_changes']['known_to_unknown'], 1)
        self.assertIsNone(oldest['playtime_changes'])
        self.assertEqual(oldest['alerts'], [])
        chosen = self.get(self.route() + '&limit=5&appid=1')
        self.assertEqual(chosen['last_known_playtime']['minutes'], 0)
        self.assertEqual(chosen['last_known_playtime']['source'], 'web_api')
        current, previous = [item['app_playtime'] for item in chosen['samples']]
        self.assertEqual(set(current), {'minutes', 'state', 'observed_at', 'source', 'conflict'})
        self.assertEqual((current['state'], current['minutes']), ('unknown', None))
        self.assertEqual(previous['minutes'], 0)
        other = self.get(self.route(other=True) + '&limit=20&appid=1')
        self.assertEqual(other['sample_count'], 1)
        self.assertEqual(other['samples'][0]['app_playtime']['minutes'], 0)
        self.assertEqual(self.pointer.read_bytes(), before)

    def test_edit_uses_pinned_observation_and_broken_older_history_stays_truncated(self):
        self.publish(fixture.observation())
        previous = json.loads(self.pointer.read_bytes())['run_id']
        self.publish(fixture.observation(), '--no-api')
        original = self.route()
        fixture.correct(self.output, 1, '策略')
        self.get(original, 409)
        path = self.route() + '&appid=1'
        self.assertEqual(self.get(path)['sample_count'], 2)
        (self.output.parent / '.games.runs' / previous / 'steam_library.json').write_bytes(b'PRIVATE')
        result = self.get(path)
        self.assertEqual((result['state'], result['sample_count']), ('truncated', 1))
        self.assertIsNone(result['last_known_playtime'])

    def test_app_projection_excludes_nonpersonal_minutes_and_raw_conflict_values(self):
        data = fixture.observation()
        data['playtimes'] = [{'appid': 1, 'playtime_forever': 31}]
        self.publish(data)
        path = self.route() + '&appid=1'
        sample = self.get(path)['samples'][0]
        self.assertEqual(sample['app_playtime']['minutes'], 0)
        self.assertTrue(sample['app_playtime']['conflict'])
        result = health.stability(self.output, appid=1)
        for timestamp in (None, 'PRIVATE', '9999-12-12T06:00:00Z'):
            result['samples'][0]['app_playtime']['observed_at'] = timestamp
            with patch.object(health, 'stability', return_value=result):
                clock = self.get(path)['samples'][0]['app_playtime']
                self.assertEqual(clock['state'], 'inconsistent')
                self.assertIsNone(clock['minutes'])
        for source, state in (('license_file', 'historical'), ('licenses', 'known_nonzero')):
            sample['app_playtime'].update(source=source, state=state, minutes=55)
            view = health._app_playtime(sample)
            self.assertIsNone(view['minutes'])
            self.assertIsNone(view['source'])
            self.assertIn(view['state'], ('historical', 'inconsistent'))

    def test_matched_failures_and_attempts_have_different_scopes(self):
        self.publish(fixture.observation())
        failed = dict(fixture.observation(), playtime_status='failed', playtime_error_code='PLAYTIME_TIMEOUT')
        self.publish(failed, '--strict', fails=True)
        self.publish(fixture.observation())
        history = self.get(self.route())
        self.assertEqual(history['diagnostics'], {'state': 'scanned', 'matched': 1})
        self.assertEqual(history['latest_recovery_at'], history['samples'][0]['collected_at'])
        (self.output.parent / '.games.failed-runs' / 'PRIVATE').mkdir()
        partial = self.get(self.route())
        self.assertEqual(partial['diagnostics'], {'state': 'partial', 'matched': 1})
        self.assertIsNone(partial['latest_recovery_at'])
        result = self.get(self.route('attempts'))
        self.assertEqual((result['state'], result['days']), ('scanned', 7))
        self.assertEqual(result['errors'], {'STRICT_SOURCE_FAILED': 1})
        self.assertEqual(result['by_scope']['accessible_snapshot'],
                         {'eligible': 3, 'current': 2, 'current_rate': 2 / 3})
        self.assertEqual(set(result['samples'][0]), {'started_at', 'outcome', 'stage', 'target', 'error_code',
                                                     'duration_ms', 'scope', 'post_publish_issue'})
        (directory(self.output) / 'PRIVATE').write_text('PRIVATE', encoding='utf-8')
        result = self.get(self.route('attempts') + '&days=30')
        self.assertEqual((result['days'], result['state'], result['invalid']), (30, 'partial', 1))
        self.assertIsNone(result['by_scope']['accessible_snapshot']['current_rate'])

    def test_missing_attempts_and_detail_cap_do_not_change_the_denominator(self):
        self.publish(fixture.observation())
        folder = directory(self.output)
        entry, = folder.iterdir()
        value = json.loads(entry.read_bytes())
        entry.unlink()
        folder.rmdir()
        path = self.route('attempts')
        missing = self.get(path)
        self.assertEqual(missing['state'], 'missing')
        self.assertIsNone(missing['counts'])
        self.assertFalse(folder.exists())
        folder.mkdir()
        for _ in range(14):
            value['run_id'] = uuid.uuid4().hex
            (folder / (value['run_id'] + '.json')).write_text(json.dumps(value), encoding='utf-8')
        result = self.get(path)
        self.assertEqual(len(result['samples']), 12)
        self.assertEqual(result['counts']['ok'], 14)

    def test_new_storage_fields_are_not_exposed_implicitly(self):
        self.publish(fixture.observation())
        source = health.stability(self.output, appid=1)
        row = source['samples'][0]
        for obj in (source, row, row['sources'], row['pics'], row['playtime'], row['app_playtime'],
                    source['diagnostics'], source['published']):
            obj['raw_note'] = 'PRIVATE'
        with patch.object(health, 'stability', return_value=source):
            self.get(self.route() + '&appid=1')
        source = health.attempts(self.output)
        source['errors']['PRIVATE'] = 1
        source['by_scope']['PRIVATE'] = {}
        source['samples'][0].update(raw_note='PRIVATE', error_code='PRIVATE')
        with patch.object(health, 'attempts', return_value=source):
            self.assertIsNone(self.get(self.route('attempts'))['samples'][0]['error_code'])

    def test_query_validation_and_untrusted_origins(self):
        self.publish(fixture.observation())
        route = self.route()
        for path in (
                '/api/health', route.replace('library=0&', ''), route.replace('library=0', 'library=2'),
                route.replace('run_id=', 'bad='), route.replace('history', 'other'), route + '&view=history',
                route + '&library=0', route + '&limit=50', route + '&days=7', route + '&limit=10&limit=5',
                route + '&appid=0', route + '&appid=01', route + '&appid=4294967296', route + '&appid=',
                route + '&appid=%EF%BC%91', route + '&path=PRIVATE', route + '&extra', route + '&',
                self.route('attempts') + '&appid=1', self.route('attempts') + '&limit=10',
                self.route('attempts') + '&days=8'):
            with self.subTest(path=path), patch.object(health, 'stability', side_effect=AssertionError):
                self.get(path, 400)
        self.get(route + '&appid=900000', 400)
        self.get(route, 403, headers={'Host': 'example.org'})
        self.get(route, 403, headers={'Origin': 'https://example.org'})
        self.get(route, 404, headers={'Origin': f'http://127.0.0.1:{self.port}'}, method='POST')

    def test_legacy_and_candidate_data_do_not_enable_health(self):
        publish_run(self.output, *fixture.collected())
        candidate = fixture.observation()
        candidate['client'] = {'state': 'partial'}
        self.publish(candidate, '--allow-candidates', output=self.other)
        for view in ('history', 'attempts'):
            self.get(self.route(view), 503)
            self.get(self.route(view, other=True), 503)

    def test_changed_pointer_rejects_old_pages_and_both_in_flight_views(self):
        self.publish(fixture.observation())
        old, old_page = self.pointer.read_bytes(), self.route()
        self.publish(fixture.observation())
        current = self.pointer.read_bytes()
        self.get(old_page, 409)
        for view, function in (('history', 'stability'), ('attempts', 'attempts')):
            original = getattr(health, function)

            def switch(*args, **kwargs):
                report = original(*args, **kwargs)
                self.pointer.write_bytes(old)
                return report

            with self.subTest(view=view), patch.object(health, function, side_effect=switch):
                self.get(self.route(view), 409)
            self.pointer.write_bytes(current)
        with patch.object(health, 'stability', side_effect=OSError('PRIVATE')):
            self.get(self.route(), 503)
        self.get(self.route())

    def test_one_scan_at_a_time_does_not_block_the_library(self):
        self.publish(fixture.observation())
        started, release = threading.Event(), threading.Event()
        original = health.stability

        def slow(*args, **kwargs):
            started.set()
            release.wait(8)
            return original(*args, **kwargs)

        with patch.object(health, 'stability', side_effect=slow):
            with ThreadPoolExecutor(max_workers=1) as worker:
                pending = worker.submit(self.get, self.route())
                try:
                    self.assertTrue(started.wait(3))
                    self.get(self.route('attempts'), 429)
                    self.request('/api/library')
                finally:
                    release.set()
                self.assertEqual(pending.result(timeout=5)['sample_count'], 1)

    def test_script_routes_are_explicit_and_same_origin(self):
        for script in ('picker.js', 'health.js'):
            response, content = self.request('/' + script)
            self.assertEqual(response.getheader('Content-Type'), 'text/javascript; charset=utf-8')
            self.assertEqual(content, (RESOURCES / 'web' / script).read_bytes())
            self.request('/' + script, 403, headers={'Origin': 'https://example.org'})
        for path in ('/other.js', '/web/picker.js', '/../picker.js', '/%2e%2e/health.js', '/api/health.js'):
            self.request(path, 404)
