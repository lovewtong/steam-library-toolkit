"""End-to-end, offline comparisons of published Steam observations."""
import json
import sys
import tempfile
import unittest
import uuid
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from steam_library_toolkit.cli import collect, history
from steam_library_toolkit.cli.enrich import enrich
from steam_library_toolkit.cli.reclassify import reclassify
from steam_library_toolkit.sources.reconcile import utc_now
from steam_library_toolkit.storage.runs import manifest_path, publish_run, read_generation
from test_derived_corrections import correct
from test_steam_families import ACCOUNT, REFS, collected, family_row, payload

OTHER = '76561198000000002'


def observation(*, own=(1,), extra=None):
    """Keep Family and package evidence consistent, including overlapping copies."""
    data = payload()
    if extra is not None:
        data['family']['records'][-1] = family_row(extra)
    data['licenses'] = []
    for row in data['family']['records']:
        appid = row['appid']
        personal = appid in own
        row['family_evidence']['own'] = personal
        data['licenses'].append({
            'appid': appid, 'shared_only': not personal,
            'license_evidence': {
                'own': personal, 'shared': True, 'shared_only': not personal,
                'free_only': False, 'expiring_only': False, 'free': False, 'expiring': False,
                'complete': True, 'method': 'package_filter_evidence',
                'owner_account_ids': [812345678], 'package_ids': [923456789],
            },
        })
    return data


class HistoryChangesTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.output = self.root / 'games.json'
        self.enterContext(patch('steam_library_toolkit.classification.overrides.ROOT', self.root))
        self.enterContext(patch.object(collect, 'load_config', return_value={}))
        self.enterContext(patch.object(collect, 'get_owned_games', side_effect=AssertionError('Network access')))
        self.enterContext(patch('steam_library_toolkit.storage.runs.new_run_metadata',
            side_effect=lambda: {'run_id': uuid.uuid4().hex, 'started_at': utc_now(),
                                 'producer': {'git_commit': 'PRIVATE_PRODUCER'}}))

    def publish(self, data, *flags, output=None, fails=False):
        args = ['collect', '--local-session', '--no-store', '-o', str(output or self.output), *flags]
        with patch.object(sys, 'argv', args), patch.object(collect, 'collect_client', return_value=data), \
                redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            if fails:
                with self.assertRaises(SystemExit) as stopped:
                    collect.main()
                self.assertEqual(stopped.exception.code, 1)
            else:
                collect.main()

    def changes(self, *, output=None, previous=None, appid=None):
        args = ['history', 'changes', '--input', str(output or self.output)]
        if previous is not None:
            args += ['--previous', str(previous)]
        if appid is not None:
            args += ['--appid', str(appid)]

        def pointers():
            return {p: p.read_bytes() for p in self.root.rglob('*.current.json')}

        before = pointers()
        out, err = StringIO(), StringIO()
        with patch.object(sys, 'argv', args), redirect_stdout(out), redirect_stderr(err):
            history.main()
        self.assertEqual(pointers(), before)
        report = json.loads(out.getvalue())
        text = json.dumps(report, ensure_ascii=False) + err.getvalue()
        for private in (ACCOUNT, OTHER, self.root.name, 'PRIVATE_PRODUCER',
                        'owner_account_ids', 'package_ids', '812345678', '923456789'):
            self.assertNotIn(private, text)
        return report

    def unavailable(self, **kwargs):
        report = self.changes(**kwargs)
        self.assertEqual(report['state'], 'unavailable', report)
        self.assertIsInstance(report['reason'], str)
        self.assertTrue(report['reason'])
        self.assertIsNone(report['counts'])
        self.assertEqual(report['changes'], [])

    def test_same_ids_can_switch_entitlement_in_both_directions(self):
        self.publish(observation())
        self.unavailable()
        self.publish(observation(own=(REFS[0],)))
        result = self.changes(output=manifest_path(self.output))
        self.assertEqual(result['state'], 'complete')
        counts = result['counts']
        for key, expected in dict(previous=3, current=3, retained=3, added=0, absent=0,
                                  shared_to_account=1, account_to_shared=1, unchanged=1).items():
            self.assertEqual(counts[key], expected, key)
        events = {row['appid']: row['events'] for row in result['changes']}
        self.assertEqual(set(events), {1, REFS[0]})
        self.assertIn('shared_to_account', events[REFS[0]])
        self.assertIn('account_to_shared', events[1])
        filtered = self.changes(appid=REFS[0])
        self.assertEqual(filtered['counts'], counts)
        self.assertEqual(filtered['changes'], [r for r in result['changes'] if r['appid'] == REFS[0]])

    def test_disagreeing_family_and_package_evidence_does_not_prove_a_transfer(self):
        self.publish(observation())
        newer = observation()
        newer['family']['records'][1]['family_evidence']['own'] = True
        self.publish(newer)
        report = self.changes(appid=REFS[0])
        self.assertEqual(report['state'], 'complete')
        self.assertEqual(report['counts']['shared_to_account'], 0)
        self.assertEqual(report['counts']['account_to_shared'], 0)
        self.assertIn('ownership_conflict', report['changes'][0]['events'])
        self.assertEqual(report['changes'][0]['after']['ownership'], 'unknown')

    def test_replacement_is_visible_even_when_totals_match(self):
        self.publish(observation())
        self.publish(observation(extra=100), '--max-unexplained-removal-ratio', '1')
        result = self.changes()
        self.assertEqual(result['state'], 'complete')
        self.assertEqual((result['counts']['added'], result['counts']['absent'], result['counts']['retained']),
                         (1, 1, 2))
        rows = {r['appid']: r for r in result['changes']}
        self.assertIn('added', rows[100]['events'])
        self.assertIn('absent', rows[REFS[1]]['events'])
        self.assertIsNone(rows[100]['before'])
        self.assertIsNone(rows[REFS[1]]['after'])

    def test_edits_and_undo_on_both_sides_do_not_create_observations(self):
        self.publish(observation())
        previous = history.copy_run(self.output, self.root / 'backup')
        correct(self.output, 1, '策略')
        correct(self.output, 1)
        self.unavailable()
        self.publish(observation(own=(1, REFS[0])))
        reference = self.changes(previous=previous)
        self.assertEqual(reference['state'], 'complete')
        self.assertEqual(reference['counts']['shared_to_account'], 1)
        for action in ('射击', None):
            correct(self.output, 1, action)
            for report in (self.changes(), self.changes(previous=previous)):
                self.assertEqual(report['state'], 'complete')
                self.assertEqual(report['counts'], reference['counts'])
                self.assertEqual(report['changes'], reference['changes'])

    def test_failed_family_read_cannot_turn_members_into_absences(self):
        self.publish(observation())
        self.publish(observation())
        initial = self.changes()
        self.assertEqual(initial['state'], 'complete')
        self.assertEqual(initial['changes'], [])
        before = manifest_path(self.output).read_bytes()
        data = observation()
        data['family'] = {'state': 'partial', 'error_code': 'FAMILY_LIST_CHANGED'}
        self.publish(data, fails=True)
        self.assertEqual(manifest_path(self.output).read_bytes(), before)
        after = self.changes()
        self.assertEqual(after['counts'], initial['counts'])
        self.assertEqual(after['changes'], [])

    def test_explicit_backup_works_without_history_and_rejects_same_or_reverse_order(self):
        self.publish(observation())
        old = history.copy_run(self.output, self.root / 'saved')
        self.unavailable(previous=old)
        self.publish(observation(own=(1, REFS[1])))
        new = history.copy_run(self.output, self.root / 'new')
        restored = history.copy_run(new, self.root / 'restored')
        self.unavailable(output=restored)
        report = self.changes(output=restored, previous=old.parent / self.output.name)
        self.assertEqual(report['state'], 'complete')
        self.assertEqual(report['counts']['shared_to_account'], 1)
        self.unavailable(output=old, previous=restored)
        self.unavailable(output=new, previous=restored)

    def test_old_files_need_both_original_hashes_but_independent_backup_still_works(self):
        self.publish(observation())
        previous = history.copy_run(self.output, self.root / 'backup')
        directory, _ = read_generation(self.output)
        self.publish(observation(own=(1, REFS[0])))
        self.assertEqual(self.changes()['state'], 'complete')
        for name in ('steam_library.json', 'steam_library.audit.json', 'classified.json',
                     'steam_library_classified.json'):
            with self.subTest(artifact=name):
                path = directory / name
                raw = path.read_bytes()
                # A parseable edit can only be detected by the saved hash.
                path.write_bytes(raw + b' ')
                try:
                    self.unavailable()
                    self.assertEqual(self.changes(previous=previous)['state'], 'complete')
                finally:
                    path.write_bytes(raw)

    def test_distinct_accounts_and_different_scopes_are_not_comparable(self):
        foreign = self.root / 'foreign.json'
        self.publish(dict(observation(), steam_id=OTHER), output=foreign)
        self.publish(observation(), '--no-family')
        client = history.copy_run(self.output, self.root / 'client')
        self.publish(observation())
        self.unavailable()
        self.unavailable(previous=foreign)
        self.unavailable(previous=client)

    def test_old_candidate_or_derived_generation_is_not_a_collection(self):
        previous = self.root / 'source.json'
        self.publish(observation(), output=previous)
        candidate = self.root / 'candidate.json'
        self.publish(dict(observation(), client={'state': 'partial'}), '--allow-candidates', output=candidate)
        legacy = self.root / 'legacy.json'
        publish_run(legacy, *collected())
        rebuilt, enriched = self.root / 'rebuilt.json', self.root / 'enriched.json'
        reclassify(previous, rebuilt)
        with patch('steam_library_toolkit.cli.enrich.cached_store_details', return_value=None), \
                redirect_stdout(StringIO()):
            enrich(previous, enriched)
        self.publish(observation())
        for target in (legacy, candidate, rebuilt, enriched):
            with self.subTest(target=target.name):
                self.unavailable(previous=target)
                self.unavailable(output=target, previous=previous)

    def test_same_origin_exposes_only_local_fields_and_rejects_later_edits_as_new_collections(self):
        self.publish(observation())
        saved = history.copy_run(self.output, self.root / 'raw')
        newer = self.root / 'newer.json'
        self.publish(observation(own=(1, REFS[0])), output=newer)
        correct(self.output, 1, '策略')
        edited = self.changes(previous=saved)
        self.assertEqual(edited['reason'], 'same_collection')
        self.assertIsNone(edited['counts'])
        self.assertEqual(edited['saved_fields']['classification_changed'], 1)
        self.assertEqual(edited['saved_fields']['metadata_changed'], 0)
        self.assertEqual(edited['saved_fields']['changes'][0]['appid'], 1)
        self.assertEqual(self.changes(previous=newer)['reason'], 'order_unverified')
        direct = self.changes(output=newer, previous=self.output)
        self.assertEqual(direct['counts']['shared_to_account'], 1)
        self.assertEqual(direct['saved_fields']['classification_changed'], 0)
        correct(self.output, 1)
        self.assertEqual(self.changes(previous=saved)['saved_fields']['changes'], [])

    def test_changes_reread_both_requested_pointers(self):
        from steam_library_toolkit.sources.changes import compare_rows
        self.publish(observation())
        old = history.copy_run(self.output, self.root / 'old')
        self.publish(observation())
        for path in (old, manifest_path(self.output)):
            before = path.read_bytes()

            def race(*args, **kwargs):
                path.write_bytes(before + b' ')
                return compare_rows(*args, **kwargs)

            try:
                with patch('steam_library_toolkit.sources.changes.compare_rows', side_effect=race), \
                        patch.object(sys, 'argv', ['history', 'changes', '--input', str(self.output),
                                                   '--previous', str(old)]), redirect_stdout(StringIO()) as out:
                    history.main()
                report = json.loads(out.getvalue())
                self.assertEqual(report['reason'], 'pointer_changed')
                self.assertIsNone(report['counts'])
                self.assertEqual(report['changes'], [])
            finally:
                path.write_bytes(before)

    def test_metadata_changes_do_not_become_ownership_transfers(self):
        self.publish(observation())
        newer = observation()
        newer['api']['records'][0]['name'] = 'PRIVATE_METADATA_TITLE'
        self.publish(newer)
        result = self.changes()
        self.assertEqual(result['counts']['unchanged'], 3)
        self.assertEqual(result['saved_fields']['metadata_changed'], 1)
        self.assertEqual(result['saved_fields']['classification_changed'], 0)
        self.assertIn('name', result['saved_fields']['changes'][0]['metadata'])
        self.assertNotIn('PRIVATE_METADATA_TITLE', json.dumps(result))

    def test_app_type_change_is_not_a_removal_or_a_classification_edit(self):
        self.publish(observation(), '--no-family')
        newer = observation()
        newer['client']['records'][0]['app_type'] = 'application'
        self.publish(newer, '--no-family')
        result = self.changes()
        self.assertEqual(result['counts']['retained'], 1)
        self.assertEqual(result['counts']['absent'], 0)
        self.assertEqual(result['counts']['app_type_changed'], 1)
        self.assertEqual(result['saved_fields']['classification_changed'], 0)
        self.assertEqual(result['saved_fields']['classification_coverage_changed'], 1)

    def test_client_scope_expansion_is_not_a_new_family_acquisition(self):
        self.publish(observation(), '--no-family')
        self.publish(observation())
        audit = read_generation(self.output)[1]['steam_library.audit.json']
        self.assertEqual(audit['previous_run']['reason'], 'scope_changed')
        self.assertIsNone(audit['previous_run']['added'])
        self.assertIsNone(audit['previous_run']['removed'])
        self.assertEqual(self.changes()['reason'], 'scope_changed')

    def test_summary_and_invalid_filters_are_read_only(self):
        self.publish(observation())
        self.publish(observation(own=(1, REFS[1])))
        args = ['history', 'changes', '--input', str(self.output), '--summary', '--appid']
        with patch.object(sys, 'argv', args + [str(REFS[1])]), redirect_stdout(StringIO()) as out:
            history.main()
        self.assertIn('共享转本账号许可 1', out.getvalue())
        self.assertIn('仅共享 → 本账号许可', out.getvalue())
        self.assertNotIn(ACCOUNT, out.getvalue())
        for bad in ('-1', '0', '１', '4294967296', '1e3'):
            with patch.object(sys, 'argv', args + [bad]), redirect_stderr(StringIO()), \
                    self.assertRaises(SystemExit) as stopped:
                history.main()
            self.assertEqual(stopped.exception.code, 2)

    def test_pre_changes_writers_can_pass_through_unrecognized_history_references(self):
        self.publish(observation())
        self.publish(observation())
        previous = read_generation(self.output)[1]['steam_library.audit.json']['previous_collection']
        correct(self.output, 1, '策略')
        _, data = read_generation(self.output)
        rows, audit = data['steam_library.json'], data['steam_library.audit.json']
        # R8-1 preserved unknown top-level audit keys but did not pin all four files.
        original = audit.pop('original_collection')
        audit['previous_collection'] = previous
        legacy = self.root / 'old-edit.json'
        publish_run(legacy, rows, audit)
        self.assertEqual(read_generation(legacy)[1]['steam_library.audit.json']['operation'],
                         'browser_classification_edit')
        self.unavailable(output=legacy)
        audit['operation'] = 'classification_rebuild'
        audit['original_collection'] = original
        rebuilt = self.root / 'old-rebuild.json'
        publish_run(rebuilt, rows, audit)
        self.unavailable(output=rebuilt)
        correct(rebuilt, 1, '射击')
        after = read_generation(rebuilt)[1]['steam_library.audit.json']
        self.assertNotIn('original_collection', after)
        self.assertNotIn('previous_collection', after)
        self.publish(observation(), output=legacy)
        self.unavailable(output=legacy)

    def test_single_generation_copy_of_web_edit_does_not_prove_origin(self):
        self.publish(observation())
        old = history.copy_run(self.output, self.root / 'old')
        self.publish(observation(own=(1, REFS[0])))
        correct(self.output, 1, '策略')
        copy = history.copy_run(self.output, self.root / 'edited')
        self.unavailable(output=copy, previous=old)
