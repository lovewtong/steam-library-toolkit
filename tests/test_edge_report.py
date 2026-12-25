"""Offline report checks use artificial strings and votes only."""
from copy import deepcopy
from html import escape
import unittest

from research.scripts import edge_report, evidence_review


SAMPLE = dict(lang='zh', text='🧭拉开木门，拉开闸门，再跳下。')
FIRST = [1, 3, 'S', 6, 8]
OTHER = [6, 8, 'A', 12, 14]


def vote(*edges):
    return dict(pick=[1, 3], edges=list(edges))


def record(a, b, candidate):
    methods = dict.fromkeys(['basic', 'syntax', 'graph', 'chains'], vote())
    methods['chains'] = candidate
    return dict(votes=[a, b], predictions=methods)


class EdgeReport(unittest.TestCase):
    def test_symmetric_only_and_separate_picks(self):
        row = record(vote(FIRST, OTHER), dict(pick=['N'], edges=[[12, 14, 'A', 6, 8], FIRST]),
                     vote([6, 8, 'S', 1, 3], OTHER))
        before = deepcopy(row)
        page = edge_report.render([SAMPLE], [row])
        self.assertEqual(row, before)
        self.assertIn('class="extra hit miss positive"', page)
        candidate = page.split('class="candidate">')[1].split('<footer')[0]
        for tag in ('命中', '漏提', '多提', 'A · 并列 —', 'S · 先后 →', '[1,3)', '[6,8)', '[12,14)', '跳下'):
            self.assertIn(tag, candidate)
        self.assertIn('分歧', page.split('<footer')[1])
        self.assertIn('无首选', page)
        row['predictions']['pairs_jieba'] = vote(FIRST, OTHER)
        page = edge_report.render([SAMPLE], [row], method='pairs_jieba')
        self.assertIn('候选 · pairs_jieba', page)
        self.assertIn('class="hit positive"', page)
        self.assertIn('候选漏提 · 0', page)

    def test_pending_does_not_score_shared_subset_or_empty(self):
        missing = dict(pick=None, edges=None)
        rows = [record(vote(FIRST), vote(FIRST, OTHER), vote(FIRST)),
                record(vote(), missing, vote(FIRST)),
                record(missing, missing, vote(FIRST)),
                record(vote(), dict(pick=[1, 3], edges=['?']), vote(FIRST)),
                record(vote(), vote(), vote(FIRST))]
        page = edge_report.render([SAMPLE] * len(rows), rows)
        for label in ('分歧', '一方未读', '双方未读', '存疑', '关系未决 · 4', '参考无关系 · 1', '候选多提 · 1'):
            self.assertIn(label, page)
        self.assertEqual(page.count('<article class="pending"'), 4)
        self.assertNotIn('命中', page)
        self.assertEqual(page.count('class="extra-tag"'), 1)
        self.assertIn('双方一致', page.split('<footer')[1].split('</footer>')[0])

    def test_masked_text_escaped_in_every_position_and_no_script(self):
        source = [dict(lang='zh', text='🧭<img> & </style><script> AppID=123456 steam://app/98765 走')]
        row = record(vote(FIRST), vote(FIRST), vote())
        row['metadata'] = 'PRIVATE'
        method = '<script>alert(2)</script>'
        row['predictions'][method] = dict(pick=[26, 38], edges=[[1, 6, 'S', 26, 38]])
        page = edge_report.render(source, [row], method)
        self.assertIn(escape(evidence_review.deck(source)['rows'][0]['text']), page)
        self.assertIn(escape(method), page)
        for forbidden in ('<script', '<img', 'AppID', '123456', '98765', 'PRIVATE', 'steam://'):
            self.assertNotIn(forbidden, page)
        for rule in ("default-src 'none'", "script-src 'none'", "connect-src 'none'", "form-action 'none'"):
            self.assertIn(rule, page)

    def test_css_filters_and_small_screen(self):
        source = [dict(lang='zh', text='跳' + 'v' * 359)]
        page = edge_report.render(source, [record(vote(FIRST), vote(FIRST), vote())])
        for key in ['miss', 'extra', 'pending', 'positive', 'negative']:
            self.assertIn(f'#{key}:checked~section>article:not(.{key})', page)
            self.assertIn(f'label for="{key}"', page)
        for item in ('width=device-width', 'overflow-wrap:anywhere', '@media(max-width:820px)',
                     '.grid{grid-template-columns:minmax(0,1fr)}'):
            self.assertIn(item, page)

    def test_reject_bad_inputs_even_unused_predictions(self):
        row = record(vote(), vote(), vote())
        for bad in ([], None, [row, row], [dict(row, votes=[vote()])], [dict(row, predictions={})],
                    [dict(row, votes=[vote(), vote([1, 3, 'X', 4, 5])])],
                    [dict(row, predictions=dict(row['predictions'], extra=dict(pick=None, edges=[])))],
                    [dict(row, predictions=dict(row['predictions'], graph=vote([1, 3, 'P', 4, 99])))]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                edge_report.render([SAMPLE], bad)
        with self.assertRaises(ValueError):
            edge_report.render([dict(SAMPLE, lang='en')], [row])
        with self.assertRaises(ValueError):
            edge_report.render([SAMPLE], [row], 'missing')
