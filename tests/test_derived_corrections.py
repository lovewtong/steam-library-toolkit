import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from support import ACCOUNT, run_bundle
from steam_library_toolkit.classification.overrides import MAIN_TO_PRIMARY
from steam_library_toolkit.cli.enrich import enrich, main as enrich_main
from steam_library_toolkit.cli.reclassify import main as reclassify_main, reclassify
from steam_library_toolkit.sources.reconcile import SourceResult, reconcile
from steam_library_toolkit.storage.runs import atomic_json, manifest_path, publish_run, read_generation
from steam_library_toolkit.web.review import ClassificationEditor


def correct(library, appid, category=None):
    editor = ClassificationEditor(library)
    _, data = read_generation(library)
    change = {
        'action': 'undo' if category is None else 'edit',
        'appid': str(appid),
        'revision': editor.revision(data['steam_library.audit.json']),
    }
    if category is not None:
        change['rule'] = {'main_category': category, 'reason': 'Verified gameplay'}
    preview = editor.change(change)
    editor.change({**change, 'preview': preview['preview']}, apply=True)


def legacy_writer(path, data):
    if path.name == 'steam_library.audit.json':
        # Serialize the old audit shape before the publisher hashes the fixture.
        data = {k: v for k, v in data.items() if k not in ('browser_rules_base', 'browser_rules_lineage')}
    atomic_json(path, data)


class DerivedCorrectionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.source = Path(tmp.name) / 'source.json'
        self.derived = Path(tmp.name) / 'derived.json'
        publish_run(self.source, *run_bundle('source'))

    def assert_classifications(self, library, expected):
        _, files = read_generation(library, 'classified.json', 'steam_library_classified.json')
        scoped = files['steam_library.audit.json'].get('browser_rules', {}).get('apps', {})
        self.assertEqual({int(aid): rule['main_category'] for aid, rule in scoped.items()}, expected)
        table = {int(row['appid']): row['main_category'] for row in files['classified.json']}
        picker = {int(row['appid']): row['analysis']['primary']
                  for row in files['steam_library_classified.json']}
        for aid in (1, 2):
            category = expected.get(aid, '其他')
            self.assertEqual(table[aid], category)
            self.assertEqual(picker[aid], MAIN_TO_PRIMARY[category])

    def test_repeated_reclassification_and_enrichment_keep_independent_edits(self):
        correct(self.source, 1, '策略')
        reclassify(self.source, self.derived)
        correct(self.derived, 2, 'RPG')
        correct(self.source, 1, '射击')
        reclassify(self.source, self.derived)
        self.assert_classifications(self.derived, {1: '射击', 2: 'RPG'})

        correct(self.source, 1, '模拟经营')
        with patch('steam_library_toolkit.cli.enrich.cached_store_details', return_value=None):
            enrich(self.source, self.derived)
            enrich(self.source, self.derived)
        self.assert_classifications(self.derived, {1: '模拟经营', 2: 'RPG'})
        self.assert_classifications(self.source, {1: '模拟经营'})

    def test_source_undo_propagates_while_target_edit_survives(self):
        correct(self.source, 1, '策略')
        reclassify(self.source, self.derived)
        correct(self.derived, 2, 'RPG')
        correct(self.source, 1)
        reclassify(self.source, self.derived)
        self.assert_classifications(self.derived, {2: 'RPG'})
        self.assert_classifications(self.source, {})

    def test_undo_of_target_edit_survives_refresh(self):
        correct(self.source, 1, '策略')
        reclassify(self.source, self.derived)
        correct(self.derived, 2, 'RPG')
        correct(self.derived, 2)
        reclassify(self.source, self.derived)
        self.assert_classifications(self.derived, {1: '策略'})

    def assert_refresh_conflict(self):
        pointer = manifest_path(self.derived)
        before = pointer.read_bytes()
        directory, _ = read_generation(self.derived)
        generations = set(directory.parent.iterdir())
        with patch('steam_library_toolkit.cli.enrich.cached_store_details', return_value=None) as store:
            for refresh in (reclassify, enrich):
                with self.subTest(command=refresh.__name__):
                    with self.assertRaisesRegex(ValueError, r'BROWSER_RULES_CONFLICT.*\b1\b'):
                        refresh(self.source, self.derived)
                    self.assertEqual(pointer.read_bytes(), before)
                    self.assertEqual(set(directory.parent.iterdir()), generations)
            store.assert_not_called()
        self.assert_classifications(self.derived, {1: 'RPG'})

    def test_conflicting_edits_leave_current_intact(self):
        correct(self.source, 1, '策略')
        reclassify(self.source, self.derived)
        correct(self.derived, 1, 'RPG')
        correct(self.source, 1, '射击')
        self.assert_refresh_conflict()
        args = ['--input', str(self.source), '-o', str(self.derived)]
        with patch('sys.argv', ['reclassify', *args]), redirect_stderr(StringIO()) as err:
            with self.assertRaises(SystemExit) as stopped:
                reclassify_main()
            self.assertEqual(stopped.exception.code, 1)
            self.assertIn('BROWSER_RULES_CONFLICT', err.getvalue())
        with patch('steam_library_toolkit.cli.enrich.cached_store_details') as store:
            with redirect_stdout(StringIO()) as out:
                self.assertEqual(enrich_main(args), 1)
            self.assertIn('BROWSER_RULES_CONFLICT', out.getvalue())
            store.assert_not_called()

    def test_undo_against_a_different_edit_leaves_current_intact(self):
        correct(self.source, 1, '策略')
        reclassify(self.source, self.derived)
        correct(self.derived, 1, 'RPG')
        correct(self.source, 1)
        self.assert_refresh_conflict()

    def publish_independent_legacy_runs(self, source_category, derived_category):
        for library, run, category in ((self.source, 'legacy-a', source_category),
                                       (self.derived, 'legacy-b', derived_category)):
            rows, audit = run_bundle(run)
            audit['browser_rules'] = {
                'steam_id': audit['steam_id'],
                'apps': {'1': {'main_category': category, 'reason': 'Verified gameplay'}},
            }
            with patch('steam_library_toolkit.storage.runs.atomic_json', side_effect=legacy_writer):
                publish_run(library, rows, audit)

    def test_legacy_rules_without_common_ancestor_reject_different_values(self):
        self.publish_independent_legacy_runs('策略', 'RPG')
        self.assert_refresh_conflict()

    def test_legacy_runs_with_identical_rules_can_refresh_and_keep_future_edits(self):
        self.publish_independent_legacy_runs('策略', '策略')
        reclassify(self.source, self.derived)
        correct(self.derived, 2, 'RPG')
        correct(self.source, 1, '射击')
        reclassify(self.source, self.derived)
        self.assert_classifications(self.derived, {1: '射击', 2: 'RPG'})

    def test_multiple_derived_levels_use_their_immediate_source(self):
        correct(self.source, 1, '策略')
        reclassify(self.source, self.derived)
        correct(self.derived, 2, 'RPG')
        child = self.source.with_name('child.json')
        reclassify(self.derived, child)
        correct(child, 2, '体育/竞速')
        correct(self.source, 1, '射击')
        reclassify(self.source, self.derived)
        reclassify(self.derived, child)
        self.assert_classifications(self.source, {1: '射击'})
        self.assert_classifications(self.derived, {1: '射击', 2: 'RPG'})
        self.assert_classifications(child, {1: '射击', 2: '体育/竞速'})

    def test_switching_to_an_unrelated_source_cannot_remove_target_edits(self):
        correct(self.source, 1, '策略')
        reclassify(self.source, self.derived)
        correct(self.derived, 2, 'RPG')
        other = self.source.with_name('unrelated.json')
        publish_run(other, *run_bundle('unrelated'))
        correct(other, 1, '射击')
        pointer = manifest_path(self.derived)
        before = pointer.read_bytes()
        with self.assertRaisesRegex(ValueError, 'BROWSER_RULES_CONFLICT'):
            reclassify(other, self.derived)
        self.assertEqual(pointer.read_bytes(), before)
        self.assert_classifications(self.derived, {1: '策略', 2: 'RPG'})

    def test_trusted_refresh_can_replace_only_a_same_account_candidate(self):
        correct(self.source, 1, '策略')
        for account in (ACCOUNT, '76561198000000002'):
            with self.subTest(same_account=account == ACCOUNT):
                target = self.derived.with_name(f'candidate-{account}.json')
                rows, audit = reconcile([SourceResult('web_api', [{'appid': 2}], steam_id=account)])
                audit.update(run_id='candidate', producer={'git_commit': 'fixture', 'dirty': False})
                for row in rows:
                    row['run_id'] = 'candidate'
                audit['browser_rules_lineage'] = 'candidate-stream'
                audit['browser_rules'] = {
                    'steam_id': account,
                    'apps': {'2': {'main_category': 'RPG', 'reason': 'Ignore candidate rules'}},
                }
                publish_run(target, rows, audit, allow_candidates=True)
                pointer = manifest_path(target)
                before = pointer.read_bytes()
                if account == ACCOUNT:
                    reclassify(self.source, target)
                    self.assert_classifications(target, {1: '策略'})
                    _, files = read_generation(target)
                    self.assertNotEqual(files['steam_library.audit.json']['browser_rules_lineage'],
                                        'candidate-stream')
                else:
                    with self.assertRaisesRegex(ValueError, 'ACCOUNT_MISMATCH'):
                        reclassify(self.source, target)
                    self.assertEqual(pointer.read_bytes(), before)
