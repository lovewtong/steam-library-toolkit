"""Synthetic Chinese agency contrasts, including the offline CLI boundary."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import mock_open, patch

from research.scripts import action_agency as agency


class ActionAgencyTests(unittest.TestCase):
    def check_actions(self, text, selected, expected):
        items = agency.analyze(text)
        self.assertEqual(agency.pick(items), ['N'] if selected is None else
                         [text.index(selected), text.index(selected) + len(selected)])
        self.assertEqual(len(items), len(expected))
        for item, (word, actor, subject, status, reason) in zip(items, expected):
            span = item['actor_span']
            self.assertEqual(text[slice(*item['span'])], word)
            self.assertEqual(text[slice(*span)] if span else None, subject)
            self.assertEqual((item['actor'], item['status']), (actor, status))
            self.assertIn(reason, item['reasons'])
        return items

    def test_repetition_does_not_turn_a_tool_into_an_action(self):
        self.assertEqual(agency.pick(agency.analyze('你反复用细砂打磨石头。')), ['N'])
        self.assertEqual(agency.pick(agency.analyze('你反复用铁锤敲响铜钟。')), [6, 8])

    def test_subject_object_possession_and_passive(self):
        self.check_actions('你击败守卫。', '击败', [('击败', 'player', '你', 'play', 'actor_player')])
        for text, other in [('你被守卫击败。', '守卫'), ('你的队友击败守卫。', '队友'),
                            ('其他玩家击败守卫。', '其他玩家')]:
            with self.subTest(text=text):
                self.check_actions(text, None, [('击败', 'other', other, 'block', 'actor_other')])
        self.check_actions('玩家被击败。', None, [('击败', 'player', '玩家', 'block', 'passive')])
        attacked = agency.analyze('你遭到攻击。')
        self.assertEqual(agency.pick(attacked), ['N'])
        self.assertIn('passive', attacked[-1]['reasons'])

    def test_command_changes_subject_until_an_explicit_return(self):
        self.check_actions('你指挥队友打开木箱，然后收集木材，随后你点燃火把。', '指挥', [
            ('指挥', 'player', '你', 'play', 'actor_player'),
            ('打开', 'other', '队友', 'block', 'delegate'),
            ('收集', 'other', '队友', 'block', 'inherited'),
            ('点燃', 'player', '你', 'play', 'actor_player')])

    def test_empty_slots_and_negation_scope(self):
        for t in ('你可以反复', '反复', '赶快', '赶紧', '你也可以', '却能', '你可以反复用工具'):
            with self.subTest(t=t):
                self.assertEqual(agency.pick(agency.analyze(t)), ['N'])
        self.assertEqual(agency.pick(agency.analyze('赶紧收集木材')), [2, 4])
        self.assertEqual(agency.pick(agency.analyze('你不能收集木材。并建造房屋。')), [9, 11])

    def test_subject_does_not_cross_sentence_boundary(self):
        first = ('打开', 'other', '守卫', 'block', 'actor_other')
        self.check_actions('守卫打开木箱，然后收集木材。', None, [
            first, ('收集', 'other', '守卫', 'block', 'inherited')])
        self.check_actions('守卫打开木箱。然后收集木材。', '收集', [
            first, ('收集', 'player', None, 'play', 'instruction')])

    def test_embedded_action_does_not_take_over_system_result(self):
        self.check_actions('系统会在你按下开关后自动打开大门。', '按下', [
            ('按下', 'player', '你', 'play', 'actor_player'),
            ('打开', 'world', '系统', 'block', 'actor_world')])

    def test_negation_scope_and_double_negative(self):
        blocked = [(word, 'player', '你', 'block', 'negation') for word in ('收集', '建造', '点燃')]
        self.check_actions('你不能收集木材、建造房屋或者点燃火把，但是你可以打开木箱。', '打开',
                           blocked + [('打开', 'player', '你', 'play', 'choice')])
        self.check_actions('你不得不收集木材。', '收集', [('收集', 'player', '你', 'play', 'concrete')])

    def test_concrete_action_outranks_tool_and_keeps_alternatives(self):
        text = '你可以使用钥匙打开木箱，并收集木材。'
        items = self.check_actions(text, '打开', [
            ('使用', 'player', '你', 'play', 'generic'),
            ('打开', 'player', '你', 'play', 'concrete'),
            ('收集', 'player', '你', 'play', 'sequence')])
        self.assertEqual(agency.pick(items, 'first'), [3, 5])
        self.assertGreater(items[1]['score'], items[0]['score'])
        row = agency.inspect([dict(lang='zh', text=text)])['rows'][0]
        self.assertEqual((row['previous'], row['selected']), ([3, 5], [7, 9]))
        self.check_actions('你可以反复打磨石头。', '打磨', [('打磨', 'player', '你', 'play', 'concrete')])

    def test_uncertain_evidence_remains_visible_without_a_pick(self):
        for text, reason in [('你可以打开木箱？', 'modal'), ('为了收集木材。', 'objective'),
                             ('你会获得奖励。', 'outcome'), ('夜里收集木材。', 'weak'),
                             ('你可以打开木箱，但该功能已移除。', 'withdrawn')]:
            with self.subTest(text=text):
                items = agency.analyze(text)
                self.assertEqual(agency.pick(items), ['N'])
                self.assertEqual(items[0]['status'], 'block' if reason == 'withdrawn' else 'review')
                self.assertIn(reason, items[0]['reasons'])

    def test_masked_pos_injection_cannot_bypass_subject_or_negation(self):
        seen = []

        def tagger(text):
            seen.append(text)
            start = text.index('打磨')
            yield start, start + 2

        snippets = [dict(lang='zh', text=p + '用细砂打磨石头。AppID=1234567') for p in ('你', '敌人', '你不能')]
        report = agency.inspect(snippets, tagger)
        self.assertEqual([r['selected'] for r in report['rows']], [[4, 6], ['N'], ['N']])
        self.assertEqual(report['rows'][0]['candidates'][0]['source'], 'pos')
        self.assertNotIn('1234567', str(seen))
        self.assertNotIn('石头', str(report))
        self.assertEqual([i['span'] for i in agency.analyze('你捡起来。', [(1, 2), (2, 4)])], [[1, 4]])

    def test_repeated_verbs_after_non_bmp_character(self):
        items = agency.analyze('🌊你收集木材，然后你收集石料。')
        self.assertEqual([i['actor_span'] for i in items], [[1, 2], [9, 10]])
        self.assertEqual([i['span'] for i in items], [[2, 4], [10, 12]])
        self.assertEqual(agency.pick(items), [2, 4])


class ActionAgencyCLI(unittest.TestCase):
    data = '[{"lang":"zh","text":"你收集木材。AppID=1234567"}]'

    def run_cli(self, data, target, error=None):
        out, err, output = StringIO(), StringIO(), mock_open()
        output.side_effect = error
        with (patch.object(sys, 'argv', ['action_agency', '--input', 'in.json', '--html', target]),
              patch.object(Path, 'read_text', return_value=data), patch.object(Path, 'open', output),
              redirect_stdout(out), redirect_stderr(err)):
            try:
                agency.main()
            except SystemExit as exc:
                self.assertEqual(exc.code, 2)
                self.assertEqual(out.getvalue(), '')
                self.assertNotIn('1234567', err.getvalue())
                return None, output
        return json.loads(out.getvalue()), output

    def test_json_is_anonymous_and_html_is_exclusive(self):
        report, output = self.run_cli(self.data, 'out.html')
        self.assertIs(report['production_enabled'], False)
        self.assertEqual(report['rows'][0]['selected'], [1, 3])
        self.assertNotIn('木材', str(report))
        self.assertNotIn('1234567', str(report))
        self.assertEqual(output.call_args.args[0], 'x')
        output().write.assert_called_once()
        self.assertIsNone(self.run_cli(self.data, 'out.html', FileExistsError)[0])

    def test_reject_bad_batches_and_suffix_before_opening_output(self):
        for data, name in [(self.data, 'out.js'), (self.data.replace('"zh"', '"en"'), 'out.html'),
                           (self.data.replace('"text"', '"text":"重复","text"'), 'out.html')]:
            with self.subTest(data=data, name=name):
                report, output = self.run_cli(data, name)
                self.assertIsNone(report)
                output.assert_not_called()
