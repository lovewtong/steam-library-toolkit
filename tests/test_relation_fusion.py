"""Original counterexamples. No test below contains a human rating."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from research.scripts import human_panels, relation_fusion as fusion


class FusionTests(unittest.TestCase):
    def test_local_hint_survives_another_result_and_keeps_offsets(self):
        hint = '使用错误的材料会带来不愉快的后果。'
        event = '你击败敌人后，闸门解锁。'
        for prefix, suffix in [('', event), ('🧭。' + event, ''), ('', '')]:
            text = prefix + hint + suffix
            row = fusion.analyze(text, 'zh')
            item, = [c for c in row['candidates']
                     if any(m.endswith('scope_hint') for m in c['methods'])]
            self.assertEqual(item['status'], 'allow')
            self.assertEqual(item['claim'][1], [len(prefix), len(prefix)+2])
            self.assertEqual(text[slice(*item['claim'][2])], '带来')
            self.assertEqual(text[slice(*item['scope'])], hint[:-1])

    def test_same_event_cannot_vote_twice_or_allow_adverbs(self):
        text = '你收集十枚金币后，关卡会自动解锁，游戏继续。'
        row = fusion.analyze(text, 'zh')
        self.assertEqual(row['selected'], ['R', [1, 3], [14, 16]])
        hits = [c for c in row['candidates'] if c['claim'] == row['selected']]
        self.assertEqual(len(hits), 1)
        self.assertGreater(len(hits[0]['methods']), 1)
        self.assertTrue(any(c['status'] == 'block' and 'non_predicate' in c['reasons']
                            for c in row['candidates']))

    def test_guards_apply_to_unclipped_context(self):
        for lang, text in [
            ('en', 'If you eat a berry, you might gain health.'),
            ('en', 'Players collect coins to buy gear. This feature was removed.'),
            ('en', 'When you finish a quest, the door opens, but only if you have a key.'),
            ('zh', '你击败敌人后，闸门解锁。此规则已移除。'),
            ('zh', '你击败敌人后，闸门不会解锁。'),
            ('zh', '你击败敌人后，闸门会解锁吗？'),
        ]:
            with self.subTest(text=text):
                self.assertEqual(fusion.analyze(text, lang)['selected'], ['N'])

    def test_gerund_as_subject_and_reversed_condition(self):
        for text, src, target in [('Defeating the boss unlocks the next stage.', 'Defeating', 'unlocks'),
                                  ('Your health increases after you eat fruit.', 'eat', 'increases')]:
            kind, a, b = fusion.analyze(text, 'en')['selected']
            self.assertEqual((kind, text[slice(*a)], text[slice(*b)]), ('R', src, target))

    def test_conflicts_and_multiple_assertions(self):
        a = ['G', [1, 3], [7, 9]]
        b = ['R', [1, 3], [7, 9]]
        c = ['G', [20, 24], [13, 15]]
        items = [dict(claim=k, status='allow') for k in (a, b, c)]
        self.assertEqual(fusion._choose(items, [1, 1, 3]), (['N'], 'compare'))
        self.assertEqual(fusion._choose(items[::-1], [3, 1, 2]), (a, 'compare'))
        items[0]['status'] = 'uncertain'
        self.assertEqual(fusion._choose(items, [3, 1, 2]), (b, 'compare'))

    def test_answers_are_withheld_until_prediction_and_never_leak(self):
        snippets = [dict(lang='zh', text='你收集十枚金币后，关卡会自动解锁。')]
        decks = human_panels.panels(snippets)
        a, b = [dict(v['deck'], rows=[dict(index=0, value='N', note='private-annotation')])
                for v in decks.values()]
        before = fusion.audit(snippets)
        self.assertIsNone(before['scores'])
        self.assertIsNone(fusion.audit(snippets, a)['scores'])
        result = fusion.audit(snippets, a, b)
        self.assertFalse(result['production_enabled'])
        self.assertNotIn('private-annotation', json.dumps(result))
        self.assertEqual(result['rows'][0]['reference'], 'N')
        for key in ('selected', 'decision', 'candidates'):
            self.assertEqual(result['rows'][0][key], before['rows'][0][key])
        with self.assertRaises(ValueError):
            fusion.audit(snippets, a, a)

    def test_disputed_and_incomplete_predictions_are_unverified(self):
        snippets = [dict(lang='zh', text=f'你收集{i}枚金币后，关卡会自动解锁。') for i in (3, 4, 5)]
        forms = []
        for slot, panel in human_panels.panels(snippets).items():
            votes = ('N', '?', '') if slot == 'A' else ('N', 'N', 'N')
            rows = [dict(index=i, value=votes[j]) for i, j in enumerate(panel['order'])]
            forms.append(dict(panel['deck'], rows=rows))
        scores = fusion.audit(snippets, *forms)['scores']
        self.assertEqual((scores['total'], scores['unresolved']), (3, 2))
        self.assertEqual(scores['methods']['selected']['unverified'], 2)
        self.assertEqual(scores['methods']['selected']['predicted'], 1)

    def test_cli_from_external_directory(self):
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as path:
            report = Path(path) / 'desk.html'
            cmd = [sys.executable, '-B', str(root / 'research/scripts/relation_fusion.py'), '--input',
                   str(root / 'examples/id2-fusion.json'), '--html', str(report)]
            p = subprocess.run(cmd, cwd=path, capture_output=True, check=True)
            self.assertEqual(len(json.loads(p.stdout)['rows']), 10)
            original = report.read_bytes()
            self.assertNotIn(b'<script', original)
            self.assertNotEqual(subprocess.run(cmd, cwd=path, capture_output=True).returncode, 0)
            self.assertEqual(report.read_bytes(), original)
