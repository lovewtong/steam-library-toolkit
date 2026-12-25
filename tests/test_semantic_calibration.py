"""Double annotation remains independent of model output, even on disagreement."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from research.scripts import human_panels, semantic_calibration as study


def sheet(slot, spans):
    rows = []
    for j, original in enumerate(slot['order']):
        vote = spans[original]
        row = dict(index=j, value=vote[0], note='private correction')
        if len(vote) == 3:
            row.update(source=vote[1], target=vote[2])
        rows.append(row)
    return dict(rows=rows, study=slot['deck']['study'], digest=slot['deck']['digest'])


class CalibrationTests(unittest.TestCase):
    def setUp(self):
        self.snippets = [
            dict(lang='zh', text='你收集十枚金币后，关卡会自动解锁。'),
            dict(lang='zh', text='收集金币，探索城市。'),
            dict(lang='zh', text='你训练士兵来保护村庄。'),
        ]
        self.slots = human_panels.panels(self.snippets)
        self.votes = [['R', [1, 3], [14, 16]], ['N'], ['G', [1, 3], [6, 8]]]
        self.a = sheet(self.slots['A'], self.votes)

    def test_proposals_are_frozen_before_rating(self):
        result = study.audit(self.snippets, self.a)
        self.assertEqual(result['agreement']['single'], 3)
        self.assertIsNone(result['scores_on_agreement'])
        self.assertNotIn('private correction', json.dumps(result))
        self.assertFalse(result['production_enabled'])
        self.assertTrue(all(r['suggestion'] is None for r in result['rows']))
        self.assertEqual(result['rows'][0]['frames'], self.votes[0])
        self.assertEqual(result['rows'][0]['relations'][0]['target_actor'], 'world')
        self.assertEqual(result['reviewer_independence'], 'unverified')
        self.assertEqual(study.audit(self.snippets)['rows'], result['rows'])

    def test_disputed_positions_type_and_question_mark_excluded(self):
        votes = [['R', [1, 3], [12, 14]], ['?'], ['R', [1, 3], [6, 8]]]
        result = study.audit(self.snippets, self.a, sheet(self.slots['B'], votes))
        self.assertIsNone(result['scores_on_agreement'])
        self.assertTrue(all(row['reference'] is None for row in result['rows']))
        self.assertEqual(result['agreement']['type_disagreement'], 1)
        self.assertEqual(result['agreement']['uncertain'], 1)
        self.assertEqual(result['agreement']['span_disagreement'], 1)

    def test_directed_overlap_and_exact_endpoints_are_separate(self):
        votes = [['R', [1, 7], [14, 16]], ['N'], ['']]
        result = study.audit(self.snippets, self.a, sheet(self.slots['B'], votes))
        self.assertEqual(result['positive_span_check'], {'positive': 1, 'exact_both_spans': 0})
        self.assertEqual(result['scores_on_agreement']['total'], 2)
        self.assertEqual(result['scores_on_agreement']['methods']['frames']['hits'], 1)
        self.assertEqual(result['rows'][0]['frames'], self.votes[0])
        self.assertEqual(result['rows'][1]['reference'], 'N')
        self.assertIsNone(result['rows'][1]['matches']['frames'])
        self.assertIsNone(result['rows'][2]['reference'])
        with self.assertRaises(ValueError):
            study.audit(self.snippets, self.a, self.a)

    def test_no_text_or_notes_in_json_and_only_masked_escaped_text_in_private_page(self):
        snippets = [dict(lang='zh', text='你收集物资。<script>secret()</script> appid=555555')]
        panels = human_panels.panels(snippets)
        a, b = (sheet(panels[key], [['N']]) for key in 'AB')
        report = study.audit(snippets, a, b)
        html = study.calibration_report.render(snippets, report, a, b)
        self.assertIn('两份一致 1 句', html)
        self.assertIn('&lt;script&gt;', html)
        self.assertNotIn('<script>', html)
        self.assertNotIn('secret', json.dumps(report))
        for private in ['555555', 'private correction']:
            self.assertNotIn(private, html)
            self.assertNotIn(private, json.dumps(report))

    def test_distinct_claims_survive_abstention_without_counting_correlated_votes(self):
        r = dict(expanded=['G', [0, 2], [4, 6]], conditions=['R', [0, 2], [4, 6]],
                 frames=['N'], result_candidates=[dict(kind='R', source=[0, 2], target=[4, 6])])
        self.assertEqual(study.candidates(r), [
            dict(claim=r['expanded'], methods=['expanded']),
            dict(claim=r['conditions'], methods=['conditions', 'result_only'])])
        self.assertEqual(study.candidates(dict(expanded=['N'], conditions=['N'], frames=['N'],
                                               result_candidates=[])), [])

    def test_review_veto_scope_does_not_rewrite_predictions(self):
        items = ['使用错误的材料会带来不愉快的后果。',
                 '你收集十枚金币后，关卡会自动解锁，游戏继续。',
                 '你收集十枚金币后，关卡会自动解锁，游戏其实不会继续。',
                 '你收集十枚金币后，关卡会自动解锁，游戏仅限特定情况。',
                 '使用错误的材料不会带来不愉快的后果。']
        report = study.audit([dict(text=t, lang='zh') for t in items])
        for row, word in zip(report['rows'], ('带来', '解锁', None, None, None), strict=True):
            self.assertEqual(row['result_candidates'], [])
            self.assertIsNone(row['suggestion'])
            if word:
                hint, = row['scope_hints']
                self.assertEqual(items[row['index']][slice(*hint['target'])], word)
            else:
                self.assertFalse(row['scope_hints'])
        self.assertIsNone(report['scores_on_agreement'])

    def test_direct_script_and_report_refuse_overwrite(self):
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as directory:
            report = Path(directory) / 'comparison.html'
            command = [sys.executable, '-B', str(root / 'research/scripts/semantic_calibration.py'),
                       '--input', str(root / 'examples/id2-frames.json'), '--html', str(report)]
            first = subprocess.run(command, cwd=directory, capture_output=True, check=True)
            output = json.loads(first.stdout)
            self.assertIsNone(output['scores_on_agreement'])
            self.assertTrue(any(row['scope_hints'] for row in output['rows']))
            self.assertIn('对照', report.read_text(encoding='utf-8'))
            saved = report.read_bytes()
            again = subprocess.run(command, cwd=directory, capture_output=True)
            self.assertNotEqual(again.returncode, 0)
            self.assertEqual(report.read_bytes(), saved)
