"""Tests on synthetic descriptions plus frozen, text-free study inputs."""
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

from research.scripts import benchmark_cross_language as bench, cross_language as model


class Direction:
    def __init__(self, value):
        self.value = value

    def __matmul__(self, other):
        return 1. if self.value == other.value else .2


class EvidenceTests(TestCase):
    def setUp(self):
        self.pair = dict(en='You explore a remote island. Choose your class and travel to the coast.',
                         zh='你要独自探索非常遥远的神秘岛屿。选择职业并沿着蜿蜒的小道旅行，到达明亮的海岸。')

    def test_rules_are_local_and_offsets_survive_masking(self):
        pair = dict(self.pair, en='[title] https://example.org/upgrade-weapons ' + self.pair['en'])
        original = deepcopy(pair)
        with patch.object(model, 'load_encoder', side_effect=AssertionError):
            out = model.analyze(pair)
        self.assertEqual(original, pair)
        self.assertEqual(out['shared'], ['B'])
        self.assertIsNone(out['suggestion'])
        self.assertIsNone(out['links'])
        for lang, expected in [('en', 'Choose your class'), ('zh', '选择职业')]:
            channel = out['channels'][lang]
            (code, a, b), = channel['prefix']
            self.assertEqual((code, pair[lang][a:b]), ('B', expected))
            self.assertNotIn('tokens', channel)
        self.assertNotIn('example.org', str(out))

    def test_symmetric_links_require_both_margins(self):
        self.assertEqual(model.mutual_nearest([]), [])
        self.assertEqual(model.mutual_nearest([[], []]), [])
        self.assertEqual(model.mutual_nearest([[.9, .8], [.2, .95]]), [(0, 0), (1, 1)])
        for mat in ([[.77]], [[.8, .8]], [[.9], [.89]], [[.88, .89]]):
            self.assertEqual(model.mutual_nearest(mat), [])
        for mat in ([[.8], []], [[float('nan')]], [[1.5]]):
            with self.assertRaises(ValueError):
                model.mutual_nearest(mat)

    def test_semantic_neighbour_never_copies_one_sided_evidence(self):
        def embed(s):
            return Direction('coast' in s or '海岸' in s)
        pair = dict(self.pair, zh=self.pair['zh'].replace('选择职业', '绕开巨石'))
        out = model.analyze(pair, (lambda t: min(25, len(t)), embed))
        self.assertEqual(out['en_only'], ['B'])
        self.assertFalse(out['channels']['zh']['expanded'])
        self.assertFalse(out['channels']['en']['tokens'])
        self.assertEqual(out['links'][0]['shared'], [])
        self.assertEqual(out['links'][0]['codes']['zh'], [])
        self.assertEqual(model.analyze(self.pair, (len, embed))['links'][0]['shared'], ['B'])

    def test_cutoff_and_long_sentences(self):
        s = 'A long and winding path. ' * 38 + 'Choose your class. ' + 'X' * 3000
        out = model.analyze(dict(self.pair, en=s))['channels']['en']
        self.assertTrue(out['capped'])
        self.assertEqual(out['characters'], 3600)
        self.assertEqual(out['prefix'], [])
        self.assertEqual(out['expanded'][0][0], 'B')
        self.assertGreaterEqual(out['expanded'][0][1], 900)
        ranges = model._segments('x' * 610)
        self.assertEqual(ranges, [(0, 240), (240, 480), (480, 610)])

    def test_masking_before_cut_does_not_restore_links_or_reviews(self):
        pair = dict(en=self.pair['en'] + ' [Gain XP](https://example.invalid)',
                    zh=self.pair['zh'] + ' https://example.invalid/?q=招募同伴，接取主线任务。')
        for text in [pair['en'], self.pair['en'].ljust(887) + '“Gain XP. This review continues.”']:
            out = model.analyze(dict(pair, en=text))['channels']
            self.assertEqual([hit[0] for hit in out['en']['prefix']], ['B'])
            self.assertNotIn('growth_or_equipment', out['en']['combined'])
            self.assertEqual([hit[0] for hit in out['zh']['prefix']], ['B', 'Q'])
            self.assertNotIn('P', out['zh']['combined'])
            self.assertEqual(out['zh']['combined']['Q'], ['legacy', 'broad', 'span'])
        for snippet in ('[quote]A real RPG![/quote]', '[RPG](https://example.invalid)',
                        'Winner of the Best ""RPG"" Award.'):
            ch = model.analyze(dict(pair, en=self.pair['en'] + ' ' + snippet))['channels']['en']
            self.assertFalse(ch['declaration'])
        self.assertEqual(model._segments('招募同伴。', [('P', 0, 4)]), [(0, 5)])

    def test_union_retains_provenance_without_double_counting_growth(self):
        self.assertEqual(model.combine(['L'], ['growth', 'quest'], ['E', 'B']),
                         {'growth_or_equipment': ['legacy', 'broad', 'span'],
                          'Q': ['broad'], 'B': ['span']})

    def test_anonymous_pair_is_required(self):
        for bad in (None, dict(en='One language only'), dict(self.pair, appid=3),
                    dict(self.pair, zh='太短'), dict(self.pair, en=False), dict(self.pair, en='A'*50001)):
            with self.assertRaises(ValueError):
                model.analyze(bad)


class BenchmarkTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = bench.predict()
        cls.labels = bench.assess(cls.rows)

    def test_no_answers_during_replay(self):
        read = bench._read

        def only_inputs(name):
            self.assertIn(name, ('inputs', 'sampling'))
            return read(name)

        with patch.object(bench, '_read', side_effect=only_inputs):
            self.assertEqual(bench.predict(), self.rows)
        self.assertTrue(all(r['suggestion'] is None for r in self.rows.values()))
        with patch.dict(bench.DIGESTS, inputs='wrong'), self.assertRaises(ValueError):
            bench.assess(self.rows)

    def test_explanation_does_not_access_readings(self):
        read = bench._read

        def without_answers(key):
            self.assertIn(key, ('inputs', 'sampling', 'aux'))
            return read(key)

        with patch.object(bench, '_read', side_effect=without_answers):
            self.assertIsNone(bench.explain(-1))
            example = bench.explain(2774690)
            self.assertIn('span', example['en']['combined']['growth_or_equipment'])
            self.assertIsNone(example['suggestion'])

    def test_paired_resampling_keeps_both_channels(self):
        new = {i: r for i, r in self.rows.items() if r['batch'] == 'fresh'}
        result = bench.measure(new, self.labels, 50)
        self.assertEqual(result, bench.measure(dict(reversed(new.items())), self.labels, 50))
        s = result['scores']
        self.assertAlmostEqual(result['paired']['delta'], s['prefix']['f1'] - s['legacy']['f1'])
        for method in ('prefix', 'legacy'):
            for field in ('tp', 'fp', 'fn'):
                self.assertEqual(s[method][field], sum(v[method][field] for v in result['languages'].values()))
                self.assertEqual(s[method][field], sum(v[method][field] for v in result['actions'].values()))
        self.assertIsNone(bench.paired({}, {}, 5)['ci95'])
        with self.assertRaises(ValueError):
            bench.paired(new, self.labels, False)

    def test_disagreements_and_abstentions_are_disjoint(self):
        self.assertEqual(bench.agreement(['NY', 'YN', 'YY', '?Y', 'N?', '??']),
                         dict(both_yes=1, both_no=0, en_only=1, zh_only=1, undecided=3))
        for batch in ('fresh', 'prior'):
            group = {i: r for i, r in self.rows.items() if r['batch'] == batch}
            result = bench.measure(group, self.labels, 5)
            self.assertEqual(sum(result['votes'].values()), len(group))
            for k, count in result['votes'].items():
                self.assertEqual(count, sum(v[k] for v in result['by_reader_a'].values()))
            self.assertLessEqual(result['aligned_codes'], result['coverage']['expanded']['shared'])

    def test_missing_duplicate_and_misaligned_inputs(self):
        raw = bench._read('inputs')
        read = bench._read
        for items in (raw[:-1], raw + raw[:1], [raw[0][:-1] + ['BL'], *raw[1:]]):
            with patch.object(bench, '_read', side_effect=lambda k: items if k == 'inputs' else read(k)):
                with self.assertRaises(ValueError):
                    bench.predict()
        with self.assertRaises(ValueError):
            bench.assess({})

    def test_broader_comparator_and_non_equipment_recall(self):
        audit = bench.sensitivity(self.rows, self.labels)['fresh']
        broad = audit['merged_growth']
        for k, tp, fp in [('legacy', 27, 9), ('prefix', 22, 3), ('union', 36, 11)]:
            self.assertEqual((broad[k]['tp'], broad[k]['fp'], broad[k]['fn']), (tp, fp, 143 - tp))
        self.assertAlmostEqual(audit['union_paired']['delta'], broad['union']['f1'] - broad['legacy']['f1'])
        for method in ('legacy', 'prefix'):
            self.assertEqual(audit['without_equipment'][method]['tp'], 9)

    def test_supplementary_ratings_are_independent(self):
        extra = bench.supplementary(self.rows)
        self.assertEqual(sum(extra['budget']['votes'].values()),
                         sum(r['batch'] == 'prior' for r in self.rows.values()))
        for g in ('prior', 'fresh'):
            self.assertEqual(sum(extra[g]['links'].values()),
                             sum(r['links'] for r in self.rows.values() if r['batch'] == g))
        with patch.object(bench, '_read', return_value=bench._read('review')[:-1]), self.assertRaises(ValueError):
            bench.supplementary(self.rows)
