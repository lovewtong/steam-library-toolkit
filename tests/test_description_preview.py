"""All external requests use synthetic AppIDs and stub responses."""
import copy
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from steam_library_toolkit.cli.enrich import enrich
from steam_library_toolkit.cli.review_classification import build_review, main as review_main
from steam_library_toolkit.classification.description_preview import preview
from steam_library_toolkit.sources.descriptions import LIMITS, parse_descriptions, valid_descriptions
from steam_library_toolkit.sources.store import cached_store_details, get_store_result
from steam_library_toolkit.storage.runs import manifest_path, publish_run, resolve_artifact
from support import run_bundle


def response(appid, **data):
    payload = {'steam_appid': appid, 'type': 'game', **data}
    return Mock(status_code=200, json=Mock(return_value={str(appid): {'success': True, 'data': payload}}))


def read(target, name):
    return json.loads(resolve_artifact(target, name).read_bytes())


class DescriptionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.cache = self.root / 'store'
        self.source = self.root / 'library.json'
        self.first = self.root / 'first.json'
        self.second = self.root / 'second.json'
        rows, audit = run_bundle('source', (1001, 1002, 1003))
        for row in rows:
            row.update(genres=['Action'], categories=['Single-player'])
        self.rules = {'1003': {'main_category': 'RPG', 'sub': 'Custom', 'reason': 'fixture'}}
        publish_run(self.source, rows, audit, overrides=self.rules)

    def test_bounded_plain_text_and_field_states(self):
        payload = parse_descriptions({'short_description': '<style>RTS</style><b>Test</b>&nbsp;value'
                                      '<img alt="deckbuilding"><script>city builder</script>',
                                      'about_the_game': 'x' * 15000})
        self.assertEqual(payload['short_description']['text'], 'Test value')
        self.assertTrue(payload['about_the_game']['truncated'])
        self.assertEqual(len(payload['about_the_game']['text']), LIMITS['about_the_game'])
        self.assertTrue(valid_descriptions(payload))
        payload['about_the_game']['text'] += 'y'
        self.assertFalse(valid_descriptions(payload))
        for value, state in ((None, 'invalid'), (False, 'invalid'), ('<p></p>', 'empty'),
                             ('\ud800', 'invalid'), ('\t', 'empty'), ('test', 'present')):
            data = parse_descriptions({'short_description': value})
            self.assertEqual(data['short_description']['state'], state)
            self.assertEqual(data['about_the_game']['state'], 'missing')

    def test_identity_and_type_gate_precede_description_parsing(self):
        for data in ({'steam_appid': 1002}, {'steam_appid': True}, {'type': 'dlc'}, {'type': None}):
            with patch('steam_library_toolkit.sources.store.get_response', return_value=response(1001, **data)), \
                    patch('steam_library_toolkit.sources.store.parse_descriptions') as parse:
                result = get_store_result(1001)
            parse.assert_not_called()
            self.assertNotIn('descriptions', result['details'] or {})
        invalid = Mock(status_code=200, json=Mock(return_value={
            '1001': {'success': 'false', 'data': {'type': 'game', 'steam_appid': 1001}}}))
        with patch('steam_library_toolkit.sources.store.get_response', return_value=invalid):
            self.assertEqual(get_store_result(1001)['status'], 'parse_error')

    def test_ordinary_collection_includes_signals_without_another_request(self):
        from steam_library_toolkit.cli.collect import collect
        appfile = self.root / 'apps.txt'
        appfile.write_text('1001 Fixture\n', encoding='utf-8')
        audit = {}
        with patch('steam_library_toolkit.sources.store.get_response',
                   return_value=response(1001, short_description='隐私文本 视觉小说')) as fetch:
            rows = collect(apps_file=appfile, use_api=False, use_client=False, cache_dir=self.cache, audit=audit)
        fetch.assert_called_once()
        rec = audit['metadata']['description_evidence']['1001']
        self.assertEqual(rec['hits'][0]['term'], '视觉小说')
        self.assertEqual(rec['fields']['about_the_game'], {'state': 'missing'})
        self.assertEqual(rec['requested_language'], 'schinese')
        self.assertNotIn('隐私文本', json.dumps([rows, audit], ensure_ascii=False))

    def test_incomplete_success_is_one_observation_without_cross_date_hits(self):
        with patch('steam_library_toolkit.sources.store.get_response', return_value=response(
                1001, short_description='tactical shooter', about_the_game='puzzle game')):
            enrich(self.source, self.first, cache_dir=self.cache, appids=[1001], descriptions_only=True)
        with patch('steam_library_toolkit.sources.store.get_response', return_value=response(
                1001, short_description='')):
            _, meta = enrich(self.first, self.second, cache_dir=self.cache, appids=[1001],
                             descriptions_only=True, refresh=True)
        record = meta['description_evidence']['1001']
        self.assertEqual(record['fields']['short_description']['state'], 'empty')
        self.assertEqual(record['fields']['about_the_game']['state'], 'missing')
        self.assertEqual(record['hits'], [])
        self.assertEqual(build_review(self.second, descriptions='full')[0]['description_preview']['decisions'],
                         {'unavailable': 2})

    def test_v7_legacy_hit_and_failed_backfill_never_displace_ordinary_metadata(self):
        with patch('steam_library_toolkit.sources.store.get_response', return_value=response(
                1001, genres=[{'description': 'Action'}])) as fetch:
            cached_store_details(1001, self.cache)
        path = self.cache / '1001.json'
        cached = json.loads(path.read_bytes())
        del cached['details']['descriptions']
        path.write_text(json.dumps(cached), encoding='utf-8')
        before = path.read_bytes()
        limited = Mock(status_code=429)
        with patch('steam_library_toolkit.sources.store.get_response', return_value=limited) as fetch:
            _, meta = enrich(self.source, self.first, cache_dir=self.cache, appids=[1001])
            self.assertEqual(meta['apps']['1001']['description_state'], 'legacy_cache')
            fetch.assert_not_called()
            for _ in range(2):
                self.assertIsNone(cached_store_details(1001, self.cache, require_descriptions=True))
            fetch.assert_called_once()
            self.assertEqual(cached_store_details(1001, self.cache)['genres'], ['Action'])
        with patch('steam_library_toolkit.sources.store.get_response',
                   return_value=response(1001, short_description='puzzle game')) as fetch:
            cached_store_details(1001, self.cache, refresh=True, require_descriptions=True)
            result = cached_store_details(1001, self.cache, require_descriptions=True)
            self.assertEqual(result['descriptions']['short_description']['text'], 'puzzle game')
            fetch.assert_called_once()
        self.assertEqual(path.read_bytes(), before)

    def test_reuse_current_cache_and_reject_invalid_block(self):
        with patch('steam_library_toolkit.sources.store.get_response',
                   return_value=response(1001, short_description='')) as fetch:
            cached_store_details(1001, self.cache)
            cached_store_details(1001, self.cache, require_descriptions=True)
            fetch.assert_called_once()
            path = self.cache / '1001.json'
            entry = json.loads(path.read_bytes())
            entry['details']['descriptions']['requested_language'] = 'other'
            path.write_text(json.dumps(entry), encoding='utf-8')
            cached_store_details(1001, self.cache, require_descriptions=True)
            self.assertEqual(fetch.call_count, 2)

    def test_only_mode_uses_frozen_rules_and_never_reclassifies_or_exports_raw_text(self):
        original = manifest_path(self.source).read_bytes()

        def store(url, *, params, **kwargs):
            self.assertEqual(params['l'], 'schinese')
            return response(params['appids'], short_description='A first-person shooter. Unexported text.',
                            about_the_game='<b>first person shooter</b>', genres=[{'description': 'RPG'}],
                            developers=['Different studio'], categories=[])
        with patch('steam_library_toolkit.sources.store.get_response', side_effect=store) as request, \
                patch('steam_library_toolkit.classification.overrides.load_overrides',
                      side_effect=AssertionError('Do not read current rules')):
            _, cold = enrich(self.source, self.first, cache_dir=self.cache, descriptions_only=True)
            _, warm = enrich(self.source, self.second, cache_dir=self.cache, descriptions_only=True)
            self.assertEqual(request.call_count, 3)
        self.assertEqual(warm['cache_hits'], 3)
        for key, record in cold['description_evidence'].items():
            self.assertEqual(record['source'], 'store_api')
            replay = warm['description_evidence'][key]
            self.assertEqual(replay['source'], 'store_cache')
            self.assertEqual(record['fetched_at'], replay['fetched_at'])
            self.assertEqual(warm['apps'][key]['applied_fields'], [])
        self.assertEqual(original, manifest_path(self.source).read_bytes())
        self.assertNotIn('Unexported text', json.dumps(warm))
        self.assertEqual(self.rules, read(self.second, 'classification_overrides.json')['apps'])
        for name in ('steam_library.json', 'classified.json', 'steam_library_classified.json'):
            old, new = read(self.source, name), read(self.second, name)
            for row in old + new:
                row.pop('run_id')
            self.assertEqual(old, new)
        output = self.root / 'report.local.json'
        with patch('steam_library_toolkit.sources.store.get_response', side_effect=AssertionError('offline')), \
                patch('sys.stdout', new_callable=io.StringIO) as stdout:
            review_main(['--input', str(self.second), '--descriptions', '-o', str(output)])
            self.assertIn('未应用', stdout.getvalue())
        report = json.loads(output.read_bytes())
        self.assertEqual(report['description_preview']['decisions'], {'suggest': 2})
        self.assertNotIn('Unexported text', json.dumps(report))
        self.assertEqual({i['appid'] for i in report['items']}, {1001, 1002})
        item = report['items'][0]
        self.assertEqual(item['description_preview']['candidate'], '射击')
        self.assertEqual(item['description_preview']['picker_primary'], '射击 (FPS/TPS)')
        self.assertEqual(item['table']['main_category'], '动作/冒险')
        self.assertNotIn('description_preview', build_review(self.second)[0])

    def test_failed_refresh_marks_history_and_keeps_unselected_evidence(self):
        with patch('steam_library_toolkit.sources.store.get_response',
                   side_effect=lambda url, params, **kw: response(params['appids'], short_description='puzzle game')):
            _, cold = enrich(self.source, self.first, cache_dir=self.cache, descriptions_only=True)
        with patch('steam_library_toolkit.sources.store.get_response', return_value=response(1001, steam_appid=1002)):
            _, partial = enrich(self.first, self.second, cache_dir=self.cache,
                                descriptions_only=True, refresh=True, appids=[1001])
        self.assertEqual(partial['state'], 'partial')
        self.assertEqual(cold['description_evidence']['1002'], partial['description_evidence']['1002'])
        self.assertTrue(partial['description_evidence']['1001']['historical'])
        report = build_review(self.second, descriptions='full')[0]
        self.assertEqual(report['description_preview']['decisions'], {'historical': 1, 'suggest': 1})

    def test_short_full_conflict_and_fail_closed_validation(self):
        legacy = build_review(self.source, descriptions='full')[0]
        self.assertEqual(legacy['description_preview']['decisions'], {'unavailable': 2})
        with patch('steam_library_toolkit.sources.store.get_response',
                   return_value=response(1001, short_description='视觉小说', about_the_game='Tower Defense')):
            _, meta = enrich(self.source, self.first, appids=[1001], cache_dir=self.cache, descriptions_only=True)
        record = meta['description_evidence']['1001']
        item = legacy['items'][0]
        self.assertEqual(preview(item, record, 'full')['decision'], 'conflict')
        self.assertEqual(preview(item, record, 'short')['candidate'], '独立/其他')
        for key, value in (('returned_appid', 1002), ('rule_version', 'future'), ('read_at', None),
                           ('raw_description', 'unexpected text'),
                           ('hits', [{'field': 'short_description', 'term': 'FPS', 'category': '策略'}])):
            altered = copy.deepcopy(record)
            altered[key] = value
            self.assertIsNone(preview(item, altered, 'short')['candidate'])
        item['applied_override'] = self.rules['1003']
        self.assertEqual(preview(item, record, 'short')['decision'], 'reviewed')

    def _enrich_at(self, source, target, now, data=None, **kwargs):
        with patch('steam_library_toolkit.sources.store.time.time', return_value=now), \
                patch('steam_library_toolkit.sources.store.get_response', return_value=data) as fetch:
            _, meta = enrich(source, target, cache_dir=self.cache, appids=[1001], **kwargs)
            self.assertEqual(fetch.call_count, int(data is not None))
        return meta

    def test_replay_v1_in_parts_keeps_upgraded_hits_at_the_same_timestamp(self):
        def store(url, *, params, **kw):
            return response(params['appids'], short_description='puzzle game')

        with patch('steam_library_toolkit.classification.descriptions.RULE_VERSION', 'description-v1'), \
                patch('steam_library_toolkit.sources.store.get_response', side_effect=store):
            enrich(self.source, self.first, cache_dir=self.cache, descriptions_only=True)
        before = build_review(self.first, descriptions='full')[0]
        self.assertEqual(before['description_preview']['decisions'], {'version_mismatch': 2})
        with patch('steam_library_toolkit.sources.store.get_response', side_effect=AssertionError('offline')):
            for appid in (1001, 1002):
                enrich(self.first, self.second, cache_dir=self.cache, appids=[appid], descriptions_only=True)
        report = build_review(self.second, descriptions='full')[0]
        self.assertEqual(report['description_preview']['decisions'], {'suggest': 2})
        self.assertEqual(report['description_preview']['suggestion_confidence'], {'medium': 2})
        self.assertEqual(report['items'][0]['description_preview']['support'], ['short_description'])
        self.assertEqual(before, build_review(self.first, descriptions='full')[0])

    def test_newer_v1_observation_blocks_older_v2_cache_without_becoming_a_suggestion(self):
        run = self._enrich_at
        run(self.source, self.first, 1000, response(1001, short_description='puzzle game'))
        with patch('steam_library_toolkit.classification.descriptions.RULE_VERSION', 'description-v1'):
            run(self.first, self.second, 1100, response(1001, short_description='visual novel'),
                descriptions_only=True, refresh=True)
        again = run(self.first, self.second, 1101)
        self.assertEqual(again['apps']['1001']['description_state'], 'retained_newer')
        preview_summary = build_review(self.second, descriptions='full')[0]['description_preview']
        self.assertEqual(preview_summary['decisions']['version_mismatch'], 1)
        self.assertNotIn('suggest', preview_summary['decisions'])
        refreshed = run(self.first, self.second, 1102, descriptions_only=True)
        self.assertEqual(refreshed['description_evidence']['1001']['rule_version'], 'description-v3')

    def test_same_input_retry_must_refetch_after_description_cooldown(self):
        run = self._enrich_at
        run(self.source, self.first, 1000, response(1001, short_description='puzzle game'))
        ordinary = self.cache / '1001.json'
        before = ordinary.read_bytes()
        run(self.first, self.second, 1100, response(1001, steam_appid=1002),
            descriptions_only=True, refresh=True)
        cooled = run(self.first, self.second, 1699, descriptions_only=True)
        self.assertEqual(cooled['description_failures'], {'1001': 1100})
        self.assertTrue(cooled['description_evidence']['1001']['historical'])
        retry = run(self.first, self.second, 1700, response(1001, short_description='visual novel'),
                    descriptions_only=True)
        self.assertFalse(retry['description_failures'])
        self.assertEqual(retry['description_evidence']['1001']['hits'][0]['term'], 'visual novel')
        self.assertEqual(ordinary.read_bytes(), before)
        # A normal metadata pass still uses the ordinary cache for other fields.
        again = run(self.first, self.second, 1701)
        self.assertEqual(again['description_evidence'], retry['description_evidence'])
        self.assertEqual(again['apps']['1001']['description_state'], 'retained_newer')

    def test_expired_ordinary_failure_blocks_older_dedicated_success_even_for_new_output(self):
        run = self._enrich_at
        run(self.source, self.first, 1000, response(1001, short_description='puzzle game'),
            descriptions_only=True)
        run(self.source, self.second, 1100, response(1001, steam_appid=1002), refresh=True)
        target = self.root / 'new.json'
        retry = run(self.source, target, 1701, response(1001, steam_appid=1002), descriptions_only=True)
        self.assertEqual(retry['description_failures'], {'1001': 1701})
        self.assertNotIn('1001', retry['description_evidence'])

    def test_same_input_retains_failure_even_when_cache_write_failed(self):
        run = self._enrich_at
        run(self.source, self.first, 1000, response(1001, short_description='puzzle game'))
        with patch('steam_library_toolkit.sources.store.atomic_json', side_effect=OSError):
            failed = run(self.first, self.second, 1100, response(1001, steam_appid=1002),
                         descriptions_only=True, refresh=True)
        self.assertEqual(failed['cache_write_errors'], 1)
        self.assertFalse((self.cache / 'descriptions-v1' / '1001.json').exists())
        ordinary = run(self.first, self.second, 1700)
        self.assertTrue(ordinary['description_evidence']['1001']['historical'])
        self.assertEqual(ordinary['apps']['1001']['description_state'], 'retained_newer')
        retry = run(self.first, self.second, 1701, response(1001, short_description='visual novel'),
                    descriptions_only=True)
        self.assertFalse(retry['description_failures'])
        self.assertEqual(retry['description_evidence']['1001']['hits'][0]['term'], 'visual novel')

    def test_destination_history_is_not_imported_from_a_different_source_generation(self):
        run = self._enrich_at
        run(self.source, self.first, 1000, response(1001, short_description='puzzle game'))
        with patch('steam_library_toolkit.sources.store.atomic_json', side_effect=OSError):
            run(self.first, self.second, 1100, response(1001, steam_appid=1002),
                descriptions_only=True, refresh=True)
        # Same account, path and AppIDs, but a new immutable source generation.
        run(self.source, self.first, 1200)
        retry = run(self.first, self.second, 1701, descriptions_only=True)
        self.assertFalse(retry['description_failures'])
        self.assertFalse(retry['description_evidence']['1001']['historical'])

    def test_newer_verified_destination_clears_the_fixed_sources_failure(self):
        run = self._enrich_at
        run(self.source, self.first, 1000, response(1001, steam_appid=1002))
        fresh = run(self.first, self.second, 1100, response(1001, short_description='visual novel'),
                    descriptions_only=True, refresh=True)
        # Ordinary negative cache still applies to metadata, but the newer
        # verified description survives even though the input still says failed.
        again = run(self.first, self.second, 1101)
        self.assertEqual(again['apps']['1001']['state'], 'identity_mismatch')
        self.assertEqual(again['description_evidence'], fresh['description_evidence'])
        self.assertFalse(again['description_failures'])

    def test_failure_wins_a_tie_between_the_two_caches(self):
        run = self._enrich_at
        run(self.source, self.first, 1000, response(1001, short_description='puzzle game'),
            descriptions_only=True)
        run(self.source, self.second, 1000, response(1001, steam_appid=1002), refresh=True)
        retry = run(self.source, self.root / 'third.json', 1001, descriptions_only=True)
        self.assertEqual(retry['apps']['1001']['state'], 'identity_mismatch')
        self.assertNotIn('1001', retry['description_evidence'])

    def test_older_ordinary_cache_cannot_revive_failed_evidence_or_replace_refresh(self):
        run = self._enrich_at
        run(self.source, self.first, 1000, response(1001, short_description='puzzle game'))
        run(self.first, self.second, 1100, response(1001, steam_appid=1002),
            descriptions_only=True, refresh=True)
        third = self.root / 'third.json'
        fourth = self.root / 'fourth.json'
        fifth = self.root / 'fifth.json'
        meta = run(self.second, third, 1101)
        self.assertEqual(meta['apps']['1001']['description_state'], 'retained_newer')
        self.assertTrue(meta['description_evidence']['1001']['historical'])
        # Once the identity mismatch TTL expires, the older v7 success must
        # not prevent a new request. Only a newer verified observation can win.
        newer = run(third, fourth, 1701, response(1001, short_description='visual novel'),
                    descriptions_only=True)
        self.assertFalse(newer['description_failures'])
        final = run(fourth, fifth, 1702)
        self.assertEqual(final['description_evidence'], newer['description_evidence'])
        self.assertEqual(final['description_evidence']['1001']['hits'][0]['term'], 'visual novel')

    def test_changed_source_semantics_reject_before_backfill(self):
        with patch('steam_library_toolkit.classification.tables.classify_library', return_value=[]), \
                patch('steam_library_toolkit.cli.enrich.cached_store_details') as request:
            with self.assertRaisesRegex(ValueError, 'ENRICH_REBUILD_REQUIRED'):
                enrich(self.source, self.first, descriptions_only=True)
        request.assert_not_called()
        self.assertFalse(manifest_path(self.first).exists())
