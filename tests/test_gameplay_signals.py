import unittest

from research.scripts.gameplay_signals import ACTIONS, signals


class GameplaySignalTests(unittest.TestCase):
    def test_bilingual_actions(self):
        cases = (
            ('solve_puzzles', '休闲/益智', 'Solve challenging puzzles', '解开谜题'),
            ('match_tiles', '休闲/益智', 'Match three gems', '消除同色方块'),
            ('find_hidden_objects', '休闲/益智', 'Find hidden objects', '寻找隐藏物品'),
            ('navigate_platforms', '动作/冒险', 'Jump from platform to platform', '在平台之间跳跃'),
            ('evade_attacks', '动作/冒险', 'Parry enemy attacks', '格挡敌人的攻击'),
            ('chain_combos', '动作/冒险', 'Chain together combos', '打出华丽的连招'),
            ('craft_shelter', '动作/冒险', 'Build a shelter to survive', '建造庇护所以生存'),
            ('shoot_enemies', '射击', 'Shoot waves of enemies', '击落敌机'),
            ('shoot_targets', '射击', 'Shoot moving targets', '射击移动目标'),
            ('command_units', '策略', 'Command your army', '调遣部队'),
            ('build_deck', '策略', 'Construct your own deck', '构筑卡组'),
            ('place_towers', '策略', 'Place defensive towers', '建造防御塔'),
            ('manage_resources', '策略', 'Manage limited resources', '分配有限的资源'),
            ('run_business', '模拟经营', 'Run your own shop', '经营一家商店'),
            ('grow_crops', '模拟经营', 'Grow crops', '种植农作物'),
            ('build_city', '模拟经营', 'Design a city', '建设一座城市'),
            ('level_character', 'RPG', 'Level up your character', '培养角色'),
            ('allocate_points', 'RPG', 'Allocate stat points', '分配技能点'),
            ('choose_class', 'RPG', 'Choose your starting class', '选择初始职业'),
            ('race_rivals', '体育/竞速', 'Race against other drivers', '在赛道上超车'),
            ('beat_lap_times', '体育/竞速', 'Beat your lap time', '刷新最佳圈速'),
            ('score_goals', '体育/竞速', 'Score goals', '射门得分'),
            ('make_story_choices', '独立/其他', 'Make choices that shape the story', '你的选择将解锁不同结局'),
        )
        self.assertEqual(ACTIONS, {key: category for key, category, _, _ in cases})
        for key, category, en, zh in cases:
            with self.subTest(action=key):
                self.assertRegex(key, r'^[a-z]+(?:_[a-z]+)+$')
                self.assertEqual(signals(en, zh), [
                    {'field': field, 'category': category, 'action': key}
                    for field in ('short_description', 'about_the_game')])

    def test_keep_concurrent_signals_without_raw_text_or_repetition(self):
        hits = signals('PRIVATE ＳＯＬＶＥ  puzzles, 解开谜题。Find hidden objects. Build a deck.', '破解谜题')
        self.assertEqual(hits, [
            {'field': 'short_description', 'category': '休闲/益智', 'action': 'solve_puzzles'},
            {'field': 'short_description', 'category': '休闲/益智', 'action': 'find_hidden_objects'},
            {'field': 'short_description', 'category': '策略', 'action': 'build_deck'},
            {'field': 'about_the_game', 'category': '休闲/益智', 'action': 'solve_puzzles'}])

    def test_skip_unrelated_or_non_player_contexts(self):
        for text in (
            'RPG, shooter, puzzle game, troops, tiles, crops, platformer, visual novel',
            '策略游戏、角色扮演、赛车、故事、剧情分支、平台跳跃、管理模拟',
            'resolve puzzles; solve. puzzles; build a deck of a ship', '管理。资源',
            'No need to solve puzzles or build a deck', 'You won’t manage resources.',
            '不要选择初始职业并分配属性点', '无需种植作物', 'Instead of running, never shoot enemies.',
            'Optional mode: solve puzzles', 'In a mini‑game, you grow crops.', 'Run a shop in a side quest.',
            '可选模式中经营一家商店', '种植作物小游戏', '支线任务里可以建造防御塔',
            'Watch others command troops.', 'Years ago you used to run a shop.',
            '背景故事讲述曾经经营餐厅的主角。', '过场动画中敌人部署军队。',
        ):
            with self.subTest(text=text):
                self.assertEqual(signals(text), [])
        self.assertEqual(signals('solve', 'puzzles'), [])
        self.assertEqual(signals(None, []), [])
        self.assertEqual(signals(), [])

    def test_reset_context_at_clause_boundaries(self):
        hits = signals('Do not grow crops, but solve puzzles. Build a deck without managing a shop.',
                       '无需经营餐厅，而是经营农场。可选模式里种植作物。')
        self.assertEqual([h['action'] for h in hits], ['solve_puzzles', 'build_deck', 'run_business'])
