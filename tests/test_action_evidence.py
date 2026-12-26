"""Behavioral tests for the bilingual action experiment, independent of the new sample."""
import unittest

from research.scripts import action_evidence as a
from research.scripts import gameplay_roles


def case(tags=(1664, 3799, 19, 21, 492), text=''):
    from steam_library_toolkit.classification import descriptions
    return gameplay_roles.calibration.model.extract(['Action'], list(tags), descriptions.extract_hits(text, ''))


class BilingualActionTests(unittest.TestCase):
    def test_action_objects_and_phrases_are_separate(self):
        examples = [
            ('Solve pixel puzzles', '破解重重烧脑谜题', 'qualified_puzzle'),
            ('Escape puzzle rooms', '解开谜题逃出密室', 'escape_rooms'),
            ('Deduce the meanings of words', '推测出每个单词的含义', 'decode_words'),
            ('Match evidence with statements', '找出证词中的漏洞', 'match_testimony'),
            ('Drag them into the correct order', '按正确的顺序排列', 'arrange_objects'),
            ('Combine two words to create items', '组合两个单词生成道具', 'combine_words'),
            ('Piece together the story from letters', '从信件拼凑出过去', 'reconstruct_story'),
            ('Discover different paths based on your choices', '根据玩家的选择解锁不同分支', 'branch_by_choice'),
            ('Beat all enemies to clear the stage', '打败全部怪物即可过关', 'clear_stage'),
            ('Jump across moving gaps', '跳过致命的陷阱', 'cross_obstacles'),
            ('Aim every shot', '瞄准屏幕上的目标', 'aim_in_game'),
            ('Master a fighting style', '掌握不同的格斗风格', 'master_style'),
            ('Branching gameplay paths', '剧情分支', 'story_branches'),
            ('A walking simulator', '步行模拟器', 'walking_sim'),
            ('A deduction game', '推理解谜游戏', 'deduction_game'),
            ('Hack-n-slash', '砍杀游戏', 'action_style'),
            ('Side-scrolling shooter', '俯视角射击', 'shooter_style'),
        ]
        for en, zh, cue in examples:
            with self.subTest(cue=cue):
                evidence = a.signals(en, '', '游玩这款游戏时可以体验到' + zh)
                a.validate(evidence)
                for lang in ('en', 'zh'):
                    self.assertIn(cue, [x['cue'] for x in evidence[lang]])
                    for hit in evidence[lang]:
                        self.assertEqual(hit['kind'], 'phrase' if hit['cue'] in a._PHRASES else 'action')

    def test_non_chinese_fields_cannot_be_counted_twice(self):
        zh = '玩家可以在这个世界探索，解决各种谜题。'
        for fallback in (None, '', 'Solve pixel puzzles.', '谜题', 'A walking simulator with 中文标点',
                         'プレイヤーはこの世界を探索する。解开谜题。'):
            item = a.signals('Solve pixel puzzles.', '', fallback, zh)
            self.assertEqual(item['zh_fields'], ['about_the_game'])
            self.assertTrue(item['zh'])
            self.assertEqual({h['field'] for h in item['zh']}, {'about_the_game'})
        # Terms in an English sentence inside a Chinese field do not count as Chinese matches.
        self.assertFalse(a.signals(zh_short='请仔细阅读下面的游戏介绍了解不同的玩法。Solve pixel puzzles.')['zh'])
        self.assertFalse(a.signals(en_short=zh)['en'])

    def test_negation_mode_enemy_and_flavor_text(self):
        for t in ('In survival mode; an arcade shooter.', 'Optional mini-game: solve visual puzzles.',
                  'You never solve pixel puzzles.', 'Enemies shoot targets.', 'Inspired by a zombie shooter.',
                  'Dodge bullets as waves approach.', 'Many endings await.', 'Fight your way to the truth.',
                  'Drag a window into view.', 'Puzzle pieces in the background.'):
            with self.subTest(text=t):
                self.assertFalse(a.signals(t)['en'])
        for t in ('无需破解重重烧脑谜题就能顺利抵达终点。', '额外挑战模式：跳过致命的陷阱。',
                  '游戏中的背景故事讲述了如何通过信件还原过去。'):
            self.assertTrue(a.usable_chinese(t))
            self.assertFalse(a.signals(zh_short=t)['zh'])

    def test_one_candidate_corroborated_by_a_top_tag(self):
        c = case()
        self.assertTrue(c.eligible)
        en = 'Solve pixel puzzles.'
        zh = '玩家可以在这个世界探索，破解重重烧脑谜题。'
        for short, local, why in ((en, '', 'english_only'), ('', zh, 'chinese_only'), (en, zh, 'both')):
            hits = a.signals(short, '', local)
            d = a.decide(c, [], hits)
            self.assertEqual((d['roles'], d['bilingual'], d['reason']), (a.A, a.P, why))
            self.assertEqual(d['english'], a.P if short else a.A)
        self.assertEqual(a.signals(en), a.signals(en * 50))
        d = a.decide(c, [], a.signals('A side-scrolling shooter'))
        self.assertEqual((d['bilingual'], d['reason']), (a.A, 'no_matching_tag'))

    def test_conflicts_abstain_including_one_against_many(self):
        en = 'Solve pixel puzzles. Match evidence with statements.'
        zh = '你可以自由探索这款游戏的多线剧情。'
        d = a.decide(case(), [], a.signals(en, '', zh))
        self.assertEqual((d['english'], d['bilingual'], d['reason']), (a.P, a.A, 'language_conflict'))
        d = a.decide(case(), [], a.signals(en, 'A branching narrative.'))
        self.assertEqual((d['english'], d['bilingual'], d['reason']), (a.A, a.A, 'multiple_categories'))

    def test_existing_evidence_wins_and_untrusted_records_fail_closed(self):
        h = a.signals('Solve pixel puzzles.')
        for c, prior in ((case(), gameplay_roles.signals('A visual novel presentation.')),
                         (case(text='A puzzle game'), []), (case(tags=(1664, 19, 21, 9, 492)), [])):
            d = a.decide(c, prior, h)
            self.assertEqual((d['reason'], d['bilingual'], d['english']), ('outside_scope', d['roles'], d['roles']))
        hit = h['en'][0]
        for bad in (dict(h, title='X'), dict(h, en=[hit, hit]), dict(h, zh=[hit]),
                    dict(h, zh_fields=['title']), dict(h, zh_fields=['short_description'] * 2),
                    dict(h, en=[dict(hit, category=a.A)]), dict(h, en=[dict(hit, kind='phrase')]),
                    dict(h, en=[dict(hit, cue='unknown')]), dict(h, en=[dict(hit, raw_text='X')])):
            with self.assertRaises(ValueError):
                a.decide(case(), [], bad)
