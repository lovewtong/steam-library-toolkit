"""Check adaptive fallback, log-odds explanations, and read-only batch handling."""
import contextlib
import io
import json
import math
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from research.scripts import reliability_inference as local


def example(**changes):
    return dict(dict(current='A', protected=False, tags=[122], genres=['Adventure'], en='', zh=''), **changes)


EN = 'Decide the fate of a party in long campaigns.'
ZH = '组织自己的冒险队伍，决定同伴的命运。多次参与冒险能够让角色解锁新的能力。'


class LocalReliabilityTests(unittest.TestCase):
    def test_mixed_records_use_the_available_language_and_share_encoders(self):
        def load(path, name):
            def project(text):
                return {name + '_983': [0, 0, 1 if text == EN else -1, 0.2, 0, 0, 0, 0]}
            return project

        records = [example(en=EN, zh=ZH), example(en=EN, zh='短'), example(en='abc', zh=ZH), example()]
        with patch.object(local.runtime, 'load_head', side_effect=load) as loads:
            result = local.replay(records, 'pinned')
        self.assertEqual([r['model'] for r in result], ['adaptive', 'en', 'zh', 'metadata'])
        self.assertEqual(loads.call_count, 2)
        self.assertEqual(result[1]['text_status'], {'en': 'used', 'zh': 'short'})
        self.assertEqual(result[2]['text_status']['en'], 'short')
        self.assertEqual(result[1]['simulation'], 'R')
        for item in result:
            p = item['probabilities']
            self.assertNotIn(item['alternative'], ('A', None))
            expected = math.log(p[item['alternative']] / p['A'])
            self.assertAlmostEqual(sum(item['logit_delta'].values()), expected)
            self.assertIsNone(item['suggestion'])
        self.assertNotIn(EN, json.dumps(result))

    def test_locked_or_missing_original_never_proposes_or_changes(self):
        with patch.object(local.runtime, 'load_head', side_effect=AssertionError):
            result = local.replay([example(protected=True), example(current='-')])
        for row, expected in zip(result, ['A', '-'], strict=True):
            self.assertEqual((row['simulation'], row['reason']), (expected, 'locked'))
            self.assertIsNone(row['alternative'])
            self.assertFalse(row['logit_delta'])

    def test_uninformative_or_tied_alternatives_are_not_arbitrarily_ranked(self):
        unknown, same = local.replay([example(tags=[492], genres=['Indie']), example(tags=[19])])
        self.assertEqual(unknown['reason'], 'no_evidence')
        self.assertIsNone(unknown['candidate'])
        self.assertIsNone(unknown['probabilities'])
        for row in [unknown, same]:
            self.assertEqual(row['simulation'], 'A')
            self.assertIsNone(row['alternative'])
            self.assertEqual(row['logit_delta'], {})

    def test_invalid_channels_and_identity_fail_before_loading(self):
        for bad in [[], [example(en=EN + ZH, zh=EN + ZH)],
                    [example(en=EN + ZH, zh=EN + '_ ' + ZH)], [example(zh=None)], [example(appid=1)],
                    [example(protected=0)], [example(current='?')], [example(tags=[1, False])]]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                local.replay(bad)
        with self.assertRaises(ValueError):
            local.replay([example(en=EN)])

    def test_duplicate_channels_are_checked_before_and_after_truncation(self):
        mixed = EN + ZH + 'x' * 900
        for extra in (' ', '，', '_', '[title]', '[link]'):
            with self.subTest(extra=extra), self.assertRaisesRegex(ValueError, 'Duplicate language channels'):
                local.prepare(example(en=mixed, zh=extra + mixed))
        with self.assertRaisesRegex(ValueError, 'Duplicate language channels'):
            local.prepare(example(en=mixed + 'English', zh=mixed + '中文'))

    def test_only_two_usable_channels_are_checked_for_duplicates(self):
        for text, expected in ((EN, {'en': EN}), (ZH, {'zh': ZH}), ('abc短', {}), ('[title][link]', {})):
            with self.subTest(text=text):
                _, texts, _ = local.prepare(example(en=text, zh=text))
                self.assertEqual(texts, expected)
        _, texts, _ = local.prepare(example(en=EN * 30, zh=ZH * 30))
        self.assertEqual(texts, {'en': (EN * 30)[:900], 'zh': (ZH * 30)[:900]})

    def test_cli_accepts_metadata_without_model_files_or_text(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'input.json'
            path.write_text(json.dumps([example()]), encoding='utf-8')
            with contextlib.redirect_stdout(io.StringIO()) as out:
                local.main(['--input', str(path)])
            self.assertEqual(json.loads(out.getvalue())[0]['model'], 'metadata')
            self.assertEqual(list(Path(d).iterdir()), [path])
            path.write_text('[{"en":"private value","en":""}]', encoding='utf-8')
            with contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit):
                local.main(['--input', str(path)])
            self.assertNotIn('private value', err.getvalue())
