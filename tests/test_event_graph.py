"""Synthetic Chinese sentences, hand-marked offsets, no external data or models."""
import unittest

from research.scripts import action_chains as chains, edge_experiment as experiment, edge_methods as methods
from research.scripts import event_graph as graph, predicate_pairs as pairs


def span(text, word):
    start = text.index(word)
    return [start, start + len(word)]


class EventGraph(unittest.TestCase):
    def test_directed_endpoints_and_cues(self):
        cases = (
            ('你命令工人建造木桥。', '命令', 'D', '建造', '工人'),
            ('你按下开关后，大门自动打开。', '按下', 'T', '打开', '自动'),
            ('你收集木材，再用木材建造房屋。', '收集', 'R', '建造', '用'),
            ('你收集木材，再用它建造房屋。', '收集', 'R', '建造', '用'),
            ('你收集木材，再用石头建造房屋。', '收集', 'S', '建造', '再'),
            ('你收集木材以便修复木桥。', '收集', 'P', '修复', '以便'),
            ('为了修复木桥，你收集木材。', '收集', 'P', '修复', '为了'),
            ('你收集木材并且建造房屋。', '收集', 'A', '建造', '并且'),
        )
        for text, left, kind, right, cue in cases:
            with self.subTest(text=text):
                row = graph.extract(text)
                edge = [*span(text, left), kind, *span(text, right)]
                self.assertEqual(row['pick'], span(text, left))
                self.assertEqual(row['edges'], [edge])
                link, = row['links']
                self.assertEqual((link['edge'], link['cue']), (edge, span(text, cue)))

    def test_repeated_verb_and_sentence_offsets(self):
        text = '🧭。你先收集木材，然后收集石头。'
        row = graph.extract(text)
        self.assertEqual(row['pick'], [4, 6])
        self.assertEqual(row['edges'], [[4, 6, 'S', 11, 13]])
        self.assertEqual(row['links'][0]['cue'], [9, 11])
        self.assertEqual([n['span'] for n in row['nodes']], [[4, 6], [11, 13]])

    def test_first_choice_can_recover_an_explicit_player_action(self):
        votes = experiment.predict('你可以取得钥匙。')
        self.assertEqual(votes['syntax']['pick'], ['N'])
        self.assertEqual(votes['graph'], dict(pick=[3, 5], edges=[]))
        self.assertEqual(graph.extract('你不能取得钥匙。')['pick'], ['N'])

    def test_restore_older_specific_choice_only_if_playable(self):
        for text, expected in (('你使用装备，然后建造木桥。', '建造'),
                               ('你使用装备并命令工人建造木桥。', '使用')):
            with self.subTest(text=text):
                base = graph.base.extract(text, syntax=True)
                self.assertEqual(base['selected'], span(text, '使用'))
                self.assertEqual(base['previous'], span(text, '建造'))
                self.assertEqual(graph.extract(text)['pick'], span(text, expected))

    def test_negated_list_nonplayer_and_trailer(self):
        for text in ('你不能收集木材、制作工具、建造房屋。', '其他玩家收集木材并建造房屋。',
                     '预告片中你收集木材并建造房屋。'):
            with self.subTest(text=text):
                tags = [span(text, w) for w in ('收集', '制作', '建造') if w in text]
                for row in (graph.extract(text), chains.extract(text, tags), pairs.extract(text, tags)):
                    self.assertEqual((row['pick'], row['edges']), (['N'], []))

    def test_mask_before_extraction_preserves_offsets_and_digest(self):
        prefix = 'https://example.org/你收集木材并建造木桥 AppID=123456'
        text = prefix + '。你修复木桥。'
        snippets = [dict(lang='zh', text=text)]
        report = graph.inspect(snippets)
        self.assertFalse(report['production_enabled'])
        row, = report['rows']
        self.assertEqual(row['pick'], span(text, '修复'))
        self.assertEqual([n['span'] for n in row['nodes']], [row['pick']])
        self.assertEqual(row['edges'], [])
        result = experiment.compare(snippets, draws=20)
        self.assertEqual(result['digest'], report['digest'])
        self.assertEqual(result['unit'], 'sentence')
        self.assertFalse(result['independence_verified'])
        self.assertFalse(result['production_enabled'])
        self.assertEqual(set(result['scores']), {'pick', 'edges'})
        for score in result['scores'].values():
            self.assertEqual(score['missing'], 1)
            self.assertNotIn('paired', score)
            self.assertEqual(set(score['methods']), set(experiment.METHODS))
        self.assertNotIn('123456', str(report))

    def test_reject_invalid_decks(self):
        for data in ([], [dict(lang='en', text='Play')], [dict(lang='zh', text='AppID=123456')],
                     [dict(lang='zh', text='你' * 361)], [dict(lang='zh', text='你', game=1)]):
            with self.subTest(data=data), self.assertRaises(ValueError):
                graph.inspect(data)


class ActionPairs(unittest.TestCase):
    def test_coordination_recovers_middle_and_removes_shortcut(self):
        text = '你收集木材、抚摸猫咪、建造房屋。'
        row = chains.extract(text)
        self.assertEqual(row['edges'], [[1, 3, 'A', 6, 8], [6, 8, 'A', 11, 13]])
        middle = next(n for n in row['nodes'] if n['span'] == [6, 8])
        self.assertTrue(middle['inferred'] and middle['player'])
        self.assertEqual(row['pick'], [1, 3])
        self.assertEqual(chains.extract('你收集木材、抚摸猫咪、不能建造房屋。')['edges'],
                         [[1, 3, 'A', 6, 8]])

    def test_tagged_pairs_do_not_need_a_pick(self):
        text = '为了烘焙蛋糕，揉搓面团。'
        row = pairs.extract(text, [[2, 4], [7, 9]])
        self.assertEqual(row['pick'], ['N'])
        self.assertEqual(row['links'], [dict(edge=[7, 9, 'P', 2, 4], cue=[0, 2], source='tag_pair')])

    def test_no_cross_sentence_edges_or_foreign_actor(self):
        for separator in ('。然后', '！然后', '；然后', '\n然后', '，敌人', '，不能'):
            text = '揉搓面团' + separator + '烘焙蛋糕。'
            with self.subTest(text=text):
                row = pairs.extract(text, [span(text, w) for w in ('揉搓', '烘焙')])
                self.assertEqual(row['edges'], [])

    def test_reject_invalid_tags(self):
        text = '揉搓面团并烘焙蛋糕。'
        for tag in ([], [0], [False, 2], [1, 2.0], [-1, 2], [1, 1], [0, len(text)+1]):
            for extract in (chains.extract, pairs.extract):
                with self.subTest(tag=tag, extract=extract), self.assertRaises(ValueError):
                    extract(text, [tag])
        for tags in ([[0, 2], [1, 3]], [[5, 7], [0, 2]], [[0, 2], [0, 2]]):
            with self.subTest(tags=tags), self.assertRaises(ValueError):
                pairs.extract(text, tags)

    def test_consensus_requires_the_same_pair(self):
        text = '揉搓面团，然后烘焙蛋糕。'
        tags = [[0, 2], [7, 9]]
        self.assertEqual(set(methods.predict(text)), set(methods.RULES))
        with self.assertRaises(ValueError):
            methods.predict(text, dict(jieba=tags))
        votes = methods.predict(text, dict(jieba=tags, ud=[]))
        self.assertEqual(set(votes), set(methods.STRUCTURE))
        self.assertEqual(votes['pairs_jieba']['edges'], [[0, 2, 'S', 7, 9]])
        self.assertEqual(votes['consensus']['edges'], [])
        both = methods.predict(text, dict(jieba=tags, ud=tags))
        self.assertEqual(both['consensus'], votes['pairs_jieba'])

    def test_models_can_only_discard_graph_edges(self):
        votes = experiment.predict('你收集木材并建造房屋。你按下开关后，大门自动打开。')
        labels = dict(mini='A', e5='T', xnli='R')
        filtered = experiment.filtered(votes, labels)
        for method, edges in (('mini', [[1, 3, 'A', 6, 8]]), ('e5', [[12, 14, 'T', 22, 24]]), ('xnli', [])):
            self.assertEqual(filtered[method], dict(pick=[1, 3], edges=edges))
        self.assertEqual(len(votes['graph']['edges']), 2)
        for bad in ({}, dict(labels, mini='?'), dict(labels, extra='A')):
            with self.subTest(labels=bad), self.assertRaises(ValueError):
                experiment.filtered(votes, bad)
