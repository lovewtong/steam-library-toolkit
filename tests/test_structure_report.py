"""Test the offline event viewer with synthetic, position-sensitive snippets."""
from copy import deepcopy
import unittest

from research.scripts import evidence_review, structure_report


class StructureReportTests(unittest.TestCase):
    def setUp(self):
        self.snippets = [
            dict(lang='zh', text='🐝你用钥匙打开门，再命令守卫拉动绳索，灯就自动亮起。AppID=118227 <script> &'),
            dict(lang='zh', text='云散了。https://example.invalid/private'),
        ]
        self.first = dict(span=[5, 7], actor='player', actor_span=[1, 2], object_span=[7, 8],
                          tool_span=[3, 5], control='direct', status='play', reasons=['actor_player', 'tool'])
        self.next = dict(self.first, span=[10, 12], object_span=[12, 14], tool_span=None, reasons=['sequence'])
        self.other = dict(span=[14, 16], actor='other', actor_span=[12, 14], object_span=[16, 18],
                          tool_span=None, control='delegated', status='block', reasons=['actor_other', 'delegate'])
        self.lamp = dict(span=[23, 25], actor='world', actor_span=[19, 20], object_span=None,
                         tool_span=None, control='automatic', status='block', reasons=['automatic'])
        self.row = dict(index=0, previous=[10, 12], selected=[5, 7], accepted=False,
                        events=[self.first, self.next, self.other, self.lamp],
                        links=[dict(left=0, right=1, kind='sequence', cue=[9, 10]),
                               dict(left=1, right=2, kind='delegate', cue=[10, 12]),
                               dict(left=2, right=3, kind='trigger', cue=[20, 21])])
        self.empty = dict(index=1, selected=['N'], previous=['N'], events=[], links=[], accepted=False)
        self.report = dict(digest=evidence_review.deck(self.snippets)['digest'], production_enabled=False,
                           rows=[self.row, self.empty])

    def render(self):
        return structure_report.render(self.snippets, self.report)

    def test_masked_text_event_roles_reasons_and_relation_indices(self):
        before = deepcopy((self.snippets, self.report))
        page = self.render()
        self.assertEqual(before, (self.snippets, self.report))
        for fragment in ('ID2-3.31', '🐝<mark class="actor">你</mark>用钥匙<mark class="action">打开</mark>门',
                         '3.30 首选</small><bdi>命令</bdi> <code>[10, 12)</code>',
                         '3.31 建议动作</small><bdi>打开</bdi> <code>[5, 7)</code>',
                         '主体</dt><dd>玩家 · <bdi>你</bdi> <code>[1, 2)</code>',
                         '对象</dt><dd><bdi>门</bdi> <code>[7, 8)</code>',
                         '工具</dt><dd><bdi>钥匙</bdi> <code>[3, 5)</code>',
                         '工具</dt><dd><small>未定位', '明确指向玩家、使用工具', '可操作 · 备选',
                         '由其他主体执行、委托他人执行', '世界或系统 · <bdi>灯</bdi>', '自动发生',
                         '事件 2　<bdi>命令</bdi> <code>[10, 12)</code></span><strong>→ 委托 →</strong>'
                         '<span>事件 3　<bdi>拉动</bdi> <code>[14, 16)</code>',
                         '连接词</small><bdi>命令</bdi> <code>[10, 12)</code>', '未提取到事件'):
            self.assertIn(fragment, page)

    def test_no_executable_html_external_content_or_unrelated_report_fields(self):
        self.first.update(span=[39, 47], tool_span=[48, 49],
                          reasons=['new_code', '<script>', 'https://example.invalid/private'], note='SECRET')
        self.row.update(selected=[39, 47], previous=[48, 49], original='SECRET')
        self.row['links'][0].update(cue=[39, 47], extra='SECRET')
        self.report.update(unknown='SECRET')
        page = self.render()
        for fragment in ("default-src 'none'", 'new_code', '&lt;script&gt;', '&amp;',
                         '连接词</small><bdi>&lt;script&gt;</bdi>', '工具</dt><dd><bdi>&amp;</bdi>'):
            self.assertIn(fragment, page)
        for leak in ('<script', ' src=', 'href="http', 'SECRET', '118227', 'example.invalid', self.report['digest']):
            self.assertNotIn(leak, page)

    def test_parallel_does_not_imply_order_and_cues_may_overlap_evidence(self):
        self.snippets[0]['text'] = self.snippets[0]['text'].replace('再命令', '并命令')
        self.report['digest'] = evidence_review.deck(self.snippets)['digest']
        self.next.update(reasons=['parallel'])
        self.row['links'][0].update(kind='parallel')
        page = self.render()
        self.assertIn('↔ 并列 ↔', page)
        self.assertIn('并列动作', page)
        self.assertNotIn('→ 先后顺序 →', page)
        self.assertIn('连接词</small><bdi>并</bdi> <code>[9, 10)</code>', page)
        for kind, label in (('resource', '资源'), ('purpose', '目的')):
            self.row['links'][0].update(kind=kind, cue=[3, 5])
            page = self.render()
            self.assertIn(f'→ {label} →', page)
            self.assertIn('连接词</small><bdi>钥匙</bdi> <code>[3, 5)</code>', page)

    def test_filters_count_rows_and_separate_calibration_from_event_status(self):
        page = self.render()
        for fragment in ('整句待核<strong>2', '待核 · 未确认通过校准', '待核 · 无建议动作', '可操作 · 建议动作',
                         'id="filter-accepted" disabled', 'id="filter-uncertain" disabled', 'id="filter-all" checked',
                         '多动作<strong>1', '有关系<strong>1', '有委托<strong>1', '有自动行为<strong>1',
                         '首选变化<strong>1', '无事件<strong>1', '4 个事件 · 3 条关系',
                         'body:has(#filter-linked:checked) details:not(.linked)', 'id="row-1"', 'id="row-2"'):
            self.assertIn(fragment, page)
        self.row.update(accepted=True, previous=['N'])
        self.next.update(control='uncertain', status='review', actor='unknown', actor_span=None)
        page = self.render()
        for fragment in ('通过校准<strong>1', '整句待核<strong>1', '有待核事件<strong>1',
                         '新增首选', '主体不明 · <small>未定位', 'class="decision">通过校准可用'):
            self.assertIn(fragment, page)

    def test_must_select_first_direct_player_action_even_when_unaccepted(self):
        for selected in (['N'], [5, 6], [10, 12], [14, 16]):
            self.row.update(selected=selected)
            with self.subTest(selected=selected), self.assertRaises(ValueError):
                self.render()
        self.row.update(selected=[10, 12])
        self.first.update(status='block', control='excluded')
        self.assertIn('<mark class="action">命令</mark>', self.render())
        self.next.update(status='block', control='objective')
        with self.assertRaises(ValueError):
            self.render()
        self.row.update(selected=['N'])
        self.assertIn('撤下首选', self.render())
        self.row.update(accepted=True)
        with self.assertRaises(ValueError):
            self.render()

    def test_reject_wrong_batch_row_order_flags_and_language(self):
        for change in (lambda r: r.pop('production_enabled'), lambda r: r.update(production_enabled=0),
                       lambda r: r.update(production_enabled=True), lambda r: r.update(digest='wrong'),
                       lambda r: r['rows'].reverse(), lambda r: r['rows'].pop(),
                       lambda r: r['rows'][0].update(index=False), lambda r: r['rows'][1].update(index=0),
                       lambda r: r['rows'][1].update(lang='en'), lambda r: r['rows'][1].pop('previous'),
                       lambda r: r['rows'][0].update(events={}), lambda r: r['rows'][0].pop('links'),
                       lambda r: r['rows'][0].update(accepted=0), lambda r: r['rows'][1].pop('selected')):
            report = deepcopy(self.report)
            change(report)
            with self.assertRaises(ValueError):
                structure_report.render(self.snippets, report)
        self.snippets[0]['text'] = self.snippets[0]['text'].replace('118227', '118228')
        with self.assertRaises(ValueError):
            self.render()
        self.snippets[1]['lang'] = 'en'
        self.report['digest'] = evidence_review.deck(self.snippets)['digest']
        with self.assertRaises(ValueError):
            self.render()

    def test_validate_every_span_including_hidden_and_unselected_evidence(self):
        for bad in ([26, 38], [47, 48], [-1, 1], [0, 50], [1, 1], [False, 2], [1, 2.0], 'bad'):
            for key in ('previous', 'selected', 'span', 'actor_span', 'object_span', 'tool_span', 'cue'):
                report = deepcopy(self.report)
                row = report['rows'][0]
                target = row if key in ('previous', 'selected') else row['events'][2]
                if key == 'cue':
                    target = row['links'][0]
                target[key] = bad
                with self.subTest(key=key, bad=bad), self.assertRaises(ValueError):
                    structure_report.render(self.snippets, report)

    def test_reject_bad_event_and_link_fields(self):
        for change in (dict(actor=[]), dict(actor='world'), dict(control='delegated'), dict(control='invalid'),
                       dict(status={}), dict(status='invalid'), dict(reasons='invalid'), dict(reasons=['x', {}]),
                       dict(span=[5, 7]), dict(span=[0, 13]), dict(actor_span=[9, 11]), dict(object_span=[10, 12]),
                       dict(tool_span=[11, 12])):
            self.row['events'][1] = dict(self.next, **change)
            with self.subTest(event=change), self.assertRaises(ValueError):
                self.render()
        self.row['events'][1] = self.next
        link = self.row['links'][0]
        for change in (dict(left=True), dict(left=-1), dict(right=4), dict(right=1.0), dict(right=0),
                       dict(kind='other'), dict(kind=[]), dict(cue=None)):
            self.row['links'][0] = dict(link, **change)
            with self.subTest(link=change), self.assertRaises(ValueError):
                self.render()
        self.row['links'][0] = link
        for target in (self.next, link):
            for key in list(target):
                original = target.pop(key)
                with self.subTest(missing=key), self.assertRaises(ValueError):
                    self.render()
                target[key] = original
