"""Synthetic checks for anonymous purpose/result annotation and validation."""

import base64
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from research.scripts import evidence_review as review


def sample():
    return [dict(lang='zh', text='🧭找路，找路以回家。'),
            dict(lang='en', text='We sailed, so the convoy arrived.'),
            dict(lang='zh', text='海边，林间。'), dict(lang='en', text='Wait.'),
            dict(lang='zh', text='安静。')]


def sheet():
    return dict(review.deck(sample()), rows=[
        dict(index=0, value='G', source=[4, 6], target=[7, 9], note='PRIVATE'),
        dict(index=1, value='R', source=[3, 9], target=[25, 32]),
        dict(index=2, value='N', source=None, target=None, note=''),
        dict(index=3, value='?'), dict(index=4, value='')])


class EvidenceReview(unittest.TestCase):
    def test_codepoint_offsets_and_exclusions(self):
        answers = sheet()
        snapshot = deepcopy(answers)
        result = review.corrections(sample(), answers)
        self.assertEqual(answers, snapshot)
        self.assertEqual((result['total'], result['blank'], result['undecided']), (5, 1, 1))
        self.assertEqual(result['corrections'], [
            dict(index=0, value='G', source=[4, 6], target=[7, 9]),
            dict(index=1, value='R', source=[3, 9], target=[25, 32]),
            dict(index=2, value='N', source=None, target=None)])
        for item, expected in zip(result['corrections'][:2], [('找路', '回家'), ('sailed', 'arrived')], strict=True):
            text = sample()[item['index']]['text']
            self.assertEqual(tuple(text[slice(*item[k])] for k in ('source', 'target')), expected)
        answers['rows'][0].update(source=[0, 1], target=[1, 3], note='🌊' * 240)
        review.validate(review.deck(sample()), answers)

    def test_target_can_precede_means_without_swapping_their_roles(self):
        snippets = [dict(lang='en', text='Win battles by upgrading weapons.')]
        row = dict(index=0, value='G', source=[15, 32], target=[0, 11])
        answers = dict(review.deck(snippets), rows=[row])
        self.assertEqual(review.corrections(snippets, answers)['corrections'], [row])
        self.assertEqual(snippets[0]['text'][slice(*row['source'])], 'upgrading weapons')
        self.assertEqual(snippets[0]['text'][slice(*row['target'])], 'Win battles')
        for invalid in ([0, 16], [15, 32], [16, 17], [0, 33]):
            with self.assertRaises(ValueError):
                review.corrections(snippets, dict(answers, rows=[dict(row, target=invalid)]))

    def test_strict_single_language_and_length(self):
        row = dict(lang='zh', text='🧭' * 360)
        self.assertEqual(review.deck([row])['rows'], [row])
        for value in (None, [], row, ['x'], [dict(row, appid=42)], [dict(row, verdict='G')],
                      [dict(row, lang='EN')], [dict(row, lang=[])], [dict(text='x')],
                      [dict(row, text='🧭' * 361)], [dict(row, text='\u200b\n\t')],
                      [dict(row, text='[title] AppId=1234')], [dict(row, text=False)], [dict(row, text='\udfff')]):
            with self.subTest(value=value), self.assertRaises(ValueError):
                review.deck(value)

    def test_digest_covers_order_language_and_hidden_text(self):
        data = sample()
        data[0]['text'] += ' ＡｐｐＩＤ＝１２３４５６ https://example.invalid'
        masked = review.deck(data)
        self.assertEqual(masked['rows'][0].keys(), {'lang', 'text'})
        self.assertEqual(masked['rows'][0]['text'].rstrip(), sample()[0]['text'])
        self.assertEqual(len(masked['rows'][0]['text']), len(data[0]['text']))
        answers = dict(sheet(), digest=masked['digest'])
        review.corrections(data, answers)
        for alternative in (data[::-1], [dict(data[0], lang='en'), *data[1:]],
                            [dict(data[0], text=data[0]['text'].replace('６', '７')), *data[1:]]):
            with self.assertRaises(ValueError):
                review.corrections(alternative, answers)

    def test_incomplete_malformed_and_wrong_batch(self):
        answers = sheet()
        rows = answers['rows']
        for bad in (None, {}, dict(answers, extra=0), dict(answers, study='other'), dict(answers, digest=''),
                    dict(answers, rows=rows[:-1]), dict(answers, rows=rows[::-1]), dict(answers, rows=None)):
            with self.assertRaises(ValueError):
                review.corrections(sample(), bad)
        for change in (dict(index=False), dict(index=0.0), dict(value=[]), dict(value='C'), dict(extra=0),
                       dict(value='N'), dict(value='?'), dict(value=''), dict(note=0), dict(note='\udfff'),
                       dict(note='🧭' * 241), dict(source=None), dict(target=None), dict(source=[0]),
                       dict(source=[False, 2]), dict(source=[1.0, 2]), dict(target=[7, 11]),
                       dict(source=[-1, 2]), dict(target=[7, 7]), dict(source=[4, 3]),
                       dict(target=[5, 8]), dict(target=[2, 5]), dict(target='回家')):
            changed = deepcopy(answers)
            changed['rows'][0].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                review.corrections(sample(), changed)
        answers['rows'][1]['source'] = [2, 3]  # space
        with self.assertRaises(ValueError):
            review.corrections(sample(), answers)

    def test_static_page_contains_only_inert_data(self):
        fragment = '</script><script>alert(9)</script><img src=x onerror="oops">__SCRIPT_HASH__'
        data = review.deck([dict(lang='en', text=fragment)])
        page = review.render(data)
        self.assertNotIn(fragment, page)
        self.assertNotIn('innerHTML', page)
        self.assertNotIn('localStorage', page)
        self.assertIn("connect-src 'none'", page)
        self.assertIn("form-action 'none'", page)
        self.assertEqual(page.count('<script>'), 1)
        script = page.split('<script>', 1)[1].split('</script>', 1)[0]
        signature = base64.b64encode(hashlib.sha256(script.encode('utf-8')).digest()).decode('ascii')
        self.assertIn(f"script-src 'sha256-{signature}'", page)
        self.assertEqual(json.loads(page.split('id="data">')[1].split('</script>')[0]), data)

    def test_cli_exclusive_create_and_no_partial_or_private_output(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            src, page, saved = (root / f for f in ('原文.json', '复核.html', '答卷.json'))
            src.write_text(json.dumps(sample(), ensure_ascii=False), encoding='utf-8-sig')

            def run(*args):
                return subprocess.run([sys.executable, '-B', review.__file__, '--input', src, *args], capture_output=True)

            result = run('--html', page)
            self.assertEqual(result.returncode, 0, result.stderr)
            html = page.read_bytes()
            self.assertNotEqual(run('--html', page).returncode, 0)
            self.assertEqual(page.read_bytes(), html)
            self.assertNotEqual(run('--html', src).returncode, 0)
            saved.write_text(json.dumps(sheet()), encoding='utf-8')
            result = run('--answers', saved)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout), review.corrections(sample(), sheet()))
            self.assertNotIn(b'PRIVATE', result.stdout + result.stderr)
            self.assertNotIn(b'sailed', result.stdout + result.stderr)
            for invalid in (json.dumps(sheet()).replace('"value": "G"', '"value":"?", "value":"G"'),
                            json.dumps(sheet()).replace('"index": 4', '"index": 3')):
                saved.write_text(invalid, encoding='utf-8')
                result = run('--answers', saved)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, b'')
                self.assertNotIn(b'PRIVATE', result.stderr)


if __name__ == '__main__':
    unittest.main()
