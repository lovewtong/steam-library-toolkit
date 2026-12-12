"""Exercise local tag evidence across the CLI, browser and replay boundary."""
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
import io
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from steam_library_toolkit.classification.tag_preview import MAX_AGE, attach_tags, validate_tag_report
from steam_library_toolkit.cli import picker, review_classification
from steam_library_toolkit.storage.runs import manifest_path, publish_run
from steam_library_toolkit.web.server import PickerLibrary
from support import run_bundle
from test_appinfo_tags import cache, entry, field, payload
from tools import benchmark_store_tags


class TagPreviewTests(unittest.TestCase):
    def setUp(self):
        self.row = {
            'appid': 5, 'table': {'main_category': '动作/冒险', 'primary_evidence': {}},
            'picker': {'evidence': {'fields': {'primary': {}}}}, 'applied_override': None,
            'description_preview': {'decision': 'no_signal', 'hits': [], 'confidence': 'none', 'candidate': None},
        }

    def preview(self, ids, age=0):
        now = 1700000000
        observation = {'state': 'present', 'tag_ids': ids, 'updated_at': now - age}
        queue = {'items': [deepcopy(self.row)]}
        attach_tags(queue, {5: observation}, read_at=now)
        validate_tag_report(queue)
        return queue['items'][0]['tag_preview']

    def test_top_five_not_first_five_recognized_or_a_vote_count(self):
        broad = [19, 21, 492, 4182, 3839]  # Action, Adventure, Indie, Singleplayer, First-Person
        self.assertEqual(self.preview(broad + [1774])['decision'], 'no_signal')
        result = self.preview(broad[:4] + [1774, 1664])
        self.assertEqual(result['matches'], [{'rank': 5, 'name': 'Shooter', 'tag_id': 1774, 'category': '射击'}])
        self.assertEqual(result['picker_primary'], '射击 (FPS/TPS)')
        result = self.preview([1774, 1663, 3814])
        self.assertEqual((result['basis'], result['confidence']), ('tags', 'low'))
        self.assertEqual(self.preview([1774, 1663, 1664])['decision'], 'conflict')
        self.assertEqual(self.preview([1625])['decision'], 'unchanged')

    def test_agreement_conflict_fallback_and_age_boundary(self):
        self.row['description_preview'].update(
            decision='suggest', hits=[{'category': '射击'}], candidate='射击', confidence='high',
            picker_primary='射击 (FPS/TPS)')
        result = self.preview([1663], MAX_AGE)
        self.assertEqual((result['basis'], result['confidence']), ('tags_and_description', 'medium'))
        result = self.preview([1664])
        self.assertEqual((result['decision'], result['candidate']), ('conflict', None))
        result = self.preview([1664], MAX_AGE + 1)
        self.assertEqual((result['state'], result['candidate'], result['basis']), ('historical', '射击', 'description'))
        self.assertEqual(self.preview([492])['confidence'], 'high')
        self.row['description_preview'].update(decision='guarded', candidate=None, confidence='none')
        self.assertEqual(self.preview([1663])['decision'], 'suggest')
        self.assertEqual(self.preview([1664])['decision'], 'conflict')

    def test_manual_rules_and_existing_proofs(self):
        for issue in ('version_mismatch', 'invalid'):
            self.row['description_preview']['decision'] = issue
            self.assertEqual(self.preview([1774])['decision'], 'guarded')
        self.row['description_preview']['decision'] = 'unavailable'
        self.row['picker']['evidence']['fields']['primary'] = {'source': 'known_name'}
        self.assertEqual(self.preview([1774])['decision'], 'guarded')
        self.row['picker']['evidence']['fields']['primary'] = {'state': 'reviewed'}
        self.assertEqual(self.preview([1774])['decision'], 'reviewed')
        self.row['picker']['evidence']['fields'] = {}
        self.row['table']['primary_evidence'] = {'source': 'description_rules'}
        self.assertEqual(self.preview([1774])['decision'], 'guarded')
        self.row['applied_override'] = {'main_category': '动作/冒险'}
        self.assertEqual(self.preview([1774])['decision'], 'reviewed')

    def test_replay_rejects_invalid_tag_payload(self):
        for ids in ([], [True], [0], [-1], [2**32], ['1774'], [1, 1], list(range(1, 22))):
            with self.subTest(ids=ids), self.assertRaises(ValueError):
                self.preview(ids)
        with self.assertRaises(ValueError):
            self.preview([1774], -1)

    def test_public_store_regression_without_title_appid_or_label_as_evidence(self):
        with patch.object(benchmark_store_tags, 'combine', wraps=benchmark_store_tags.combine) as combine:
            stats = benchmark_store_tags.benchmark()
        self.assertEqual((stats['selected'], stats['unavailable'], combine.call_count), (32, 4, 28))
        for call in combine.call_args_list:
            self.assertFalse({'name', 'appid', 'label'} & call.args[0].keys())
        policies = stats['metrics']['policies']
        self.assertEqual(policies['table']['correct'], 14)
        self.assertGreaterEqual(policies['candidate']['correct'], 27)
        self.assertLessEqual(policies['candidate']['changes']['regressed'], 1)


class TagIntegrationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.library, self.path = root / 'library.json', root / 'appinfo.vdf'
        rows, audit = run_bundle('tag-fixture', (990001, 990002))
        for row in rows:
            row.update(genres=['Action'], name='Unseen fixture')
        publish_run(self.library, rows, audit, overrides={
            '990002': {'main_category': '动作/冒险', 'reason': 'Synthetic confirmation'}})
        self.argv = ['--input', str(self.library), '--appinfo', str(self.path)]

    def test_cli_browser_parity_without_description_records_or_changes_to_the_saved_run(self):
        data = payload([(0, 1663), (1, 987654)], inner=990001, extra=[field(b'other', b'private')])
        content = cache(entry(data, outer=990001, stamp=int(time.time())))
        self.path.write_bytes(content)
        before = manifest_path(self.library).read_bytes()
        plain = PickerLibrary(self.library).read()
        self.assertNotIn('tag_preview', plain['run'])
        target = self.path.with_name('report.json')
        with redirect_stdout(io.StringIO()) as out:
            review_classification.main(self.argv + ['-o', str(target)])
        self.assertIn('FPS', out.getvalue())
        report = json.loads(target.read_bytes())
        validate_tag_report(report)
        self.assertEqual(report['tag_preview']['scope'], 1)
        detail = report['items'][0]['tag_preview']
        self.assertEqual(detail.pop('tag_ids'), [1663, 987654])
        self.assertNotIn('private', json.dumps(report))
        web = PickerLibrary(self.library, appinfo=self.path).read()
        self.assertEqual([g['tag_preview'] for g in web['games'] if 'tag_preview' in g], [detail])
        self.assertNotIn('tag_ids', json.dumps(web))
        self.assertEqual(self.path.read_bytes(), content)
        self.assertEqual(manifest_path(self.library).read_bytes(), before)
        self.assertEqual(PickerLibrary(self.library).read(), plain)

    def test_unavailable_input_is_visible_and_does_not_write(self):
        with redirect_stdout(io.StringIO()) as out:
            review_classification.main(self.argv)
        self.assertIn('没有可用标签', out.getvalue())
        self.assertIn('missing', out.getvalue())
        self.path.write_bytes(b'bad file')
        web = PickerLibrary(self.library, appinfo=self.path).read()
        self.assertEqual(web['run']['tag_preview']['states'], {'invalid': 1})
        with self.assertRaises(ValueError):
            PickerLibrary(self.path.with_name('missing.json'), appinfo=self.path).read()
        with redirect_stderr(io.StringIO()):
            for args in (['--descriptions', 'short'], ['-o', str(self.path)]):
                with self.assertRaises(SystemExit):
                    review_classification.main(self.argv + args)
            for args in ([], ['--serve', '--export-collections'], ['--serve', '--allow-candidates']):
                with patch('sys.argv', ['picker', *self.argv, *args]), self.assertRaises(SystemExit):
                    picker.main()
        self.assertEqual(self.path.read_bytes(), b'bad file')
