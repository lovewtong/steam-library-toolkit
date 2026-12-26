"""A reviewer can resume safely without mixing languages, inputs or judgments."""
from copy import deepcopy
from pathlib import Path
import json
import subprocess
import sys
import tempfile
import unittest

from research.scripts import character_review as review


def sample():
    return [dict(en='Select your class. Explore strange islands and search for hidden treasure.',
                 zh='你需要探索遥远的神秘岛屿。寻找藏在这里的宝藏，调查失踪事件背后的真相。'),
            dict(en='Explore the far reaches of the universe as an interstellar merchant.',
                 zh='你可以选择职业，在高耸的树冠之间展开冒险。通过线索找出前往失落神殿的路。')]


def blank(data):
    return dict(data, rows=[dict(id=r['id'], value='', quote='', note='') for r in data['rows']])


class ReviewContracts(unittest.TestCase):
    def test_order_identity_and_complementary_arms(self):
        pairs = sample()
        first, a = review.deck(pairs, 'a')
        second, b = review.deck(pairs, 'b')
        both, plan = review.deck(pairs, 'both')
        self.assertEqual(first, review.deck(pairs, 'a')[0])
        self.assertFalse(set(a) & set(b))
        self.assertCountEqual(a + b, plan)
        self.assertEqual(len({r['digest'] for r in (first, second, both)}), 3)
        with self.assertRaises(ValueError):
            review.compare(pairs[::-1], 'both', blank(both))
        with self.assertRaises(ValueError):
            review.compare(pairs, 'a', blank(second))
        with self.assertRaises(ValueError):
            review.deck([], 'both')
        with self.assertRaises(ValueError):
            review.deck([dict(pairs[0], title='foo')], 'a')

    def test_pending_is_not_no_and_entries_do_not_leak(self):
        pairs = sample()
        data, plan = review.deck(pairs, 'both')
        answers = blank(data)
        answers['rows'][plan.index((0, 'en'))].update(value='Y', quote='Select your class', note='private')
        answers['rows'][plan.index((1, 'en'))].update(value='N')
        answers['rows'][plan.index((1, 'zh'))].update(value='?')
        result = review.compare(pairs, 'both', answers)
        self.assertNotIn('private', str(result))
        self.assertNotIn('Select', str(result))
        self.assertEqual((result['total'], result['blank'], result['undecided']), (4, 1, 1))
        self.assertEqual(result['scores']['roles'], dict(tp=1, tn=1, fn=0, fp=0))

    def test_invalid_answer_is_rejected_as_a_whole(self):
        data, _ = review.deck(sample(), 'both')
        good = blank(data)
        for change in [dict(id='wrong'), dict(value='yes'), dict(value='Y'), dict(note=False),
                       dict(value='Y', quote='\u200b'), dict(quote='not verbatim'), dict(value='N', note='x'*241),
                       dict(extra=''), dict(value=True), dict(quote='\ud800')]:
            item = deepcopy(good)
            item['rows'][-1].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                review.validate(data, item)
        for item in (None, good['rows'], dict(good, rows=good['rows'][:-1]),
                     dict(good, rows=good['rows'][::-1]), dict(good, digest='x'), dict(good, extra=[])):
            with self.assertRaises(ValueError):
                review.validate(data, item)

    def test_raw_links_and_numbered_references_are_hidden(self):
        pairs = sample()
        urls = ['https://store.steampowered.com/app/123456789/GAME/?l=english',
                'www.example.org/123456789', 'steam://run/123456789', 'AppID=123456789']
        pairs[0]['en'] = ' '.join(urls) + ' ' + pairs[0]['en']
        data, plan = review.deck(pairs, 'both')
        visible = data['rows'][plan.index((0, 'en'))]['text']
        self.assertNotIn('123456789', visible)
        self.assertNotIn('steampowered', visible)
        self.assertEqual(visible.index('Select'), pairs[0]['en'].index('Select'))
        self.assertNotIn('123456789', review.render(data))

    def test_ids_adjacent_to_chinese_and_full_width_separators(self):
        for token in ('AppID: 12345678', 'App ID：12345678', 'ＡｐｐＩＤ＝１２３４５６７８',
                      'steam://run/12345678', 'store.steampowered.com/app/12345678/foo'):
            pairs = sample()
            pairs[0]['zh'] = '游戏' + token + '，选择职业。' + pairs[0]['zh']
            data, plan = review.deck(pairs, 'both')
            shown = data['rows'][plan.index((0, 'zh'))]['text']
            self.assertEqual(shown, '游戏' + ' ' * len(token) + '，选择职业。' + sample()[0]['zh'])
        self.assertEqual(review._visible_text('myAppId:12'), 'myAppId:12')

    def test_html_embeds_only_prompt_prefixes_as_safe_data(self):
        pairs = sample()
        fragment = '</script><script>alert(123)</script>'
        pairs[0]['en'] += fragment + 'x' * 920 + 'HIDDEN_TAIL'
        data, _ = review.deck(pairs, 'both')
        changed = deepcopy(pairs)
        changed[0]['en'] += 'extra'
        newer, _ = review.deck(changed, 'both')
        self.assertNotEqual(data['digest'], newer['digest'])
        html = review.render(data)
        self.assertNotIn(fragment, html)
        self.assertNotIn('HIDDEN_TAIL', html)
        self.assertIn("connect-src 'none'", html)
        raw = html.split('id="data">', 1)[1].split('</script>', 1)[0]
        self.assertEqual(json.loads(raw), data)
        self.assertTrue(all(r.keys() == {'id', 'lang', 'text'} for r in data['rows']))

    def test_cli_refuses_overwrite_and_duplicate_keys(self):
        with tempfile.TemporaryDirectory() as directory:
            inputs = Path(directory) / 'input.json'
            page = inputs.with_suffix('.html')
            cmd = [sys.executable, '-B', review.__file__, '--input', str(inputs), '--html', str(page)]
            inputs.write_text('{"en":"secret","en":"oops"}', encoding='utf-8')
            bad = subprocess.run(cmd, capture_output=True)
            self.assertNotEqual(bad.returncode, 0)
            self.assertNotIn(b'secret', bad.stderr)
            self.assertFalse(page.exists())
            inputs.write_text(json.dumps(sample()), encoding='utf-8')
            run = subprocess.run(cmd, capture_output=True)
            self.assertEqual(run.returncode, 0, run.stderr)
            page.write_text('preserve', encoding='utf-8')
            self.assertNotEqual(subprocess.run(cmd, capture_output=True).returncode, 0)
            self.assertEqual(page.read_text(encoding='utf-8'), 'preserve')
