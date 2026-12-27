"""Evidence and history of personal clocks. No credentials or network."""
import json
import unittest

from steam_library_toolkit.sources.playtime_quality import playtime_detail, validate_playtime
from steam_library_toolkit.storage.schema import validate_artifacts
from steam_library_toolkit.web.view_model import play_facets
import test_steam_families as fixtures


class PersonalClockTests(unittest.TestCase):
    def test_observed_zero_and_no_personal_record_are_distinct(self):
        rows, audit = fixtures.collected()
        validate_playtime(rows, audit)
        zero, *shared = rows
        self.assertEqual(playtime_detail(zero)['minutes'], 0)
        self.assertEqual(play_facets(zero)['playtime_source'], 'web_api')
        for row in shared:
            self.assertEqual(play_facets(row)['playtime_reason'], 'no_personal_record')
            self.assertIsNone(playtime_detail(row)['minutes'])
        times = audit['source_quality']['playtime']
        self.assertEqual(times['known_zero'], 1)
        self.assertEqual(times['unknown_reasons'], {'no_personal_record': 2})
        self.assertEqual(times['unknown_by_type'], {'game': 2})
        self.assertEqual(times['unknown_by_ownership'], {shared[0]['ownership']: 2})

    def test_missing_fields_are_not_empty_lists_or_explicit_zeros(self):
        data = fixtures.payload()
        for fields, expected in (({}, 'missing_field'), ({'playtime_forever': None}, 'null_field')):
            data['api']['records'] = [{'appid': 1, **fields}]
            data['playtimes'] = [{'appid': 1, 'playtime_forever': None}]
            rows, audit = fixtures.collected(data)
            validate_playtime(rows, audit)
            self.assertEqual(rows[0]['playtime_quality'], {'reason': 'field_unreported', 'sources': {
                'web_api': expected, 'client_last_played_times': 'missing_field'}})
            self.assertIsNone(rows[0]['playtime_minutes'])

    def test_failed_api_and_disabled_api_are_distinct(self):
        data = fixtures.payload()
        data['api'] = {'state': 'unavailable', 'error_code': 'WEB_API_FAILED'}
        for enabled, state in ((True, 'unavailable'), (False, 'not_requested')):
            rows, audit = fixtures.collected(data, use_api=enabled)
            validate_playtime(rows, audit)
            self.assertEqual(audit['source_quality']['playtime']['unknown_reasons'], {'incomplete_lookup': 3})
            self.assertEqual(rows[0]['playtime_quality']['sources']['web_api'], state)

    def test_membership_and_package_lists_are_not_personal_clocks(self):
        data = fixtures.payload()
        data['api']['records'] = []
        for group in (data['licenses'], data['client']['records'], data['family']['records']):
            for app in group:
                app.update(playtime_forever=666, playtime_2weeks=66, rtime_last_played=6)
        rows, audit = fixtures.collected(data)
        validate_playtime(rows, audit)
        self.assertEqual(audit['source_quality']['playtime']['unknown'], 3)
        self.assertTrue(all(e['state'] == 'unknown' for row in rows for e in row['playtime_evidence'].values()))

    def test_conflict_retains_both_values_and_selects_web(self):
        data = fixtures.payload()
        data['playtimes'] = [{'appid': 1, 'playtime_forever': 60}]
        rows, audit = fixtures.collected(data)
        validate_playtime(rows, audit)
        item = playtime_detail(rows[0])
        self.assertEqual(item['values'], {'web_api': 0, 'client_last_played_times': 60})
        self.assertEqual(item['reason'], 'conflict')
        self.assertEqual(item['minutes'], 0)
        self.assertEqual(audit['source_quality']['playtime']['conflicts'], 1)

    def test_cross_check_saved_observations_counts_and_timestamps(self):
        saved = json.dumps(fixtures.collected())
        for change in (
            lambda r, a: r['playtime']['evidence']['web_api'].update(value=False),
            lambda r, a: r['playtime'].update(minutes=True),
            lambda r, a: r['playtime_quality'].update(reason='conflict'),
            lambda r, a: r['playtime_quality']['sources'].update(web_api='positive'),
            lambda r, a: r['evidence']['web_api'].update(present=False),
            lambda r, a: a['sources']['web_api'].update(count=0),
            lambda r, a: a['sources']['web_api'].update(count=2**32),
            lambda r, a: a['sources']['web_api'].update(fetched_at='2021-03-14T00:00:00Z'),
            lambda r, a: a['sources']['web_api'].update(error_code='WEB_API_FAILED'),
            lambda r, a: a['source_quality']['playtime'].update(unknown_by_ownership={'unknown': 1}),
            lambda r, a: a['source_quality']['playtime'].update(unknown_by_type={}),
            lambda r, a: a['source_quality']['playtime'].update(known_zero=True),
        ):
            rows, audit = json.loads(saved)
            validate_artifacts(rows, audit)
            change(rows[0], audit)
            with self.assertRaisesRegex(ValueError, 'SCHEMA_INVALID'):
                validate_artifacts(rows, audit)

    def test_new_collection_requires_both_sides_of_quality_evidence(self):
        saved = json.dumps(fixtures.collected())
        for change in (
            lambda r, a: a.pop('source_quality'),
            lambda r, a: a['source_quality'].pop('playtime'),
            lambda r, a: a.update(source_quality=None),
            lambda r, a: r.pop('playtime_quality'),
            lambda r, a: r['playtime_quality'].pop('sources'),
            lambda r, a: a.update(client_playtime_status='failed'),
        ):
            rows, audit = json.loads(saved)
            change(rows[-1], audit)
            with self.assertRaisesRegex(ValueError, '^SCHEMA_INVALID'):
                validate_artifacts(rows, audit)

    def test_invalid_evidence_on_unknown_rows_has_a_fixed_error(self):
        saved = json.dumps(fixtures.collected())
        for change in (
            lambda r: r.pop('sources'),
            lambda r: r.update(sources=[{}]),
            lambda r: r.update(evidence=None),
            lambda r: r['evidence'].update(web_api=1),
            lambda r: r['evidence']['web_api'].pop('present'),
            lambda r: r.pop('playtime'),
            lambda r: r['playtime'].pop('minutes'),
            lambda r: r['playtime'].pop('source'),
            lambda r: r['playtime_evidence']['playtime_forever'].pop('observed_at'),
            lambda r: r.pop('playtime_minutes'),
            lambda r: r.pop('playtime_available'),
            lambda r: r.pop('ownership'),
            lambda r: r['playtime_quality']['sources'].update(web_api=['PRIVATE']),
        ):
            rows, audit = json.loads(saved)
            change(rows[-1])
            with self.assertRaisesRegex(ValueError, '^SCHEMA_INVALID') as rejected:
                validate_artifacts(rows, audit)
            self.assertNotIn('PRIVATE', str(rejected.exception))

    def test_derived_metadata_can_change_type_without_rewriting_the_original_audit(self):
        data = fixtures.payload()
        data['api']['records'] = []
        data['client']['records'][0]['app_type'] = 'unknown'
        rows, audit = fixtures.collected(data, include_family=False)
        validate_artifacts(rows, audit)
        audit['operation'] = 'metadata_enrichment'
        rows[0]['app_type'] = 'game'
        audit['summary']['types'] = {'game': 1}
        validate_artifacts(rows, audit)
        self.assertEqual(audit['source_quality']['playtime']['unknown_by_type'], {'unknown': 1})

    def test_legacy_conflict_is_visible_without_inventing_missing_reasons(self):
        data = fixtures.payload()
        data['playtimes'] = [{'appid': 1, 'playtime_forever': 60}]
        rows, audit = fixtures.collected(data)
        for item in rows:
            del item['playtime_quality']
        del audit['source_quality']['playtime']
        validate_artifacts(rows, audit)
        view = play_facets(rows[0])
        self.assertEqual(view['playtime_reason'], 'conflict')
        self.assertEqual(view['playtime_source'], 'web_api')
        self.assertEqual(view['playtime_minutes'], 0)
        self.assertNotIn('playtime_reason', play_facets(rows[-1]))

    def test_legacy_evidence_disagreement_is_not_rendered_as_zero(self):
        rows, audit = json.loads(json.dumps(fixtures.collected()))
        row = rows[0]
        for item in rows:
            del item['playtime_quality']
        del audit['source_quality']['playtime']
        validate_playtime(rows, audit)
        self.assertEqual(play_facets(row)['playtime_state'], 'known_zero')
        row['playtime']['evidence']['web_api']['value'] = 10
        self.assertEqual(playtime_detail(row)['state'], 'inconsistent')
        self.assertIsNone(play_facets(row)['playtime_minutes'])
        self.assertEqual(play_facets(row)['playtime_reason'], 'inconsistent')
