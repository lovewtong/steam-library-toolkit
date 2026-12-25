import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from steam_library_toolkit.classification.five import classify_one
from steam_library_toolkit.classification.tables import classify_library
from steam_library_toolkit.classification.overrides import read_rules
from steam_library_toolkit.cli.reclassify import reclassify
from steam_library_toolkit.cli.review_classification import build_review
from steam_library_toolkit.cli.collections import build_plan
from steam_library_toolkit.storage.runs import publish_run, resolve_artifact
from steam_library_toolkit.web.server import PickerLibrary
from support import ACCOUNT, run_bundle
from tools.review_classification_sample import evaluate, FIXTURES, ROOT


# The historical sample predates the picker label correction. On Your Tail
# still has conflicting RPG genre evidence before applying the AppID review.
ADVENTURE_IDS = {365160, 428660, 1234430, 1432100, 1623940, 1921980, 2132560}
ALIGNED_WITH_TABLE = ADVENTURE_IDS - {2132560}


class ClassificationBatch02Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = FIXTURES['batch-02']
        cls.samples = json.loads(cls.fixture.read_text(encoding='utf-8'))['samples']
        cls.rules = read_rules(ROOT / 'src/steam_library_toolkit/resources/rules/classification_overrides.json')
        cls.reviewed = {s['appid'] for s in cls.samples if s['action'] == 'add_appid_override'}
        cls.previous = {aid: rule for aid, rule in cls.rules.items() if int(aid) not in cls.reviewed}

    def test_frozen_expectations_baseline_and_field_scope(self):
        self.assertEqual(len({s['appid'] for s in self.samples}), 155)
        self.assertEqual(self.reviewed, {s['appid'] for s in self.samples})
        followup = {s['appid'] for s in self.samples if s.get('followup_reviewed_at') == '2026-12-02'}
        self.assertEqual(followup, {349040, 998940, 1541840})
        main_only = {s['appid'] for s in self.samples if s.get('followup_reviewed_at') == '2026-12-04'}
        self.assertEqual(len(main_only), 23)
        self.assertTrue({43110, 43160, 1449560, 2871050} <= main_only)
        report = evaluate(self.fixture)
        self.assertEqual(report['matched'], 155)
        self.assertEqual(report['evidence_status'], {'refreshed': 155})
        self.assertEqual({s['appid'] for s in self.samples if s['baseline']['primary'] == '冒险'},
                         ADVENTURE_IDS)
        for sample in self.samples:
            with self.subTest(appid=sample['appid']):
                before = classify_one(sample, self.previous)
                baseline = sample['baseline']
                if sample['appid'] in ADVENTURE_IDS:
                    baseline = {**baseline, 'primary': '动作/冒险'}
                self.assertEqual({'main_category': classify_library([sample], self.previous)[0]['main_category'],
                                  **{k: before['analysis'][k] for k in ('primary', 'sub')}}, baseline)
                after = classify_one(sample, self.rules)
                fields = after['classification_evidence']['fields']
                if sample['appid'] in ADVENTURE_IDS:
                    # Between Horizons and On Your Tail were reviewed as puzzle games.
                    reset = sample['appid'] in {1921980, 2132560}
                    for field, fallback in (('vibe', '待核对'), ('intensity', '未知')):
                        self.assertEqual(fields[field]['source'], 'reset' if reset else 'known_name')
                        self.assertEqual(fields[field]['state'], 'unknown' if reset else 'inferred')
                        self.assertEqual(after['analysis'][field], fallback if reset else before['analysis'][field])
                rule = self.rules[str(sample['appid'])]
                expected_fields = {'main_category', 'reason', 'reference'}
                if sample['appid'] != 34330 and sample['appid'] not in main_only:
                    expected_fields.add('sub')
                self.assertEqual(set(rule), expected_fields)
                self.assertEqual(fields['primary']['state'], 'reviewed')
                self.assertEqual(fields['primary']['reference'], sample['reference'])
                self.assertEqual(fields['sub']['state'] == 'reviewed', 'sub' in rule)
                if sample['appid'] in (43110, 43160, 1449560):
                    self.assertEqual(fields['sub']['state'], 'inferred')
                    self.assertEqual(fields['sub']['source'], 'known_name')
                if sample['appid'] == 2871050:
                    self.assertEqual(sample['baseline']['primary'], '其他')
                    self.assertEqual(sample['expected']['main_category'], '射击')
                    self.assertEqual(sample['expected']['primary'], '射击 (FPS/TPS)')
                    self.assertIn('/apps/2871050/ss_e029089fe37db8ae3cfbd1ec1b2bde10d28cae57',
                                  fields['primary']['reference'])
                    self.assertEqual(fields['sub']['state'], 'unknown')
                for field in ('vibe', 'intensity', 'slogan'):
                    self.assertNotEqual(fields[field]['state'], 'reviewed')

    def test_supplemental_samples_only_review_the_primary_category(self):
        report = evaluate(FIXTURES['p1-supplement'])
        expected = {100: ('射击', '射击 (FPS/TPS)'), 2103130: ('模拟经营', '策略/模拟')}
        self.assertEqual({row['appid'] for row in report['results']}, set(expected))
        self.assertEqual(report['matched'], 2)
        self.assertEqual(report['evidence_status'], {'refreshed': 2})
        for row in report['results']:
            with self.subTest(appid=row['appid']):
                main, primary = expected[row['appid']]
                self.assertEqual(row['actual'], {'main_category': main, 'primary': primary, 'sub': '待核对'})
                self.assertEqual(set(self.rules[str(row['appid'])]), {'main_category', 'reason', 'reference'})
                for evidence in (row['fields']['primary'], row['table_fields']['main_category']):
                    self.assertEqual(evidence['state'], 'reviewed')
                    self.assertEqual(evidence['reference'], row['reference'])
                self.assertEqual(row['fields']['sub']['state'], 'unknown')
                self.assertNotEqual(row['table_fields']['tags']['state'], 'reviewed')
                for field in ('vibe', 'intensity', 'slogan'):
                    self.assertNotEqual(row['fields'][field]['state'], 'reviewed')

    def test_saved_rebuild_preserves_rows_and_resolves_the_frozen_queue_and_plan_agrees(self):
        ids = tuple(s['appid'] for s in self.samples)
        rows, audit = run_bundle('batch02-before', ids)
        samples = {s['appid']: s for s in self.samples}
        for row in rows:
            row.update({k: copy.deepcopy(samples[row['appid']][k]) for k in ('name', 'genres')})
        original_rows = copy.deepcopy(rows)
        with tempfile.TemporaryDirectory() as directory:
            source, target = Path(directory) / 'before.json', Path(directory) / 'after.json'
            with patch('steam_library_toolkit.classification.overrides.load_overrides', return_value=self.previous):
                publish_run(source, rows, audit)
            old_review = build_review(source)[0]
            self.assertEqual({i['appid'] for i in old_review['items'] if i['priority'] == 1},
                             set(ids) - ALIGNED_WITH_TABLE)
            self.assertEqual({i['appid'] for i in old_review['items'] if i['priority'] == 2},
                             ALIGNED_WITH_TABLE)
            for item in old_review['items']:
                if item['appid'] in ADVENTURE_IDS:
                    reasons = ['name_heuristic', 'primary_unreviewed']
                    if item['appid'] == 2132560:
                        reasons.insert(0, 'primary_disagreement')
                    self.assertEqual(item['reasons'], reasons, item['appid'])
            original_files = {p: p.read_bytes() for p in Path(directory).rglob('*') if p.is_file()}
            with patch('steam_library_toolkit.classification.overrides.load_overrides', return_value=self.rules):
                reclassify(source, target)
            self.assertTrue(all(p.read_bytes() == data for p, data in original_files.items()))
            self.assertEqual(build_review(source)[0], old_review)
            self.assertEqual(rows, original_rows)
            rebuilt = json.loads(resolve_artifact(target).read_bytes())
            for row in rebuilt:
                row['run_id'] = audit['run_id']
            self.assertEqual(rebuilt, original_rows)
            self.assertEqual(build_review(target)[0]['items'], [])
            table = {r['appid']: r for r in json.loads(resolve_artifact(target, 'classified.json').read_bytes())}
            shown = {int(g['appid']): g for g in PickerLibrary(target).read()['games']}
            plan, *_ = build_plan(target, ACCOUNT)
            self.assertEqual(set(plan['eligible_appids']), set(ids))
            frozen = read_rules(resolve_artifact(target, 'classification_overrides.json'))
            self.assertEqual(set(frozen), {str(aid) for aid in self.reviewed})
            for aid, sample in samples.items():
                with self.subTest(appid=aid):
                    self.assertEqual(table[aid]['main_category'], sample['expected']['main_category'])
                    for field in ('primary', 'sub'):
                        self.assertEqual(shown[aid]['analysis'][field], sample['expected'][field])
                    self.assertIn(aid, plan['collections']['核心玩法-' + sample['expected']['primary']])
                    self.assertEqual(frozen[str(aid)]['reference'], sample['reference'])

    def test_same_names_on_other_appids_do_not_gain_reviewed_status(self):
        for sample in self.samples:
            with self.subTest(appid=sample['appid']):
                game = {**sample, 'appid': 4294967295}
                self.assertNotEqual(classify_one(game, self.rules)['classification_evidence']['fields']['primary']['state'],
                                    'reviewed')
                self.assertNotEqual(classify_library([game], self.rules)[0]['classification_evidence']['fields']['main_category']['state'],
                                    'reviewed')


if __name__ == '__main__':
    unittest.main()
