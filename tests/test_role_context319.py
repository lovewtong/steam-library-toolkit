"""Counterfactual wording pairs. Only synthetic text enters this test."""
import unittest

from research.scripts import audit_role_context, role_context


class RoleContextTests(unittest.TestCase):
    def check(self, en, zh, expected, flags):
        for lang, text in (('en', en), ('zh', zh)):
            with self.subTest(lang=lang, text=text):
                result = role_context.inspect_text(text, lang)
                self.assertEqual(result, dict(
                    original=audit_role_context.inspect_text(text, lang)['original'],
                    contextual=expected, flags=flags))

    def test_mixture_order_is_immaterial(self):
        for en, zh in (
            ('A mix of RPG and racing.', '融合了角色扮演和赛车。'),
            ('A mix of racing and RPG.', '融合了赛车和角色扮演。'),
            ('Combining fantasy RPG with racing.', '将角色扮演与赛车结合。'),
            ('Combining racing with fantasy RPG.', '将赛车与角色扮演结合。'),
            ('A mixture of puzzles and fantasy RPG.', '融合解密和对话的角色扮演游戏。'),
            ('Role-playing mixed with racing.', 'ＲＰＧ与赛车相融合。'),
        ):
            self.check(en, zh, ['hybrid'], ['blend'])

    def test_order_with_compound_role_names(self):
        for en, zh in [('JRPG', 'JRPG'), ('action RPG', '动作 RPG'),
                       ('fantasy role-playing game', '角色扮演游戏'), ('RPG mechanics', 'RPG 元素')]:
            for left, right in [(en, 'music'), ('music', en)]:
                self.assertEqual(role_context.inspect_text(
                    f'Blends {left} with {right}.', 'en')['contextual'], ['hybrid'])
            for left, right in [(zh, '音乐'), ('音乐', zh)]:
                self.assertEqual(role_context.inspect_text(
                    f'结合了{left}和{right}。', 'zh')['contextual'], ['hybrid'])

    def test_awards_need_local_support(self):
        self.check('Winner of the “Best RPG” award.', '荣获“最佳角色扮演游戏”奖项。', [], ['award'])
        self.check('Nominated for Best Indie RPG.', '入围最佳独立角色扮演游戏。', [], ['award'])
        self.check('Best RPG at the Festival Awards.', '年度最佳 RPG 大奖。', [], ['award'])
        self.check('Play the best RPG in the world.', '畅玩全球最佳动作角色扮演游戏。', ['explicit'], [])
        self.check('An award-winning studio brings you a new action RPG.',
                   '获奖工作室推出一款新动作角色扮演游戏。', ['explicit'], [])

    def test_creators_comparisons_and_tools(self):
        self.check('From the creators of an acclaimed RPG.', '出自经典角色扮演游戏的原班人马。', [], ['reference'])
        self.check('Our previous game was an RPG.', '我们的上一部作品是角色扮演游戏。', [], ['reference'])
        self.check('Compared to a classic RPG, combat is faster.', '与许多 RPG 不同，战斗更快。', [], ['reference'])
        self.check('Inspired by tabletop RPGs.', '灵感源于经典角色扮演游戏。', [], ['reference'])
        self.check('A map editor for RPG Maker.', '使用 RPG 制作大师。', [], ['tool'])
        self.check('A new RPG creation kit.', '全新角色扮演游戏创作工具。', [], ['tool'])

    def test_real_declaration_survives_unrelated_mention(self):
        self.check('Winner of Best RPG. This is an action RPG.', '获得最佳 RPG 奖。本作是动作 RPG。',
                   ['explicit'], ['award'])
        self.check('An RPG made with RPG Maker.', '使用 RPG 制作大师开发的角色扮演游戏。',
                   ['explicit'], ['tool'])
        self.check('From the creators of an RPG comes a new JRPG.', '前作是 RPG，新作是动作 RPG。',
                   ['explicit'], ['reference'])
        self.check('From the makers of our last game comes a classic RPG.',
                   '前作团队带来一款经典角色扮演游戏。', ['explicit'], [])
        self.check('An RPG with side quests. Also a mix of RPG and racing.',
                   '一款 RPG。还融合了角色扮演与赛车。', ['explicit', 'hybrid'], ['blend'])

    def test_award_for_something_else(self):
        for text in ('Play the best RPG with award-winning visuals.',
                     'Play the best RPG with prize money.',
                     'A new RPG with an award-winning soundtrack.'):
            self.assertEqual(role_context.inspect_text(text, 'en')['contextual'], ['explicit'])

    def test_reference_list_does_not_make_a_declaration(self):
        for text, lang in [('For fans of classic puzzles, action games and RPGs.', 'en'),
                           ('For fans of puzzles, racing and action RPGs.', 'en'),
                           ('灵感来自解谜，赛车和 RPG。', 'zh')]:
            self.assertEqual(role_context.inspect_text(text, lang)['contextual'], [])
        for text, lang in [('Inspired by racing, this is a classic RPG.', 'en'),
                           ('灵感来自赛车，本作是一款角色扮演游戏。', 'zh')]:
            self.assertEqual(role_context.inspect_text(text, lang)['contextual'], ['explicit'])

    def test_repeated_references_remain_scoped_until_subject_changes(self):
        self.check('For fans of classic RPGs and tactical RPGs.', '灵感来自日式 RPG 和美式 RPG。',
                   [], ['reference'])
        self.check('Inspired by RPGs and JRPGs.', '灵感来自桌面 RPG、日式 RPG 和美式 RPG。',
                   [], ['reference'])
        self.check('Inspired by RPGs and JRPGs, this game is an action RPG.',
                   '灵感来自日式 RPG 和美式 RPG，本作是一款动作 RPG。', ['explicit'], ['reference'])
        self.check('Awarded Best RPG at the annual festival.', '获奖最佳角色扮演游戏。', [], ['award'])

    def test_existing_exclusions_and_weak_statements(self):
        self.check('Not a mix of racing and RPG.', '并非赛车与 RPG 的混合。', [], [])
        self.check('See https://example.org/RPG here.', '网址 https://example.org/RPG。', [], [])
        self.check('RPG elements.', '包含 RPG 元素。', ['hybrid'], [])
        self.check('Action R.P.G.', '动作角色扮演游戏。', ['explicit'], [])
        with self.assertRaises(ValueError):
            role_context.inspect_text('RPG', 'invalid')


if __name__ == '__main__':
    unittest.main()
