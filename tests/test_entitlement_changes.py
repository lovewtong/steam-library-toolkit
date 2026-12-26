"""Compare synthetic collections produced by the actual source reconciler."""
from copy import deepcopy
import json
import unittest

from steam_library_toolkit.sources.changes import compare_rows, evidence_notes
from steam_library_toolkit.sources.reconcile import SourceResult, reconcile


def collection(*, family=None, licenses=None, client=True, api=True):
    def source(name, rows, **kwargs):
        return SourceResult(name, rows, steam_id='76561198000000001', **kwargs)

    app = {'appid': 10, 'name': 'PRIVATE_NAME', 'app_type': 'game'}
    records = []
    if family:
        own, shared, count = family
        records.append({**app, 'family_evidence': {
            'verified': True, 'source': 'family_library', 'exclude_reason': 0,
            'own': own, 'shared': shared, 'owner_count': count}})
    sources = [
        source('client_library', [app] if client else [], completeness={'verified': True}),
        source('family_library', records, completeness={
            'verified': True, 'account_checked': True, 'group_checked': True, 'owners_checked': True,
            'reads': 2, 'family_state': 'member', 'member_count': 4, 'returned_apps': len(records),
            'max_apps': 100000, 'eligible_games': len(records)}),
        source('web_api', [app] if api else [], status='ok' if api else 'failed'),
    ]
    if licenses:
        own, shared = licenses
        sources.append(source('licenses', [{**app, 'shared_only': not own, 'license_evidence': {
            'own': own, 'shared_only': not own, 'shared': shared, 'complete': True, 'free_only': False,
            'expiring_only': False, 'owner_account_ids': [191911], 'package_ids': [828282],
            'method': 'package_filter_evidence'}}]))
    else:
        sources.append(source('licenses', [], status='failed'))
    return reconcile(sources)


class EntitlementChangesTests(unittest.TestCase):
    def test_shared_to_account_and_back_while_still_visible_by_client(self):
        borrowed = collection(family=(False, True, 1), licenses=(False, True))
        owned = collection(family=(True, True, 2), licenses=(True, True))
        for before, after, event in ((borrowed, owned, 'shared_to_account'),
                                     (owned, borrowed, 'account_to_shared')):
            result = compare_rows(*before, *after)
            self.assertEqual(result['counts'][event], 1)
            self.assertEqual(result['counts']['member_source_changed'], 0)
            self.assertEqual(result['counts']['ownership_conflict'], 0)
            self.assertEqual(result['changes'][0]['before']['license_sources'], ['family_library', 'licenses'])

    def test_coverage_is_directional_and_global_even_when_selecting_one_id(self):
        no_proof, verified = collection(), collection(licenses=(True, False))
        for before, after, direction, ownership in (
                (no_proof, verified, 'now_present', 'resolved'), (verified, no_proof, 'now_missing', 'now_unknown')):
            report = compare_rows(*before, *after, appid=99)
            self.assertEqual(report['changes'], [])
            coverage = report['evidence_coverage']
            self.assertEqual(coverage['licenses'][direction], 1)
            self.assertEqual(coverage['ownership'][ownership], 1)
            self.assertEqual(sum(coverage['ownership'].values()), report['counts']['ownership_unknown'])
            self.assertEqual(report['counts']['shared_to_account'] + report['counts']['account_to_shared'], 0)
            self.assertIn('许可清单', ''.join(evidence_notes(report)))
        unchanged = compare_rows(*no_proof, *no_proof)
        self.assertEqual(unchanged['evidence_coverage']['ownership']['both_unknown'], 1)
        self.assertEqual(list(evidence_notes(unchanged)), ['有 1 项两次都无法确认归属。'])

    def test_disjoint_sources_and_conflicts_do_not_resolve_unknown_ownership(self):
        family = collection(family=(False, True, 1))
        packages = collection(licenses=(True, False))
        report = compare_rows(*family, *packages)
        coverage = report['evidence_coverage']
        self.assertEqual(coverage['family_library']['now_missing'], 1)
        self.assertEqual(coverage['licenses']['now_present'], 1)
        self.assertEqual(report['counts']['ownership_incomparable'], 1)
        self.assertEqual(sum(coverage['ownership'].values()), 0)
        conflict = collection(family=(False, True, 1), licenses=(True, False))
        for old, new in ((conflict, packages), (packages, conflict), (collection(), conflict)):
            report = compare_rows(*old, *new)
            self.assertEqual(report['counts']['ownership_conflict'], 1)
            self.assertEqual(sum(report['evidence_coverage']['ownership'].values()), 0)

    def test_added_and_absent_do_not_change_coverage_of_retained_apps(self):
        empty, app = collection(client=False), collection(licenses=(False, True))
        for old, new in ((empty, app), (app, empty), (app, app)):
            report = compare_rows(*old, *new)
            self.assertEqual(list(evidence_notes(report)), [])
            self.assertFalse(any(any(v.values()) for v in report['evidence_coverage'].values()))

    def test_shared_copy_loss_preserves_own_license(self):
        before = collection(family=(True, True, 3), licenses=(True, True))
        after = collection(family=(True, False, 1), licenses=(True, False))
        change, = compare_rows(*before, *after)['changes']
        self.assertEqual(change['events'], ['license_evidence_changed'])
        self.assertEqual(change['before']['ownership'], 'account_license')
        self.assertEqual(change['after']['ownership'], 'account_license')

    def test_shared_only_holder_count_and_free_or_expiring_flags_are_evidence(self):
        before = collection(family=(False, True, 2), licenses=(False, True))
        for field in ('free_only', 'expiring_only', 'owner_count'):
            after = deepcopy(before)
            if field == 'owner_count':
                after[0][0]['family_evidence'][field] = 1
            else:
                after[0][0]['license_evidence'][field] = True
            self.assertEqual(compare_rows(*before, *after)['changes'][0]['events'], ['license_evidence_changed'])

    def test_conflict_precedes_unconfirmed_or_inconsistent_ownership(self):
        for family, licenses in (((False, True, 1), (True, False)), ((True, False, 1), (False, True))):
            conflict = collection(family=family, licenses=licenses)
            self.assertTrue(conflict[0][0]['ownership_conflict'])
            conflict[0][0]['ownership_conflict'] = False  # disagreement still visible in original fields
            change, = compare_rows(*collection(), *conflict)['changes']
            self.assertIn('ownership_conflict', change['events'])
            self.assertNotIn('ownership_unknown', change['events'])
            self.assertEqual(change['after']['ownership'], 'unknown')
        before = collection(licenses=(True, False))
        after = deepcopy(before)
        after[0][0]['ownership'] = 'shared'
        self.assertEqual(compare_rows(*before, *after)['changes'][0]['events'], ['ownership_conflict'])

    def test_losing_an_auxiliary_source_does_not_invalidate_the_common_channel(self):
        before = collection(family=(False, True, 1), licenses=(False, True))
        after = collection(family=(True, True, 2), api=False)
        self.assertEqual(after[1]['status'], 'degraded')
        result = compare_rows(*before, *after)
        self.assertEqual(result['counts']['shared_to_account'], 1)
        self.assertEqual(result['counts']['license_sources_changed'], 1)
        self.assertEqual(result['changes'][0]['after']['license_sources'], ['family_library'])
        self.assertEqual(compare_rows(*before, *collection(licenses=(True, False)))['counts']['shared_to_account'], 1)

    def test_no_common_channel_requires_review_even_if_the_label_agrees(self):
        before = collection(family=(False, True, 1))
        for licenses in ((True, False), (False, True)):
            counts = compare_rows(*before, *collection(licenses=licenses))['counts']
            self.assertEqual(counts['ownership_incomparable'], 1)
            self.assertEqual(counts['license_sources_changed'], 1)
            self.assertEqual(counts['shared_to_account'], 0)

    def test_client_only_scope_uses_licenses_not_an_unrelated_family_record(self):
        before = collection(family=(False, True, 1), licenses=(False, True))
        after = collection(family=(True, True, 2), licenses=(True, True))
        for _, audit in (before, after):
            audit['membership'] = 'client_snapshot'
            del audit['sources']['family_library']
        change, = compare_rows(*before, *after)['changes']
        self.assertEqual(change['before']['license_sources'], ['licenses'])
        self.assertIsNone(change['after']['family_evidence'])
        self.assertIn('shared_to_account', change['events'])

    def test_invalid_family_proof_cannot_support_a_transition(self):
        before = collection(family=(True, True, 2))
        for key, value in (('owners_checked', False), ('reads', 1), ('member_count', 2)):
            after = collection(family=(False, True, 2))
            after[1]['sources']['family_library']['completeness'][key] = value
            change, = compare_rows(*before, *after)['changes']
            self.assertIn('ownership_unknown', change['events'], key)
            self.assertNotIn('account_to_shared', change['events'])
            self.assertIsNone(change['after']['family_evidence'])

    def test_empty_collection_and_absent_app_do_not_imply_license_loss(self):
        old = collection(family=(True, True, 2))
        empty = collection(client=False)
        comparison = compare_rows(*old, *empty)
        self.assertEqual(comparison['changes'][0]['events'], ['absent'])
        self.assertEqual(comparison['counts']['current'], 0)
        self.assertEqual(comparison['counts']['ownership_unknown'], 0)
        self.assertFalse(any(compare_rows(*empty, *empty)['counts'].values()))

    def test_unknown_cannot_be_promoted_by_the_api_or_a_saved_label(self):
        before = collection()
        before[0][0]['ownership'] = 'account_license'
        change, = compare_rows(*before, *before)['changes']
        self.assertEqual(change['events'], ['ownership_unknown'])
        self.assertEqual(change['before']['ownership_reason'], 'missing_evidence')

    def test_partial_or_malformed_pics_is_not_an_ownership_transition(self):
        before = collection(licenses=(True, False))
        for variant in ('partial', 'missing', 'conflicting', 'non_boolean', 'incomplete', 'no_shared_package'):
            after = collection(licenses=(False, True))
            rows, audit = after
            evidence = rows[0]['license_evidence']
            if variant == 'partial':
                audit['sources']['licenses']['state'] = 'partial'
            elif variant == 'missing':
                rows[0]['evidence']['licenses']['present'] = False
            elif variant == 'conflicting':
                evidence['own'] = True
            elif variant == 'non_boolean':
                evidence['shared_only'] = 1
            elif variant == 'incomplete':
                evidence['complete'] = False
            else:
                evidence['shared'] = False
            counts = compare_rows(*before, *after)['counts']
            self.assertEqual(counts['ownership_unknown'], 1, variant)
            self.assertEqual(counts['account_to_shared'], 0, variant)

    def test_unknown_type_is_a_coverage_change_in_either_direction(self):
        known = collection(licenses=(True, False))
        unknown = deepcopy(known)
        unknown[0][0]['app_type'] = 'unknown'
        for before, after, event in ((known, unknown, 'app_type_unavailable'),
                                     (unknown, known, 'app_type_resolved')):
            counts = compare_rows(*before, *after)['counts']
            self.assertEqual(counts[event], 1)
            self.assertEqual(counts['app_type_changed'], 0)
            self.assertEqual(counts['added'] + counts['absent'], 0)

    def test_membership_and_type_provenance_are_separate(self):
        before = collection(family=(False, True, 1), client=False)
        after = collection(family=(False, True, 1))
        change, = compare_rows(*before, *after)['changes']
        self.assertEqual(change['events'], ['member_source_changed', 'app_type_source_changed'])
        after[0][0]['provenance']['app_type'] = 'family_library'
        self.assertEqual(compare_rows(*before, *after)['changes'][0]['events'], ['member_source_changed'])

    def test_sorted_union_filter_and_all_types_keep_global_counts_and_do_not_mutate(self):
        before = collection(licenses=(True, False))
        after = deepcopy(before)
        for rows, keys in ((before[0], [30, 1]), (after[0], [30, 20])):
            for key in keys:
                rows.append({**deepcopy(rows[0]), 'appid': key, 'app_type': 'dlc'})
        after[0][1]['app_type'] = 'demo'
        original = deepcopy((before, after))
        result = compare_rows(*before, *after)
        self.assertEqual([entry['appid'] for entry in result['changes']], [1, 20, 30])
        self.assertIsNone(result['changes'][0]['after'])
        self.assertIsNone(result['changes'][1]['before'])
        self.assertEqual(result['changes'][2]['events'], ['app_type_changed'])
        for key, value in dict(previous=3, current=3, retained=2, added=1, absent=1, unchanged=1).items():
            self.assertEqual(result['counts'][key], value)
        selected = compare_rows(*before, *after, appid=10)
        self.assertEqual(selected['counts'], result['counts'])
        self.assertEqual(selected['changes'][0]['events'], ['unchanged'])
        self.assertEqual(compare_rows(*before, *after, appid=31)['changes'], [])
        self.assertEqual((before, after), original)

    def test_comparison_never_exports_raw_identity_or_arbitrary_text(self):
        before = collection(licenses=(True, False))
        after = deepcopy(before)
        row = after[0][0]
        row['app_type'] = row['provenance']['app_type'] = row['membership']['source'] = 'PRIVATE_VALUE'
        row['license_evidence']['free_only'] = 'PRIVATE_VALUE'
        output = json.dumps(compare_rows(*before, *after))
        for value in ('PRIVATE', '76561198000000001', '191911', '828282', 'package_ids', 'owner_account_ids'):
            self.assertNotIn(value, output)

    def test_invalid_filter_and_duplicate_appid_are_rejected(self):
        data = collection()
        for value in (True, -1, 2 ** 32, '10'):
            with self.assertRaises(ValueError):
                compare_rows(*data, *data, appid=value)
        with self.assertRaises(ValueError):
            compare_rows(data[0] * 2, data[1], *data)
