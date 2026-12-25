"""Synthetic snippets exercise masking, direction, scopes and review-only display."""
from copy import deepcopy
import unittest

from research.scripts import evidence_review, fusion_report


class FusionReportTests(unittest.TestCase):
    def setUp(self):
        self.snippets = [dict(lang='zh', text='🐳为了穿越浅滩，你制造木筏。AppID=994431 <script>'),
                         dict(lang='en', text='You explore the shore. https://example.invalid/secret')]
        claim = ['G', [9, 11], [3, 5]]
        candidate = dict(claim=claim, methods=['expanded', 'local_frames', 'expanded'],
                         scope=[1, 13], status='allow', reasons=['clear'])
        self.report = dict(digest=evidence_review.deck(self.snippets)['digest'], rows=[
            dict(index=0, lang='zh', decision='inspect', selected=claim,
                 candidates=[candidate], note='PRIVATE'),
            dict(index=1, lang='en', decision='none', selected=['N'], candidates=[], reference=None),
        ])

    def test_masking_direction_and_no_implicit_reference(self):
        saved = deepcopy((self.snippets, self.report))
        html = fusion_report.render(self.snippets, self.report)
        self.assertEqual(saved, (self.snippets, self.report))
        self.assertIn('制造 <code>[9, 11)</code> → 目的　穿越 <code>[3, 5)</code>', html)
        self.assertIn('作用范围 [1, 13)', html)
        self.assertIn('保留 · 复核首选', html)
        self.assertIn('原词表加句式 / 局部 · 固定结构', html)
        self.assertEqual(html.count('原词表加句式'), 1)
        self.assertIn("default-src 'none'", html)
        self.assertIn('&lt;script&gt;', html)
        for value in ('PRIVATE', '<script>', '994431', 'example.invalid', 'secret', '两份答卷'):
            self.assertNotIn(value, html)

    def test_conflict_is_not_promoted_and_opaque_metadata_stays_hidden(self):
        row = self.report['rows'][0]
        original = row['candidates'][0]
        row.update(decision='compare', selected=['N'], reference='N')
        row['candidates'].append(dict(original, claim=['R', [9, 11], [3, 5]], methods=['local_PRIVATE'],
                                      reasons=['PRIVATE']))
        html = fusion_report.render(self.snippets, self.report)
        self.assertNotIn('PRIVATE', html)
        self.assertNotIn('复核首选', html)
        self.assertIn('暂不选出首条关系', html)
        self.assertIn('两份答卷一致 · 无明确关系', html)
        self.assertEqual(html.count('保留 · 未选项'), 2)
        row.update(decision='withheld')
        original.update(status='block', reasons=['negated'])
        row['candidates'][1].update(status='uncertain', reasons=['modal'])
        html = fusion_report.render(self.snippets, self.report)
        self.assertIn('排除 · 未选项</b>　行动或变化被否定', html)
        self.assertIn('待核 · 未选项</b>　可能性或设想', html)

    def test_reject_mismatched_or_misleading_evidence(self):
        for change in (lambda data: data.update(digest='changed'), lambda data: data.pop('digest'),
                       lambda data: data['rows'].pop(),
                       lambda data: data['rows'][0].update(index=1),
                       lambda data: data['rows'][0]['candidates'][0].update(status='block'),
                       lambda data: data['rows'][0]['candidates'][0].update(scope=[4, 10])):
            data = deepcopy(self.report)
            change(data)
            with self.assertRaises(ValueError):
                fusion_report.render(self.snippets, data)
