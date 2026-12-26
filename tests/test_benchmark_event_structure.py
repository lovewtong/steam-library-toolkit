"""Reproduce successive contrast panels and test private comparisons."""
import unittest

from research.scripts import benchmark_event_structure as bench


class EventBenchmark(unittest.TestCase):
    def test_transfer_is_separate_from_development_and_boundary_probes(self):
        result = bench.run(draws=100)
        self.assertFalse(result['production_enabled'] or result['human_verified'])
        self.assertFalse(result['gates']['complete'] or result['gates']['controls'])
        self.assertEqual(result['development']['methods']['syntax']['hits'], 35)
        self.assertEqual(result['development']['methods']['syntax']['false_on_negative'], 21)
        for name, expected in zip(bench.PANELS, ([4, 29, 27], [0, 0, 7], [2, 2, 3]), strict=True):
            panel = result['contrasts'][name]
            self.assertEqual([panel['methods'][m]['complete'] for m in bench.MODES], expected)
        held = result['contrasts']['holdout']
        self.assertEqual(held['excluded_groups_1_based'], list(range(7, 13)))
        self.assertEqual(held['methods']['syntax']['groups'], 30)
        self.assertEqual(held['methods']['syntax']['screened']['groups'], 24)
        self.assertEqual(result['contrasts']['transfer']['methods']['syntax']['negative_errors'], 3)
        variants = result['tag_coverage']['holdout']['variant']
        self.assertEqual([variants[k]['both'] for k in ('revised', 'jieba', 'ud')], [13, 16, 12])

    def test_single_rater_or_disagreement_never_yields_accuracy(self):
        data = [dict(lang='zh', text='你收集不稳定矿石。')]
        panels = bench.metrics.ba.prior.verb_review.panels(data)

        def answer(slot, vote):
            return dict(panels[slot]['deck'], rows=[dict(index=0, vote=vote)])

        a = answer('A', [1, 3])
        for b in (None, answer('B', ['N'])):
            self.assertIsNone(bench.compare(data, a, b)['evaluation'])
        report = bench.compare(data, a, answer('B', [1, 3]), syntax=True)
        self.assertEqual(report['evaluation']['methods']['selected']['hits'], 1)
        self.assertFalse(report['independence_verified'])
        self.assertNotIn('矿石', str(report))
        with self.assertRaises(ValueError):
            bench.compare(data, a, a)
        with self.assertRaises(ValueError):
            bench.verify(data)

    def test_actor_returns_to_player_after_delegation(self):
        for mode, options in bench.MODES.items():
            with self.subTest(mode=mode):
                text = '你命令守卫修理城墙，随后由你本人打开大门。'
                events = bench.engine.extract(text, **options)['events']
                self.assertEqual([(text[slice(*e['span'])], e['control']) for e in events],
                                 [('命令', 'direct'), ('修理', 'delegated'), ('打开', 'direct')])
                self.assertEqual(events[-1]['object_span'], [18, 20])
                first, second = bench.engine.extract('你 命令工人修建城墙。', **options)['events']
                self.assertEqual((first['actor_span'], second['actor_span']), ([0, 1], [4, 6]))
                row = bench.engine.extract('你不能收集、酿造、编织。', **options)
                self.assertEqual([e['status'] for e in row['events']], ['block']*3)
                self.assertEqual((row['selected'], row['links']), (['N'], []))

    def test_modifiers_and_effects_do_not_become_arguments(self):
        row = bench.engine.extract('正是玩家自己编织篮子。', syntax=True)
        self.assertEqual(row['events'][0]['object_span'], [8, 10])
        for options in bench.MODES.values():
            text = '你先踏上石板。'
            alone = bench.engine.extract(text, **options)
            together = bench.engine.extract(text+'系统自动关闭大门。', **options)
            self.assertEqual(alone['events'][0], together['events'][0])
            self.assertEqual(together['links'], [])
