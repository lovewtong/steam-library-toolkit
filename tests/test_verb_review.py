"""All votes and prompts here are synthetic, never observations of human review."""
import base64
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from research.scripts import evidence_review, verb_review as vr


def samples(n=8):
    return [dict(lang='zh', text=f'🧭拉开木门，拉开闸门。{i} AppID=123456') for i in range(n)]


def answer(panel, votes):
    return dict(panel['deck'], rows=[dict(index=j, vote=votes[i]) for j, i in enumerate(panel['order'])])


class VerbReview(unittest.TestCase):
    def test_validate_chinese_only_and_original_length(self):
        row = dict(lang='zh', text='🧭' * 360)
        self.assertEqual(vr.compare([row])['rows'], [[None, None]])
        for bad in (None, [], row, ['句子'], [dict(row, text='')], [dict(row, lang='en')],
                    [dict(row, text='🧭' * 361)], [dict(row, score=1)], [dict(row, text='\udfff')],
                    [dict(row, text='[title] steam://app/1234')], [dict(row, text=' \n\u200b')]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                vr.panels(bad)

    def test_separate_reproducible_masked_pages_and_csp(self):
        for n in (1, 2, 3, 8):
            source = samples(n)
            source[0]['text'] += '</script><script>alert(1)</script>__LIMIT__'
            slots = vr.panels(source)
            self.assertEqual(slots, vr.panels(source))
            self.assertNotEqual(slots['A']['deck']['digest'], slots['B']['deck']['digest'])
            if n > 1:
                self.assertNotEqual(slots['A']['order'], slots['B']['order'])
            for slot, panel in slots.items():
                order = panel['order']
                self.assertEqual(sorted(order), list(range(n)))
                if n > 2:
                    self.assertNotEqual(order, sorted(order))
                page = vr.render(panel['deck'])
                data = json.loads(page.split('id="data">')[1].split('</script>')[0])
                self.assertEqual(data.keys(), {'study', 'digest', 'rows'})
                self.assertEqual(data['study'], f'{vr.STUDY}-{slot}')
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

    def test_agreement_only_for_exact_boundaries_or_two_negatives(self):
        source = samples()
        slots = vr.panels(source)
        left = [[1, 3], ['N'], [1, 3], [1, 3], ['?'], None, ['N'], ['?']]
        right = [[1, 3], ['N'], [1, 2], [6, 8], ['?'], None, [1, 3], None]
        a, b = answer(slots['A'], left), answer(slots['B'], right)
        original = deepcopy([a, b])
        result = vr.compare(source, a, b)
        self.assertEqual([a, b], original)
        self.assertEqual(result['rows'], [[x, y] for x, y in zip(left, right, strict=True)])
        self.assertEqual(result['summary'], dict(total=8, agreed=2, missing=1, single=1, uncertain=1,
                                                  type_disagreement=1, span_disagreement=2, question_marks=3))
        self.assertNotIn('木门', str(result))
        self.assertEqual(vr.compare(source, b=b)['rows'], [[None, y] for y in right])
        self.assertEqual(vr.compare(source, a)['summary']['agreed'], 0)
        self.assertEqual(vr.compare(source)['summary']['missing'], len(source))

    def test_bind_seat_order_and_masked_input(self):
        source = samples(3)
        slots = vr.panels(source)
        a, b = [answer(slot, [['N'], None, ['?']]) for slot in slots.values()]
        for bad in (b, dict(b, study=a['study']), dict(a, rows=a['rows'][::-1]), dict(a, rows=[]),
                    dict(a, rows=None), dict(a, extra=True), {}, False):
            with self.assertRaises(ValueError):
                vr.compare(source, bad)
        with self.assertRaises(ValueError):
            vr.compare(source, a, a)
        with self.assertRaises(ValueError):
            vr.compare(source[::-1], a, b)
        source[0]['text'] = source[0]['text'].replace('123456', '654321')
        with self.assertRaises(ValueError):
            vr.compare(source, a, b)

    def test_strict_code_points_and_visible_spans(self):
        source = [dict(lang='zh', text='🧭' * 12 + '喷 \u200b AppID=123456')]
        a = answer(vr.panels(source)['A'], [[0, 12]])
        self.assertEqual(vr.compare(source, a)['rows'], [[[0, 12], None]])
        for vote in ([], [True, 2], [0.0, 2], [0, 13], [5, 5], [3, 2], [-1, 1], [25, 35],
                     [13, 16], [16, 28], ['N', 2], 'N', '?', '喷', ['X'], {}, False):
            with self.subTest(vote=vote), self.assertRaises(ValueError):
                vr.compare(source, dict(a, rows=[dict(index=0, vote=vote)]))
        for row in ({}, dict(index=0), dict(index=False, vote=None), dict(index=0, vote=None, score=1)):
            with self.assertRaises(ValueError):
                vr.compare(source, dict(a, rows=[row]))

    def test_direct_cli_and_exclusive_directory(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source, out = root/'材料.json', root/'盲评'
            source.write_text(json.dumps(samples()), encoding='utf-8-sig')

            def run(path):
                return subprocess.run([sys.executable, '-B', vr.__file__, '--input', source, '--html-dir', path],
                                      capture_output=True)

            result = run(out)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, b'')
            self.assertEqual(sorted(p.name for p in out.iterdir()), ['A.html', 'B.html'])
            for slot, panel in vr.panels(samples()).items():
                self.assertEqual((out/f'{slot}.html').read_bytes(), vr.render(panel['deck']).encode())
            (out/'A.html').write_text('KEEP', encoding='utf-8')
            self.assertNotEqual(run(out).returncode, 0)
            self.assertEqual((out/'A.html').read_text(encoding='utf-8'), 'KEEP')
            source.write_text('[{"lang":"zh","text":"PRIVATE","text":"PRIVATE"}]', encoding='utf-8')
            result = run(root/'invalid')
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn(b'PRIVATE', result.stdout + result.stderr)
            self.assertFalse((root/'invalid').exists())


if __name__ == '__main__':
    unittest.main()
