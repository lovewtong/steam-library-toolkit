"""Small changes in wording, subject and purpose should have predictable effects."""
import unittest

from research.scripts import benchmark_player_tasks as bench, player_tasks as tasks


sample = bench.sample.prior
A, S, RPG = tasks.A, tasks.S, tasks.RPG
SHOOTER = [4231, 1774, 19, 21, 122]
ACTION = [4231, 1646, 19, 21, 122]


def example(text, zh='', tags=SHOOTER):
    return dict(appid=1, state='available', genres=['Action', 'RPG'], tags=tags,
                hits=sample.prior.core.descriptions.extract_hits(text), roles=sample.gameplay_roles.signals(text),
                evidence=sample.action_evidence.signals(text, '', zh),
                puzzle=sample.puzzle_objectives.signals(text, '', zh),
                activity=sample.prior.activity_evidence.signals(text, '', zh),
                player=tasks.signals(text, '', zh))


def assess(text, zh='', tags=SHOOTER):
    return bench.explain(example(text, zh, tags))['player']


class PlayerEvidenceTests(unittest.TestCase):
    def test_role_and_field_are_attributed(self):
        zh = '在这款游戏中你必须瞄准移动的目标完成任务。'
        hits = tasks.signals('You aim at moving targets.', 'Aim at targets.', zh, '短文本')
        self.assertEqual([(h['language'], h['field'], h['cue']) for h in hits],
                         [('en', 'short_description', 'aimed_play'), ('en', 'about_the_game', 'aimed_play'),
                          ('zh', 'short_description', 'aimed_play')])
        self.assertTrue(all(h['role'] == 'task' and h['category'] == S for h in hits))
        tasks.validate(hits, sample.action_evidence.signals('', '', zh))

    def test_optional_automated_and_nonplayer_actions(self):
        for phrase in ('Enemies aim at targets.', 'Your allies aim at targets.', 'Enemies aim and shoot.',
                       'You never aim at targets.', 'You do not aim at targets.', 'Aim at targets automatically.',
                       'Optional mode: aim at targets.', 'In a cutscene you aim at targets.',
                       'You watch players aim at targets.', 'The camera records every shot you take.',
                       'For example, you aim at targets.', 'Auto-aim means you aim at targets.',
                       'The main character aims at targets.', 'Aim at targets in a mini-game.'):
            with self.subTest(phrase=phrase):
                self.assertEqual(tasks.signals(phrase), [])
                self.assertIsNone(assess('An arcade shooter. ' + phrase)['suggestion'])
        for phrase in ('在额外模式中你需要瞄准移动的目标完成任务。',
                       '在这款游戏中你不需要瞄准移动的目标。',
                       '系统会自动瞄准移动的目标并完成这项任务。'):
            self.assertEqual(tasks.signals('', '', phrase), [])

    def test_role_cannot_be_forged_or_duplicated(self):
        row = example('Line up shots at targets.')
        hit, = row['player']
        for bad in ([hit, hit], [dict(hit, role='focus')], [dict(hit, field='title')],
                    [dict(hit, language='zh')], [dict(hit, cue='raw_text')], [dict(hit, appid=1)],
                    [dict(hit, category=A)], ['string'], None):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                bench.explain(dict(row, player=bad))

    def test_multiple_spellings_are_one_choice(self):
        d = assess('Spend your skill points. Allocate 5 skill points.', '你需要分配自己的技能点数来升级角色。')
        self.assertEqual(d['evidence']['build'], ['points'])
        self.assertIsNone(d['suggestion'])
        for phrase in ('Choose a class and spend 5 skill points.',
                       'Pick one of four hero classes. Invest points into your stats.'):
            self.assertEqual(assess(phrase)['suggestion'], RPG)
        self.assertEqual(assess('', '你需要选择初始职业并分配自己的技能点数。')['suggestion'], RPG)

    def test_subject_change_with_identical_build_actions(self):
        npc = bench.explain(example('NPCs choose a character class. NPCs allocate skill points.'))
        self.assertEqual(npc['previous']['suggestion'], RPG)
        self.assertIsNone(npc['player']['suggestion'])
        self.assertEqual(npc['player']['evidence']['build'], [])
        self.assertEqual(assess('You choose a character class. You allocate skill points.')['suggestion'], RPG)

    def test_role_requires_an_object_or_style(self):
        self.assertIsNone(assess('An arcade shooter.')['suggestion'])
        self.assertIsNone(assess('Aim at moving targets.')['suggestion'])
        self.assertIsNone(assess('A boss battle. Fight waves of enemies.', tags=ACTION)['suggestion'])
        self.assertEqual(assess('Melee combat. Fight waves of enemies.', tags=ACTION)['suggestion'], A)
        self.assertEqual(assess('A precision platformer. Climb steep walls.', tags=ACTION)['suggestion'], A)
        self.assertEqual(assess('An arcade shooter. Cast spells at enemies.')['suggestion'], S)


class UniformConflictTests(unittest.TestCase):
    def test_two_old_routes_now_treat_growth_equally(self):
        results = [bench.explain(example(frame + ' Shoot enemies. Level up your character.'))
                   for frame in ('An arcade shooter.', 'A first-person shooter.')]
        self.assertNotEqual(results[0]['previous_route'], results[1]['previous_route'])
        self.assertEqual([d['previous']['suggestion'] for d in results], [None, S])
        for d in results:
            for policy in ('uniform', 'player'):
                self.assertEqual((d[policy]['suggestion'], d[policy]['secondary']), (S, RPG))
                self.assertEqual(d[policy]['evidence']['candidates'], [S])

    def test_style_change_cannot_overrule_a_real_conflict(self):
        for frame in ('An arcade shooter.', 'A first-person shooter.'):
            text = frame + ' Shoot enemies.'
            for clause in (' Choose your class and level up.', ' Allocate your skill points.'):
                self.assertEqual(assess(text + clause)['reason'], 'competing_activities')
            self.assertEqual(assess(text + ' You must solve all puzzles.')['reason'], 'protected_objective')
            self.assertEqual(assess(text + ' Shooting is secondary.')['reason'], 'competing_activities')
            self.assertEqual(assess(text + ' Parry incoming attacks.')['reason'], 'outside_pair')

    def test_language_growth_and_decisions_have_different_weight(self):
        text = 'An arcade shooter. Shoot enemies.'
        weak = assess(text, '你需要升级角色并且不断增强自己的实力。')
        self.assertEqual((weak['suggestion'], weak['secondary']), (S, RPG))
        d = assess(text, '你需要选择初始职业并分配自己的技能点数。')
        self.assertEqual(d['reason'], 'language_conflict')
        self.assertIsNone(d['suggestion'])
        self.assertIsNone(d['hint'])

    def test_no_double_vote_for_translation_or_repetition(self):
        text = 'An arcade shooter. Aim at targets. Aim at targets.'
        en = assess(text)
        both = assess(text, '在这款游戏中你必须瞄准移动的目标完成任务。')
        for k in ('primary', 'suggestion', 'secondary', 'hint', 'reason'):
            self.assertEqual(en[k], both[k])
        for field in ('tasks', 'candidates'):
            self.assertEqual(both['evidence'][field], [S])
