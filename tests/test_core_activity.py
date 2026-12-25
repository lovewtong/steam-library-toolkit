"""Check player tasks, evidence attribution, vetoes and separate secondary hints."""
import unittest

from research.scripts import activity_evidence as cues, benchmark_activity as bench


A, P, S, RPG = cues.A, cues.P, cues.S, cues.RPG
SHOOTER = [1774, 5395, 19, 21, 63]
PLATFORM = [5537, 1625, 19, 21, 63]
COMBAT = [4231, 1743, 19, 21, 63]
TEXT = 'A 3D platformer. Shoot enemies. An arcade shooter.'


def example(text, tags=SHOOTER, zh='', genres=('Action',)):
    return dict(appid=1, state='available', genres=list(genres), tags=tags,
                hits=bench.sample.core.descriptions.extract_hits(text),
                roles=cues.actions.roles.signals(text), evidence=cues.actions.signals(text, '', zh),
                puzzle=cues.prior.previous.signals(text, '', zh), activity=cues.signals(text, '', zh))


class ActivityCueTests(unittest.TestCase):
    def test_subject_and_context(self):
        for text in ('The guards shoot enemies.', 'They can solve puzzles.', 'A visitor must solve puzzles.',
                     'You cannot shoot enemies.', 'Never shoot enemies.', 'Optional mode: Shoot enemies.',
                     'In a minigame, shoot enemies.', 'In the bonus mode: shoot enemies.',
                     'An NPC can aim and fire.', 'A trailer: jump between platforms.',
                     'Fans of the arcade shooter should try this.'):
            with self.subTest(text=text):
                self.assertEqual(cues.signals(text), [])
        self.assertEqual(cues.signals('Never jump between platforms, but you must shoot enemies.'),
                         cues.signals('Shoot enemies.'))

    def test_repetition_is_not_a_second_task_and_source_fields_are_retained(self):
        hits = cues.signals('Shoot enemies. Shoot enemies.', 'Players can shoot enemies.',
                            '游戏中玩家需要射击成群的敌人，击倒怪物。')
        self.assertEqual([(x['language'], x['field'], x['cue']) for x in hits],
                         [('en', 'short_description', 'gun_task'), ('en', 'about_the_game', 'gun_task'),
                          ('zh', 'short_description', 'gun_task')])
        self.assertFalse(cues.signals(zh_short='射击敌人。', zh_long='Shoot enemies.'))
        for zh in ('在这款游戏中玩家不得射击敌人，必须尽快逃离。', '游戏中警卫需要射击成群的敌人，保护大门。'):
            self.assertEqual(cues.signals(zh_short=zh), [])

    def test_forged_role_language_or_duplicate_is_rejected(self):
        row = example('Shoot enemies.')
        item, = row['activity']
        for records in (None, [None], [item, item], [dict(item, category=A)], [dict(item, role='focus')],
                        [dict(item, language='zh')], [dict(item, field='title')], [dict(item, extra=1)],
                        [dict(item, cue=[])], [dict(item, language=[])]):
            with self.subTest(records=records), self.assertRaises(ValueError):
                bench.explain(dict(row, activity=records))


class CoreActivityTests(unittest.TestCase):
    def test_action_with_a_frame_can_reopen_an_early_decision(self):
        d = bench.explain(example(TEXT))
        self.assertEqual((d['route'], d['scope'], d['reason']),
                         ('description_unchanged', 'supported_pair', 'task_and_frame'))
        self.assertEqual((d['choices']['cautious'], d['choices']['activity']), (A, S))
        self.assertIsNone(d['secondary'])

    def test_neither_an_unqualified_action_nor_repeated_style_suffices(self):
        for text, tags in [('Aim and shoot.', SHOOTER), ('Solve puzzles.', PLATFORM),
                           ('A 3D platformer. An arcade shooter. An arcade shooter.', SHOOTER)]:
            d = bench.explain(example(text, tags))
            self.assertEqual(d['reason'], 'no_confirmed_activity')
            self.assertEqual(d['choices']['activity'], d['choices']['cautious'])
        self.assertEqual(bench.explain(example('Solve puzzles.', PLATFORM))['choices']['reopened'], P)

    def test_explicit_focus_needs_a_matching_tag(self):
        text = 'A 3D platformer. The main focus is solving puzzles.'
        d = bench.explain(example(text, PLATFORM))
        self.assertEqual((d['reason'], d['choices']['activity']), ('explicit_focus', P))
        other = bench.explain(example(text))
        self.assertEqual((other['reason'], other['choices']['activity']), ('no_activity_tag', A))

    def test_early_return_cannot_hide_a_language_conflict(self):
        d = bench.explain(example(TEXT, zh='在这款游戏里玩家需要解开逻辑谜题，打开门。'))
        self.assertEqual(d['baseline_reason'], 'outside_scope')
        self.assertEqual((d['reason'], d['choices']['activity']), ('prior_conflict', A))
        self.assertIsNone(d['secondary'])

    def test_conflicting_actions_or_focus_keep_prior(self):
        for extra in ('Jump between platforms.', 'Melee combat is the core.'):
            d = bench.explain(example(TEXT + ' ' + extra))
            self.assertEqual(d['reason'], 'competing_activities')
            self.assertEqual(d['choices']['activity'], d['choices']['cautious'])
            self.assertIsNone(d['secondary'])

    def test_secondary_requires_separate_support(self):
        mobility = bench.explain(example(TEXT + ' Your guns are also mobility tools.'))
        self.assertEqual((mobility['choices']['activity'], mobility['secondary']), (S, A))
        combat = 'A fighting game. Use attack buttons to perform attacks. Level up your character.'
        d = bench.explain(example(combat, COMBAT, genres=('RPG', 'Action')))
        self.assertEqual((d['choices']['cautious'], d['choices']['activity'], d['secondary']), (RPG, A, RPG))
        self.assertIsNone(bench.explain(example('Level up your character.', COMBAT))['secondary'])
        self.assertIsNone(bench.explain(example(combat + ' Allocate your skill points.', COMBAT))['secondary'])

    def test_scope_protects_earlier_objectives_and_unrelated_pairs(self):
        for text, tags, scope in [('A puzzle platformer. Report anomalies.', PLATFORM, 'protected_objective'),
                                  ('', PLATFORM, 'tag_fallback'),
                                  ('An arcade shooter. Shoot enemies.', [4231, 1774, 19, 21, 63], 'other_pair')]:
            d = bench.explain(example(text, tags))
            self.assertEqual((d['scope'], d['reason']), (scope, 'outside_scope'))
            self.assertEqual(d['choices']['activity'], d['choices']['cautious'])
            self.assertIsNone(d['secondary'])
