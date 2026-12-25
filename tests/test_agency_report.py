"""Exercise the local player-action page with synthetic snippets only."""
from copy import deepcopy
import unittest

from research.scripts import agency_report, evidence_review


class AgencyReportTests(unittest.TestCase):
    def setUp(self):
        self.snippets = [
            dict(lang='zh', text='🐝你可推开门，守卫会举起灯，再拉动绳索。AppID=118227 <script> &'),
            dict(lang='zh', text='云散了。https://example.invalid/private'),
        ]
        self.best = dict(span=[3, 5], actor='player', actor_span=[1, 2], source='compound',
                         score=8, status='play', reasons=['actor_player', 'choice'], note='PRIVATE')
        self.other = dict(span=[10, 12], actor='other', actor_span=[7, 9], source='lexicon',
                          score=15, status='block', reasons=['actor_other', 'delegate'])
        self.unsure = dict(span=[15, 17], actor='unknown', actor_span=None, source='pos',
                           score=8, status='review', reasons=['unknown', 'weak', 'PRIVATE'])
        self.row = dict(index=0, selected=[3, 5], previous=[10, 12], reference='PRIVATE',
                        candidates=[self.unsure, self.other, self.best])
        self.report = dict(production_enabled=False, digest=evidence_review.deck(self.snippets)['digest'],
                           rows=[self.row, dict(index=1, selected=['N'], previous=['N'], candidates=[])],
                           extra='PRIVATE')

    def render(self):
        return agency_report.render(self.snippets, self.report)

    def test_masked_quotes_intervals_actors_reasons_and_original_order(self):
        before = deepcopy((self.snippets, self.report))
        page = self.render()
        self.assertEqual(before, (self.snippets, self.report))
        self.assertIn('ID2-3.30', page)
        self.assertIn('🐝<mark class="actor">你</mark>可<mark class="action">推开</mark>门', page)
        self.assertIn('原规则（含修订）</small><bdi>举起</bdi> <code>[10, 12)</code>', page)
        self.assertIn('3.30 本次首选</small><bdi>推开</bdi> <code>[3, 5)</code>', page)
        self.assertIn('玩家 · <bdi>你</bdi> <code>[1, 2)</code>', page)
        self.assertIn('其他主体 · <bdi>守卫</bdi> <code>[7, 9)</code>', page)
        self.assertIn('主体不明 · 未定位主体原文', page)
        self.assertIn('复合动词 · 得分 8', page)
        self.assertIn('得分不代表概率', page)
        self.assertIn('明确指向玩家、明示可操作', page)
        self.assertIn('由其他主体执行、委托他人执行', page)
        self.assertIn('主体不明、证据较弱、需核对原文', page)
        self.assertIn('未提取到动作候选', page)
        self.assertLess(page.index('candidate play chosen'), page.index('candidate block'))
        self.assertLess(page.index('candidate block'), page.index('candidate review'))
        self.assertIn("default-src 'none'", page)
        self.assertIn('&lt;script&gt; &amp;', page)
        for private in ('<script', ' src=', 'href="http', 'PRIVATE', '118227', 'example.invalid',
                        self.report['digest']):
            self.assertNotIn(private, page)

    def test_escape_all_slices_and_never_echo_unknown_reason_codes(self):
        self.best.update(span=[33, 41], actor_span=[42, 43], reasons=['<script>', 'PRIVATE'])
        self.row.update(previous=[42, 43], selected=[33, 41])
        self.other.update(actor='world', actor_span=[33, 41], reasons=['actor_world', 'automatic'])
        page = self.render()
        self.assertIn('<mark class="action">&lt;script&gt;</mark> <mark class="actor">&amp;</mark>', page)
        self.assertIn('<bdi>&amp;</bdi> <code>[42, 43)</code>', page)
        self.assertIn('世界或系统 · <bdi>&lt;script&gt;</bdi>', page)
        self.assertNotIn('PRIVATE', page)
        self.assertNotIn('<script', page)

    def test_difference_and_state_filters_count_sentences_not_candidates(self):
        self.unsure.update(actor='player', status='play', source='slot', reasons=['implied', 'instruction'])
        self.row.update(previous=['N'])
        page = self.render()
        self.assertIn('新增首选<strong>1', page)
        self.assertIn('首选未变<strong>1', page)
        self.assertIn('可操作<strong>1', page)
        self.assertIn('排除<strong>1', page)
        self.assertIn('多候选<strong>1', page)
        self.assertIn('无候选<strong>1', page)
        self.assertIn('可操作 · 备选', page)
        self.assertIn('可操作 2 · 排除 1', page)
        self.assertIn('隐含玩家、祈使或指令', page)
        self.assertIn('id="filter-review" disabled', page)
        self.assertIn('id="filter-all" checked', page)
        self.assertIn('body:has(#filter-block:checked) details:not(.block)', page)
        self.assertIn('id="row-1" class="added play block multi"', page)
        self.assertIn('id="row-2" class="same empty"', page)
        self.row.update(previous=[15, 17])
        self.assertIn('更换首选<strong>1', self.render())

    def test_old_pick_cannot_supply_support(self):
        self.row.update(previous=[3, 5])
        self.row['candidates'].remove(self.best)
        with self.assertRaises(ValueError):
            self.render()
        self.row['selected'] = ['N']
        page = self.render()
        self.assertIn('撤下首选<strong>1', page)
        self.assertIn('3.30 本次首选</small><small>未选出动作', page)
        self.assertNotIn('<mark', page.split('<blockquote>')[1].split('</blockquote>')[0])
        self.assertIn('candidate review', page)
        self.assertIn('candidate block', page)

    def test_highest_playable_score_then_earliest_start_then_end(self):
        for selected in (['N'], [3, 4], [10, 12], [15, 17]):
            self.row.update(selected=selected)
            with self.subTest(selected=selected), self.assertRaises(ValueError):
                self.render()
        self.unsure.update(actor='player', status='play', score=9)
        self.assertIn('<mark class="action">拉动</mark>', self.render())
        self.unsure.update(score=8)
        with self.assertRaises(ValueError):
            self.render()
        self.row.update(selected=[3, 5])
        self.row['candidates'].append(dict(self.best, span=[3, 4]))
        with self.assertRaises(ValueError):
            self.render()
        self.row.update(selected=[3, 4])
        self.assertIn('<mark class="action">推</mark>开门', self.render())

    def test_reject_wrong_batch_or_shape(self):
        for change in (lambda r: r.pop('production_enabled'), lambda r: r.update(production_enabled=0),
                       lambda r: r.update(production_enabled=True), lambda r: r.update(digest='wrong'),
                       lambda r: r['rows'].reverse(), lambda r: r['rows'].pop(),
                       lambda r: r['rows'][0].update(index=False), lambda r: r['rows'][1].update(index=0),
                       lambda r: r['rows'][0].update(lang='en'), lambda r: r['rows'][1].pop('previous'),
                       lambda r: r['rows'][1].update(candidates={}), lambda r: r['rows'][0].pop('selected')):
            report = deepcopy(self.report)
            change(report)
            with self.assertRaises(ValueError):
                agency_report.render(self.snippets, report)
        self.snippets[0]['text'] = self.snippets[0]['text'].replace('118227', '118228')
        with self.assertRaises(ValueError):
            self.render()
        self.snippets[1]['lang'] = 'en'
        self.report['digest'] = evidence_review.deck(self.snippets)['digest']
        with self.assertRaises(ValueError):
            self.render()

    def test_reject_bad_selection_and_hidden_evidence_in_all_roles(self):
        for value in ([20, 32], [41, 42], [-1, 1], [0, 44], [2, 2], [1, False], [1, 2.0], 'bad'):
            for field in ('selected', 'previous', 'span', 'actor_span'):
                report = deepcopy(self.report)
                row = report['rows'][0]
                target = row if field in ('selected', 'previous') else row['candidates'][0]
                target[field] = value
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    agency_report.render(self.snippets, report)
        self.row['previous'] = [0, 13]
        with self.assertRaises(ValueError):
            self.render()

    def test_validate_unselected_candidates_too(self):
        for change in (dict(actor_span=[9, 11]), dict(actor_span=[11, 12]), dict(span=[0, 13]),
                       dict(actor='villain'), dict(source=[]), dict(status={}), dict(actor=[]),
                       dict(source='unknown'), dict(status='maybe'), dict(score=True), dict(score=2.0),
                       dict(status='play'), dict(reasons=['unknown', {}]), dict(reasons='weak'),
                       dict(span=[3, 5]), dict(span=None), dict(span=['N'])):
            self.row['candidates'] = [self.best, dict(self.other, **change)]
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.render()
        for field in self.other:
            other = self.other.copy()
            other.pop(field)
            self.row['candidates'] = [self.best, other]
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.render()
