"""Exercise the private event graph renderer with synthetic reports only."""
from copy import deepcopy
import unittest

from research.scripts import event_report, evidence_review


class EventReportTests(unittest.TestCase):
    def setUp(self):
        self.snippets = [
            dict(lang='zh', text='🐝为了震慑对手，你在城门用鼓槌擂响战鼓。AppID=1177044 <script>'),
            dict(lang='zh', text='我 & 你 https://example.invalid/private'),
        ]
        self.claim = ['G', [15, 17], [3, 5]]
        self.event = dict(verb=[15, 17], actor=[8, 9], object=[17, 19], tool=[13, 15],
                          place=[10, 12], note='PRIVATE')
        self.goal = dict(verb=[3, 5], actor=None, object=[5, 7], tool=None, place=None)
        self.edge = dict(source=0, target=1, kind='G', cue=[1, 3], status='allow', reasons=['clear'])
        self.row = dict(index=0, lang='zh', previous=['N'], selected=self.claim,
                        nodes=[self.event, self.goal], edges=[self.edge], reference='PRIVATE')
        self.report = dict(digest=evidence_review.deck(self.snippets)['digest'], production_enabled=False,
                           rows=[self.row, dict(index=1, lang='zh', previous=['N'], selected=['N'],
                                                nodes=[], edges=[])], extra='PRIVATE')

    def render(self):
        return event_report.render(self.snippets, self.report)

    def test_masked_text_roles_direction_and_local_only(self):
        initial = deepcopy((self.snippets, self.report))
        page = self.render()
        self.assertEqual(initial, (self.snippets, self.report))
        self.assertIn('新增首选<strong>1', page)
        self.assertIn('首选未变<strong>1', page)
        self.assertIn('未提取到候选关系', page)
        self.assertIn('3.27 旧首选', page)
        self.assertIn('3.28 独立事件首选', page)
        self.assertIn('🐝为了<mark class="end">震慑</mark>对手，你在城门用鼓槌<mark class="start">擂响</mark>', page)
        self.assertIn('擂响</mark> <code>[15, 17)</code> → 目的', page)
        self.assertIn('保留 · 事件首选', page)
        self.assertIn('线索　<bdi>为了</bdi> <code>[1, 3)</code>', page)
        chain = page.split('<div class="chain">')[1]
        self.assertLess(chain.index('擂响'), chain.index('→'))
        self.assertLess(chain.index('→'), chain.index('震慑'))
        for role, word in [('主体', '你'), ('工具', '鼓槌'), ('地点', '城门'), ('对象', '战鼓'), ('对象', '对手')]:
            self.assertIn(f'<dt>{role}</dt><dd><bdi>{word}</bdi>', chain)
        self.assertIn('<dt>主体</dt><dd><span class="unknown">未知', page)
        self.assertIn("default-src 'none'", page)
        self.assertIn('&lt;script&gt;', page)
        self.assertIn('我 &amp; 你', page)
        for value in ('<script', ' src=', 'href="http', 'PRIVATE', '1177044', 'example.invalid',
                      self.report['digest']):
            self.assertNotIn(value, page)

    def test_escape_all_quotes_after_masking(self):
        self.row['selected'] = ['N']
        self.edge.update(cue=[34, 42], status='uncertain', reasons=['<script>'])
        self.goal.update(verb=[34, 42], object=[19, 34])
        page = self.render()
        self.assertIn('<mark class="end">&lt;script&gt;</mark>', page)
        self.assertIn('线索　<bdi>&lt;script&gt;</bdi>', page)
        self.assertIn('需核对原文', page)
        self.assertNotIn('1177044', page)
        self.assertNotIn('<script', page)

    def test_multiple_edges_share_an_event_and_keep_withheld_reasons(self):
        self.row.update(previous=['R', [3, 5], [15, 17]])
        self.row['nodes'].append(dict(self.goal, verb=[17, 19], object=None))
        self.row['edges'].extend([
            dict(self.edge, kind='R', source=1, target=2, status='block', reasons=['negated']),
            dict(self.edge, source=2, status='uncertain', reasons=['weak_context', 'ambiguous_head', 'PRIVATE']),
        ])
        page = self.render()
        self.assertIn('更换首选<strong>1', page)
        self.assertIn('关系类型变化、方向相反', page)
        self.assertIn('结果<span>→</span>', page)
        self.assertEqual(page.count('事件 2</small>'), 3)
        self.assertIn('阻断</strong><span>行动或变化被否定', page)
        self.assertIn('待核</strong><span>缺少玩家动作证据、动词边界不明确、需核对原文', page)
        self.assertNotIn('PRIVATE', page)

    def test_reject_duplicate_relations_verbs_and_overlapping_roles(self):
        for extra in (self.edge.copy(), dict(self.edge, status='block', cue=[8, 9])):
            self.row['edges'] = [self.edge, extra]
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                self.render()
        self.row['edges'] = [self.edge]
        self.row['nodes'].append(dict(self.event, actor=None))
        with self.assertRaises(ValueError):
            self.render()
        self.row['nodes'].pop()
        self.row.update(selected=['N'], edges=[])
        for role in ('actor', 'object', 'tool', 'place'):
            for span in ([15, 17], [14, 16], [16, 18]):
                self.row['nodes'] = [dict(self.event, **{role: span})]
                with self.subTest(role=role, span=span), self.assertRaises(ValueError):
                    self.render()

    def test_old_pick_does_not_supply_support(self):
        self.row.update(previous=self.claim)
        self.assertIn('首选未变<strong>2', self.render())
        self.row['edges'].clear()
        with self.assertRaises(ValueError):
            self.render()
        self.row['selected'] = ['N']
        page = self.render()
        self.assertIn('撤下首选<strong>1', page)
        self.assertIn('未连接的事件', page)
        self.assertIn('鼓槌', page)

    def test_exact_allowed_edge_required(self):
        for change in (dict(status='block'), dict(status='uncertain'), dict(kind='R'), dict(source=1, target=0)):
            self.row['edges'] = [dict(self.edge, **change)]
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.render()
        self.row['edges'] = [self.edge]
        self.row['selected'] = ['G', [15, 16], [3, 5]]
        with self.assertRaises(ValueError):
            self.render()

    def test_reject_wrong_batch_or_invalid_rows(self):
        for change in (lambda data: data.pop('production_enabled'), lambda data: data.update(production_enabled=0),
                       lambda data: data.update(production_enabled=True), lambda data: data.update(digest='wrong'),
                       lambda data: data['rows'].reverse(), lambda data: data['rows'].pop(),
                       lambda data: data['rows'][0].update(index=False), lambda data: data['rows'][0].update(lang='en'),
                       lambda data: data['rows'][0].update(nodes={}), lambda data: data['rows'][1].pop('edges'),
                       lambda data: data['rows'][0].update(previous=['R', [1, 3], [2, 4]]),
                       lambda data: data['rows'][0].update(previous=['G', [20, 33], [3, 5]])):
            data = deepcopy(self.report)
            change(data)
            with self.assertRaises(ValueError):
                event_report.render(self.snippets, data)
        self.snippets[1]['lang'] = self.report['rows'][1]['lang'] = 'en'
        self.report['digest'] = evidence_review.deck(self.snippets)['digest']
        with self.assertRaises(ValueError):
            self.render()

    def test_validate_unselected_and_isolated_evidence(self):
        self.row['selected'] = ['N']
        for change in (dict(source=False), dict(target=2), dict(source=-1), dict(target=0), dict(kind=[]),
                       dict(status=[]), dict(status='pending'), dict(reasons='clear'), dict(reasons=[{}]),
                       dict(cue=[20, 33]), dict(cue=None), dict(cue=[0, True]), dict(cue=[1, 43])):
            self.row['edges'] = [dict(self.edge, **change)]
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.render()
        self.row['edges'] = []
        for key in ('actor', 'object', 'tool', 'place', 'verb'):
            for span in ([20, 33], [42, 43], [0, False], [-1, 2], [1, 1], 'invalid'):
                self.row['nodes'] = [dict(self.event, **{key: span})]
                with self.subTest(key=key, span=span), self.assertRaises(ValueError):
                    self.render()
            self.row['nodes'] = [dict(self.event)]
            self.row['nodes'][0].pop(key)
            with self.assertRaises(ValueError):
                self.render()
