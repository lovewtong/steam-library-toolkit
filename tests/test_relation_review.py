"""Synthetic coverage for the independent, anonymous RPG correction desk."""

import base64
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from research.scripts import relation_review as review


def sample():
    return [
        dict(en='Play a tactical RPG. 🧭', zh='在这款战术角色扮演游戏中探索地牢。'),
        dict(en='A race through the woods.', zh='赛车游戏，附带角色扮演系统。'),
        dict(en='Investigate an old castle.', zh='查看地图，发现下一处线索。'),
    ]


def blank(data):
    return dict(data, rows=[dict(id=row['id'], value='', quote='', note='') for row in data['rows']])


class RelationReview(unittest.TestCase):
    def test_comparison_is_blind_to_marks_and_never_writes_them(self):
        pairs = [dict(en='A card game with RPG elements. Build a deck, collect cards, and fight a series of duels.',
                      zh='这是一款加入了角色扮演元素的卡牌游戏，你需要组建卡组，打出卡牌，才能在一场又一场的对决中获胜。')]
        marks = blank(review.deck(pairs)[0])
        marks['rows'][0].update(value='S', quote='RPG elements', note='private')
        marks['rows'][1].update(value='?')
        snapshot = deepcopy(marks)
        result = review.compare(pairs, None, marks)
        self.assertEqual(marks, snapshot)
        self.assertNotIn('private', json.dumps(result))
        self.assertEqual(result['undecided'], 1)
        self.assertEqual(len(result['corrections']), 1)
        self.assertEqual(result['matches']['relation'], 1)
        marks['rows'][0]['value'] = 'C'
        different = review.compare(pairs, None, marks)
        self.assertEqual(different['matches']['relation'], 0)
        self.assertEqual(different['corrections'][0]['relation'], 'S')

    def test_order_is_explicit_and_map_stays_private(self):
        pairs = sample()
        full, plan = review.deck(pairs)
        self.assertEqual(plan, [(i, lang) for i in range(3) for lang in ('en', 'zh')])
        selection = [[2, 'zh'], [0, 'en']]
        data, plan = review.deck(pairs, selection)
        self.assertEqual(plan, [(2, 'zh'), (0, 'en')])
        self.assertEqual(data, review.deck(pairs, selection)[0])
        self.assertNotEqual(full['digest'], data['digest'])
        self.assertEqual(data.keys(), {'study', 'digest', 'rows'})
        self.assertEqual([r['text'] for r in data['rows']], [pairs[2]['zh'], pairs[0]['en']])
        self.assertTrue(all(r.keys() == {'id', 'lang', 'text'} for r in data['rows']))
        self.assertNotIn('castle', review.render(data))

    def test_partial_corrections_preserve_position_and_omit_private_fields(self):
        selection = [[1, 'zh'], [0, 'en'], [2, 'zh'], [1, 'en'], [0, 'zh']]
        data, _ = review.deck(sample(), selection)
        answers = blank(data)
        rows = answers['rows']
        rows[0].update(value='S', quote='附带角色扮演系统', note='private')
        rows[1].update(value='C', quote='tactical RPG')
        del rows[1]['note']
        rows[2].update(value='?')
        rows[3].update(value='N')
        del rows[3]['quote']
        rows[4].update(quote='地牢')
        result = review.corrections(sample(), selection, answers)
        self.assertEqual((result['total'], result['undecided'], result['blank']), (5, 1, 1))
        self.assertEqual(result['corrections'], [dict(index=1, lang='zh', value='S'),
                                                dict(index=0, lang='en', value='C'),
                                                dict(index=1, lang='en', value='N')])
        self.assertNotIn('private', str(result))
        self.assertNotIn('tactical', str(result))

    def test_digest_covers_hidden_text_and_selection_even_for_identical_prompts(self):
        pairs = sample()
        pairs[0]['en'] = pairs[1]['en'] = '🧭' * 900 + 'HIDDEN'
        selection = [[0, 'en'], [1, 'en']]
        data, _ = review.deck(pairs, selection)
        self.assertEqual(data['rows'][0]['text'], '🧭' * 900)
        self.assertNotIn('HIDDEN', review.render(data))
        for i, lang in ((0, 'en'), (2, 'zh')):
            changed = deepcopy(pairs)
            changed[i][lang] += 'extra'
            with self.assertRaises(ValueError):
                review.corrections(changed, selection, blank(data))
        with self.assertRaises(ValueError):
            review.corrections(pairs, selection[::-1], blank(data))

    def test_input_and_selection_fail_closed(self):
        first = sample()[0]
        for pairs in (None, [], first, [42], [dict(first, title='secret')], [dict(first, appid=1)],
                      [dict(en='x')], [dict(first, en=' ')], [dict(first, zh=False)], [dict(first, zh='\udfff')],
                      [dict(first, en='x' * 50001)], [dict(first, zh='[title] https://example.com')]):
            with self.subTest(kind=type(pairs)), self.assertRaises(ValueError):
                review.deck(pairs)
        for selection in ([], 'all', {}, [1], [[False, 'en']], [[1.0, 'en']], [[0, []]], [[-1, 'zh']],
                          [[3, 'en']], [[1, 'EN']], [[1]], [[0, 'zh', 1]], [[1, 'en']] * 2):
            with self.subTest(selection=selection), self.assertRaises(ValueError):
                review.deck(sample(), selection)

    def test_invalid_exports_are_rejected_atomically(self):
        data, _ = review.deck(sample())
        answers = blank(data)
        answers['rows'][0].update(value='N')
        for change in (dict(id='bad'), dict(value='yes'), dict(value=True), dict(note=None), dict(quote=3),
                       dict(value='C'), dict(value='S'), dict(quote='tactical RPG'), dict(quote='\udfff'),
                       dict(value='S', quote='\u200b'), dict(extra='x'), dict(note='🧭' * 241)):
            changed = deepcopy(answers)
            changed['rows'][-1].update(change)
            with self.subTest(keys=change.keys()), self.assertRaises(ValueError):
                review.corrections(sample(), None, changed)
        for bad in (None, [], dict(answers, study='id2-321'), dict(answers, digest='bad'),
                    dict(answers, rows=answers['rows'][::-1]), dict(answers, rows=answers['rows'][:-1]),
                    dict(answers, extra=1)):
            with self.assertRaises(ValueError):
                review.validate(data, bad)

    def test_verbatim_only_in_visible_window(self):
        pair = dict(en='a' * 894 + ' AppID=12345 hidden', zh='正文\n' + ' ' * 4 + '\u200b后文')
        data, _ = review.deck([pair])
        self.assertEqual(data['rows'][0]['text'], 'a' * 894 + ' ' * 6)
        for i, text in [(0, 'AppID'), (0, 'hidden'), (0, 'a' * 241), (1, '  '), (1, '\u200b')]:
            answers = blank(data)
            answers['rows'][i].update(value='C', quote=text)
            with self.assertRaises(ValueError):
                review.validate(data, answers)

    def test_link_masks_keep_codepoint_offsets(self):
        for token in ('[title]', '[link]', 'App ID：1234567', 'ＡｐｐＩＤ＝１２３４５６７',
                      'www.example.com/app/1234567', 'store.steampowered.com/app/1234567/game',
                      'https://example.invalid/app/(one)?ids=1,2,3;payload=omitted',
                      'ｈｔｔｐｓ：／／example.invalid/items?id=1,2,3',
                      'https://example.com/run?appid=1234567', 'steam://rungameid/1234567',
                      'SteamID64=76561198123456789', '76561198123456789', 'STEAM_0:1:1234567', '[U:1:1234567]'):
            with self.subTest(token=token):
                text = '🧭游戏' + token + '，开始'
                self.assertEqual(review._visible_text(text), '🧭游戏' + ' ' * len(token) + '，开始')
        self.assertEqual(review._visible_text('myAppId:12'), 'myAppId:12')

    def test_html_embeds_untrusted_text_as_data_only(self):
        fragment = '</script><script>alert(9)</script><img src=x onerror="oops">__SCRIPT_HASH__'
        data, _ = review.deck([dict(en=fragment, zh='正文')])
        page = review.render(data)
        self.assertNotIn(fragment, page)
        self.assertNotIn('innerHTML', page)
        self.assertIn("connect-src 'none'", page)
        self.assertIn("form-action 'none'", page)
        self.assertEqual(page.count('<script>'), 1)
        script = page.split('<script>', 1)[1].split('</script>', 1)[0]
        signature = base64.b64encode(hashlib.sha256(script.encode('utf-8')).digest()).decode('ascii')
        self.assertIn(f"script-src 'sha256-{signature}'", page)
        self.assertEqual(json.loads(page.split('id="data">')[1].split('</script>')[0]), data)

    def test_cli_round_trip_utf8_and_non_overwrite(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            inputs, order, page, saved = [root / name for name in ('原文.json', '顺序.json', '复核.html', '进度.json')]
            inputs.write_text(json.dumps(sample(), ensure_ascii=False), encoding='utf-8-sig')
            order.write_text('[[0,"en"],[1,"zh"]]', encoding='utf-8')
            cmd = [sys.executable, '-B', review.__file__, '--input', inputs, '--selection', order]

            def run(mode, path):
                return subprocess.run([*cmd, mode, path], capture_output=True)

            result = run('--html', page)
            self.assertEqual(result.returncode, 0, result.stderr)
            html = page.read_text(encoding='utf-8')
            data = json.loads(html.split('id="data">')[1].split('</script>')[0])
            answers = blank(data)
            answers['rows'][0].update(value='C', quote='tactical RPG', note='PRIVATE')
            saved.write_text(json.dumps(answers), encoding='utf-8')
            result = run('--answers', saved)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)['corrections'], [dict(index=0, lang='en', value='C')])
            self.assertNotIn(b'PRIVATE', result.stdout + result.stderr)
            self.assertNotIn(b'tactical', result.stdout + result.stderr)
            self.assertNotEqual(run('--html', page).returncode, 0)
            self.assertEqual(page.read_text(encoding='utf-8'), html)
            saved.write_text(json.dumps(answers).replace('"value": "C"', '"value":"?", "value":"C"'), encoding='utf-8')
            invalid = run('--answers', saved)
            self.assertNotEqual(invalid.returncode, 0)
            self.assertEqual(invalid.stdout, b'')
            self.assertNotIn(b'PRIVATE', invalid.stderr)
            order.write_text('null', encoding='utf-8')
            self.assertNotEqual(run('--html', root / 'null.html').returncode, 0)


if __name__ == '__main__':
    unittest.main()
