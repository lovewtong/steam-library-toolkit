"""Synthetic action graphs and immutable offline scores, never a Steam session."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from research.scripts import benchmark_gameplay_events as bench, event_report, gameplay_events as ev


ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / 'examples' / 'id2-events.json'


def show(text, node):
    return {k: text[slice(*v)] if v else None for k, v in node.items()}


class Events(unittest.TestCase):
    def test_direction_roles_and_chain(self):
        t = '玩家在林中用弓箭射击敌人以保护商队。'
        graph = ev.graph(t)
        self.assertEqual(show(t, graph['nodes'][0]),
                         dict(actor='玩家', tool='弓箭', place='林中', verb='射击', object='敌人'))
        t = '为了打开石门，你将宝石放入凹槽。'
        g = ev.graph(t)
        self.assertEqual(g['selected'], ['G', [11, 13], [2, 4]])
        self.assertEqual(show(t, g['nodes'][0])['object'], '宝石')
        t = '你收集木材来修建哨塔，以便抵御敌军。'
        g = ev.graph(t)
        self.assertEqual([(e['source'], e['target']) for e in g['edges']], [(0, 1), (1, 2)])
        self.assertEqual([show(t, n)['verb'] for n in g['nodes']], ['收集', '修建', '抵御'])

    def test_world_subject_and_repeated_verb(self):
        t = '你点燃草堆后，烟雾会遮挡敌人的视线。'
        g = ev.graph(t)
        self.assertEqual(g['selected'][0], 'R')
        self.assertEqual(show(t, g['nodes'][1])['actor'], '烟雾')
        t = '你收集木材来建造营地。你收集石料来修建哨塔。'
        g = ev.graph(t)
        self.assertEqual(len(g['nodes']), 4)
        self.assertNotEqual(g['nodes'][0]['verb'], g['nodes'][2]['verb'])
        self.assertEqual([e['source'] for e in g['edges']], [0, 2])

    def test_weak_negated_non_player_and_retracted(self):
        for text in ('你绝不使用钥匙来打开大门。', '你按下按钮，结果仍未打开大门。',
                     '你收集燃料来启动发电机，但此机制已移除。', '你收集木材。以便修复木桥。',
                     '敌人收集木材来建造营地。', '你可能收集木材来建造营地。',
                     '你收集木材来建造营地？', '收集木材、修补围墙、探索群山。'):
            with self.subTest(text=text):
                self.assertEqual(ev.graph(text)['selected'], ['N'])

    def test_propagate_uncertainty_even_for_reverse_generation_order(self):
        g = ev.graph('队友按下开关，就能使用钥匙打开宝箱。')
        self.assertEqual(g['selected'], ['N'])
        self.assertEqual([e['status'] for e in g['edges']], ['block', 'uncertain'])

    def test_means_and_modals_do_not_drop_another_actor(self):
        for text, actor, verb in (('村民使用钥匙打开宝箱。', '村民', '使用'),
                                  ('敌人就会收集木材来修建城墙。', '敌人', '收集'),
                                  ('现在村民们使用钥匙打开宝箱。', '村民们', '使用'),
                                  ('所有敌人都会使用钥匙打开宝箱。', '敌人', '使用'),
                                  ('你的敌人使用钥匙打开宝箱。', '敌人', '使用'),
                                  ('你击败敌人后， 守卫使用钥匙打开宝箱。', '守卫', '使用')):
            with self.subTest(text=text):
                g = ev.graph(text)
                self.assertEqual(g['selected'], ['N'])
                self.assertEqual([e['status'] for e in g['edges']], ['block'])
                source = show(text, g['nodes'][g['edges'][0]['source']])
                self.assertEqual((source['actor'], source['verb']), (actor, verb))
        for actor in ('敌人', '你的敌人', '玩家的所有敌人'):
            with self.subTest(actor=actor):
                self.assertEqual(ev.graph(actor+'按下开关后，使用钥匙打开宝箱。')['selected'], ['N'])
        self.assertEqual(ev.graph('你的敌人按下开关后，你使用钥匙打开宝箱。')['selected'],
                         ['G', [11, 13], [15, 17]])

    def test_non_player_result_blocks_only_its_outgoing_action(self):
        for tail in ('敌人就会打开宝箱来获得奖励。', '敌人就会使用钥匙打开宝箱。'):
            text = '你按下开关后，' + tail
            with self.subTest(text=text):
                g = ev.graph(text)
                self.assertEqual(g['selected'], ['R', [1, 3], [11, 13]])
                first, second = g['edges']
                self.assertEqual((first['kind'], first['status']), ('R', 'allow'))
                self.assertEqual((second['kind'], second['status']), ('G', 'block'))
                self.assertEqual(first['target'], second['source'])
                self.assertEqual(show(text, g['nodes'][first['target']])['actor'], '敌人')

    def test_opponent_as_object_does_not_block_player_actions(self):
        for text, kinds in (('你射击敌人来保护村民。', 'G'), ('玩家使用弓箭击败敌人。', 'G'),
                            ('你击败敌人后，使用钥匙打开宝箱。', 'G'),
                            ('你击败敌人就会收集木材来修建城墙。', 'RG'),
                            ('你按下开关后，你就会打开宝箱来获得奖励。', 'RG')):
            with self.subTest(text=text):
                g = ev.graph(text)
                self.assertEqual(g['selected'][0], kinds[0])
                self.assertEqual([(e['kind'], e['status']) for e in g['edges']],
                                 [(k, 'allow') for k in kinds])

    def test_mask_and_inconsistent_selection(self):
        for token in ('[title]', ' ', '[link]'):
            snippets = [dict(lang='zh', text=f'你用{token}打开宝箱，就能获得奖励。')]
            report = ev.inspect(snippets)
            self.assertIsNone(report['rows'][0]['nodes'][0]['tool'])
            self.assertIn('未知', event_report.render(snippets, report))
            self.assertEqual(report['rows'][0]['selected'][0], 'R')
            report['rows'][0]['selected'] = ['N']
            with self.assertRaises(ValueError):
                event_report.render(snippets, report)

    def test_private_cli_no_overwrite_or_raw_text(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)/'events.html'
            args = [sys.executable, str(ROOT/'research/scripts/gameplay_events.py'), '--input', str(EXAMPLE), '--html', str(p)]
            data = json.loads(subprocess.check_output(args, cwd=d))
            self.assertNotIn('text', data['rows'][0])
            self.assertFalse(data['production_enabled'])
            page = p.read_bytes()
            self.assertIn('哨塔', page.decode())
            self.assertNotEqual(subprocess.run(args, cwd=d, capture_output=True).returncode, 0)
            self.assertEqual(p.read_bytes(), page)
        for bad in ([], [dict(lang='zh', text='x', title='y')], [dict(lang='en', text='Go')]):
            with self.assertRaises(ValueError):
                ev.inspect(bad)


class Benchmark(unittest.TestCase):
    def test_frozen_evidence(self):
        r = bench.run(draws=20)
        self.assertFalse(r['production_enabled'] or r['human_verified'] or r['provenance']['archive_verified'])
        self.assertEqual(r['provenance']['verified_exclusions'], 1217)
        self.assertEqual(r['development']['total'], 464)
        self.assertEqual(r['fresh']['total'], 144)
        self.assertEqual(r['fresh']['counts'], dict(G=38, R=18, N=77))
        self.assertEqual(r['fresh']['unresolved'], 11)
        for k, n, hit in zip(bench.METHODS, (24, 13, 27), (10, 7, 11)):
            rec = r['fresh']['methods'][k]
            self.assertEqual((rec['predicted'], rec['hits']), (n, hit))
        self.assertEqual(r['fresh']['changes']['events'], dict(gains=1, losses=4, new_negative_errors=1))
        self.assertEqual(sum(r['fresh']['failure_points'].values()), 56)
        self.assertEqual(r['fresh']['failure_points']['no_pair'], 36)
        self.assertEqual(r['role_probe']['exact_source'], 8)
        self.assertEqual(r['role_probe']['roles']['tool']['support'], 11)
        self.assertEqual(r['role_probe']['roles']['object']['hits'], 4)
        self.assertEqual(r['contrast_dev']['events']['complete'], 14)
        self.assertEqual(r['contrast_fresh']['events']['complete'], 0)
        self.assertFalse(r['gates']['precision'] or r['gates']['contrast'])

    def test_graph_integrity(self):
        nodes = [[[0, 2], None, None, None, None], [[4, 6], None, None, None, None]]
        edges = [['G', 0, 1, [3, 4], 'allow', ['clear']]]
        good = ['G', [0, 2], [4, 6]]
        bench._validate(6, good, nodes, edges)
        for x, y, z in [(['N'], nodes, edges), (good, nodes, []), (good, nodes, [edges[0][:2]+[2]+edges[0][3:]]),
                        (good, nodes+nodes[:1], edges), (good, nodes, [['G', 1, 0, [0, 8], 'allow', []]])]:
            with self.assertRaises(ValueError):
                bench._validate(6, x, y, z)
        with self.assertRaises(ValueError):
            bench.samples(archive=list(range(1, 825)))

    def test_explicit_null_archive_is_not_an_omitted_archive(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/'archive.json'
            path.write_text('null', encoding='utf8')
            args = [sys.executable, '-B', str(ROOT/'research/scripts/benchmark_gameplay_events.py'), '--archive-ids', str(path)]
            result = subprocess.run(args, cwd=d, capture_output=True)
            self.assertEqual(result.returncode, 2)
            self.assertIn(b'Expected a list of archive identifiers', result.stderr)
            self.assertFalse(result.stdout)

    def test_partial_readings_count_all_rows_and_unverified_predictions(self):
        snippets = [dict(lang='zh', text=f'你收集木材来建造{word}。') for word in ('营地', '城墙', '哨塔', '木桥')]
        panels = bench.human_panels.panels(snippets)

        def answer(slot, blanks):
            rows = [dict(index=j, value='') if i in blanks else
                    dict(index=j, value='G', source=[1, 3], target=[6, 8])
                    for j, i in enumerate(panels[slot]['order'])]
            return dict(panels[slot]['deck'], rows=rows)

        data = bench.compare(snippets, answer('A', {1, 3}), answer('B', {2, 3}))
        self.assertEqual(data['pending']['single'], [1, 2])
        self.assertEqual(data['pending']['missing'], [3])
        self.assertEqual(data['panel']['question_marks'], 0)
        result = data['evaluation']
        self.assertEqual((result['total'], result['unresolved'], result['positives']), (4, 3, 1))
        self.assertEqual(result['paired']['events']['games'], 1)
        events = result['methods']['events']
        self.assertEqual((events['predicted'], events['hits'], events['unverified']), (1, 1, 3))
        self.assertIsNone(bench.compare(snippets, answer('A', {0, 1}), answer('B', {2, 3}))['evaluation'])

    def test_bound_answers_and_abstentions(self):
        snippets = [dict(lang='zh', text='你收集木材来建造营地。')]
        panels = bench.human_panels.panels(snippets)

        def answer(slot, kind):
            row = dict(index=0, value=kind, note='')
            if kind == 'G':
                row.update(source=[1, 3], target=[6, 8])
            return dict(panels[slot]['deck'], rows=[row])

        a = answer('A', 'G')
        for b in (None, answer('B', '?'), answer('B', 'N')):
            self.assertIsNone(bench.compare(snippets, a, b)['evaluation'])
        r = bench.compare(snippets, a, answer('B', 'G'))
        self.assertEqual(r['evaluation']['exact_hits']['events'], 1)
        with self.assertRaises(ValueError):
            bench.compare(snippets, a, a)
        with self.assertRaises(ValueError):
            bench.compare([dict(lang='zh', text='你收集木材来建造哨塔。')], a)
