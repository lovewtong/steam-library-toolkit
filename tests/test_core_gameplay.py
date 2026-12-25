"""Adversarial and paired checks for the primary-gameplay experiment."""
from copy import deepcopy
import unittest
from unittest.mock import patch

from research.scripts import benchmark_core as core
from research.scripts import core_gameplay as gameplay
from research.scripts.gameplay_signals import signals


def example(i=1, short='a puzzle game', long='', tags=None):
    return {'window': 200, 'group': 'mixed', 'appid': i, 'state': 'available',
            'genres': ['Action'], 'tags': tags or [1664, 1625, 19, 21, 492],
            'hits': core.descriptions.extract_hits(short, long), 'actions': signals(short, long),
            'labels': ['休闲/益智'] * 2, 'secondary': [None, None]}


class CoreGameplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fitted = core.calibration.model.fit(core.calibration.development()[0])

    def decisions(self, row):
        core._verify_row(row)
        return core._predict(core.calibration._case(row), row['actions'], self.fitted)

    def test_distinguish_a_title_phrase_from_evidence_of_play(self):
        for text, expected, strict, action in (
                ('', 'no_second_signal', False, False),
                ('A puzzle game', 'long_support', True, False),
                ('Solve puzzles', 'matching_action', True, True),
                ('Optional mode: solve puzzles', 'no_second_signal', False, False),
                ('Solve puzzles and jump across platforms', 'competing_action', False, False),
                ('A puzzle game. Jump across platforms', 'competing_action', False, False)):
            with self.subTest(text=text):
                values, gate = self.decisions(example(long=text))
                self.assertEqual(gate, expected)
                self.assertEqual(values['v2'], '动作/冒险')
                self.assertEqual(values['corroborated'], '休闲/益智')
                self.assertEqual(values['conservative'] == '休闲/益智', strict)
                self.assertEqual(values['action_backed'] == '休闲/益智', action)

    def test_reject_weak_or_extra_evidence_and_protect_v2_decisions(self):
        for row, why in (
                (example(short='FPS', tags=[1663, 1625, 19, 21, 492]), 'no_explicit_summary'),
                (example(long='Solve puzzles', tags=[1664, 1625, 1663, 19, 21]), 'third_category'),
                (example(short='visual novel'), 'no_corroboration'),
                (example(short='puzzle game and visual novel'), 'outside_scope'),
                (example(short='puzzle platformer', tags=[5537, 1625, 19, 21, 492]), 'outside_scope')):
            with self.subTest(gate=why):
                values, gate = self.decisions(row)
                self.assertEqual(gate, why)
                self.assertEqual(values['conservative'], values['v2'])
                self.assertEqual(values['action_backed'], values['v2'])

    def test_a_secondary_match_is_still_an_incorrect_primary(self):
        row = example(long='Solve puzzles')
        baseline = self.decisions(row)
        row.update(labels=['动作/冒险'] * 2, secondary=['休闲/益智'] * 2)
        self.assertEqual(self.decisions(row), baseline)
        rows = [row, dict(example(2), labels=[None, None]), dict(example(3), labels=['RPG', '策略'])]
        report = core.evaluate(rows, self.fitted)
        self.assertEqual([report[k] for k in ('available', 'scored', 'insufficient', 'disagree')], [3, 1, 1, 1])
        result = report['policies'][core.PRIMARY]
        self.assertEqual((result['correct'], result['secondary_only']), (0, 1))
        self.assertEqual(result['vs_v2']['regressed'], 1)
        self.assertEqual(result['vs_v2']['assigned'], 3)
        self.assertEqual(result['vs_v2']['new_secondary_misses'], 1)
        self.assertEqual(report['action_signals']['secondary'], 1)
        self.assertEqual(len(report['counterexamples']), 1)

    def test_invalid_trace_duplicate_or_injected_text_cannot_be_scored(self):
        row = example(long='Solve puzzles')
        signal = row['actions'][0]
        for bad in (dict(name='raw text'), dict(secondary=['休闲/益智', None]),
                    dict(secondary=['RPG']), dict(labels=[None, None], secondary=['RPG', None]),
                    dict(state='too_few_tags'), dict(actions=[signal, signal]),
                    dict(actions=[dict(signal, category='射击')]), dict(actions=[dict(signal, text='private')]),
                    dict(actions=[dict(signal, field='title')]), dict(actions=[dict(signal, action='unknown')])):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                core.evaluate([dict(row, **bad)], self.fitted)
        with self.assertRaises(ValueError):
            core.evaluate([row, row], self.fitted)
        with self.assertRaises(ValueError):
            core.evaluate([], self.fitted)

    def test_public_draw_alignment_and_model_independence(self):
        with patch.object(core.calibration.model, 'fit', return_value=self.fitted) as fit:
            report = core.benchmark()
        self.assertEqual(sum(len(v) for v in fit.call_args.args[0].values()), 182)
        self.assertEqual(report['excluded_ids'], 2224)
        self.assertEqual(report['fixture_sha256'], 'cf3ce021894c062057b4d2249c48f0b97ef492af0171ca5a19b93b182725ae29')
        self.assertEqual(report['primary'], 'corroborated')
        for name, counts, scores, paired in (
                ('general', [48, 48, 3, 0, 45, 20], [16, 26, 31, 33, 33, 33, 31], [2, 2, 0, 0]),
                ('mixed', [128, 127, 16, 3, 108, 65], [36, 51, 43, 59, 52, 47, 46], [16, 10, 1, 3])):
            g = report['groups'][name]
            self.assertEqual([g[k] for k in ('selected', 'available', 'insufficient', 'disagree', 'scored',
                                             'agreed_secondary')], counts)
            self.assertEqual(g['calibrated50_differences'], 0)
            self.assertEqual([g['policies'][k]['correct'] for k in ('table', 'description', 'v2', 'weighted',
                                                                     'corroborated', 'conservative',
                                                                     'action_backed')], scores)
            delta = g['policies'][core.PRIMARY]['vs_v2']
            self.assertEqual([delta[k] for k in ('assigned', 'improved', 'regressed', 'different_miss')], paired)
            self.assertEqual(sum(g['gates'].values()), g['available'])

        mixed = report['groups']['mixed']
        misses = {e['appid'] for e in mixed['counterexamples'] if core.PRIMARY in e['policy_misses']}
        self.assertEqual(misses, {3897080, 1225200, 3907100, 4996610})
        self.assertEqual(mixed['policies'][core.PRIMARY]['vs_v2']['new_secondary_misses'], 2)
        self.assertEqual(mixed['action_signals']['found'], 20)

    def test_explanation_cannot_see_the_answer_or_another_sample(self):
        fixture, _ = core.calibration._read(core.FIXTURE)
        aid = next(r['appid'] for r in fixture['rows'] if r['state'] == 'available')
        with patch.object(core.calibration.model, 'fit', return_value=self.fitted):
            answer = core.benchmark(explain=aid)
            self.assertTrue({'choices', 'gate', 'hits', 'tags', 'actions'} <= answer.keys())
            self.assertFalse({'labels', 'secondary'} & answer.keys())
            with self.assertRaises(ValueError):
                core.benchmark(explain=0)
            altered = deepcopy(fixture)
            altered['rows'][0]['group'] = 'mixed'
            read = core.calibration._read
            with patch.object(core.calibration, '_read', side_effect=lambda p: (altered, 'invalid')
                              if p == core.FIXTURE else read(p)), self.assertRaises(ValueError):
                core.benchmark()


class AnonymousCoreGameplayTests(unittest.TestCase):
    EN = 'Choose a class. Explore the desert and travel between the villages.'
    ZH = '管理有限的资源。穿越荒芜的沙漠，沿途寻找水源，并在各个村庄之间运送货物。'

    def setUp(self):
        self.pair = dict(zh='[title] 角色扮演游戏 ＲＰＧ ' + self.ZH,
                         en='[link] JRPG role-playing game R.P.G ' + self.EN)

    def test_only_distinct_anonymous_prose_survives_masking(self):
        self.assertEqual(gameplay.clean_pair(self.pair), dict(en=self.EN, zh=self.ZH))
        same = self.EN + self.ZH
        invalid = [dict(en=self.EN), dict(self.pair, zh=None), dict(self.pair, en=[self.EN]),
                   dict(self.pair, en='RPG ' * 6 + 'Go'), dict(self.pair, zh='角色扮演游戏' * 6 + '走'),
                   dict(en='RPG ' + same, zh='角色扮演 ' + same)]
        for field in ('appid', 'title', 'tags', 'genres', 'current', 'protected', 'scores', 'actions', 'labels'):
            invalid.append(dict(self.pair, **{field: None}))
        with patch.object(gameplay.runtime, 'load_components') as load:
            for batch in [[], self.pair, *[[self.pair, bad] for bad in invalid]]:
                with self.subTest(batch=batch), self.assertRaises(ValueError):
                    gameplay.encode(batch, None)
            load.assert_not_called()

    def test_masked_duplicates_checked_before_and_after_cutoff(self):
        body = (self.EN + self.ZH) * 12
        invalid = [
            dict(en='[title] ActionRPG ' + body, zh='角色扮演游戏 ' + body.lower().replace(' ', '_')),
            dict(en='RPG ' + body, zh='角色扮演游戏 ' + body),
            dict(en='JRPG ' + body + ' extra', zh='角色扮演 ' + body + ' 其他'),
            dict(en='https://example.org/choose-your-class', zh=self.ZH),
        ]
        with patch.object(gameplay.runtime, 'load_components') as load:
            for pair in invalid:
                with self.subTest(prefix=pair['en'][:12]), self.assertRaises(ValueError):
                    gameplay.encode([self.pair, pair], None)
            load.assert_not_called()

    def test_mask_compounds_links_and_crossing_tokens_without_refilling_window(self):
        for label in ('ActionRPG', 'ＴａｃｔｉｃａｌＲＰＧ', 'ActionRolePlayingGame', 'RPGElements',
                      'RPGmechanics', 'RPGgameplay', 'role.playing.game', 'RPGfeatures', 'RPGsystems', 'JRPGinspired',
                      'http://example.net/side-quests', 'HTTPS://example.net/#RPG', 'www.example.net'):
            with self.subTest(label=label):
                pair = dict(self.pair, en=label + ' ' + self.EN)
                self.assertEqual(gameplay.clean_pair(pair)['en'], self.EN)
        for token in ('ActionRPG', 'https://example.net'):
            text = self.EN.ljust(896) + token + ' Earn XP.'
            self.assertEqual(gameplay.clean_pair(dict(self.pair, en=text))['en'], self.EN)
        self.assertEqual(gameplay.scrub('WarpGate roleplayer'), 'WarpGate roleplayer')
        self.assertEqual(gameplay.scrub('www.example.org，选择职业。'), '，选择职业。')

    def test_both_encoders_receive_only_masked_text_in_both_languages(self):
        calls = []

        def load(models, name):
            def embed(text):
                calls.append((name, text))
                return {'mini': 0, 'e5': 1}[name] + {self.EN: 1, self.ZH: 3}[text]
            return embed, lambda v: {name + '_983': [v] + [0] * 7}

        def contrasts(v, axes):
            return dict(RT=-v / 4, RS=0, RA=v / 4)

        with patch.object(gameplay.runtime, 'load_components', side_effect=load), \
                patch.object(gameplay.play_contrasts, 'directions'), \
                patch.object(gameplay.play_contrasts, 'project', side_effect=contrasts):
            (views, actions), = gameplay.encode([self.pair], None)
        self.assertCountEqual(calls, [(name, text) for name in ('mini', 'e5') for text in (self.EN, self.ZH)])
        # Fixed wire order: en-mini, en-e5, zh-mini, zh-e5. Contrast order: RA, RS, RT.
        self.assertEqual(views, [[[v] + [0] * 7, [v / 4, 0, -v / 4]] for v in (1, 2, 3, 4)])
        self.assertEqual(actions, dict(en=['build', 'specialize'], zh=['manage']))

    def test_player_filter_applies_to_both_generations_of_action_rules(self):
        self.assertEqual(gameplay.actions(dict(
            en='NPCs can earn XP. NPCs can finish side quests, but you shoot enemies.',
            zh='怪物也能解决支线任务。击败敌人获得经验值。')), dict(en=['reflex'], zh=['growth']))

        def cues(clause):
            return gameplay.actions(dict(en='Walk along the river.', zh=clause))['zh']

        self.assertEqual(cues('射击敌人获得经验值。'), ['growth', 'reflex'])
        self.assertEqual(cues('NPC 可以学习技能。'), [])
        self.assertEqual(cues('敌人 也 能 学习技能。'), [])
        for action in ('选择职业', '分配属性点'):
            self.assertEqual(cues(action), ['build', 'specialize'])
            for prefix in ('你不', '你不再', '你无需', '敌人可以', '非玩家角色会', 'NPC也能'):
                with self.subTest(prefix=prefix, action=action):
                    self.assertEqual(cues(prefix + action), [])
                    self.assertEqual(cues(prefix + action + '，但你可以管理资源。'), ['manage'])

    def test_prediction_is_anonymous_read_only_and_counts_each_action_once(self):
        features = [[[[0, 0, .1, 0, 0, 0, 0, 0], [0, 0, 0]] for _ in range(4)],
                    dict(en=['build', 'specialize'], zh=['build', 'specialize'])]
        original = deepcopy(features)
        result = gameplay.predict(features, gameplay.parameters(), gameplay.role_model.parameters())
        self.assertEqual(features, original)
        self.assertEqual(set(result), {'winner', 'scores', 'actions', 'suggestion'})
        self.assertIn(result['winner'], gameplay.cal.CLASSES)
        self.assertEqual(result['actions'], ['build', 'specialize'])
        self.assertIsNone(result['suggestion'])
        scores = result['scores']
        self.assertEqual(set(scores), {'baseline', 'semantic', 'actions', 'secondary', 'any_role'})
        self.assertTrue(all(0 <= p <= 1 for p in scores.values()))
        self.assertAlmostEqual(scores['any_role'], scores['actions'] + scores['secondary'])
        features[1]['zh'] = []
        self.assertEqual(gameplay.unpack(features)[2], gameplay.unpack(original)[2])

    def test_malformed_scores_and_contrasts_are_rejected(self):
        for field, limit in ((0, 100), (1, 2)):
            for bad in (True, '0', None, float('nan'), float('inf'), -limit - .01, limit + .01):
                views = [[[0] * 8, [0] * 3] for _ in range(4)]
                views[-1][field][-1] = bad
                with self.subTest(field=field, bad=bad), self.assertRaises(ValueError):
                    gameplay.unpack([views, dict(en=[], zh=[])])
