"""Synthetic controls only. No panel, assessment, or newly encoded text."""
from copy import deepcopy
from math import log
import unittest

from research.scripts import source_ablation as ab


def example(scores=None):
    views = [[scores or [0.] * 8, [0., 0., 0.]] for _ in ab.core.cal.VIEW_KEYS]
    return dict(features=[views, dict(en=['identity', 'quest'], zh=['quest'])],
                lexical=dict(current='S', protected=False), genres=['Strategy'], tags=[1663])


def weights(*values):
    return {'robust': list(values) + [0.] * (16 - len(values))}


class SourceAblationTests(unittest.TestCase):
    def test_same_strict_inputs_for_all_eight_predictions(self):
        row = example([0., .3, .4, .1, 0., 0., 0., 0.])
        row.update(genres=[' rPG ', '角色扮演', 'Strategy'], tags=[4231, 17305, 122, 1663])
        before = deepcopy(row)
        previous = ab.model.parameters()
        out = ab.explain(row, previous)
        self.assertEqual(row, before)
        self.assertIsNone(out['suggestion'])
        self.assertEqual(out['sources']['matches'], [[4, 1663, 'S', .7]])
        self.assertEqual(out['sources']['specific'], ['T'])
        text = ab.core.predict(row['features'], ab.core.parameters(), previous)
        self.assertEqual(out['winner']['none'], text['winner'])
        self.assertEqual(out['forecasts']['none']['R'], text['scores']['baseline'])
        self.assertEqual(len(out['forecasts']), 8)
        evidence = ab.core.unpack(row['features'])[0]
        for key, active in ab.PATTERNS.items():
            oracle = ab.model.decide('S' if 'current' in active else '-', False, evidence,
                                     dict(en=['quest'], zh=['quest']),
                                     ['Strategy'] if 'genres' in active else [],
                                     row['tags'] if 'tags' in active else [], previous, hide_role_tags=True)
            p = out['forecasts'][key]
            self.assertEqual(p, oracle['forecasts']['robust'])
            self.assertEqual(out['winner'][key], oracle['candidate'])
            self.assertAlmostEqual(out['margins'][key], log(p['R'] / max(v for k, v in p.items() if k != 'R')))
        row.update(evidence=object(), signs=object(), result=object(), strict=object())
        row['lexical'].update(forecasts=object(), labels=object(), cues=object())
        self.assertEqual(ab.explain(row, previous), out)

    def test_six_orders_split_interactions_even_when_the_competitor_changes(self):
        out = ab.explain(example(), weights(0, 0, 2, 3, 0, 0, 1, 4))
        self.assertIsNone(out['winner']['none'])
        self.assertEqual(out['winner']['current+genres'], 'T')
        self.assertEqual(out['winner']['all'], 'S')
        self.assertEqual(out['contributions'], dict(current=-3, genres=-1.5, tags=-2.5))
        self.assertEqual(sum(out['contributions'].values()), out['margins']['all'] - out['margins']['none'])

    def test_no_penalty_for_missing_empty_or_entirely_masked_sources(self):
        row = example()
        row['lexical']['current'] = '-'
        for genres, tags, state in ((None, None, 'missing'), ([], [], 'empty'),
                                    (['JRPG'], [21725, 122], 'masked'), (['Indie'], [492], 'weak')):
            with self.subTest(state=state):
                out = ab.explain(dict(row, genres=genres, tags=tags), ab.model.parameters())
                self.assertEqual(out['observations'], dict(current='missing', genres=state, tags=state))
                self.assertEqual(set(out['contributions'].values()), {0})
                self.assertEqual(set(out['gate'].values()), {'-'})
        self.assertEqual(set(ab.explain(example(), weights())['observations'].values()), {'other_support'})

    def test_gate_uses_full_distribution_and_respects_locks(self):
        row = example([-8, 0, 1.1, -8, -8, -8, -8, -8])
        out = ab.explain(row, weights(1))
        self.assertEqual(out['gate'], {'1': 'R', '2': 'R', '4': 'S'})
        for current, protected in (('S', True), ('-', False)):
            row['lexical'].update(current=current, protected=protected)
            out = ab.explain(row, weights(1))
            self.assertEqual(set(out['gate'].values()), {current})
            self.assertEqual(set(out['reasons'].values()), {'locked'})
        self.assertEqual(set(ab.explain(example(), weights())['reasons'].values()), {'tie'})
        weak = example([0, 0, 1.1, 0, 0, 0, 0, 0])
        self.assertEqual(set(ab.explain(weak, weights(1))['reasons'].values()), {'low_confidence'})

    def test_reject_invalid_even_if_hidden(self):
        row = example()
        for bad in (dict(tags=[122, 122]), dict(genres=['RPG', 2]),
                    dict(lexical=dict(current='S', protected=0)),
                    dict(features=[row['features'][0], dict(en=['explicit'], zh=[])])):
            with self.assertRaises(ValueError):
                ab.explain(dict(row, **bad), weights())
