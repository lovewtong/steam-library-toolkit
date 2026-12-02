"""Store identity and portable effective observations, using synthetic runs only."""
import copy
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import Mock, patch

from steam_library_toolkit.cli.enrich import enrich
from steam_library_toolkit.sources.metadata import apply_observation, inherit_field_evidence, parse_fields
from steam_library_toolkit.sources.store import cached_store_details, get_store_result
from steam_library_toolkit.storage.runs import load_library, manifest_path, publish_run, resolve_artifact
from support import run_bundle


def response(appid, payload):
    return Mock(status_code=200, json=Mock(return_value={str(appid): {'success': True, 'data': payload}}))


class StoreIdentityTests(unittest.TestCase):
    def test_response_identity_is_required_before_parsing_fields(self):
        for identity, expected in ((None, 'identity_missing'), (True, 'identity_invalid'),
                                   ('1', 'identity_invalid'), (0, 'identity_invalid'),
                                   (2**32, 'identity_invalid'), (2, 'identity_mismatch'), (1, 'success')):
            with self.subTest(identity=identity), patch('steam_library_toolkit.sources.store.get_response',
                    return_value=response(1, {'steam_appid': identity, 'genres': [], 'type': 'game'})):
                result = get_store_result(1)
            self.assertEqual(result['status'], expected)
            self.assertEqual(result['requested_appid'], 1)
            if expected == 'success':
                self.assertEqual(result['details']['field_states']['genres'], 'empty')
            else:
                self.assertIsNone(result['details'])
        with patch('steam_library_toolkit.sources.store.get_response', return_value=response(1, {})):
            self.assertEqual(get_store_result(1)['status'], 'identity_missing')

    def test_alias_responses_preserve_fields_and_identity_on_direct_and_cached_reads(self):
        for requested, returned in ((21110, 21090), (21120, 21090), (1449560, 412020)):
            with self.subTest(requested=requested), tempfile.TemporaryDirectory() as directory:
                row = {'appid': requested, 'genres': ['Original'], 'developers': ['Original studio']}
                original = copy.deepcopy(row)
                with patch('steam_library_toolkit.sources.store.get_response', return_value=response(requested,
                        {'steam_appid': returned, 'genres': [], 'developers': ['Other studio']})) as request:
                    for source in ('store_api', 'store_cache'):
                        stats, observation, metadata = {}, {}, {}
                        details = cached_store_details(requested, directory, audit_meta=stats, observation=observation)
                        apply_observation(row, details, stats, observation, metadata)
                        self.assertEqual(row, original)
                        self.assertEqual(stats.get('success', 0), 0)
                        self.assertEqual(metadata['apps'][str(requested)]['state'], 'identity_mismatch')
                        self.assertEqual(observation['source'], source)
                        self.assertEqual(observation['returned_appid'], returned)
                        self.assertEqual(observation['requested_appid'], requested)
                        self.assertTrue(all(item['action'] == 'retained'
                                            for item in metadata['apps'][str(requested)]['field_actions'].values()))
                    self.assertEqual(request.call_count, 1)

    def test_old_or_misbound_success_cache_is_refetched_then_reused(self):
        for schema, requested, returned in ((6, 1, 1), (7, 2, 1), (7, 1, 2), (7, 1, True)):
            with self.subTest(cache=(schema, requested, returned)), tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / '1.json'
                path.write_text(json.dumps({'schema_version': schema, 'fetched_at': 100,
                    'status': 'success', 'requested_appid': requested, 'returned_appid': returned,
                    'identity_state': 'matched', 'details': parse_fields({'genres': []})}), encoding='utf-8')
                with patch('steam_library_toolkit.sources.store.time.time', return_value=101), \
                        patch('steam_library_toolkit.sources.store.get_response', return_value=response(1,
                            {'steam_appid': 1, 'genres': [{'description': 'Verified'}]})) as request:
                    direct, warm = {}, {}
                    cached_store_details(1, directory, observation=direct)
                    result = cached_store_details(1, directory, observation=warm)
                    self.assertEqual(request.call_count, 1)
                self.assertEqual(result['genres'], ['Verified'])
                self.assertEqual(direct['source'], 'store_api')
                self.assertEqual(warm['source'], 'store_cache')
                self.assertEqual(warm['identity_state'], 'matched')
                self.assertEqual(json.loads(path.read_text())['schema_version'], 7)


class EffectiveObservationTests(unittest.TestCase):
    def test_partial_failure_and_portable_multigeneration_keep_effective_evidence(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, first, second = (root / name for name in ('source.json', 'first.json', 'second.json'))
            rows, audit = run_bundle('original')
            audit['metadata'] = {'apps': {}}
            for row in rows:
                row.update(genres=[], categories=[])
                row.setdefault('provenance', {})['store_metadata'] = 'store_api'
                audit['metadata']['apps'][str(row['appid'])] = {
                    'state': 'success', 'fields': {'genres': 'empty', 'categories': 'empty'},
                    'applied_fields': ['genres', 'categories'], 'source': 'store_api',
                    'fetched_at': 100, 'read_at': 101}
            publish_run(source, rows, audit)
            source_pointer = manifest_path(source).read_bytes()
            def failure(appid, cache_dir, refresh, stats, **kwargs):
                stats.update(not_found=1, cache_hits=0)
                kwargs['observation'].update(source='store_api', fetched_at=200, read_at=201)
            with patch('steam_library_toolkit.cli.enrich.cached_store_details', side_effect=failure):
                _, first_meta = enrich(source, first, appids=[1])
            self.assertEqual(set(first_meta['apps']), {'1'})
            for appid in ('1', '2'):
                self.assertEqual(first_meta['effective_fields'][appid]['genres']['state'], 'empty')
                self.assertEqual(first_meta['effective_fields'][appid]['genres']['fetched_at'], 100)
                self.assertEqual(first_meta['effective_fields'][appid]['genres']['identity_state'], 'unverified')
            def partial(appid, cache_dir, refresh, stats, **kwargs):
                stats.update(success=1, cache_hits=0)
                kwargs['observation'].update(source='store_api', fetched_at=300, read_at=301,
                    requested_appid=appid, returned_appid=appid, identity_state='matched')
                return parse_fields({'genres': [{'description': 'New genre'}]})
            with patch('steam_library_toolkit.cli.enrich.cached_store_details', side_effect=partial):
                _, second_meta = enrich(first, second, appids=[2])
            fields = second_meta['effective_fields']
            self.assertEqual(fields['1'], first_meta['effective_fields']['1'])
            self.assertEqual(fields['2']['genres']['fetched_at'], 300)
            self.assertEqual(fields['2']['genres']['identity_state'], 'matched')
            self.assertEqual(fields['2']['categories']['fetched_at'], 100)
            self.assertEqual(load_library(second)[1]['categories'], [])
            # Copy only the latest pointer and generation; no ancestor run is available.
            detached = root / 'detached' / 'library.json'
            detached.parent.mkdir()
            pointer = json.loads(manifest_path(second).read_text())
            shutil.copytree(resolve_artifact(second).parent, detached.parent / pointer['path'])
            shutil.copy2(manifest_path(second), manifest_path(detached))
            with patch('steam_library_toolkit.cli.enrich.cached_store_details', side_effect=failure):
                _, detached_meta = enrich(detached, root / 'third.json')
            self.assertEqual(detached_meta['effective_fields'], fields)
            self.assertEqual(manifest_path(source).read_bytes(), source_pointer)
            self.assertEqual(load_library(source), rows)

    def test_legacy_empty_value_without_applied_observation_stays_unknown(self):
        rows = [{'appid': 1, 'genres': [], 'categories': [], 'provenance': {'store_metadata': 'store_api'}}]
        for prior in (None, {}, {'apps': {'1': {'state': 'not_found', 'fields': {'genres': 'empty'}}}}):
            evidence = inherit_field_evidence(rows, prior)['1']['genres']
            self.assertEqual(evidence['state'], 'unknown')
            self.assertIsNone(evidence['fetched_at'])
            self.assertEqual(evidence['reason'], 'prior_observation_unavailable')

    def test_new_observation_updates_only_applied_field_evidence(self):
        row = {'appid': 1, 'genres': ['Original'], 'categories': []}
        metadata = {'effective_fields': inherit_field_evidence([row], None)}
        observation = {'source': 'store_api', 'fetched_at': 100, 'read_at': 101,
                       'requested_appid': 1, 'returned_appid': 1, 'identity_state': 'matched'}
        apply_observation(row, parse_fields({'genres': [], 'categories': None}), {'success': 1}, observation, metadata)
        effective = metadata['effective_fields']['1']
        self.assertEqual(effective['genres']['state'], 'empty')
        self.assertEqual(effective['genres']['identity_state'], 'matched')
        self.assertEqual(effective['categories']['state'], 'unknown')
        saved = copy.deepcopy(effective)
        apply_observation(row, None, {'identity_mismatch': 1}, {'source': 'store_api'}, metadata)
        self.assertEqual(metadata['effective_fields']['1'], saved)
