"""Offline checks for RPG probabilities, masking, decisions and historical refitting."""
import unittest
from unittest.mock import call, patch

from research.scripts import fit_role_model as training, role_inference as local, role_model as model


EN = 'A tactical RPG. Complete side quests to save the city.'
ZH = '招募伙伴，穿越广阔的荒野，在城镇之间寻找遗失的秘密，保护自己的家园免受侵害。'


def example(**changes):
    scores = [int(c == 'R') for c in model.cal.CLASSES]
    evidence = {lang: {name: dict(scores=scores) for name in ('mini', 'e5')} for lang in ('en', 'zh')}
    return dict(dict(current='A', protected=False, genres=[], tags=[], evidence=evidence,
                     cues=dict(en=[], zh=[])), **changes)


class RoleDecisionTests(unittest.TestCase):
    def test_secondary_only_uses_probability_left_after_primary(self):
        self.assertEqual(model.partition(.25, .5), dict(main=.25, secondary=.375, absent=.375, any_role=.625))
        self.assertEqual(model.partition(1, 1)['secondary'], 0)
        self.assertEqual(model.partition(0, 1)['secondary'], 1)
        for bad in (True, None, -.1, 1.01, float('nan')):
            for pair in ((bad, .5), (.5, bad)):
                with self.subTest(pair=pair), self.assertRaises(ValueError):
                    model.partition(*pair)

    def test_protected_and_unknown_tables_lock_every_policy(self):
        params = model.parameters()
        for current, protected in [('A', True), ('-', False), ('-', True)]:
            r = model.decide(**example(current=current, protected=protected), params=params)
            self.assertFalse(r['eligible'])
            self.assertEqual(r['guarded_reason'], 'locked')
            self.assertEqual(r['labels'], dict.fromkeys(model.POLICIES, current))
            self.assertIsNone(r['suggestion'])
        with self.assertRaises(ValueError):
            model.decide(**example(protected=0), params=params)

    def test_bilingual_cues_count_once_and_only_modify_the_rpg_logit(self):
        pair = dict(en=['quest'], zh=['party', 'quest'])
        single = dict(en=['party', 'quest'], zh=[])
        row = example()
        x = model.design('A', row['evidence'], pair, model.base.observe([], []))
        self.assertEqual(x, model.design('A', row['evidence'], single, model.base.observe([], [])))
        for c, basic, robust in zip(model.cal.CLASSES, x['dropout'], x['robust'], strict=True):
            self.assertEqual(robust[:len(basic)], basic)
            self.assertEqual(sum(robust[len(basic):]), 2 if c == 'R' else 0)
        for bad in (dict(en=[]), dict(en=['quest', 'quest'], zh=[]), dict(en=[], zh=['unknown'])):
            with self.assertRaises(ValueError):
                model.channels(bad)

    def test_entering_rpg_needs_a_strict_fourfold_advantage_only_when_weak(self):
        params = model.parameters()
        for cues, tags, hide, old, cost, choice in [
            (['growth', 'quest'], [], False, .15, 4, 'A'),
            ([], [], False, .149, 4, 'R'),
            (['explicit'], [], False, .3, 2, 'A'),
            (['party', 'quest'], [], False, .299, 2, 'R'),
            ([], [122], False, .2, 2, 'R'),
            ([], [122], True, .2, 4, 'A'),
        ]:
            p = dict(R=.6, A=old, T=.4 - old)
            with self.subTest(p=p, cues=cues, tags=tags, hide=hide), patch.object(
                    model.cal, 'probabilities', return_value=p):
                r = model.decide(**example(cues=dict(en=cues, zh=[]), tags=tags),
                                 params=params, hide_role_tags=hide)
                self.assertEqual((r['cost'], r['labels']['guarded']), (cost, choice))
                if cost == 4:
                    self.assertEqual(r['labels']['robust'], 'R')

    def test_leaving_rpg_uses_total_role_probability_at_half(self):
        with patch.object(model.cal, 'probabilities', return_value=dict(A=.6, R=.2, T=.2)):
            for conditional, cost, choice in [(.374, 2, 'A'), (.375, 4, 'R')]:
                with patch.object(model, 'side_probability', return_value=conditional):
                    r = model.decide(**example(current='R'), params=model.parameters())
                    self.assertEqual((r['cost'], r['labels']['guarded']), (cost, choice))
                    self.assertEqual(r['labels']['robust'], 'A')


class RoleTrainingTests(unittest.TestCase):
    def test_conditional_fit_excludes_primary_rpg_and_unknowns_instead_of_negatives(self):
        self.assertEqual(training.conditional_label('AAYY'), 1)
        self.assertEqual(training.conditional_label('AANN'), 0)
        for marks in ('RRYY', 'RRNN', '??NN', 'ASNN', 'A?YY', 'AANY', 'AA??', 'AAN?'):
            self.assertIsNone(training.conditional_label(marks), marks)
        with self.assertRaises(ValueError):
            training.fit_binary([((1,), 1)])
        with self.assertRaises(ValueError):
            training.fit([{1: {}}, {1: {}}])

    def test_metadata_masks_recompute_unprotected_current_and_keep_tag_ranks(self):
        row = example(current='R', genres=[' JRPG ', '角色扮演', 'Action'], tags=[122, 1774])
        natural, no_tags, genre, both = training.variants(row)
        self.assertEqual([x['secondary'][3:5] for x in (natural, no_tags, genre, both)],
                         [(1, .6), (1, 0), (0, .6), (0, 0)])
        self.assertEqual(both['refit'][model.cal.CLASSES.index('S')][6], .9)
        for protected, expected in [(False, 'RRAA'), (True, 'RRRR')]:
            variants = training.variants(dict(row, protected=protected))
            for x, current in zip(variants, expected, strict=True):
                self.assertEqual([v[2] for v in x['refit']], [int(c == current) for c in model.cal.CLASSES])
        *_, empty = training.variants(dict(row, genres=['RPG'], tags=[122]))
        self.assertFalse(any(v[2] for v in empty['refit']))

    def test_reproduce_supervision_counts_and_all_frozen_coefficients(self):
        frozen = model.parameters()
        fitted = training.fit(training.role_history.historical())
        self.assertEqual(fitted.keys(), frozen.keys())
        for key, count in [('primary_n', 565), ('secondary_n', 442), ('secondary_positives', 29)]:
            self.assertEqual(fitted[key], count)
            self.assertEqual(frozen[key], count)
        self.assertEqual(fitted['baseline'], model.base.parameters()['adaptive'])
        for key in ('baseline', 'refit', 'dropout', 'robust', 'secondary'):
            for a, b in zip(fitted[key], frozen[key], strict=True):
                self.assertAlmostEqual(a, b, delta=1e-7, msg=key)


class RoleInferenceTests(unittest.TestCase):
    def test_bilingual_batch_with_missing_metadata_keeps_real_text_and_never_proposes(self):
        row = dict(current='A', protected=False, genres=[], tags=[], en=EN, zh=ZH)
        scores = [int(c == 'R') for c in model.cal.CLASSES]
        with patch.object(local.text.runtime, 'load_head',
                          side_effect=lambda path, name: lambda text: {name + '_983': scores}) as loads:
            r, locked = local.replay([row, dict(row, protected=True)], 'pinned')
        self.assertEqual(loads.call_count, 2)
        self.assertEqual(r['sources'], dict(specific=[], broad=[], weights={}, matches=[], observed=0))
        self.assertEqual(r['candidate'], 'R')
        self.assertEqual((r['labels']['retain'], r['labels']['guarded']), ('A', 'R'))
        self.assertEqual(r['role'], model.partition(r['forecasts']['robust']['R'], r['conditional']))
        self.assertEqual(locked['role'], r['role'])
        self.assertEqual(locked['labels']['guarded'], 'A')
        self.assertIsNone(r['suggestion'])
        self.assertNotIn(EN, str(r))
        self.assertNotIn(ZH, str(r))

    def test_lexical_mask_reencodes_only_changed_text_on_both_983_heads(self):
        masked = EN.replace('RPG', '   ')
        seen = []

        def load(path, name):
            def infer(text):
                seen.append((name, text))
                code = (EN, ZH, masked).index(text) + (1 if name == 'mini' else 4)
                return {name + '_983': [code] * 8, name + '_854': [-1] * 8}
            return infer

        with patch.object(local.text.runtime, 'load_head', side_effect=load) as loads:
            [(original, edited)] = local.encode([dict(en=EN, zh=ZH)], 'pinned', stress=True)
        loads.assert_has_calls([call('pinned', 'mini'), call('pinned', 'e5')], any_order=True)
        self.assertEqual(loads.call_count, 2)
        self.assertCountEqual(seen, [(name, t) for name in ('mini', 'e5') for t in (EN, ZH, masked)])
        self.assertEqual(original['cues'], dict(en=['explicit', 'quest'], zh=['party']))
        self.assertEqual(edited['cues'], dict(en=['quest'], zh=['party']))
        for item, expected in [(original, [1, 4, 2, 5]), (edited, [3, 6, 2, 5])]:
            scores = [item['evidence'][lang][name]['scores'] for lang in ('en', 'zh') for name in ('mini', 'e5')]
            self.assertEqual(scores, [[v] * 8 for v in expected])

    def test_missing_language_or_identity_fails_before_any_encoder_is_loaded(self):
        row = dict(current='A', protected=False, genres=[], tags=[], en=EN, zh=ZH)
        with patch.object(local.text.runtime, 'load_head', side_effect=AssertionError):
            for bad in ([], [dict(row, appid=1)], [row, dict(row, zh='短')], [dict(row, en='')]):
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    local.replay(bad, 'pinned')
