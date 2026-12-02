import http.client
import json
from pathlib import Path
import tempfile
import threading
import unittest

from support import run_bundle
from steam_library_toolkit.storage.runs import manifest_path, publish_run, read_generation
from steam_library_toolkit.web.server import PickerLibrary, create_server
from steam_library_toolkit.web.view_model import play_facets


class PickerReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.target = Path(tmp.name) / 'source.json'
        self.second = Path(tmp.name) / 'other.json'
        publish_run(self.target, *run_bundle('first'))
        rows, audit = run_bundle('first')
        audit['steam_id'] = '76561198000000002'
        publish_run(self.second, rows, audit)
        self.server = create_server(PickerLibrary(self.target, edit=True), 0,
                                    extra_libraries=[PickerLibrary(self.second, edit=True), PickerLibrary(self.second)])
        worker = threading.Thread(target=self.server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(worker.join)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def request(self, route, body=None, origin=True):
        port = self.server.server_port
        conn = http.client.HTTPConnection('127.0.0.1', port, timeout=5)
        try:
            headers = {'Content-Type': 'application/json'}
            if origin:
                headers['Origin'] = f'http://127.0.0.1:{port}'
            conn.request('GET' if body is None else 'POST', route,
                         body=json.dumps(body) if body is not None else None, headers=headers)
            response = conn.getresponse()
            return response.status, json.loads(response.read())
        finally:
            conn.close()

    def edit(self):
        _, run = self.request('/api/run')
        return {'action': 'edit', 'appid': '1', 'revision': run['editor']['revision'],
                'rule': {'main_category': '策略', 'reason': 'Reviewed mechanics'}}

    def test_preview_apply_and_undo_create_generations_and_preserve_original(self):
        directory, prior = read_generation(self.target, 'classified.json', 'steam_library_classified.json')
        original = {p.name: p.read_bytes() for p in directory.iterdir()}
        before_pointer = manifest_path(self.target).read_bytes()
        change = self.edit()
        status, preview = self.request('/api/review/preview', change)
        self.assertEqual(status, 200, preview)
        self.assertEqual(preview['after']['main_category'], '策略')
        self.assertEqual(preview['after']['primary'], '策略/模拟')
        self.assertEqual(manifest_path(self.target).read_bytes(), before_pointer)
        change['preview'] = preview['preview']
        self.assertEqual(self.request('/api/review/apply', {**change, 'rule': {'main_category':'射击','reason':'changed'}})[0], 409)
        self.assertEqual(self.request('/api/review/apply', change)[0], 200)
        self.assertEqual(self.request('/api/review/apply', change)[0], 409)
        _, result = self.request('/api/library')
        self.assertEqual(result['games'][0]['analysis']['primary'], '策略/模拟')
        self.assertEqual(result['run']['editor']['undo_appid'], '1')
        undo = {'action':'undo','appid':'1','revision':result['run']['editor']['revision']}
        _, preview = self.request('/api/review/preview', undo)
        self.assertEqual(self.request('/api/review/apply', {**undo,'preview':preview['preview']})[0],200)
        _, current = read_generation(self.target, 'classified.json', 'steam_library_classified.json')
        for file in ('classified.json', 'steam_library.json', 'steam_library_classified.json'):
            self.assertEqual([{k:v for k,v in row.items() if k != 'run_id'} for row in prior[file]],
                             [{k:v for k,v in row.items() if k != 'run_id'} for row in current[file]])
        self.assertEqual(original, {p.name:p.read_bytes() for p in directory.iterdir()})

    def test_other_account_readonly_mode_foreign_origins_and_stale_previews(self):
        status, choices = self.request('/api/libraries')
        self.assertEqual(status, 200)
        self.assertEqual([c['account'] for c in choices],['***0001','***0002','***0002'])
        self.assertEqual(self.request('/api/library?library=not-configured')[0],404)
        change = self.edit()
        self.assertEqual(self.request('/api/review/preview?library=1',change)[0],409)
        self.assertEqual(self.request('/api/review/preview?library=2',change)[0],404)
        self.assertEqual(self.request('/api/review/preview',change,origin=False)[0],403)
        _, result = self.request('/api/review/preview',change)
        publish_run(self.target, *run_bundle('second'))
        self.assertEqual(self.request('/api/review/apply',{**change,'preview':result['preview']})[0],409)
        self.assertEqual(self.request('/api/run')[1]['run_id'],'second')

    def test_consumers_keep_unknown_zero_historical_and_false_distinct(self):
        self.assertEqual(play_facets({})['playtime_minutes'],None)
        record = {'appid':1, 'playtime_evidence':{'playtime_forever':{'state':'known_zero','value':0}},
                  'is_controller':False,'is_multiplayer':True}
        proof = {'state':'known','source':'store_api','identity_state':'matched','returned_appid':1,'requested_appid':1}
        view = play_facets(record, {'is_controller':proof, 'is_multiplayer':proof})
        self.assertEqual((view['playtime_minutes'],view['playtime_state'],view['is_controller'],view['is_multiplayer']),
                         (0,'known_zero',False,True))
        record['playtime_evidence']['playtime_forever']={'state':'historical','value':90}
        self.assertEqual(play_facets(record)['playtime_state'],'historical')
        self.assertEqual(play_facets({'playtime_minutes':0})['playtime_state'],'unverified')
        self.assertIsNone(play_facets(record)['is_controller'])
        self.assertIsNone(play_facets(record, {'is_controller': {**proof,'identity_state':'unverified'}})['is_controller'])
        self.assertIsNone(play_facets(record, {'is_controller': {**proof,'returned_appid':2}})['is_controller'])

    def test_corrections_follow_verified_library_across_normal_operations(self):
        from steam_library_toolkit.cli.reclassify import reclassify
        from steam_library_toolkit.cli.enrich import enrich
        from unittest.mock import patch
        change = self.edit()
        _, preview = self.request('/api/review/preview', change)
        self.assertEqual(self.request('/api/review/apply', {**change,'preview':preview['preview']})[0], 200)
        published = self.target.parent / 'rebuilt.json'
        reclassify(self.target, published)
        enriched = self.target.parent / 'enriched.json'
        with patch('steam_library_toolkit.cli.enrich.cached_store_details', return_value=None):
            enrich(self.target, enriched)
        publish_run(self.target, *run_bundle('collection-without-game', (2,)))
        publish_run(self.target, *run_bundle('collected-again'))
        for target in (published, enriched, self.target):
            _, payloads = read_generation(target,'classified.json')
            self.assertEqual(payloads['classified.json'][0]['main_category'], '策略')
            self.assertEqual(payloads['steam_library.audit.json']['browser_rules']['apps']['1'], change['rule'])
        self.assertNotIn('browser_rules',read_generation(self.second)[1]['steam_library.audit.json'])

    def test_unknown_retained_store_flags_are_unknown_in_picker(self):
        from steam_library_toolkit.sources.metadata import inherit_field_evidence
        rows, audit = run_bundle('retained')
        for row in rows:
            row['is_controller'] = False
        effective = inherit_field_evidence(rows, None)
        effective['2']['is_controller'] = {'source':'store_cache', 'state':'known', 'identity_state':'matched',
                                          'requested_appid':2, 'returned_appid':2}
        audit['metadata'] = {'effective_fields': effective}
        publish_run(self.target, rows, audit)
        _, data = self.request('/api/library')
        self.assertEqual([g['is_controller'] for g in data['games']], [None,False])
