"""Synthetic Chinese event, role and evidence offsets for both extraction passes."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from research.scripts import action_agency, event_structure as structure, player_verbs


def span(text, word):
    # For a repeated material, the cue is its second (consumed) occurrence.
    start = text.rindex(word)
    return [start, start + len(word)]


class EventStructureTests(unittest.TestCase):
    def test_directed_links_and_exact_cues(self):
        cases = [
            ('你收集贝壳，然后你点燃篝火。', 'sequence', '然后', '收集', '点燃', 'direct'),
            ('你收集贝壳，并且点燃篝火。', 'parallel', '并且', '收集', '点燃', 'direct'),
            ('你收集贝壳，以便制作项链。', 'purpose', '以便', '收集', '制作', 'objective'),
            ('为了制作项链，你收集贝壳。', 'purpose', '为了', '收集', '制作', 'objective'),
            ('你靠近石碑后，机关自动打开石门。', 'trigger', '后', '靠近', '打开', 'automatic'),
            ('你指派水手修补船帆。', 'delegate', '指派', '指派', '修补', 'delegated'),
            ('你收集贝壳，再用贝壳制作项链。', 'resource', '贝壳', '收集', '制作', 'direct'),
        ]
        for text, kind, cue, src, dst, control in cases:
            for refine in (False, True):
                with self.subTest(text=text, refine=refine):
                    row = structure.extract(text, refine=refine)
                    link, = row['links']
                    left, right = (row['events'][link[key]] for key in ('left', 'right'))
                    self.assertEqual((link['kind'], link['cue']), (kind, span(text, cue)))
                    self.assertEqual((row['selected'], left['span']), (span(text, src), span(text, src)))
                    self.assertEqual((right['span'], right['control']), (span(text, dst), control))
                    if kind == 'delegate':
                        self.assertEqual(left['object_span'], span(text, '水手'))
                        self.assertEqual((right['actor'], right['actor_span']), ('other', left['object_span']))
                        self.assertEqual(right['object_span'], span(text, '船帆'))
                    if kind == 'resource':
                        self.assertEqual(left['object_span'], [3, 5])
                        self.assertEqual(right['tool_span'], link['cue'])

    def test_embedded_player_ends_at_temporal_marker(self):
        for text, actor, verb, obj in [('敌人会在你靠近时攻击你。', 'other', '攻击', '你'),
                                       ('系统会在你靠近时打开大门。', 'world', '打开', '大门')]:
            main = action_agency.analyze(text)[-1]
            self.assertEqual((main['actor'], main['status']), (actor, 'block'))
            for refine in (False, True):
                with self.subTest(text=text, refine=refine):
                    row = structure.extract(text, refine=refine)
                    action, effect = row['events']
                    self.assertEqual((action['actor'], action['actor_span']), ('player', [4, 5]))
                    self.assertEqual((row['selected'], action['span']), ([5, 7], [5, 7]))
                    self.assertEqual((effect['actor'], effect['actor_span'], effect['status']), (actor, [0, 2], 'block'))
                    self.assertEqual((effect['span'], effect['object_span']), (span(text, verb), span(text, obj)))
                    self.assertEqual(row['links'], [dict(left=0, right=1, kind='trigger', cue=[7, 8])])

    def test_object_modifiers_and_real_negation_including_legacy_paths(self):
        for clause, verb, role, noun in [('把不稳定矿石放入炉中。', '放入', 'object_span', '不稳定矿石'),
                                         ('用不明钥匙打开铁箱。', '打开', 'tool_span', '不明钥匙')]:
            for neg in ('', '不能'):
                text = '你' + neg + clause
                target = span(text, verb)
                expected = ['N'] if neg else target
                legacy = player_verbs.inspect([dict(lang='zh', text=text)], {'tag': lambda _: [target]})
                picks = legacy['rows'][0]['picks']
                self.assertEqual((picks['rules'], picks['tag']), (expected, expected))
                for refine in (False, True):
                    with self.subTest(text=text, refine=refine):
                        row = structure.extract(text, refine=refine)
                        event, = row['events']
                        self.assertEqual((row['previous'], row['selected']), (expected, expected))
                        self.assertEqual((event['span'], event[role]), (target, span(text, noun)))
                        self.assertEqual('negation' in event['reasons'], bool(neg))

    def test_hard_boundaries_reset_context(self):
        for text in ('你收集贝壳。然后你点燃篝火。', '你收集贝壳。再用贝壳制作项链。', '你靠近石碑。机关自动打开石门。'):
            for refine in (False, True):
                with self.subTest(text=text, refine=refine):
                    row = structure.extract(text, refine=refine)
                    self.assertEqual(len(row['events']), 2)
                    self.assertEqual(row['links'], [])

    def test_refinement_matches_counted_material_without_merging_similar_names(self):
        text = '你收集三枚红贝壳，用这些红贝壳制作项链。'
        self.assertEqual(structure.extract(text)['links'], [])
        self.assertEqual(structure.extract(text, refine=True)['links'], [
            dict(left=0, right=1, kind='resource', cue=span(text, '这些红贝壳'))])
        for other in ('用这些蓝贝壳', '不能用这些红贝壳'):
            self.assertEqual(structure.extract(text.replace('用这些红贝壳', other), refine=True)['links'], [])

    def test_cli_masks_before_extraction_and_never_accepts_uncalibrated_rows(self):
        text = 'AppID=1234567。🌊你收集三枚贝壳，用这些贝壳制作项链。'
        data = json.dumps([dict(lang='zh', text=text)])
        for options in ([], ['--refine']):
            with (patch.object(sys, 'argv', ['event_structure', '--input', 'in.json', *options]),
                  patch.object(Path, 'read_text', return_value=data), redirect_stdout(StringIO()) as out,
                  patch.object(structure, 'extract', wraps=structure.extract) as extract):
                structure.main()
            self.assertEqual(extract.call_args.args[0], ' ' * 13 + text[13:])
            report = json.loads(out.getvalue())
            row, = report['rows']
            self.assertFalse(report['production_enabled'])
            self.assertFalse(row['accepted'])
            self.assertTrue(all('calibration' not in event for event in row['events']))
            self.assertEqual(row['selected'], span(text, '收集'))
            self.assertEqual([link['kind'] for link in row['links']], ['resource'] if options else [])
            self.assertNotIn('1234567', str(report))
            self.assertNotIn('贝壳', str(report))

    def test_cli_rejects_non_chinese_input_without_echoing_it(self):
        with (patch.object(sys, 'argv', ['event_structure', '--input', 'in.json']),
              patch.object(Path, 'read_text', return_value='[{"lang":"en","text":"private sample"}]'),
              redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()) as err,
              self.assertRaises(SystemExit) as failure):
            structure.main()
        self.assertEqual(failure.exception.code, 2)
        self.assertEqual(out.getvalue(), '')
        self.assertNotIn('private sample', err.getvalue())
