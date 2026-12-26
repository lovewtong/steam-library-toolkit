"""Synthetic inputs and votes only. These checks do not represent judgments by readers."""
import base64
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from research.scripts import edge_review as er, evidence_review, verb_review


def samples(n=6):
    return [dict(lang='zh', text=f'🧭拉开木门，拉开闸门，再跳下。{i} AppID=123456') for i in range(n)]


def sheet(panel, votes):
    return dict(panel['deck'], rows=[dict(index=j, **votes[i]) for j, i in enumerate(panel['order'])])


def vote(pick=None, edges=None):
    return dict(pick=pick, edges=edges)


class EdgeReview(unittest.TestCase):
    def test_chinese_only_and_strict_input(self):
        row = dict(lang='zh', text='🧭' * 360)
        self.assertEqual(er.compare([row])['rows'], [[vote(), vote()]])
        for bad in (None, [], row, ['句子'], [dict(row, text='')], [dict(row, lang='en')],
                    [dict(row, text='🧭' * 361)], [dict(row, score=1)], [dict(row, text='\udfff')],
                    [dict(row, text='[title] steam://app/1234')], [dict(row, text=' \n\u200b')]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                er.panels(bad)

    def test_separate_reproducible_masked_pages_and_csp(self):
        for n in (1, 2, 3, 8):
            source = samples(n)
            source[0]['text'] += '</script><script>alert(1)</script>__LIMIT__'
            slots = er.panels(source)
            self.assertEqual(slots, er.panels(source))
            self.assertNotEqual(slots['A']['deck']['digest'], slots['B']['deck']['digest'])
            if n > 1:
                self.assertNotEqual(slots['A']['order'], slots['B']['order'])
            for slot, panel in slots.items():
                order = panel['order']
                self.assertEqual(sorted(order), list(range(n)))
                if n > 2:
                    self.assertNotEqual(order, sorted(order))
                page = er.render(panel['deck'])
                data = json.loads(page.split('id="data">')[1].split('</script>')[0])
                self.assertEqual(data.keys(), {'study', 'digest', 'rows'})
                self.assertEqual(data['study'], f'{er.STUDY}-{slot}')
                self.assertNotEqual(data['study'], verb_review.panels(source)[slot]['deck']['study'])
                masked = evidence_review.deck(source)['rows']
                self.assertEqual(data['rows'], [masked[i] for i in order])
                for forbidden in ('AppID', '123456', 'innerHTML', 'localStorage', '</script><script>'):
                    self.assertNotIn(forbidden, page)
                self.assertIn("connect-src 'none'", page)
                self.assertIn("form-action 'none'", page)
                self.assertEqual(page.count('<script>'), 1)
                script = page.split('<script>')[1].split('</script>')[0]
                signature = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
                self.assertIn(f"script-src 'sha256-{signature}'", page)
                for kind in 'SADRPT':
                    self.assertIn(f'<option value="{kind}">', page)

    def test_restore_canonicalize_only_parallel_and_keep_blank_separate(self):
        source = samples()
        slots = er.panels(source)
        left = [vote([1, 3], [[6, 8, 'A', 1, 3], [12, 14, 'P', 6, 8]]),
                vote(['N'], []), vote(None, []), vote(['?'], ['?']), vote([1, 3]), vote()]
        right = [vote([1, 3], [[12, 14, 'P', 6, 8], [1, 3, 'A', 6, 8]]),
                 vote(['N'], []), vote(['N'], None), vote(['?'], ['?']), vote([1, 3], ['?']), vote()]
        a = sheet(slots['A'], left)
        b = sheet(slots['B'], right)
        original = deepcopy([a, b])
        result = er.compare(source, a, b)
        self.assertEqual([a, b], original)
        normalized = deepcopy(left)
        normalized[0]['edges'][0] = [1, 3, 'A', 6, 8]
        self.assertEqual(result['rows'], [[x, y] for x, y in zip(normalized, right, strict=True)])
        self.assertEqual(result['summary'], dict(total=6, both_decided=2, agreed=2))
        self.assertNotIn('木门', str(result))
        self.assertEqual(er.compare(source, b=b)['rows'], [[vote(), y] for y in right])
        self.assertEqual(er.compare(source, a)['rows'], [[x, vote()] for x in normalized])
        for kind in 'SDRPT':
            forward = vote([1, 3], [[1, 3, kind, 6, 8]])
            reverse = vote([1, 3], [[6, 8, kind, 1, 3]])
            pair = er.compare(source, sheet(slots['A'], [forward] * 6), sheet(slots['B'], [reverse] * 6))
            self.assertEqual(pair['rows'], [[forward, reverse]] * 6)
            self.assertEqual(pair['summary']['agreed'], 0)

    def test_strict_seat_batch_and_order(self):
        source = samples(3)
        a, b = [sheet(panel, [vote(), vote(['N'], []), vote(['?'])]) for panel in er.panels(source).values()]
        for bad in (b, dict(b, study=a['study']), dict(a, rows=a['rows'][::-1]), dict(a, rows=[]),
                    dict(a, rows=None), dict(a, extra=True), {}, False):
            with self.assertRaises(ValueError):
                er.compare(source, bad)
        with self.assertRaises(ValueError):
            er.compare(source, a, a)
        with self.assertRaises(ValueError):
            er.compare(source[::-1], a, b)
        source[0]['text'] = source[0]['text'].replace('123456', '654321')
        with self.assertRaises(ValueError):
            er.compare(source, a, b)

    def test_strict_code_points_and_visible_spans(self):
        source = [dict(lang='zh', text='🧭' * 12 + '喷 \u200b AppID=123456')]
        panel = er.panels(source)['A']
        good = vote([0, 12], [[0, 12, 'S', 12, 13]])
        a = sheet(panel, [good])
        self.assertEqual(er.compare(source, a)['rows'], [[good, vote()]])
        for span in ([], [True, 2], [0.0, 2], [0, 13], [5, 5], [3, 2], [-1, 1], [25, 35],
                     [13, 16], [16, 28], ['N', 2], 'N', '?', '喷', ['X'], {}, False):
            with self.subTest(span=span), self.assertRaises(ValueError):
                er.compare(source, sheet(panel, [vote(span)]))
            if isinstance(span, list):
                for edge in ([*span, 'S', 12, 13], [12, 13, 'S', *span]):
                    with self.assertRaises(ValueError):
                        er.compare(source, sheet(panel, [vote(edges=[edge])]))
        for row in ({}, dict(index=0), dict(index=False, **vote()), dict(index=0, extra=1, **vote())):
            with self.assertRaises(ValueError):
                er.compare(source, dict(a, rows=[row]))

    def test_invalid_overlap_duplicate_reverse_conflict_and_kind(self):
        source = samples(1)
        panel = er.panels(source)['A']
        edge = [1, 3, 'S', 6, 8]
        for bad in ('?', ['N'], {}, 0, False, [None], [edge, '?'], [edge, edge],
                    [edge, [6, 8, 'S', 1, 3]], [edge, [1, 3, 'D', 6, 8]], [edge, [6, 8, 'A', 1, 3]],
                    [[1, 3, 'P', 2, 4]], [[1, 3, 'T', 1, 3]], [[1, 3, 'D', 1, 2]], [[1, 3, 'T', 6]],
                    [[1, 3, 'X', 6, 8]], [[1, 3, 'SA', 6, 8]], [[1, 3, [], 6, 8]], [[1, 3, True, 6, 8]]):
            with self.subTest(edges=bad), self.assertRaises(ValueError):
                er.compare(source, sheet(panel, [vote(edges=bad)]))

    def test_cli_end_to_end_without_raw_text(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source, out = root/'材料.json', root/'盲评'
            snippets = samples()
            source.write_text(json.dumps(snippets), encoding='utf-8-sig')

            def run(*args):
                return subprocess.run([sys.executable, '-B', er.__file__, '--input', source, *args],
                                      capture_output=True)

            result = run('--html-dir', out)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, b'')
            self.assertEqual(sorted(p.name for p in out.iterdir()), ['A.html', 'B.html'])
            for slot, panel in er.panels(snippets).items():
                self.assertEqual((out/f'{slot}.html').read_bytes(), er.render(panel['deck']).encode())
                data = sheet(panel, [vote(['N'], [])] * 6)
                (root/slot).write_text(json.dumps(data), encoding='utf-8')
            result = run('--a', root/'A', '--b', root/'B')
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)['summary']['agreed'], 6)
            self.assertEqual(json.loads(run('--b', root/'B').stdout)['rows'][0], [vote(), vote(['N'], [])])
            (out/'A.html').write_text('KEEP', encoding='utf-8')
            self.assertNotEqual(run('--html-dir', out).returncode, 0)
            self.assertEqual((out/'A.html').read_text(encoding='utf-8'), 'KEEP')
            for raw in ('null', '{"study":"PRIVATE","study":"PRIVATE"}'):
                (root/'A').write_text(raw, encoding='utf-8')
                result = run('--a', root/'A')
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn(b'PRIVATE', result.stdout + result.stderr)


if __name__ == '__main__':
    unittest.main()
