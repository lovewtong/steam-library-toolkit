"""Only pinned, published observations can contribute source quality samples."""
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from io import StringIO
import json
from pathlib import Path
import shutil
import sys
import unittest
from unittest.mock import patch

from steam_library_toolkit.cli import history
from steam_library_toolkit.storage import quality, runs
from steam_library_toolkit.storage.collection import OBSERVATION_FILES, observation_reference
from test_derived_corrections import correct
import test_history_changes as fixtures


class QualityHistoryTests(unittest.TestCase):
    def setUp(self):
        case = fixtures.HistoryChangesTests()
        self.addCleanup(case.doCleanups)
        case.setUp()
        self.output, self.publish = case.output, case.publish
        self.pointer = runs.manifest_path(self.output)

    def publish_modified(self, modify, *, legacy=False):
        """Change synthetic diagnostics before the publisher computes hashes."""
        write = runs.atomic_json

        def writer(path, data):
            if path.name == 'steam_library.audit.json':
                data = deepcopy(data)
                modify(data)
            elif legacy and path.name == 'steam_library.json':
                data = deepcopy(data)
                for row in data:
                    row.pop('playtime_quality', None)
            write(path, data)

        with patch.object(runs, 'atomic_json', side_effect=writer):
            self.publish(fixtures.observation())

    def cli(self, *flags, source=None):
        args = ['history', 'quality', '--input', str(source or self.output), *flags]
        out, err = StringIO(), StringIO()
        with patch.object(sys, 'argv', args), redirect_stdout(out), redirect_stderr(err):
            history.main()
        self.assertEqual(err.getvalue(), '')
        for value in (self.output.parent.name, fixtures.ACCOUNT, 'PRIVATE', '812345678', '923456789',
                      'run_id', 'appid', *map(str, fixtures.REFS)):
            self.assertNotIn(value, out.getvalue())
        return out.getvalue() if '--summary' in flags else json.loads(out.getvalue())

    def test_summary_is_a_short_redacted_view_of_the_same_checked_results(self):
        self.assertIn('没有可核验的已发布采集', self.cli('--summary'))
        self.publish(fixtures.observation())
        old, _ = runs.read_generation(self.output)
        self.publish(dict(fixtures.payload(), missing_appinfo=3))
        self.publish(dict(fixtures.observation(), license_status='failed', license_error_code='PICS_CACHE_TIMEOUT',
                          client_timing={'pics_ms': 1500}))
        (old / 'classified.json').unlink()
        summary = self.cli('--summary', source=self.pointer)
        for text in ('最近 2 次已发布采集', '客户端与家庭库', 'UTC', '不含失败尝试', '许可不可用', 'PICS 等待 1.5 秒',
                     '缓存超时', '许可应用数 未知', '许可应用数 4，缺 common 3', '库内有许可 3，缺类型 3，已补 3', '已截断'):
            self.assertIn(text, summary)
        self.assertNotIn('成功率', summary)
        self.assertIn('查询上限', self.cli('--limit', '1', '--summary'))

    def test_incomplete_file_map_cannot_understate_the_read_budget(self):
        self.publish(fixtures.observation())
        reference = observation_reference(self.pointer.read_bytes())
        with patch.object(quality, '_size', side_effect=AssertionError('invalid map must fail before file access')):
            for files in (None, {}, {'steam_library.audit.json': '0' * 64}):
                with self.subTest(files=files), self.assertRaisesRegex(ValueError, 'invalid_reference'):
                    quality._reserve(self.output.parent, dict(reference, files=files), 100)

    def test_newest_first_counts_only_published_collections_not_failures_edits_or_undo(self):
        self.publish(dict(fixtures.observation(), license_status='failed', license_error_code='PICS_LIST_TIMEOUT',
                          client_timing={'pics_ms': 1200}))
        correct(self.output, 1, '策略')
        self.publish(dict(fixtures.observation(), license_status='failed', license_error_code='PICS_CACHE_TIMEOUT',
                          client_timing={'pics_ms': 1500, 'pics_idle_cutoff_ms': 1500}))
        self.publish(dict(fixtures.observation(), license_status='failed'), '--strict', fails=True)
        correct(self.output, 1, '射击')
        correct(self.output, 1)
        before = self.pointer.read_bytes()
        with patch.object(Path, 'iterdir', side_effect=AssertionError('directory scan')):
            result = self.cli(source=self.pointer)
        self.assertEqual(self.pointer.read_bytes(), before)
        self.assertEqual(result['scope'], 'published_collections_only')
        self.assertEqual(result['membership'], 'accessible_snapshot')
        self.assertEqual(result['sample_count'], 2)
        self.assertEqual(result['sources']['licenses'], {'unavailable': 2})
        self.assertEqual(result['sources']['family_library'], {'complete': 2})
        self.assertEqual(result['sources']['license_file'], {'unknown': 2})
        latest, earlier = [sample['pics'] for sample in result['samples']]
        self.assertEqual((latest['timeout'], latest['wait_ms'], latest['idle_cutoff_ms']), ('cache', 1500, 1500))
        self.assertEqual((earlier['timeout'], earlier['wait_ms']), ('list', 1200))
        for key in ('license_apps', 'retained_apps', 'missing_appinfo', 'missing_names', 'resolved_types'):
            self.assertIsNone(latest[key])

    def test_distinct_denominators_legacy_unknowns_and_redaction(self):
        def legacy(audit):
            audit.pop('source_quality', None)
            audit['sources']['licenses']['completeness'] = {'missing_appinfo': 0}
            audit['sources']['PRIVATE'] = {'state': 'complete', 'count': 10}
            audit['sources']['web_api']['error'] = 'PRIVATE'

        self.publish_modified(legacy, legacy=True)
        # The fourth license is a DLC outside the selected library. The
        # other three carry no names or types, resolved by client and Family.
        self.publish(dict(fixtures.payload(), missing_appinfo=3, client_timing={'pics_ms': 110000}))
        result = self.cli()
        self.assertEqual((result['state'], result['reason']), ('available', 'no_verified_previous'))
        recent, old = [sample['pics'] for sample in result['samples']]
        self.assertEqual(recent, {'license_apps': 4, 'missing_appinfo': 3, 'retained_apps': 3,
                                  'missing_names': 3, 'resolved_names': 3, 'missing_types': 3, 'resolved_types': 3,
                                  'wait_ms': 110000, 'idle_cutoff_ms': None, 'timeout': None})
        self.assertEqual(old['missing_appinfo'], 0)
        for key in ('wait_ms', 'missing_types', 'resolved_types', 'retained_apps'):
            self.assertIsNone(old[key])

    def test_invalid_or_stale_diagnostics_cannot_create_counts_or_a_timeout(self):
        def corrupt(audit):
            audit['client_timing'] = {'pics_ms': True, 'pics_idle_cutoff_ms': 420001}
            audit['source_quality']['pics'] = {'retained_apps': 3, 'missing_names': True, 'resolved_names': 0,
                                               'missing_types': 1, 'resolved_types': 2}
            audit['sources']['licenses']['completeness'] = {'missing_appinfo': 100}

        def unavailable(audit):
            corrupt(audit)
            audit['sources']['licenses'].update(state='partial', status='failed', error_code='PRIVATE')

        self.publish_modified(corrupt)
        self.publish_modified(lambda audit: audit['source_quality']['pics'].update(license_apps=20))
        self.publish_modified(unavailable)
        failed, mismatched, invalid = [s['pics'] for s in self.cli()['samples']]
        self.assertTrue(all(value is None for value in failed.values()))
        self.assertIsNone(mismatched['retained_apps'])
        self.assertEqual(invalid['missing_types'], 1)
        for key in ('missing_names', 'resolved_names', 'resolved_types', 'missing_appinfo', 'wait_ms'):
            self.assertIsNone(invalid[key])

    def test_in_range_overlap_must_agree_with_member_rows(self):
        self.publish_modified(lambda a: a['source_quality']['pics'].update(
            retained_apps=0, missing_names=0, missing_types=0, resolved_names=0, resolved_types=0))
        pics = self.cli()['samples'][0]['pics']
        self.assertEqual(pics['license_apps'], 3)
        for key in ('retained_apps', 'missing_names', 'missing_types', 'resolved_names', 'resolved_types'):
            self.assertIsNone(pics[key])

    def test_limits_stop_before_reading_older_files_and_exclude_unverified_tail(self):
        self.publish(fixtures.observation())
        old, _ = runs.read_generation(self.output)
        self.publish(fixtures.observation())
        self.publish(fixtures.observation())
        for name in OBSERVATION_FILES:
            with self.subTest(name=name):
                path = old / name
                raw = path.read_bytes()
                path.write_bytes(raw + b' ')
                try:
                    result = self.cli()
                    self.assertEqual((result['state'], result['sample_count']), ('truncated', 2))
                    self.assertEqual(result['sources']['licenses'], {'complete': 2})
                finally:
                    path.write_bytes(raw)
        with patch('steam_library_toolkit.storage.changes.Observation.referenced', side_effect=AssertionError):
            result = self.cli('--limit', '1')
        self.assertEqual((result['sample_count'], result['reason']), (1, 'limit_reached'))
        for value in (0, -1, 21, True, '3'):
            with self.assertRaises(ValueError):
                quality.quality(self.output, limit=value)

    def test_default_limit_and_explicit_maximum(self):
        for _ in range(6):
            self.publish(fixtures.observation())
        self.assertEqual(self.cli()['sample_count'], 5)
        self.assertEqual(self.cli('--limit', '20')['sample_count'], 6)

    def test_linked_artifacts_are_excluded_even_if_the_bytes_match(self):
        self.publish(fixtures.observation())
        old, _ = runs.read_generation(self.output)
        self.publish(fixtures.observation())
        (self.output.parent / 'alias').hardlink_to(old / 'classified.json')
        result = self.cli()
        self.assertEqual((result['state'], result['sample_count']), ('truncated', 1))
        folder, _ = runs.read_generation(self.output)
        with patch.object(Path, 'is_junction', lambda path: path == folder):
            self.assertEqual(self.cli()['state'], 'unavailable')

    def test_account_scope_and_time_must_match_even_when_hashes_are_valid(self):
        for source, flags, reason in ((dict(fixtures.observation(), steam_id=fixtures.OTHER), (), 'history_mismatch'),
                                      (fixtures.observation(), ('--no-family',), 'scope_changed')):
            with self.subTest(reason=reason):
                other = self.output.parent / (reason + '.json')
                self.publish(source, *flags, output=other)
                origin, _ = runs.read_generation(other)
                ref = observation_reference(runs.manifest_path(other).read_bytes())
                self.publish_modified(lambda audit: audit.update(previous_collection=ref))
                root = runs.read_generation(self.output)[0].parent
                shutil.copytree(origin, root / origin.name)
                result = self.cli()
                self.assertEqual((result['state'], result['reason'], result['sample_count']), ('truncated', reason, 1))
        # A clock reversal within the same account and scope also stops the walk.
        self.publish(fixtures.observation())
        with patch('steam_library_toolkit.sources.reconcile.utc_now', return_value='2001-01-01T00:00:00Z'):
            self.publish(fixtures.observation())
        self.assertEqual(self.cli()['reason'], 'order_unverified')

    def test_unverified_origin_and_derived_runs_are_never_reported_as_collections(self):
        self.publish(fixtures.observation())
        rebuilt = self.output.parent / 'rebuilt.json'
        fixtures.reclassify(self.output, rebuilt)
        correct(self.output, 1, '策略')
        copied = history.copy_run(self.output, self.output.parent / 'backup')
        for path in (rebuilt, copied, self.output.parent / 'missing.json'):
            self.assertEqual(self.cli(source=path)['state'], 'unavailable')

    def test_moving_pointer_broken_manifest_or_io_budget_never_return_false_success(self):
        self.publish(fixtures.observation())
        self.publish(fixtures.observation())
        before = self.pointer.read_bytes()
        with patch.object(quality, '_pointer', side_effect=[before, before + b' ']):
            result = self.cli()
        self.assertEqual((result['reason'], result['sample_count']), ('pointer_changed', 0))
        folder, _ = runs.read_generation(self.output)
        with patch.object(quality, 'MAX_BYTES', sum(p.stat().st_size for p in folder.iterdir())):
            result = self.cli()
        self.assertEqual((result['reason'], result['sample_count']), ('byte_limit', 1))
        manifest = json.loads(before)
        manifest['files']['../PRIVATE'] = '0' * 64
        self.pointer.write_text(json.dumps(manifest), encoding='utf-8')
        with patch.object(quality, 'read_snapshot', side_effect=AssertionError):
            self.assertEqual(self.cli()['state'], 'unavailable')
        self.pointer.write_bytes(before)
        (folder / 'classified.csv').write_bytes(b'PRIVATE')
        self.assertEqual(self.cli()['sample_count'], 0)
