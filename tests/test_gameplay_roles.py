"""Development cases and minimal pairs. No test title or AppID is a prediction feature."""
import unittest

from research.scripts import gameplay_roles as roles
from research.scripts.benchmark_core import FIXTURE, calibration

A, S, P, N = roles.ACTION, roles.SHOOTER, roles.PUZZLE, roles.STORY


class RoleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rows = calibration._read(FIXTURE)[0]['rows']
        cls.cases = {row['appid']: calibration._case(row) for row in rows if row['state'] == 'available'}

    def predict(self, appid, short, long=''):
        return roles.decide(self.cases[appid], roles.signals(short, long))

    def test_previous_misses_replayed_with_paraphrases(self):
        for aid, short, long, previous, new, reason in (
                (3897080, 'Melee combat is central, shooting is supportive.', '', S, A, 'explicit_pair'),
                (1225200, 'Visual novel storytelling.', 'Solve intricate puzzles.', N, P, 'task_over_frame'),
                (4996610, 'An escape-room visual novel.', 'Find clues to escape.', N, P, 'task_over_frame'),
                (3907100, 'An interactive puzzle game.', 'Follow several plot lines.', P, P,
                 'insufficient_relation')):
            with self.subTest(appid=aid):
                d = self.predict(aid, short, long)
                self.assertEqual((d['corroborated'], d['roles'], d['reason']), (previous, new, reason))

    def test_direction_matters_and_mention_order_does_not(self):
        for text in ('Melee-focused shooter. Gunplay plays a supporting role.',
                     'Ranged attacks are secondary, melee combat is central.',
                     '近战为主，射击为辅。', '射击只是辅助。核心玩法是近战。'):
            with self.subTest(text=text):
                d = self.predict(3897080, text)
                self.assertEqual((d['roles'], d['reason']), (A, 'explicit_pair'))
        for text in ('Shooting is central. Melee attacks are optional.', '射击为主，近战为辅。'):
            self.assertEqual(self.predict(3897080, text)['roles'], S)

    def test_guard_can_block_an_unsupported_change_without_picking_an_alternative(self):
        d = self.predict(3897080, 'Gunplay is optional.')
        self.assertEqual((d['guard'], d['roles'], d['reason']), (d['v2'], d['v2'], 'veto'))
        d = self.predict(1225200, 'You must solve puzzles.')
        self.assertEqual((d['guard'], d['roles'], d['reason']), (N, P, 'puzzle_goal'))
        d = self.predict(3907100, 'Your choices shape the story. Puzzles are optional.')
        self.assertEqual((d['roles'], d['reason']), (N, 'choice_over_optional_puzzle'))

    def test_negated_or_local_mode_descriptions_cannot_assign_a_core(self):
        for text in ('This is not a melee-focused game.', 'Melee combat is not central.',
                     'Shooting is central in multiplayer mode.', 'In the challenge mode, solve puzzles to progress.',
                     'In a side quest, you must solve puzzles.', 'Optional mini-game: solve puzzles to escape.',
                     'Watch the hero solve puzzles to escape.', '故事并非以近战为主。', '不主打射击。',
                     '在挑战模式中，射击为主。', '无需解谜才能前进。', '可选小游戏中必须解开谜题。'):
            with self.subTest(text=text):
                self.assertEqual(roles.signals(text), [])
        self.assertEqual([m['cue'] for m in roles.signals('Not melee-focused, but gunplay is central.')],
                         ['shooting_core'])

    def test_frame_is_not_an_action_and_repetition_is_not_an_extra_vote(self):
        self.assertEqual(self.predict(1225200, 'Visual novel presentation.')['roles'], N)
        self.assertEqual(self.predict(1225200, 'Solve puzzles.')['roles'], N)
        self.assertEqual(self.predict(1225200, '视觉小说式叙事。', '破解谜题。')['roles'], P)
        self.assertEqual(self.predict(3907100, '你的选择决定剧情。谜题是可选的。')['roles'], N)
        text = 'Melee-focused. '
        self.assertEqual(roles.signals(text * 20), roles.signals(text))
        self.assertEqual(len(roles.signals(text, text)), 2)

    def test_contradictions_and_unrelated_goals_do_not_create_suggestions(self):
        for a, b in (('Melee-focused.', 'Melee is supportive.'),
                     ('Melee is central.', 'Gunplay is central.'),
                     ('Gunplay is supportive.', 'Gunplay is central.')):
            d = self.predict(3897080, a, b)
            self.assertEqual((d['roles'], d['reason']), (d['v2'], 'conflicting_evidence'))
        d = self.predict(1225200, 'Your choices shape the story.', 'You must solve puzzles.')
        self.assertEqual((d['roles'], d['reason']), (d['guard'], 'conflicting_evidence'))
        d = self.predict(600990, 'Shooting is central. Melee combat is secondary.')
        self.assertNotEqual(d['roles'], S)
        self.assertEqual(d['roles'], d['guard'])

    def test_validation_rejects_forged_or_duplicate_evidence(self):
        hit, = roles.signals('Melee combat is central.')
        for records in ([hit, hit], [dict(hit, category=S)], [dict(hit, role='goal')], [dict(hit, cue='custom')],
                        [dict(hit, field='title')], [dict(hit, raw_text='extra')], [dict(hit, cue=[])], None):
            with self.assertRaises(ValueError):
                roles.decide(self.cases[3897080], records)
