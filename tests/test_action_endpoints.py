"""Offline endpoint inspection, without Steam, models or private game text."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from research.scripts import action_endpoints as rules, dependency_probe as parse, inspect_endpoints as study


class EndpointTests(unittest.TestCase):
    def test_predicate_forms_do_not_require_lookup(self):
        for lang, text, action, goal in (
            ('en', 'You polish the mirror to dazzle the ghost.', 'polish', 'dazzle'),
            ('en', 'By dredging the river, you reroute the canal.', 'dredging', 'reroute'),
            ('zh', '为了震慑对手，你擂响战鼓。', '擂响', '震慑'),
            ('zh', '你通过摇晃树枝来惊走乌鸦。', '摇晃', '惊走'),
        ):
            with self.subTest(text=text):
                row = study.inspect([dict(lang=lang, text=text)])['rows'][0]
                self.assertEqual(row['previous'], ['N'])
                self.assertEqual(row['closed'], ['N'])
                kind, src, dst = row['selected']
                self.assertEqual((kind, text[slice(*src)], text[slice(*dst)]), ('G', action, goal))
                self.assertFalse(rules.known(action, lang))

    def test_objects_modifiers_and_comma_positions(self):
        for text, src, dst in (
            ('🧭. When you hit the target, your power increases.', 'hit', 'increases'),
            ('If you push the lever, the castle gates will open.', 'push', 'open'),
            ('Collecting the power cells opens the vault.', 'Collecting', 'opens'),
            ('You can apply poison to weaken the enemy.', 'apply', 'weaken'),
            ('Fly to collect gems.', 'Fly', 'collect'),
            ('You travel to London to deliver the letter.', 'travel', 'deliver'),
            ('You pull the lever, so you can escape.', 'pull', 'escape'),
            ('You can unlock the gate, by using a special key.', 'using', 'unlock'),
        ):
            with self.subTest(text=text):
                found = rules.candidates(text, 'en')
                self.assertEqual([(text[slice(*x)], text[slice(*y)]) for _, x, y in
                                  (c['claim'] for c in found)], [(src, dst)])

    def test_non_actions_are_not_promoted_by_new_path(self):
        for lang, text in (
            ('en', 'You return to base.'),
            ('en', 'You tap the drum to awaken the stone. This rule has been removed.'),
            ('en', 'NPCs smelt the ore to fill the mold.'),
            ('zh', '你拨动开关来启动机关，此功能已移除。'),
            ('zh', '敌人摇响铜铃来警告同伴。'),
        ):
            self.assertFalse(any(r['status'] == 'allow' for r in rules.candidates(text, lang)))

    def test_previous_choice_and_unresolved_tie_are_preserved(self):
        left, right = ['G', [1, 3], [7, 9]], ['R', [1, 3], [7, 9]]
        items = [dict(claim=c, status='allow', source_known=True, target_known=True) for c in (left, right)]
        self.assertEqual(study.choose(['N'], items), ['N'])
        self.assertEqual(study.choose(left, items[::-1]), left)
        items[0]['status'] = 'uncertain'
        self.assertEqual(study.choose(['N'], items), right)

    def test_private_cli_and_exclusive_html_write(self):
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/'check.html'
            args = [sys.executable, '-B', str(root/'research/scripts/inspect_endpoints.py'), '--input',
                    str(root/'examples/id2-endpoints.json'), '--html', str(path)]
            run = subprocess.run(args, cwd=temp, check=True, capture_output=True)
            result = json.loads(run.stdout)
            self.assertFalse(result['production_enabled'])
            self.assertEqual(len(result['rows']), 10)
            self.assertNotIn(b'polish', run.stdout)
            content = path.read_bytes()
            self.assertNotIn(b'<script', content)
            self.assertNotEqual(subprocess.run(args, cwd=temp, capture_output=True).returncode, 0)
            self.assertEqual(content, path.read_bytes())

    def test_parser_probe_can_be_checked_without_downloads(self):
        text = 'When you spin the wheel, the gate opens.'
        words = [parse.Word(1, 0, 4, 'ADV', 3, 'mark'),
                 parse.Word(3, 9, 13, 'VERB', 9, 'advcl'), parse.Word(9, 34, 39, 'VERB', 0, 'root')]
        expected = ['R', [9, 13], [34, 39]]
        result = parse.probe(text, 'en', ['N'], ['N'], [words])
        self.assertEqual(result['syntax'], expected)
        self.assertEqual(parse.probe(text, 'en', expected, expected, [])['syntax'], expected)
        self.assertFalse(parse.probe(text, 'en', ['N'], expected, [])['supported'])
        self.assertEqual(parse.probe(text, 'en', ['N'], expected, [])['syntax'], ['N'])

    def test_parser_support_needs_two_disjoint_verbs_in_either_order(self):
        text = '扭转开锁'
        edge = ['G', [2, 4], [0, 2]]
        for spans, supported in (
            ([(0, 4)], False),
            ([(0, 4), (0, 4)], False),
            ([(0, 3), (2, 4)], False),
            ([(0, 1), (1, 2)], False),
            ([(0, 2), (2, 4)], True),
            ([(0, 4), (0, 1), (3, 4)], True),
        ):
            with self.subTest(spans=spans):
                words = [parse.Word(i, a, b, 'VERB', 0, 'root') for i, (a, b) in enumerate(spans, 1)]
                row = parse.probe(text, 'zh', ['N'], edge, [words])
                self.assertIs(row['supported'], supported)
                self.assertEqual(row['syntax'], edge if supported else ['N'])

    def test_parser_fallback_cannot_pair_overlapping_verbs(self):
        words = [parse.Word(1, 0, 2, 'ADP', 2, 'case'), parse.Word(2, 2, 5, 'VERB', 3, 'advcl'),
                 parse.Word(3, 4, 6, 'VERB', 0, 'root')]
        row = parse.probe('通过开锁逃生', 'zh', ['N'], ['N'], [words])
        self.assertEqual(row['parsed_pairs'], [])
        self.assertEqual(row['syntax'], ['N'])

    def test_bad_model_rejected_before_native_loader(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(sys.modules, {'ufal': unittest.mock.Mock()}):
            path = Path(temp)
            (path/parse.MODELS['en'][0]).write_bytes(b'not a model')
            with self.assertRaises(ValueError):
                parse.load(path, {'en'})
            sys.modules['ufal'].udpipe.Model.load.assert_not_called()
