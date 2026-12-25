import json
from math import log
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from research.scripts import benchmark_gameplay_loops as replay, declaration_scope as scope
from research.scripts import fit_gameplay_loops as fit, gameplay_loops as model, loop_metrics


PAIR = dict(en='This is a turn-based strategy RPG with heroes. Choose your class. Build a deck.',
            zh='这是一款模拟经营游戏。经营一家餐厅，解锁新的家具并亲自为所有到访的客人制作美味佳肴。')


class GameplayLoopsTests(unittest.TestCase):
    def test_source_positions_and_exclusions(self):
        text = '“Build a deck.” Unlike a shooter. 🧩 Solve tricky puzzles. Build a deck.'
        hits = model.competing(text, 'en')
        self.assertEqual([(k, text[a:b]) for k, a, b in hits],
                         [('puzzle', 'Solve tricky puzzles'), ('deck', 'Build a deck')])
        text = '这不是塔防游戏。你要经营一家餐厅。收集资源，收集资源。'
        hits = model.competing(text, 'zh')
        self.assertEqual([(k, text[a:b]) for k, a, b in hits[:2]],
                         [('management', '经营一家餐厅'), ('survival', '收集资源')])
        self.assertFalse(model.competing('https://example.test/shooter', 'en'))

    def test_negation_and_compound_adjectives(self):
        for sentence in ("You cannot build a deck.", "You don't build a deck.", "No tower defense."):
            self.assertFalse(model.competing(sentence, 'en'))
        self.assertFalse(model.competing('不能收集资源。', 'zh'))
        self.assertEqual([k for k, _, _ in model.competing(
            'Not a shooter, but a platformer. A non-linear deckbuilding game.', 'en')], ['platform', 'deck'])
        for text in ("A shooter with an RPG.", "This cannot be a strategy RPG.",
                     "It won't be a strategy RPG.", "A shooter instead of an RPG.",
                     "It's a non-RPG game.", "一款非RPG游戏。"):
            self.assertEqual(scope.anchors(text), [], text)

    def test_contrast_resets_scope_without_shifting_offsets(self):
        text = 'A shooter, however, this is a strategy RPG.'
        (start, end), = scope.anchors(text)
        self.assertEqual(text[start:end], 'this is a strategy RPG')

    def test_direct_frames(self):
        for text in ('An action RPG with dungeons.', 'This strategy RPG is fun. An RPG.',
                     '这是一款融合了策略元素的角色扮演游戏。', '一款轻松的卡牌ＲＰＧ游戏。'):
            with self.subTest(text=text):
                frames = scope.anchors(text)
                self.assertTrue(frames)
                for start, end in frames:
                    self.assertLess(start, end)
                    self.assertLessEqual(end, len(text))
                self.assertEqual(scope.scoped('S', frames), 'C')

    def test_no_upgrade_for_comparison_equipment_or_subsystem(self):
        for text in ('For fans of RPG games.', 'This is not an RPG.', 'It isn’t a strategy RPG.',
                     'A game with RPG elements.', 'An RPG Maker project.', 'The world of an RPG.',
                     'Shoot an RPG.', '“An amazing RPG”', '像素游戏借鉴了一款经典RPG游戏。',
                     '这是一款具有RPG养成机制的射击游戏。', '用这款RPG制作工具。',
                     '这是一款以RPG游戏为灵感的射击游戏。',
                     '这不是一款策略角色扮演游戏。', '《一款角色扮演游戏》'):
            with self.subTest(text=text):
                self.assertEqual(scope.anchors(text), [])
                self.assertEqual(scope.scoped('S', []), 'S')

    def test_suffix_cannot_change_evidence_or_scores(self):
        for tail, suffix in [(' shooter', 's'), (' “A strategy RPG. Build a deck.', '”')]:
            text = PAIR['en'].ljust(900 - len(tail)) + tail
            self.assertEqual(len(text), 900)
            params = replay._read('model')
            self.assertEqual(model.analyze(dict(PAIR, en=text), params),
                             model.analyze(dict(PAIR, en=text + suffix), params))

    def test_no_cross_language_transfer_or_raw_output(self):
        a = model.analyze(PAIR, replay._read('model'))
        self.assertIn('deck', a['channels']['en']['features'])
        self.assertNotIn('deck', a['channels']['zh']['features'])
        self.assertIn('management', a['channels']['zh']['features'])
        self.assertFalse(a['channels']['zh']['frames'])
        self.assertIsNone(a['suggestion'])
        self.assertNotIn('heroes', json.dumps(a))
        changed = dict(PAIR, zh='这是一款策略角色扮演游戏。带领自己的团队在未知的世界寻找古老城镇的宝物。发现隐藏在远古群山之间的秘密，和向导一起踏上通往王城的大道。')
        b = model.analyze(changed, replay._read('model'))
        self.assertEqual(a['channels']['en'], b['channels']['en'])

    def test_reject_extra_fields_and_invalid_inputs(self):
        for pair in [None, {}, dict(PAIR, appid=1), dict(PAIR, zh=None),
                     dict(PAIR, en='x' * 50001), dict(PAIR, en='RPG')]:
            with self.assertRaises(ValueError):
                model.extract(pair)
        for flags in [['unpublished'], ['L', 'L']]:
            with self.assertRaises(ValueError):
                model.evaluate(flags, replay._read('model'))

    def test_cli_and_replay_share_the_same_model_pin(self):
        expected = model.parameters()
        original = model.PARAMS.read_bytes().replace(b'\r\n', b'\n')
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'parameters.json'
            with patch.object(model, 'PARAMS', path):
                path.write_bytes(original.replace(b'\n', b'\r\n'))
                self.assertEqual(model.parameters(), expected)
                path.write_bytes(original + b' ')
                with self.assertRaises(ValueError):
                    model.parameters()
                with self.assertRaises(ValueError):
                    replay._read('model')

    def test_margin_explains_decision(self):
        row = model.evaluate(['deck', 'explicit', 'competing', 'competing_explicit'],
                             replay._read('model'))
        best, other = row['labels']['loops'], row['runner_up']
        self.assertAlmostEqual(sum(row['contributions'].values()), row['margin'])
        self.assertAlmostEqual(log(row['scores'][best]/row['scores'][other]), row['margin'])


class LoopReplayTests(unittest.TestCase):
    def test_historical_training_and_weights(self):
        self.assertEqual(fit.target('RAYY', 0), 'C')
        self.assertEqual(fit.target('RAYY', 1), 'S')
        self.assertIsNone(fit.target('AAN?', 1))
        with self.assertRaises(ValueError):
            fit.target('RANN', 0)
        train = replay.training()
        self.assertEqual(len(train), 835)
        self.assertEqual(fit.fit(train), replay._read('model'))

    def test_first_panel(self):
        report = replay.report(replay._read('model'))
        self.assertFalse(report['primary_passed'])
        self.assertEqual(report['pooled']['counts'], dict(C=79, S=20, N=88))
        self.assertEqual(report['pooled']['unresolved'], 11)
        self.assertEqual(report['agreement']['both_resolved'], 89)
        self.assertEqual(report['agreement']['reference_differs'], 7)
        self.assertEqual(report['agreement']['loops']['both_correct'], 68)
        self.assertAlmostEqual(report['bootstrap']['vs_declaration']['delta'], -.0211576503)
        self.assertLess(report['unresolved_range'][1], 0)

    def test_missing_games_and_training_overlap(self):
        read = replay._read
        for key in ('inputs', 'sampling', 'development', 'ratings'):
            rows = read(key)
            altered = rows[:-1] if key != 'sampling' else [[read('development')[0][0], *rows[0][1:]], *rows[1:]]
            with patch.object(replay, '_read', side_effect=lambda k, c=False: altered if k == key else read(k, c)):
                with self.assertRaises(ValueError, msg=key):
                    if key == 'development':
                        replay.training()
                    else:
                        replay.report(read('model'), draws=10)

    def test_unresolved_f1_extrema(self):
        predictions = {1: dict(en=dict(declaration='C', mechanics='C', loops='C'),
                               zh=dict(declaration='S', mechanics='N', loops='C'))}
        interval = loop_metrics.sensitivity(predictions, {1: dict(en='CC', zh='CS')})
        self.assertAlmostEqual(interval[0], -1/3)
        self.assertAlmostEqual(interval[1], 1/3)

    def test_scope_improves_recall_but_misses_precision_gate_on_fresh_games(self):
        params = replay._read('model')
        report = replay.report(params, True)
        self.assertEqual(report['pooled']['counts'], dict(C=96, S=27, N=45))
        self.assertEqual(report['pooled']['unresolved'], 12)
        self.assertEqual(report['agreement']['both_resolved'], 79)
        scope = report['scope']
        self.assertEqual(scope['agreement']['both_correct'], 57)
        core = scope['pooled']['core']
        baseline = report['pooled']['methods']['declaration']['core']
        self.assertEqual((core['tp'], core['fp'], core['fn']), (87, 12, 9))
        self.assertGreater(scope['vs_declaration']['ci95'][0], 0)
        self.assertLess(core['precision'], baseline['precision'])
        self.assertFalse(scope['primary_passed'])
        self.assertFalse(report['primary_passed'])
        self.assertGreater(scope['unresolved_range'][0], 0)
        self.assertTrue(replay.sampling(True)[1].isdisjoint(replay.sampling(False)[1]))
