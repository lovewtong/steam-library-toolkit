"""Gameplay evidence, reference separation and counterfactual checks."""
from contextlib import redirect_stderr
from copy import deepcopy
from io import StringIO
from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import patch

from research.scripts import benchmark_gameplay as bench, play_semantics as model


def evidence(votes, signs='', cues=()):
    result = {'en': {'cues': list(cues)}, 'zh': {'cues': []}}
    for (lang, name), vote in zip(model.VIEWS, votes, strict=True):
        values = [int(c == vote) for c in model.old.CLASSES]
        margins = {k: .03 if k[0] in signs else -.03 if k[1] in signs else 0 for k in model.contrasts.PAIRS}
        result[lang][name] = dict(scores=values, margins=margins)
    return result


class GameplayTests(TestCase):
    def test_hold_and_reversal_are_separate(self):
        r = model.decide('M', False, evidence('DDDM', 'M', ['manage_team']))
        self.assertEqual(r['labels']['vote'], 'D')
        self.assertEqual(r['hold'], 'unclear_direct_play')
        self.assertEqual(r['labels']['combined'], 'M')
        r = model.decide('D', False, evidence('DDDD', 'M', ['manage_team']))
        self.assertEqual(r['labels']['guard'], 'D')
        self.assertEqual(r['labels']['combined'], 'M')
        self.assertIsNone(r['suggestion'])

    def test_neither_topic_nor_style_can_nominate(self):
        self.assertNotIn('shooter_style', model.annotate('Supports 60 FPS. Not a bullet hell.', 'en'))
        self.assertIn('shooter_style', model.annotate('First-person shooter.', 'en'))
        self.assertIn('shooter_style', model.annotate('第一人称射击游戏。', 'zh'))
        r = model.decide('A', False, evidence('AAAA', 'S', ['shooter_style']))
        self.assertEqual(r['labels']['combined'], 'A')
        for cues, target in [([], 'A'), (['aim'], 'S'), (['shooter_style'], 'S'),
                             (['melee', 'shooter_style'], 'A')]:
            r = model.decide('A', False, evidence('SSSS', 'S', cues))
            self.assertEqual(r['labels']['combined'], target)

    def test_negated_style_does_not_break_a_split(self):
        for lang, text in [('en', 'Without a first-person shooter, you manage a team.'),
                           ('zh', '这里没有第一人称射击。'), ('zh', '游戏不包含第一人称射击。'),
                           ('zh', '本作不涉及弹幕射击。'), ('en', 'Runs at 60 FPS.')]:
            x = evidence('SSDD', 'S')
            x[lang]['cues'] = model.annotate(text, lang)
            self.assertNotIn('shooter_style', x[lang]['cues'])
            self.assertEqual(bench.play_review.decide('A', False, x)['labels']['selective'], 'A')
        self.assertIn('shooter_style', model.annotate("A twin-stick shooter where you can't see.", 'en'))

    def test_both_positive_actions_prevent_an_unconfirmed_switch(self):
        r = model.decide('D', False, evidence('DDMM', 'M', ['play_ball', 'manage_team']))
        self.assertEqual(r['labels']['contrast'], 'M')
        self.assertEqual(r['labels']['combined'], 'D')

    def test_role_choices_not_just_leveling(self):
        for votes, cues, target in [('RRRA', ['grow'], 'A'), ('RRRA', ['build'], 'R'),
                                    ('RAAA', ['build'], 'A'), ('RRAA', ['quest_choice'], 'R')]:
            r = model.decide('A', False, evidence(votes, 'R', cues))
            self.assertEqual(r['labels']['combined'], target)
        self.assertEqual(model.decide('R', False, evidence('SSSS', 'S', ['build']))['hold'],
                         'character_choices')

    def test_dead_band_is_strict_and_needs_three_views(self):
        x = evidence('????', 'D')
        x['en']['mini']['margins']['DM'] = model.MARGIN
        self.assertEqual(model.decide('M', False, x)['axes']['DM'], 'D')
        x['zh']['mini']['margins']['DM'] = -model.MARGIN
        r = model.decide('M', False, x)
        self.assertEqual((r['winner'], r['axes']['DM']), ('?', '?'))
        self.assertEqual(set(r['labels'].values()), {'M'})

    def test_inactive_and_invalid_states(self):
        for c in (*model.old.CLASSES, '-'):
            r = model.decide(c, c != '-', evidence('DDDD', 'M', ['manage_team']))
            self.assertEqual(set(r['labels'].values()), {c})
            self.assertFalse(r['eligible'])
        for item in [None, {'zh': {}}, dict(evidence('RRRR'), appid=5)]:
            with self.assertRaises(ValueError):
                model.decide('A', False, item)
        for changes in [dict(cues=['x']), dict(cues=['grow', 'grow']), dict(label='M')]:
            data = evidence('DDDD')
            data['zh'].update(changes)
            with self.assertRaises(ValueError):
                model.decide('A', False, data)
        for val in (True, 2.1, float('nan'), float('inf'), '1'):
            data = evidence('DDDD')
            data['en']['mini']['margins']['AS'] = val
            with self.assertRaises(ValueError):
                model.decide('A', False, data)

    def test_selective_requires_a_vote_for_retaining_the_old_class(self):
        for votes, axes, expected in [('SSSS', '', 'S'), ('SSSD', '', 'S'),
                                      ('SSSA', '', 'A'), ('SSSA', 'S', 'S')]:
            r = bench.play_review.decide('A', False, evidence(votes, axes))
            self.assertEqual(r['labels']['selective'], expected)
            self.assertEqual(r['labels']['combined'], 'A')
        r = bench.play_review.decide('R', False, evidence('TTTT', 'R', ['build']))
        self.assertEqual(r['labels']['selective'], 'T')

    def test_split_requires_both_contrast_and_corroboration(self):
        for votes, signs, cues, expected in [('SSDD', 'S', ['shooter_style'], 'S'),
                                              ('SDDT', 'S', ['aim'], 'A'),
                                              ('SSDD', '', ['aim'], 'A'),
                                              ('SSDD', 'S', ['melee', 'aim'], 'A')]:
            r = bench.play_review.decide('A', False, evidence(votes, signs, cues))
            self.assertEqual(r['labels']['selective'], expected)
            r = bench.play_review.decide('A', True, evidence(votes, signs, cues))
            self.assertEqual(set(r['labels'].values()), {'A'})

    def test_duplicate_keys_do_not_override_protection(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'private-game.json'
            path.write_text('{"protected":true,"protected":false}', encoding='utf8')
            with self.assertRaises(ValueError):
                bench.local.read_entry(path)
            errors = StringIO()
            with redirect_stderr(errors), self.assertRaises(SystemExit):
                bench.main(['--input', str(path), '--models', tmp])
            self.assertNotIn(str(path), errors.getvalue())


class ReplayTests(TestCase):
    def test_review_and_explain_are_blind(self):
        read = bench._read

        def blind(part):
            self.assertEqual(part, 'holdout')
            return read(part)

        with patch.object(bench, '_read', side_effect=blind):
            rows = bench.predict()
            for view in ['all', 'hold', 'role', 'change', 'contrast', 'unconfirmed']:
                for row in bench.review(rows, view):
                    item = rows[row['appid']]
                    self.assertFalse(item['related'])
                    self.assertTrue(item['result']['eligible'])
                    self.assertIsNone(row['suggestion'])
            with patch('builtins.print'):
                bench.main(['--explain', str(next(iter(rows)))])

    def test_duplicate_history_and_alignment(self):
        one = bench._read('holdout')[0]
        for batch in ([one, one], [[bench.prior._read('sampling')[0][0], *one[1:]]]):
            with patch.object(bench, '_read', return_value=batch), self.assertRaises(ValueError):
                bench.predict()
        rows = bench.predict()
        for part, fn in [('assessment', bench.assess), ('sampling', bench.sampling)]:
            with patch.object(bench, '_read', return_value=bench._read(part)[1:]), self.assertRaises(ValueError):
                fn(rows)
        first = next(iter(rows))
        data = deepcopy(rows[first])
        data['related'] = True
        with self.assertRaises(ValueError):
            bench.measure({first: data}, {first: 'M'})

    def test_denominators_and_paired_changes(self):
        panels = bench.report()['panels']
        self.assertEqual(set(panels), set(bench.GROUPS))
        self.assertEqual(sum(p['sampling']['sampled'] for p in panels.values()), 108)
        for panel in panels.values():
            self.assertEqual(panel['sampling']['included'], panel['consensus']['rows'])
            for m in (panel['consensus'], *panel['readers'].values()):
                results = m['policies']
                self.assertEqual(set(results), set(bench.POLICIES))
                for result in results.values():
                    self.assertEqual(result['n'], m['known'])
                    self.assertEqual(result['hits'] - results['retain']['hits'], result['gains'] - result['losses'])
                    d = result['vs_vote']
                    self.assertEqual(result['hits'] - results['vote']['hits'], d['gains'] - d['losses'])
                    self.assertLessEqual(d['unknown'], m['rows'] - m['known'])

    def test_unconfirmed_changes_are_visible_without_altering_decisions(self):
        r = bench.play_review.decide('M', False, evidence('DDDD', 'D'))
        rows = {1: dict(related=False, result=r)}
        before = deepcopy(rows)
        self.assertEqual([q['appid'] for q in bench.review(rows, 'unconfirmed')], [1])
        self.assertEqual(rows, before)
        self.assertEqual(r['labels']['selective'], 'D')
        rows[1]['result'] = bench.play_review.decide('M', False, evidence('DDDD', 'D', ['play_ball']))
        self.assertEqual(bench.review(rows, 'unconfirmed'), [])
        rows[1]['result'] = bench.play_review.decide('M', True, evidence('DDDD', 'D'))
        self.assertEqual(bench.review(rows, 'unconfirmed'), [])

    def test_validation_is_separate_from_development_and_first_draw(self):
        initial = bench._read('sampling')
        with patch.object(bench, '_read', wraps=bench._read) as reads:
            rows = bench.predict(True)
            bench.review(rows, 'all')
            self.assertFalse(any('assessment' in args.args[0] for args in reads.call_args_list))
        self.assertTrue(set(rows).isdisjoint(r[0] for r in initial))
        samples = bench._read('validation-sampling')
        self.assertEqual(len(samples), 44)
        self.assertTrue({r[0] for r in samples}.isdisjoint(r[0] for r in initial))
        for v, label in [(False, 'retrospective'), (True, 'fresh')]:
            result = bench.report(validation=v)
            self.assertEqual(result['selective_evaluation'], label)
            for panel in result['panels'].values():
                m = panel['consensus']
                self.assertEqual(m['rows'], panel['sampling']['included'])
                scores = m['policies']
                change = scores['selective']['vs_vote']
                self.assertEqual(change['gains'] - change['losses'],
                                 scores['selective']['hits'] - scores['vote']['hits'])
        with self.assertRaises(ValueError):
            bench.assess(rows, False)

    def test_synthetic_pairs_not_counted_as_public_games(self):
        report = bench.challenge()
        self.assertEqual(report['pairs'], 12)
        for k in ('axis', 'vote'):
            self.assertEqual(report['both_correct'][k], sum(x[k] == x['expected'] for x in report['details']))
