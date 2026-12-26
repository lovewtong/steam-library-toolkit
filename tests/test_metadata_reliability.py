"""Source isolation, decision boundaries and historical coefficient replay."""
import unittest

from research.scripts import fit_reliability as training, gameplay_calibration as cal
from research.scripts import metadata_reliability as model, play_contrasts


def evidence(choice):
    result = {'en': {'cues': []}, 'zh': {'cues': []}}
    for lang, name in cal.VIEW_KEYS:
        result[lang][name] = dict(scores=[float(c == choice) for c in cal.CLASSES],
                                  margins=dict.fromkeys(play_contrasts.PAIRS, 0.))
    return result


class MetadataTests(unittest.TestCase):
    def test_aliases_do_not_stack_or_renumber_after_ignored_tags(self):
        obs = model.observe([' FPS ', '射击', 'Action', 'Adventure', 'Indie'], [492, 1774, 1663, 4255])
        self.assertEqual((obs['specific'], obs['broad']), (['S'], ['A']))
        self.assertEqual(obs['weights'], {'S': 0.9})
        self.assertEqual((obs['observed'], obs['matches'][0]), (4, [2, 1774, 'S', 0.9]))
        self.assertEqual(model.observe([], [19, 1625])['weights'], {'A': 0.9})
        puzzle = model.observe(['Casual', '解谜'], [])
        self.assertEqual((puzzle['specific'], puzzle['broad']), (['P'], []))

    def test_compounds_share_one_vote_and_role_mask_includes_hybrids(self):
        for tag, codes in ((4231, 'AR'), (5537, 'AP'), (17305, 'RT'), (21725, 'RT')):
            self.assertEqual(model.observe([], [tag])['weights'], dict.fromkeys(codes, 0.5))
        self.assertEqual(model.ROLE_TAGS, {122, 4231, 4434, 10695, 17305, 21725, 4474, 1754})

    def test_missing_tags_are_neutral_and_conflict_is_relative_to_current(self):
        blank = model.design('metadata', None, 'A', model.observe([], []))
        self.assertEqual(blank, [(1, 0, 0, 0, 0, 0, 0)] + [(0,) * 7] * 7)
        obs = model.observe(['Action', 'Shooter'], [1774, 19])
        action, shooter = model.design('metadata', None, 'A', obs)[:2]
        self.assertEqual(action[:-1], (1, 0, 1, 0, 0.54, 0.54))
        self.assertAlmostEqual(action[-1], 0.46)
        self.assertEqual(shooter, (0, 1, 0, 1, 1, 0, 0))

    def test_each_single_language_uses_its_two_real_encoders_only(self):
        params, obs = model.parameters(), model.observe([], [])
        for lang, other in [('en', 'zh'), ('zh', 'en')]:
            pair = {lang: {'mini': {'scores': [1, 0] + [0] * 6}, 'e5': {'scores': [1, 1] + [0] * 6}}}
            self.assertEqual(model.views(pair, 'S', lang)[:2], [(1, 0.5, 0), (0.5, 0, 1)])
            p = model.forecast(lang, 'S', pair, obs, params)
            self.assertEqual(max(p, key=p.get), 'A')
            self.assertAlmostEqual(sum(p.values()), 1)
            pair[other] = None
            self.assertEqual(model.forecast(lang, 'S', pair, obs, params), p)
        self.assertEqual(model.forecast('metadata', '-', None, obs, params), dict.fromkeys(cal.CLASSES, 0.125))

    def test_omitted_sources_cannot_affect_forecasts(self):
        params, text = model.parameters(), evidence('S')
        empty = model.observe([], [])
        for key, excluded in [('genre', model.observe([], [4434])), ('tags', model.observe(['RPG'], [])),
                              ('refit', model.observe(['RPG'], [4434]))]:
            self.assertEqual(model.forecast(key, 'A', text, empty, params),
                             model.forecast(key, 'A', text, excluded, params))

    def test_only_competing_goals_veto_a_switch(self):
        params = model.parameters()
        for current, winner, signal in [('M', 'D', 'operate'), ('D', 'M', 'race_goal'),
                                        ('R', 'A', 'role_play'), ('T', 'R', 'tactics')]:
            for signs in ([], [signal]):
                r = model.decide(current, False, evidence(winner), dict(en=signs, zh=[]), [], [], params)
                self.assertEqual(r['labels']['adaptive'], winner)
                self.assertEqual(r['conflict'], bool(signs))
                self.assertEqual(r['labels']['counter'], current if signs else winner)
                self.assertIsNone(r['suggestion'])
        self.assertFalse(model.counterevidence('A', 'R', ['R']))
        self.assertFalse(model.counterevidence('R', 'R', ['R']))

    def test_protection_and_unknown_class_lock_every_policy(self):
        params = model.parameters()
        for current, protected in [(c, True) for c in cal.CLASSES] + [('-', False), ('-', True)]:
            r = model.decide(current, protected, evidence('S'), dict(en=[], zh=[]), ['Shooter'], [1774], params)
            self.assertFalse(r['eligible'])
            self.assertEqual(r['reason'], 'locked')
            self.assertEqual(set(r['labels'].values()), {current})
            self.assertIsNone(r['suggestion'])

    def test_tie_minimum_and_strict_advantage(self):
        for top, old, expected in [(0.5, 0.5, 'tie'), (0.599, 0.1, 'low_confidence'),
                                   (0.6, 0.3, 'low_advantage'), (0.6, 0.299, 'simulate')]:
            self.assertEqual(model.gate(dict(S=top, A=old, R=1 - top - old), 'A', True),
                             ('S' if expected == 'simulate' else 'A', expected))

    def test_invalid_sources_and_designs(self):
        for tags in (None, [True], [0], [-1], [2**32], ['1774'], [19, 19], list(range(1, 7))):
            with self.subTest(tags=tags), self.assertRaises(ValueError):
                model.observe([], tags)
        with self.assertRaises(ValueError):
            model.observe([None], [])
        with self.assertRaises(ValueError):
            model.views({}, 'A', 'fr')
        with self.assertRaises(ValueError):
            cal.features([[0] * 8] * 2, 'A')
        with self.assertRaises(ValueError):
            cal.features([[0] * 8] * 3, 'A', channels=3)
        with self.assertRaises(ValueError):
            cal.features([[0] * 8, [float('nan')] * 8], 'A', channels=2)
        for ridge in ([], [0], [-1], [float('inf')], [float('nan')]):
            with self.subTest(ridge=ridge), self.assertRaises(ValueError):
                cal.fit_design([([(0,)] * 8, 'A')], ridge)

    def test_reproduce_frozen_parameters_from_disjoint_history(self):
        folds = training.historical()
        self.assertEqual(list(map(len, folds)), [96, 72, 34, 60, 142])
        self.assertEqual(len(set().union(*folds)), 404)
        frozen, fitted = model.parameters(), training.fit(folds)
        self.assertEqual(fitted.keys(), frozen.keys())
        self.assertEqual(fitted['control'], frozen['control'])
        for name in model.DESIGNS:
            for a, b in zip(fitted[name], frozen[name], strict=True):
                self.assertAlmostEqual(a, b, places=8, msg=name)
