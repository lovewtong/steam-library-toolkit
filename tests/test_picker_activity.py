"""Exercise the picker HTTP boundary using synthetic, published collections."""
import http.client
import json
import threading
import unittest
from contextlib import closing
from datetime import datetime
from unittest.mock import patch

import test_history_changes as history
from test_derived_corrections import correct
from test_steam_families import ACCOUNT, REFS, collected
from steam_library_toolkit.storage.runs import manifest_path, publish_run, read_generation
from steam_library_toolkit.web.server import PickerLibrary, create_server


class PickerActivityTests(unittest.TestCase):
    def setUp(self):
        # Reuse the isolated collector without inheriting its CLI tests.
        self.fixture = history.HistoryChangesTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.publish = self.fixture.publish
        self.output = self.fixture.output
        self.other = self.fixture.root / 'other.json'
        server = create_server(PickerLibrary(self.output), 0,
                               extra_libraries=[PickerLibrary(manifest_path(self.other))])
        self.port = server.server_port
        worker = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        worker.start()
        self.addCleanup(worker.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

    def get(self, route='/api/library', *, status=200):
        with closing(http.client.HTTPConnection('127.0.0.1', self.port, timeout=10)) as conn:
            conn.request('GET', route)
            response = conn.getresponse()
            self.assertEqual(response.status, status)
            self.assertEqual(response.getheader('Cache-Control'), 'no-store')
            body = response.read().decode('utf-8')
        for private in (ACCOUNT, history.OTHER, self.fixture.root.name, 'PRIVATE_PRODUCER',
                        'owner_account_ids', 'package_ids', '812345678', '923456789', 'PRIVATE_RAW'):
            self.assertNotIn(private, body)
        result = json.loads(body)
        if isinstance(result, dict) and 'activity' in result:
            activity = json.dumps(result['activity'])
            for key in ('run_id', 'steam_id', 'producer', 'files', 'raw_app_types', 'playtime_evidence',
                        'collection_baseline', 'original_collection', 'previous_collection', 'start_run_id'):
                self.assertNotIn(f'"{key}"', activity)
        return result

    def test_first_collection_distinguishes_app_count_from_displayed_games(self):
        data = history.observation()
        data['client']['records'].append({'appid': 997, 'name': 'Helper', 'app_type': 'tool'})
        self.publish(data)
        page = self.get()
        self.assertEqual(len(page['games']), 3)
        activity = page['activity']
        self.assertEqual(activity['app_count'], 4)
        self.assertEqual(activity['sources']['client_library'], {'state': 'complete', 'count': 2})
        self.assertEqual(activity['sources']['family_library'], {'state': 'complete', 'count': 3})
        self.assertEqual(activity['operation'], 'collection')
        self.assertEqual(activity['collected_at'], page['run']['generated_at'])
        self.assertIsNone(activity['failure'])
        self.assertEqual(activity['comparison'], {
            'state': 'unavailable', 'reason': 'no_verified_previous', 'counts': None, 'changes': []})

    def test_pre_baseline_generation_has_no_inferred_collection_time(self):
        publish_run(self.output, *collected())
        page = self.get()
        self.assertEqual(len(page['games']), 3)
        self.assertIsNone(page['activity']['collected_at'])
        self.assertIsNone(page['activity']['failure'])
        self.assertEqual(page['activity']['comparison']['reason'], 'unverified_collection')
        self.assertIsNone(page['activity']['comparison']['counts'])

    def test_same_size_replacement_and_both_transfers_match_cli_evidence(self):
        older = history.observation()
        older['family']['records'][-1]['name'] = '旧作 & <archive>'
        older['licenses'][-1]['license_evidence']['note'] = 'PRIVATE_RAW'
        self.publish(older)
        newer = history.observation(own=(REFS[0],), extra=100)
        newer['family']['records'][-1]['name'] = '新作'
        self.publish(newer, '--max-unexplained-removal-ratio', '1')
        cli = self.fixture.changes()
        pointer = manifest_path(self.output)
        before = pointer.read_bytes()
        result = self.get()['activity']['comparison']
        self.assertEqual(pointer.read_bytes(), before)
        self.assertEqual(result['state'], 'complete')
        self.assertEqual(result['previous_at'], cli['previous']['collected_at'])
        self.assertEqual(result['counts'], cli['counts'])
        for key in ('added', 'absent', 'account_to_shared', 'shared_to_account'):
            self.assertEqual(result['counts'][key], 1, key)
        items = {row['appid']: row for row in result['changes']}
        self.assertEqual(len(result['changes']), 4)
        self.assertEqual(items[REFS[1]]['name'], '旧作 & <archive>')
        self.assertEqual(items[100]['name'], '新作')
        for expected in cli['changes']:
            item = items[expected['appid']]
            self.assertIsInstance(item['name'], str)
            self.assertEqual({k: v for k, v in item.items() if k != 'name'}, expected)

    def test_unverified_old_name_is_never_returned_and_current_games_still_load(self):
        older = history.observation()
        older['family']['records'][-1]['name'] = 'Only in history'
        self.publish(older)
        previous, _ = read_generation(self.output)
        self.publish(history.observation(extra=100), '--max-unexplained-removal-ratio', '1')
        self.assertEqual(self.get()['activity']['comparison']['state'], 'complete')
        artifact = previous / 'steam_library.json'
        artifact.write_bytes(artifact.read_bytes().replace(b'Only in history', b'PRIVATE_RAW'))
        page = self.get()
        self.assertEqual({int(g['appid']) for g in page['games']}, {1, REFS[0], 100})
        self.assertEqual(page['activity']['comparison'], {
            'state': 'unavailable', 'reason': 'history_unverified', 'counts': None, 'changes': []})

    def test_return_of_license_evidence_does_not_look_like_a_new_purchase(self):
        from steam_library_toolkit.cli.history import changes_summary
        first = history.observation()
        first['client']['records'].append({'appid': 40000, 'name': 'Client only', 'app_type': 'game'})
        first.update(license_status='failed', licenses=[])
        self.publish(first)
        second = history.observation()
        second['client']['records'] = first['client']['records']
        second['licenses'].append({**second['licenses'][0], 'appid': 40000})
        self.publish(second)
        report = self.fixture.changes(appid=1)
        view = self.get()['activity']['comparison']
        self.assertEqual(view['counts']['license_sources_changed'], 4)
        self.assertEqual(view['counts']['ownership_unknown'], 1)
        self.assertEqual(view['counts']['shared_to_account'], 0)
        self.assertEqual(view['counts']['account_to_shared'], 0)
        self.assertEqual(report['evidence_coverage']['ownership']['resolved'], 1)
        self.assertEqual(view['counts'], report['counts'])
        self.assertEqual(report['previous']['license_state'], 'unavailable')
        self.assertEqual(report['current']['license_state'], 'complete')
        self.assertEqual(view['evidence_notes'][0], '上次未能完整读取许可清单，本次已恢复。')
        self.assertIn('本次有 4 项多了许可清单证据。', view['evidence_notes'])
        self.assertIn('仍需核对', ''.join(view['evidence_notes']))
        self.assertIn('有 1 项上次归属未知，本次已确认。', view['evidence_notes'])
        self.assertTrue(set(view['evidence_notes']).issubset(changes_summary(report, appid=1)))

    def test_sibling_pointer_is_not_a_valid_current_even_with_valid_hashes(self):
        self.publish(history.observation())
        self.publish(dict(history.observation(), steam_id=history.OTHER), output=self.other)
        library = PickerLibrary(self.output, edit=True)
        pointer = manifest_path(self.output)
        foreign = manifest_path(self.other).read_bytes()
        pointer.write_bytes(foreign)
        for route in ('/api/library', '/api/run'):
            self.assertEqual(self.get(route, status=503)['error'], 'LIBRARY_UNAVAILABLE')
        self.assertEqual(self.get('/api/libraries')[0]['status'], 'unavailable')
        self.assertEqual(self.get('/api/library?library=1')['run']['account'], '***0002')
        with self.assertRaisesRegex(ValueError, 'GENERATION_MISMATCH'):
            library.editor.change({}, apply=True)
        self.assertEqual(pointer.read_bytes(), foreign)

    def test_switched_pointer_during_activity_read_rejects_the_mixed_response(self):
        self.publish(history.observation())
        pointer = manifest_path(self.output)
        old = pointer.read_bytes()
        self.publish(history.observation(own=(1, REFS[0])))

        def switch(*_):
            pointer.write_bytes(old)

        with patch('steam_library_toolkit.web.activity.latest_failure', side_effect=switch):
            result = self.get(status=503)
        self.assertEqual(result['error'], 'LIBRARY_UNAVAILABLE')
        self.assertNotIn('games', result)
        self.assertNotIn('activity', result)
        self.assertEqual(self.get()['activity']['comparison']['reason'], 'no_verified_previous')

    def test_edit_and_undo_preserve_the_observation_and_original_comparison(self):
        self.publish(history.observation())
        self.publish(history.observation(own=(1, REFS[0])))
        original = self.get()
        self.assertEqual(original['activity']['comparison']['state'], 'complete')
        for category, operation in (('策略', 'browser_classification_edit'), (None, 'browser_classification_undo')):
            correct(self.output, 1, category)
            page = self.get()
            self.assertNotEqual(page['run']['run_id'], original['run']['run_id'])
            self.assertEqual(page['activity']['operation'], operation)
            manifest = json.loads(manifest_path(self.output).read_bytes())
            self.assertEqual(page['activity']['saved_at'], manifest['committed_at'])
            self.assertNotEqual(page['activity']['saved_at'], page['activity']['collected_at'])
            self.assertEqual(page['activity']['collected_at'], original['activity']['collected_at'])
            self.assertEqual(page['activity']['comparison'], original['activity']['comparison'])

    def test_strict_failure_shows_both_personal_and_pics_reasons(self):
        self.publish(history.observation())
        failed = dict(history.observation(), license_status='failed', license_error_code='PICS_CACHE_TIMEOUT',
                      playtime_status='failed', playtime_error_code='PLAYTIME_TIMEOUT')
        self.publish(failed, '--strict', fails=True)
        activity = self.get()['activity']
        self.assertEqual(activity['failure']['required_playtime_error'], 'PLAYTIME_TIMEOUT')
        self.assertEqual(activity['failure']['required_pics_error'], 'PICS_CACHE_TIMEOUT')
        self.assertIn('等待个人游玩记录超时', activity['failure_hint'])
        self.assertIn('PICS 缓存', activity['failure_hint'])
        failed['family'] = {'state': 'partial', 'error_code': 'FAMILY_LIST_CHANGED'}
        self.publish(failed, fails=True)
        activity = self.get()['activity']
        self.assertNotIn('required_playtime_error', activity['failure'])
        self.assertNotIn('游玩记录', activity['failure_hint'])

    def test_library_selection_scopes_failures_and_history_and_keeps_summaries_small(self):
        self.publish(history.observation())
        self.publish(history.observation(own=(1, REFS[0])))
        failed = history.observation()
        failed['family'] = {'state': 'partial', 'error_code': 'FAMILY_LIST_CHANGED'}
        self.publish(failed, fails=True)
        self.publish(dict(history.observation(extra=100), steam_id=history.OTHER), output=self.other)
        primary = self.get()['activity']
        failure = primary['failure']
        self.assertEqual(set(failure), {'finished_at', 'stage', 'error_code'})
        self.assertIn('按原范围重试', primary['failure_hint'])
        self.assertEqual((failure['stage'], failure['error_code']), ('family', 'FAMILY_SOURCE_FAILED'))
        self.assertGreater(datetime.fromisoformat(failure['finished_at']), datetime.fromisoformat(primary['collected_at']))
        self.assertEqual(primary['comparison']['counts']['shared_to_account'], 1)
        other = self.get('/api/library?library=1')
        self.assertEqual(other['run']['account'], '***0002')
        self.assertIsNone(other['activity']['failure'])
        self.assertNotIn('failure_hint', other['activity'])
        self.assertEqual(other['activity']['comparison']['reason'], 'no_verified_previous')
        self.assertEqual(self.get('/api/library?library=0')['activity'], primary)
        self.assertNotIn('activity', self.get('/api/run'))
        choices = self.get('/api/libraries')
        self.assertEqual(len(choices), 2)
        for choice in choices:
            self.assertNotIn('activity', choice)
