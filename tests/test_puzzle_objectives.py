"""Synthetic bilingual objectives and their interaction with frozen policies."""
import unittest

from research.scripts import puzzle_objectives as p


A, N, P = p.actions.A, p.N, p.P
TAGS = (3799, 1664, 6129, 19, 21)  # First recognized tag is narrative, strict majority puzzle.
STORY = 'Your responses change the ending.'
REPORT = 'Report anomalies.'
ZH_STORY = '每次对话结束后，你的回答会决定结局。'
ZH_REPORT = '玩家需要在走廊里找出异常现象。'


def predict(en='', zh='', tags=TAGS):
    hits = p.ab.core.descriptions.extract_hits(en, '')
    roles = p.actions.roles.signals(en)
    evidence = p.actions.signals(en, '', zh)
    return p.decide(['Action'], list(tags), hits, roles, evidence, p.signals(en, '', zh))


class ObjectiveSignalsTests(unittest.TestCase):
    def test_objectives_in_either_language_carry_the_original_field(self):
        examples = (
            ('spot_anomaly', REPORT, ZH_REPORT, P),
            ('spot_difference', 'Find the differences between these images.', '玩家需要仔细寻找两幅画面之间的不同。', P),
            ('hidden_object_goal', 'Find all hidden items.', '观察整个房间并且收集所有隐藏的道具。', P),
            ('puzzle_progress', 'Solve all the puzzles.', '玩家需要解开每个机关谜题。', P),
            ('dialogue_consequence', STORY, ZH_STORY, N),
        )
        for cue, en, zh, label in examples:
            with self.subTest(cue=cue):
                records = p.signals(en * 3, '', '', zh * 3)
                self.assertEqual(records, [
                    dict(language='en', field='short_description', cue=cue, category=label),
                    dict(language='zh', field='about_the_game', cue=cue, category=label),
                ])
                p.validate(records, p.actions.signals(en, '', '', zh))
                for result in (predict(en), predict(zh=zh), predict(en, zh)):
                    self.assertEqual(result['baseline_reason'], 'no_evidence')
                    self.assertEqual(result['reason'], 'puzzle_goal' if label == P else 'story_decision')
                    self.assertEqual(result['choices'], dict(full=A, majority=P, objective=label, combined=label))

    def test_nonplayer_optional_negated_and_generic_descriptions(self):
        for en in ('No need to spot anomalies or solve each puzzle.', 'Your decisions will not determine the ending.',
                   'Optional mini-game: find all hidden items.', 'In challenge mode; report anomalies.',
                   'An enemy can spot anomalies.', 'Enemies report anomalies.', 'Watch detectives report anomalies.',
                   'Background story: find all hidden items.', 'The system will automatically report anomalies.',
                   'A walking simulator. A branching narrative.', 'A deduction game.', 'Solve eachpuzzle.',
                   'Observe a mystery. Hidden objects. Multiple endings. Dialogue options.'):
            with self.subTest(en=en):
                self.assertEqual(p.signals(en), [])
        for zh in ('这一关不需要解开每个机关谜题。', '在这个世界无需收集所有隐藏的道具。', '在此可选模式中你可以寻找异常。',
                   '前方的敌人可以自行上报异常现象。', '这个背景故事描述了他们如何上报异常。', '这是一款步行模拟器，具有多个结局。',
                   '在这个场景里科学家会负责寻找异常。', '这只是一个游戏示例，寻找异常现象。'):
            with self.subTest(zh=zh):
                self.assertTrue(p.actions.usable_chinese(zh))
                self.assertEqual(p.signals(zh_short=zh), [])
        self.assertEqual(p.signals('Watch for anomalies.'), p.signals(REPORT))
        self.assertEqual(p.signals('Do not report anomalies, but ' + STORY), p.signals(STORY))

    def test_subject_prohibition_adverb_and_plural_endings(self):
        for text in ('In this walking simulator, guards report anomalies.',
                     'A walking simulator. You are forbidden to report anomalies.'):
            self.assertEqual(p.signals(text), [])
        for zh in ('请在走廊里寻找异常美丽的风景。', '警卫负责报告异常情况，请不要靠近。', '在此走廊内禁止玩家报告异常。'):
            self.assertTrue(p.actions.usable_chinese(zh))
            self.assertEqual(p.signals(zh_short=zh), [])
        for ending in ('ending', 'endings'):
            decision = predict('Report anomalies. Your decisions will affect the ' + ending + '.')
            self.assertEqual(decision['reason'], 'conflicting_objectives')
            self.assertEqual(decision['choices']['combined'], decision['choices']['full'])

    def test_prohibitions_keep_earlier_or_contrasting_player_goals(self):
        for zh in ('进入游戏之后请勿报告异常现象。', '进入大厅之后切勿寻找隐藏物品。',
                   '开始任务以后勿解开每个谜题。'):
            with self.subTest(zh=zh):
                self.assertTrue(p.actions.usable_chinese(zh))
                self.assertEqual(p.signals(zh_short=zh), [])
        for zh in ('你的决定会影响结局，请勿报告异常现象。', '请勿报告异常现象，但你的回答会影响结局。'):
            self.assertEqual(p.signals(zh_short=zh), p.signals(zh_short=ZH_STORY))

    def test_actions_must_be_instructions_or_player_tasks(self):
        for en in ('A walking simulator. Guards are trained to report anomalies.',
                   'The attendants must watch for anomalies.', 'They solve every puzzle.',
                   'Officials are asked to find all hidden objects.',
                   'Two visitors compare the pictures to find differences.',
                   'They choose replies to change the story.'):
            with self.subTest(en=en):
                self.assertEqual(p.signals(en), [])
        result = predict('A walking simulator. Guards are trained to report anomalies.')
        self.assertEqual(result['reason'], 'no_objective')
        self.assertEqual(result['choices']['objective'], N)
        for en in ('Watch for anomalies.', 'As a guard, watch for anomalies.',
                   'In this walking simulator you must watch for anomalies.',
                   'Players are trained to report anomalies.', 'Your task is to detect anomalies.',
                   'They report anomalies, but you must watch for anomalies.'):
            with self.subTest(en=en):
                self.assertEqual(p.signals(en), p.signals(REPORT))

    def test_reported_actions_and_negated_goals_are_not_player_instructions(self):
        self.assertFalse(p.signals('Guards patrol the halls, report anomalies and return to their posts.'))
        for text in ('值班的警卫需要报告异常现象。', '找到隐藏物品并非本作的目标。'):
            self.assertFalse(p.signals(zh_short=text))

    def test_decision_owner_must_be_the_player(self):
        for en in ('The mayor’s decisions shape the plot.', "The captain's responses affect the ending.",
                   "The visitors' dialogue choices change the story.", 'Their decisions determine the ending.'):
            with self.subTest(en=en):
                self.assertEqual(p.signals(en), [])
        for en in ('Your decisions shape the plot.', "The player's responses affect the ending.",
                   'Players’ dialogue choices change the story.', 'Choose your replies to change the story.'):
            with self.subTest(en=en):
                self.assertEqual(p.signals(en), p.signals(STORY))
        self.assertEqual(p.signals(zh_short='这位市长的对话选择会影响剧情发展。'), [])
        self.assertEqual(p.signals(zh_short='玩家的对话选择会影响剧情发展。'), p.signals(zh_short=ZH_STORY))

    def test_player_purpose_and_progression_requirements(self):
        for text in ('Use your scanners to detect visual anomalies.',
                     'You must rely on your senses to spot subtle anomalies.',
                     'The only way to progress is to identify any anomalies.',
                     'The game asks you to check for anomalies.',
                     'You will need to watch for anomalies.'):
            with self.subTest(text=text):
                self.assertEqual(p.signals(text), p.signals(REPORT))
        for text in ('Tap into your knowledge of numbers to solve all puzzles.',
                     'The way to escape is to solve each puzzle.',
                     'The guide instructs players to solve every puzzle.'):
            with self.subTest(text=text):
                self.assertEqual(p.signals(text), p.signals('Solve each puzzle.'))
        for text in ('The visitors use your scanners to detect anomalies.',
                     'Ask your assistants to detect anomalies.',
                     'The guide asks the tourists to solve every puzzle.',
                     'The only way to lose is to solve all puzzles.'):
            with self.subTest(text=text):
                self.assertEqual(p.signals(text), [])

    def test_locale_fallbacks_and_missing_fields_never_supply_extra_evidence(self):
        for missing in (None, '', '找出异常', REPORT, 'このゲームではプレイヤーが走廊里找出异常现象。'):
            with self.subTest(missing=missing):
                self.assertEqual(p.signals(REPORT, None, missing), p.signals(REPORT))
                self.assertEqual(p.signals(None, None, missing, ZH_STORY), p.signals(zh_long=ZH_STORY))
        mixed = '欢迎来到这个充满秘密的世界，准备好开始新的冒险。' + REPORT
        self.assertTrue(p.actions.usable_chinese(mixed))
        self.assertEqual(p.signals(ZH_STORY, '', mixed), [])

    def test_invalid_records_are_rejected_even_before_an_out_of_scope_return(self):
        evidence = p.actions.signals(REPORT, '', '', ZH_REPORT)
        en, zh = p.signals(REPORT, '', '', ZH_REPORT)
        for bad in (None, en, [None], [en, en], [zh, zh], [dict(en, language='de')], [dict(en, field='title')],
                    [dict(en, category=N)], [dict(en, cue='unknown')], [dict(en, cue=[])],
                    [dict(en, raw=REPORT)], [dict(zh, field='short_description')], [dict(en, language='zh')]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                p.decide(['Action'], [1774, 1663, 1646, 19, 21], [], [], evidence, bad)
        with self.assertRaises(ValueError):
            p.validate([zh], p.actions.signals())


class ObjectivePolicyTests(unittest.TestCase):
    def test_walking_style_alone_does_not_veto_a_concrete_goal(self):
        for result in (predict('A walking simulator. ' + REPORT), predict('A walking simulator.', ZH_REPORT),
                       predict(zh='玩家可以在这款步行模拟器中上报异常。')):
            self.assertEqual(result['reason'], 'puzzle_goal')
            self.assertEqual(result['choices'], dict(full=N, majority=N, objective=P, combined=P))
        for phrase, label in (('A walking simulator.', N), ('A deduction game.', P), ('A branching narrative.', N)):
            result = predict(phrase)
            self.assertEqual(result['reason'], 'no_objective')
            self.assertEqual(set(result['choices'].values()), {label})

    def test_other_prior_phrases_and_actions_cannot_be_overruled(self):
        for en, label in (('A walking simulator. A branching story. ' + REPORT, N),
                          ('Piece together the story from letters. ' + REPORT, N),
                          ('A deduction game. ' + STORY, P), ('Solve pixel puzzles. ' + STORY, P)):
            with self.subTest(en=en):
                result = predict(en)
                self.assertEqual(result['reason'], 'conflicting_objectives')
                self.assertEqual(set(result['choices'].values()), {label})

    def test_conflict_blocks_majority_even_if_several_cues_support_it(self):
        many = 'Find all hidden items. Solve all the puzzles. ' + REPORT * 10
        for result in (predict(many + STORY), predict(many, ZH_STORY), predict(STORY, ZH_REPORT)):
            self.assertEqual(result['reason'], 'conflicting_objectives')
            self.assertEqual(result['choices'], dict(full=A, majority=P, objective=A, combined=A))

    def test_old_conflicts_and_unsupported_actions_stay_closed(self):
        for en, zh, why in (('A walking simulator. Solve pixel puzzles.', '', 'multiple_categories'),
                            ('A walking simulator.', '请在游戏中仔细查找并破解重重烧脑谜题。', 'language_conflict'),
                            ('Aim every shot.', '', 'no_matching_tag')):
            with self.subTest(why=why):
                result = predict(en + ' ' + REPORT, zh)
                self.assertEqual((result['baseline_reason'], result['reason']), (why, 'prior_conflict'))
                self.assertEqual(set(result['choices'].values()), {A})

    def test_prior_description_or_role_and_missing_mixed_tags_limit_scope(self):
        for en, label in (('A visual novel. ', N), ('Story is central. ', A)):
            result = predict(en + REPORT)
            self.assertEqual((result['baseline_reason'], result['reason']), ('outside_scope', 'outside_scope'))
            self.assertEqual(set(result['choices'].values()), {label})
        for tags, en, majority in (([1664, 6129, 1774, 19, 21], REPORT, P),
                                   ([3799, 11014, 1774, 19, 21], STORY, N)):
            result = predict(en, tags=tags)
            self.assertEqual((result['baseline_reason'], result['reason']), ('no_evidence', 'outside_scope'))
            self.assertEqual(result['choices'], dict(full=A, majority=majority, objective=A, combined=majority))

    def test_no_objective_uses_strict_majority_of_recognized_tags_regardless_of_first(self):
        for tags, rank, first, majority in ((TAGS, 1, N, P), ([19, 21, 1664, 3799, 11014], 3, P, N),
                                            ([3799, 1664, 19, 21, 492], 1, N, None),
                                            ([1664, 3799, 6129, 1774, 19], 1, P, None)):
            with self.subTest(tags=tags):
                result = predict(tags=tags)
                self.assertEqual(result['reason'], 'no_objective')
                match = result['matches'][0]
                self.assertEqual((match['rank'], match['category'], result['majority']), (rank, first, majority))
                self.assertEqual(result['choices'], dict(full=A, majority=majority or A,
                                                         objective=A, combined=majority or A))
        with self.assertRaises(ValueError):
            predict(tags=[3799, 1664, 1664, 19, 21])
