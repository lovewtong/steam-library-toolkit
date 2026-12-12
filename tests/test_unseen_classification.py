"""New AppIDs take the same route from store observations to explanations, edits and undo."""
from contextlib import redirect_stdout
import csv
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from support import run_bundle, ACCOUNT
from steam_library_toolkit.cli import classify_five, classify_table, reclassify
from steam_library_toolkit.cli.collections import build_plan
from steam_library_toolkit.cli.enrich import enrich
from steam_library_toolkit.cli.review_classification import build_review
from steam_library_toolkit.storage.runs import manifest_path, publish_run, resolve_artifact
from steam_library_toolkit.web.server import PickerLibrary


def artifact(path, name='classified.json'):
    return json.loads(resolve_artifact(path, name).read_bytes())


class UnseenClassificationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.source, self.enriched, self.out = [root / f'{n}.json' for n in ('library', 'enriched', 'inferred')]
        self.cache = root / 'cache'
        # Every game has the same unknown title. No inference may depend on the ID or title.
        examples = [
            (['Action'], 'top-down shooter', '俯视射击游戏'),
            (['Action', 'Casual'], 'puzzle game', '逻辑谜题'),
            (['Action'], 'first-person shooter', 'logic puzzles'),
            (['Action'], 'first-person shooter', ''),
            (['Action'], 'FPS', 'FPS'),
            ([], 'no evidence', 'a story'),
            (['Action'], 'build towers and repel waves of enemies', '建造防御塔抵御多波敌人'),
            (['Strategy', 'Simulation'], 'farming sim', '农场模拟'),
            (['Action'], 'third person shooter', '第三人称射击'),
        ]
        self.ids = list(range(980001, 980001 + len(examples)))
        rows, audit = run_bundle('base', self.ids)
        for row in rows:
            row['name'] = 'Unseen specimen'
        publish_run(self.source, rows, audit, overrides={})

        def response(url, params, **kwargs):
            aid = params['appids']
            genres, short, about = examples[self.ids.index(aid)]
            data = {'steam_appid': aid, 'type': 'game', 'short_description': short,
                    'about_the_game': about + ' PRIVATE TEXT' if about else '',
                    'genres': [{'description': genre} for genre in genres]}
            return Mock(status_code=200, json=Mock(return_value={str(aid): {'success': True, 'data': data}}))

        rules = {'980009': {'main_category': 'RPG', 'reason': 'Checked this exact edition'},
                 '980001': {'developers': ['Original studio'], 'reason': 'Developer only'}}
        with patch('steam_library_toolkit.sources.store.get_response', side_effect=response), \
                patch('steam_library_toolkit.classification.overrides.load_overrides', return_value=rules):
            enrich(self.source, self.enriched, cache_dir=self.cache)
        self.pointer = manifest_path(self.enriched)
        self.before = self.pointer.read_bytes()
        with patch('steam_library_toolkit.sources.store.get_response', side_effect=AssertionError), \
                patch('steam_library_toolkit.classification.overrides.load_overrides', side_effect=AssertionError):
            reclassify.reclassify(self.enriched, self.out, use_descriptions=True)
        self.assertEqual(self.pointer.read_bytes(), self.before)

    def test_verified_inference_explains_two_outputs_and_protects_manual_fields(self):
        table = artifact(self.out)
        five = artifact(self.out, 'steam_library_classified.json')
        self.assertEqual([r['main_category'] for r in table], [
            '射击', '休闲/益智', '动作/冒险', '动作/冒险', '动作/冒险', '其他', '动作/冒险', '模拟经营', 'RPG'])
        self.assertEqual(artifact(self.out, 'classification_overrides.json'),
                         artifact(self.enriched, 'classification_overrides.json'))
        self.assertEqual(table[0]['developers'], ['Original studio'])
        self.assertEqual(artifact(self.out, 'steam_library.audit.json')['classification']['description_inferred'], 3)
        self.assertEqual(five[0]['analysis']['primary'], '射击 (FPS/TPS)')
        for n in (0, 1, 7):
            proof = table[n]['classification_evidence']['fields']['main_category']
            fields = five[n]['classification_evidence']['fields']
            self.assertEqual(proof, fields['primary'])
            self.assertEqual((proof['source'], proof['state'], proof['confidence']),
                             ('description_rules', 'inferred', 'high'))
            self.assertEqual(proof['previous_category'], artifact(self.enriched)[n]['main_category'])
            self.assertEqual(len(proof['hits']), 2)
            self.assertTrue(proof['matched_genres'])
            self.assertTrue(all(fields[k]['state'] == 'unknown' for k in ('sub', 'intensity', 'vibe')))
            self.assertEqual(fields['slogan']['state'], 'generated')
        self.assertEqual(table[-1]['classification_evidence']['fields']['main_category']['state'], 'reviewed')
        report = build_review(self.out, descriptions='full')[0]
        self.assertEqual({r['appid'] for r in report['items']}, set(self.ids[:-1]))
        page = PickerLibrary(self.out).read()
        byid = {int(g['appid']): g for g in page['games']}
        fact = byid[980001]['category_explanation']
        self.assertEqual((fact['perspective'], fact['matched_genres']), ('俯视', ['action']))
        self.assertEqual(fact['hits'], table[0]['classification_evidence']['fields']['main_category']['hits'])
        self.assertEqual(byid[980009]['category_explanation']['state'], 'reviewed')
        self.assertEqual(byid[980003]['description_preview']['decision'], 'conflict')
        self.assertEqual(byid[980006]['category_explanation']['state'], 'unknown')
        self.assertNotIn('PRIVATE TEXT', json.dumps([table, five, report, page]))
        plan = build_plan(self.out, ACCOUNT)[0]
        self.assertFalse(plan['write_supported'])
        self.assertEqual(plan['collections']['核心玩法-射击 (FPS/TPS)'], [980001])

    def test_edit_and_undo_restore_inferred_primary_and_its_evidence(self):
        picker = PickerLibrary(self.out, edit=True)
        original = artifact(self.out)
        for action, expected in [('edit', '策略'), ('undo', '射击')]:
            request = {'revision': picker.read()['run']['editor']['revision'], 'action': action, 'appid': '980001'}
            if action == 'edit':
                request['rule'] = {'main_category': expected, 'reason': 'Checked', 'developers': ['Original studio']}
            changes = picker.editor.change(request)
            self.assertEqual(changes['after']['main_category'], expected)
            picker.editor.change({**request, 'preview': changes['preview']}, apply=True)
            current = artifact(self.out)
            self.assertEqual(current[0]['main_category'], expected)
            for row, baseline in zip(current, original):
                if action == 'undo' or row['appid'] != 980001:
                    self.assertEqual({**row, 'run_id': baseline['run_id']}, baseline)
        self.assertEqual(self.before, self.pointer.read_bytes())

    def test_confirming_simulation_does_not_restore_strategy_details(self):
        picker = PickerLibrary(self.out, edit=True)
        before = artifact(self.out, 'steam_library_classified.json')[7]
        self.assertEqual(before['analysis']['primary'], '策略/模拟')
        self.assertEqual(artifact(self.out)[7]['main_category'], '模拟经营')
        groups = build_plan(self.out, ACCOUNT)[0]['collections']
        for action in ('edit', 'undo'):
            request = {'revision': picker.read()['run']['editor']['revision'], 'action': action, 'appid': '980008'}
            if action == 'edit':
                request['rule'] = {'main_category': '模拟经营', 'reason': 'Confirmed primary only'}
            preview = picker.editor.change(request)
            self.assertEqual(preview['before'], preview['after'])
            picker.editor.change({**request, 'preview': preview['preview']}, apply=True)
            current = artifact(self.out, 'steam_library_classified.json')[7]
            self.assertEqual(current['analysis'], before['analysis'])
            fields = current['classification_evidence']['fields']
            self.assertEqual(fields['primary']['state'], 'reviewed' if action == 'edit' else 'inferred')
            for key in ('sub', 'vibe', 'intensity'):
                self.assertEqual(fields[key], before['classification_evidence']['fields'][key])
            self.assertEqual(build_plan(self.out, ACCOUNT)[0]['collections'], groups)
        request = {'revision': picker.read()['run']['editor']['revision'], 'action': 'edit', 'appid': '980008',
                   'rule': {'main_category': '模拟经营', 'sub': '农场', 'reason': 'Verified gameplay'}}
        preview = picker.editor.change(request)
        self.assertEqual(preview['after']['sub'], '农场')
        self.assertEqual(preview['after']['intensity'], '未知')

    def test_description_only_cannot_silently_switch_a_frozen_inference(self):
        target = self.out.parent / 'changed.json'
        with patch('steam_library_toolkit.sources.store.get_response', side_effect=AssertionError):
            enrich(self.out, target, cache_dir=self.cache, descriptions_only=True)
        before = manifest_path(target).read_bytes()
        with patch('steam_library_toolkit.sources.store.get_response', return_value=Mock(status_code=404)), \
                self.assertRaisesRegex(ValueError, 'ENRICH_REBUILD_REQUIRED'):
            enrich(self.out, target, cache_dir=self.cache, descriptions_only=True, refresh=True, appids=[980001])
        self.assertEqual(before, manifest_path(target).read_bytes())

    def test_partial_enrichment_keeps_inference_rules_but_normal_runs_use_local_rules(self):
        target = self.out.parent / 'partial.json'
        pointer = manifest_path(self.out)
        before = pointer.read_bytes()
        with patch('steam_library_toolkit.sources.store.get_response', side_effect=AssertionError), \
                patch('steam_library_toolkit.classification.overrides.load_overrides', return_value={}) as local:
            _, metadata = enrich(self.out, target, cache_dir=self.cache, appids=[980003])
            local.assert_not_called()
            self.assertEqual(set(metadata['apps']), {'980003'})
            self.assertEqual(artifact(target, 'classification_overrides.json'),
                             artifact(self.out, 'classification_overrides.json'))
            table = artifact(target)
            self.assertEqual(table[0]['developers'], ['Original studio'])
            self.assertEqual(table[0]['main_category'], '射击')
            self.assertEqual(table[-1]['main_category'], 'RPG')
            self.assertEqual(table[-1]['classification_evidence']['fields']['main_category']['state'], 'reviewed')
            self.assertEqual(pointer.read_bytes(), before)
            normal = self.out.parent / 'normal.json'
            enrich(self.enriched, normal, cache_dir=self.cache, appids=[980003])
            local.assert_called_once_with()
            self.assertEqual(artifact(normal, 'classification_overrides.json')['apps'], {})

    def test_inference_enrichment_requires_manifest_bound_rules_before_fetch(self):
        target = self.out.parent / 'missing-rules.json'
        pointer = manifest_path(self.out)
        manifest = json.loads(pointer.read_bytes())
        del manifest['files']['classification_overrides.json']
        pointer.write_text(json.dumps(manifest), encoding='utf-8')
        with patch('steam_library_toolkit.cli.enrich.cached_store_details') as fetch, \
                self.assertRaisesRegex(ValueError, 'ENRICH_SOURCE_INVALID'):
            enrich(self.out, target, cache_dir=self.cache, appids=[980003])
        fetch.assert_not_called()
        self.assertFalse(manifest_path(target).exists())

    def test_inference_enrichment_merges_target_edits_and_source_undo(self):
        target = self.out.parent / 'merged.json'

        def change(path, appid, rule=None):
            picker = PickerLibrary(path, edit=True)
            request = {'revision': picker.read()['run']['editor']['revision'], 'appid': appid,
                       'action': 'edit' if rule else 'undo', 'rule': rule}
            preview = picker.editor.change(request)['preview']
            picker.editor.change({**request, 'preview': preview}, apply=True)

        original = artifact(self.out, 'classification_overrides.json')['apps']
        source_edit = {'main_category': '策略', 'reason': 'Source review'}
        target_edit = {'main_category': '其他', 'reason': 'Target review'}
        with patch('steam_library_toolkit.sources.store.get_response', side_effect=AssertionError), \
                patch('steam_library_toolkit.classification.overrides.load_overrides', side_effect=AssertionError):
            change(self.out, '980001', source_edit)
            enrich(self.out, target, cache_dir=self.cache, appids=[980003])
            self.assertEqual(artifact(target, 'classification_overrides.json')['apps']['980001'], source_edit)
            change(target, '980002', target_edit)
            change(self.out, '980001')
            enrich(self.out, target, cache_dir=self.cache, appids=[980003])
            self.assertEqual(artifact(target, 'classification_overrides.json')['apps'],
                             {**original, '980002': target_edit})
            self.assertEqual(artifact(target)[0]['main_category'], '射击')
            self.assertEqual(artifact(target)[1]['main_category'], '其他')

    def test_no_prediction_with_missing_or_uncertain_evidence(self):
        from copy import deepcopy
        from steam_library_toolkit.classification.pipeline import classify_run
        rows = artifact(self.out, 'steam_library.json')
        audit = artifact(self.out, 'steam_library.audit.json')
        for condition in ('missing', 'bad_genre', 'historical', 'truncated', 'mismatch', 'v2', 'failed', 'known'):
            shadow = deepcopy(audit)
            meta = shadow['metadata']
            rec = meta['description_evidence']['980001']
            row = dict(rows[0])
            if condition == 'missing':
                del meta['effective_fields']['980001']['genres']
                del meta['apps']['980001']
            elif condition == 'bad_genre':
                meta['effective_fields']['980001']['genres']['returned_appid'] = 1
            elif condition == 'historical':
                rec['historical'] = True
            elif condition == 'truncated':
                rec['fields']['about_the_game']['truncated'] = True
            elif condition == 'mismatch':
                rec['returned_appid'] = 980002
            elif condition == 'v2':
                rec['rule_version'] = 'description-v2'
            elif condition == 'failed':
                meta['description_failures']['980001'] = rec['fetched_at']
            else:
                row['name'] = 'BioShock'
            with self.subTest(condition=condition):
                table, five = classify_run([row], {}, shadow)
                self.assertEqual(table[0]['main_category'], '动作/冒险')
                self.assertNotEqual(five[0]['classification_evidence']['source'], 'description_rules')

    def test_legacy_exports_match_the_saved_run(self):
        root = self.out.parent
        csv_file, md, five = root / 'out.csv', root / 'out.md', root / 'five.json'
        with patch('steam_library_toolkit.classification.overrides.load_overrides', side_effect=AssertionError):
            with patch.object(sys, 'argv', ['table', '-i', str(self.out), '--csv', str(csv_file), '--md', str(md)]):
                classify_table.main()
            with patch.object(sys, 'argv', ['five', '-i', str(manifest_path(self.out)), '-o', str(five)]):
                classify_five.main()
        self.assertEqual(json.loads(five.read_bytes()), artifact(self.out, 'steam_library_classified.json'))
        with csv_file.open(encoding='utf-8-sig', newline='') as stream:
            self.assertEqual([r['main_category'] for r in csv.DictReader(stream)],
                             [r['main_category'] for r in artifact(self.out)])
        self.assertIn('射击', md.read_text(encoding='utf-8'))

    def test_explanation_does_not_forward_arbitrary_proof_payload(self):
        from steam_library_toolkit.web.server import _explain
        tab = artifact(self.out)[0]
        proof = tab['classification_evidence']['fields']['main_category']
        rec = artifact(self.out, 'steam_library.audit.json')['metadata']['description_evidence']['980001']
        proof.update(reason={'text': 'PRIVATE'}, confidence='PRIVATE', support=['PRIVATE', 'genre'])
        detail = _explain(tab, rec)
        self.assertNotIn('PRIVATE', json.dumps(detail))
        self.assertEqual(detail['support'], ['genre'])

    def test_failure_timestamp_and_empty_fields_agree_across_consumers(self):
        rows = artifact(self.out, 'steam_library.json')
        audit = artifact(self.out, 'steam_library.audit.json')
        meta = audit['metadata']
        rec = meta['description_evidence']['980001']
        meta['description_failures']['980001'] = rec['fetched_at']
        empty = meta['description_evidence']['980002']
        empty.update(fields={k: {'state': 'missing'} for k in empty['fields']}, hits=[])
        target = self.out.parent / 'stale.json'
        publish_run(target, rows, audit, overrides={})
        self.assertEqual(artifact(target, 'steam_library.audit.json')['classification']['description_unavailable'], 2)
        games = {int(g['appid']): g for g in PickerLibrary(target).read()['games']}
        self.assertEqual(games[980001]['description_preview']['decision'], 'historical')
        self.assertEqual(games[980001]['category_explanation']['perspective'], '未知')
        self.assertEqual(games[980002]['description_preview']['decision'], 'unavailable')
        self.assertEqual(artifact(target)[0]['main_category'], '动作/冒险')

    def test_cli_is_explicit_and_does_not_change_source(self):
        target = self.out.parent / 'cli.json'
        output = io.StringIO()
        with patch.object(sys, 'argv', ['reclassify', '--input', str(self.enriched),
                                        '-o', str(target), '--use-descriptions']), redirect_stdout(output):
            reclassify.main()
        self.assertIn('推断改类 3 款', output.getvalue())
        self.assertEqual(self.pointer.read_bytes(), self.before)
        self.assertEqual(artifact(self.enriched)[0]['main_category'], '动作/冒险')
