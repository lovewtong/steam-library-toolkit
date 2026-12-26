"""Offline coverage checks for collection-time fallback and provenance."""
import contextlib
import io
import json
import sys
import time
import unittest
from unittest.mock import patch

import test_appinfo_shards as shards
import test_appinfo_tags as vdf
import test_collection_baseline as baseline
import test_steam_families as families
from steam_library_toolkit.cli import collect
from steam_library_toolkit.sources.changes import compare_rows
from steam_library_toolkit.sources.reconcile import SourceResult, reconcile
from steam_library_toolkit.storage.runs import read_generation


def sparse():
    data = families.payload()
    data['client']['records'][0].update(name='Unknown App 1', app_type='unknown')
    data['family']['records'].pop(0)
    data['family']['completeness']['eligible_games'] = 2
    data['licenses'][0].update(pics_detail='empty_body', pics_final_empty=True)
    data['licenses'][1].update(pics_detail='empty_common', name='  ')
    data['licenses'][2].update(pics_detail='present', name='Title', app_type='Game')
    data['licenses'][3].update(pics_detail='missing_common', app_type='unknown')
    data['missing_appinfo'] = 2
    return data


class FieldQualityTests(unittest.TestCase):
    def setUp(self):
        self.case = baseline.CollectionBaselineTests()
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()
        self.path = self.case.output.with_name('private-appinfo.vdf')

    def test_quality_separates_license_apps_from_retained_and_field_gaps(self):
        rows, audit = families.collected(sparse(), strict=True)
        quality = audit['source_quality']
        pics = quality['pics']
        self.assertEqual((pics['license_apps'], pics['retained_apps']), (4, 3))
        self.assertEqual((pics['license_missing_types'], pics['license_missing_names']), (3, 3))
        self.assertEqual(pics['details'], {'empty_body': 1, 'empty_common': 1, 'present': 1, 'missing_common': 1})
        self.assertEqual(pics['final_frame_empty'], 1)
        self.assertNotIn('missing_common', pics['retained_details'])
        for key in ('names', 'types'):
            self.assertEqual((pics['missing_' + key], pics['resolved_' + key]), (2, 1))
            self.assertEqual(pics[key + '_from'], {'family_library': 1})
            self.assertEqual(quality[key]['unresolved'], 1)
        self.assertNotIn('name', rows[0]['provenance'])
        self.assertEqual(rows[0]['name'], 'Unknown App 1')

    def test_placeholder_from_old_bridge_does_not_mask_snapshot_name(self):
        for value in ('Unknown App 1', '  UNKNOWN APP 1  ', '  ', '\u200b', '\ufeff', '\x01'):
            rows, _ = reconcile([SourceResult('licenses', [{'appid': 1, 'name': value}]),
                                 SourceResult('license_file', [{'appid': 1, 'name': 'Real name'}])])
            self.assertEqual(rows[0]['name'], 'Real name')
            self.assertEqual(rows[0]['provenance']['name'], 'license_file')

    def test_duplicate_records_and_untrusted_hints_are_not_raw_quality_counts(self):
        data = sparse()
        data['licenses'][0].update(pics_detail=['PRIVATE'], pics_final_empty=True)
        data['licenses'][1].update(pics_detail='PRIVATE', pics_final_empty=1)
        data['licenses'] *= 2
        data['missing_appinfo'] = 8
        _, audit = families.collected(data)
        source = audit['sources']['licenses']
        self.assertEqual(source['count'], 4)
        self.assertNotIn('missing_appinfo', source['completeness'])
        pics = audit['source_quality']['pics']
        self.assertEqual(pics['details']['unreported'], 2)
        self.assertEqual(pics['final_frame_empty'], 0)
        self.assertEqual(sum(pics['details'].values()), 4)
        self.assertNotIn('PRIVATE', json.dumps(audit))

    def test_no_coverage_claim_for_failed_source_and_distinguish_empty(self):
        for status, state in [('failed', 'unavailable'), ('partial', 'partial')]:
            _, report = families.collected(dict(sparse(), license_status=status))
            self.assertEqual(report['source_quality']['pics'], {'state': state})
        _, report = families.collected(dict(sparse(), licenses=[], missing_appinfo=0))
        self.assertEqual(report['source_quality']['pics']['retained_apps'], 0)
        self.assertEqual(report['source_quality']['pics']['missing_names'], 0)

    def test_cache_fills_only_existing_fields_and_never_changes_client_snapshot(self):
        stamp = int(time.time())
        self.path.write_bytes(vdf.cache(*(vdf.entry(vdf.payload(inner=i, name=b'Local title', kind=b'Game'),
                                                    outer=i, stamp=stamp)
                                          for i in (1, *families.REFS, 4, 5))))
        snapshot = self.case.output.with_name('snapshot.json')
        self.case.invoke(sparse(), '--appinfo', str(self.path), '--strict', '--snapshot-out', str(snapshot))
        _, data = read_generation(self.case.output)
        audit, rows = data['steam_library.audit.json'], data['steam_library.json']
        quality = audit['source_quality']
        self.assertEqual(quality['local_appinfo'], {'requested': 1, 'states': {'present': 1}, 'names': 1, 'types': 1})
        self.assertEqual(quality['pics']['types_from'], {'family_library': 1, 'local_appinfo': 1})
        self.assertEqual(quality['pics']['missing_types'], 2)
        self.assertEqual(quality['pics']['resolved_types'], 2)
        self.assertEqual(audit['summary']['classifiable_games'], 3)
        self.assertEqual([r['appid'] for r in rows], sorted((1, *families.REFS)))
        self.assertEqual(rows[0]['provenance']['app_type'], 'local_appinfo')
        self.assertEqual(rows[0]['name'], 'Local title')
        self.assertTrue(all(r['name'].startswith('Family Game') for r in rows[1:]))
        self.assertEqual(rows[0]['evidence']['local_appinfo'], {'updated_at': stamp, 'fields': ['name', 'app_type']})
        self.assertNotIn('private-appinfo', json.dumps(audit))
        self.assertNotIn('Local title', snapshot.read_text(encoding='utf-8'))
        self.assertIn('补足名称 1 个', self.case.temp_log.getvalue())

    def test_sharded_cache_type_keeps_real_name_and_reaches_history_and_difference(self):
        self.path.mkdir()
        number = vdf.appinfo_tags._shard_id(1)
        shard = shards.shard(shards.record(1, stamp=int(time.time()), name=b'Cache title'), number=number)
        (self.path / f'appinfo_{number:02x}.vdf').write_bytes(shard)
        data = sparse()
        data['api']['records'] = []
        data['client']['records'][0]['name'] = 'Client title'
        before, old = families.collected(data)
        rows, audit = families.collected(data, appinfo=self.path)
        self.assertEqual(rows[0]['name'], 'Client title')
        self.assertEqual(rows[0]['provenance']['name'], 'client_library')
        self.assertEqual(rows[0]['evidence']['local_appinfo']['fields'], ['app_type'])
        self.assertEqual(audit['difference_summary']['client_not_api']['by_type'], {'game': 1})
        self.assertEqual(audit['difference_summary']['license_not_client']['by_type'], {'unknown': 1, 'game': 2})
        change = compare_rows(before, old, rows, audit, appid=1)['changes'][0]
        self.assertIn('app_type_resolved', change['events'])
        self.assertEqual(change['after']['app_type_source'], 'local_appinfo')

    def test_strict_failure_keeps_pointer_when_playtimes_are_not_available(self):
        self.case.invoke(sparse(), '--strict')
        pointer = self.case.pointer.read_bytes()
        for data in (dict(sparse(), playtime_status='failed'), dict(sparse(), playtimes=None)):
            self.case.invoke(data, '--strict', exit_code=1)
            self.assertEqual(self.case.pointer.read_bytes(), pointer)
            rows, report = families.collected(data, strict_membership=True)
            self.assertEqual(len(rows), 3)
            self.assertEqual(report['status'], 'degraded')
            self.assertNotEqual(report['sources']['client_last_played_times']['state'], 'complete')

    def test_invalid_or_stale_cache_cannot_create_type_or_ownership(self):
        for content, state in ((b'bad', 'invalid'), (vdf.cache(vdf.entry(vdf.payload(inner=1), outer=1)), 'stale')):
            self.path.write_bytes(content)
            rows, report = families.collected(sparse(), appinfo=self.path)
            previous, _ = families.collected(sparse())
            self.assertEqual(report['source_quality']['local_appinfo']['states'], {state: 1})
            self.assertEqual([r['ownership'] for r in rows], [r['ownership'] for r in previous])
            self.assertEqual(rows[0]['app_type'], 'unknown')
            self.assertNotIn('local_appinfo', rows[0]['evidence'])

    def test_cache_only_if_trusted_and_never_used_to_expand_candidates(self):
        data = sparse()
        data['client'] = data['family'] = {'state': 'unavailable'}
        with patch('steam_library_toolkit.sources.appinfo_tags.read_appinfo_details') as read:
            _, audit = families.collected(data, appinfo=self.path, allow_candidate_membership=True)
            read.assert_not_called()
        self.assertEqual(audit['source_quality']['local_appinfo'], {'state': 'unverified_membership'})

    def test_aliases_and_non_client_mode_rejected_before_authentication(self):
        out = self.case.output
        for path in (out, self.case.pointer, out.with_suffix('.audit.json'), out.with_suffix('.collect.lock'),
                     out.with_suffix('.candidates.collect.lock'), out.parent):
            with self.subTest(alias=path.name):
                client = self.case.invoke(sparse(), '--appinfo', str(path), exit_code=2)
                client.assert_not_called()
        with patch.object(sys, 'argv', ['collect', '--source', 'api', '--appinfo', str(self.path)]), \
                contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as stopped:
            collect.main()
        self.assertEqual(stopped.exception.code, 2)
        self.assertFalse(self.case.pointer.exists())
