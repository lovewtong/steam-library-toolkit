"""Synthetic, in-memory checks for the private predicate comparison."""
from copy import deepcopy
import unittest

from research.scripts import endpoint_report, evidence_review


class EndpointReportTests(unittest.TestCase):
    def setUp(self):
        self.snippets = [dict(lang='zh', text='🐝为了收集花蜜，你培育花朵。AppID=1177044 <script>'),
                         dict(lang='en', text='Feed & harvest. https://example.invalid/hidden')]
        self.claim = ['G', [9, 11], [3, 5]]
        self.candidate = dict(claim=self.claim, scope=[1, 13], status='allow', reasons=['clear'],
                              pattern='purpose', source_known=False, target_known=True, note='PRIVATE')
        self.row = dict(index=0, lang='zh', previous=['N'], selected=self.claim,
                        candidates=[self.candidate], reference='PRIVATE')
        self.report = dict(digest=evidence_review.deck(self.snippets)['digest'], rows=[
            self.row, dict(index=1, lang='en', previous=['N'], selected=['N'], candidates=[])])

    def render(self):
        return endpoint_report.render(self.snippets, self.report)

    def test_masking_semantic_direction_and_word_flags(self):
        saved = deepcopy((self.snippets, self.report))
        page = self.render()
        self.assertEqual(saved, (self.snippets, self.report))
        self.assertIn('新增首选<strong>1', page)
        self.assertIn('首选未变<strong>1', page)
        self.assertIn('无新候选', page)
        self.assertIn('保留 · 目的句 · 与合并后首选相同', page)
        self.assertIn('培育</mark> <code>[9, 11)</code> <span class="new">表外</span> → 目的', page)
        self.assertIn('收集</mark> <code>[3, 5)</code> 表内', page)
        self.assertIn('作用范围 [1, 13)', page)
        self.assertIn('为了<mark class="end">收集</mark>花蜜，你<mark class="start">培育</mark>花朵', page)
        self.assertIn('命中词表不代表判断正确', page)
        self.assertIn("default-src 'none'", page)
        self.assertIn('&lt;script&gt;', page)
        self.assertIn('Feed &amp; harvest', page)
        for forbidden in ('<script', ' src=', 'href="http', 'PRIVATE', '1177044', 'example.invalid', 'hidden'):
            self.assertNotIn(forbidden, page)

    def test_old_selection_can_stand_without_new_support(self):
        self.row.update(previous=self.claim, candidates=[])
        self.assertIn('首选未变<strong>2', self.render())
        self.row['candidates'] = [
            dict(self.candidate, status='block', pattern='means', reasons=['negated']),
            dict(self.candidate, status='uncertain', pattern='condition',
                 reasons=['weak_context', 'ambiguous', 'PRIVATE'])]
        page = self.render()
        self.assertIn('阻断 · 手段句</b>　行动或变化被否定', page)
        self.assertIn('待核 · 条件句</b>　缺少可靠的动作或变化线索、存在多个可能的解释、需核对原文', page)
        self.assertNotIn('PRIVATE', page)
        self.assertNotIn('与合并后首选相同', page)
        self.row.update(selected=['N'])
        self.assertIn('撤下首选<strong>1', self.render())

    def test_replacement_requires_exact_allowed_claim(self):
        self.row.update(previous=['R', [9, 11], [3, 5]])
        page = self.render()
        self.assertIn('更换首选<strong>1', page)
        self.assertIn('旧首选', page)
        self.assertIn('合并后首选', page)
        for claim in (['G', [3, 5], [9, 11]], ['G', [9, 12], [3, 5]]):
            self.row.update(selected=claim)
            with self.assertRaises(ValueError):
                self.render()

    def test_scope_and_endpoint_escape_markup_after_masking(self):
        row = self.report['rows'][1]
        claim = ['R', [0, 4], [7, 14]]
        row.update(selected=claim, candidates=[dict(self.candidate, pattern='effect', claim=claim,
                                                    scope=[0, len(self.snippets[1]['text'])],
                                                    source_known=True, target_known=False)])
        page = self.render()
        self.assertIn('保留 · 结果句', page)
        self.assertIn('<mark class="start">Feed</mark> &amp; <mark class="end">harvest</mark>', page)
        self.assertIn('harvest</mark> <code>[7, 14)</code> <span class="new">表外</span>', page)
        self.assertNotIn('example.invalid', page)

    def test_reject_mismatched_batch_order_language_and_counts(self):
        for change in (lambda data: data.pop('digest'), lambda data: data.update(digest='wrong'),
                       lambda data: data['rows'].pop(), lambda data: data['rows'].reverse(),
                       lambda data: data['rows'][0].update(index=False),
                       lambda data: data['rows'][0].update(lang='en')):
            data = deepcopy(self.report)
            change(data)
            with self.assertRaises(ValueError):
                endpoint_report.render(self.snippets, data)

    def test_reject_invalid_or_invisible_ranges_even_if_not_selected(self):
        for edge in (['R', [True, 2], [3, 4]], ['R', [9, 11], [10, 13]], ['G', [9, 11], [20, 27]],
                     ['G', [9, 11], [2, 80]], ['?']):
            for field in ('previous', 'selected', 'claim'):
                data = deepcopy(self.report)
                row = data['rows'][0]
                if field == 'claim':
                    row['selected'] = ['N']
                    row['candidates'][0].update(claim=edge, scope=[0, 36])
                else:
                    row[field] = edge
                with self.subTest(edge=edge, field=field), self.assertRaises(ValueError):
                    endpoint_report.render(self.snippets, data)

    def test_reject_unsupported_selection_and_malformed_evidence(self):
        for change in (dict(status='block'), dict(status='uncertain'), dict(pattern='<script>'),
                       dict(status='unknown'), dict(reasons='clear'), dict(source_known=1),
                       dict(target_known=None), dict(scope=[4, 13]), dict(scope=[1, 10]),
                       dict(scope=[True, 13]), dict(scope=[0, 37]), dict(claim=['N'])):
            self.row['candidates'] = [dict(self.candidate, **change)]
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.render()
