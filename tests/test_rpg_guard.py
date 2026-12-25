"""Checks for review-only RPG safeguards, sealed panels and held-out tradeoffs."""
from unittest import TestCase
from unittest.mock import patch

from research.scripts import benchmark_rpg_guard as bench
from research.scripts import rpg_guard as guard, rpg_control as control, rpg_guard_model as model


def cues(text):
    return model.extract({'short_description': text})


def controls(text):
    return control.detect({'short_description': text})['observed']


def decide(text, *, margin=.75, current='R', protected=False, partner='S'):
    row = dict(pair=[partner, 'R'], scores={'profile': margin}, protected=False,
               trials={'profile': partner if margin > 0 else 'R'})
    out = model.decide(row, cues(text), current, 'profile', .5, protected=protected)
    label, reason = control.compare(out, partner, cues(text), controls(text))
    return out['labels']['evidence'], label, reason


class EvidenceTests(TestCase):
    def test_affirmed_and_negated_activity(self):
        self.assertEqual(decide('You can shoot.'), ('S', 'S', 'direct_control'))
        for clause in ('You cannot shoot.', 'Enemies shoot at you.', 'An optional shooter.',
                       'A shooter is planned.', '60 FPS.', 'A trailer inspired by a shooter.'):
            self.assertEqual(decide(clause)[:2], ('R', 'R'), clause)
        self.assertEqual(cues('No platforming, but you can shoot.')['active'], ['S'])
        self.assertEqual(cues('A shooter. An optional shooter.')['mixed'], ['S'])
        self.assertEqual(decide('A shooter. An optional shooter.')[:2], ('R', 'R'))

    def test_role_versus_equipment(self):
        for clause in ('You can choose a class.', 'Pick two talents.', 'Assign points to skills.',
                       'Select up to four perks.', 'Invest skill points.'):
            self.assertIn('route', cues(clause)['active'])
            self.assertEqual(decide('A shooter. '+clause)[:2], ('R', 'R'))
        for clause in ('Enemies choose a class.', 'The system selects a class.', 'Choose a skin.',
                       'Select a weapon.', 'Change your appearance.', 'No skills to choose from.'):
            self.assertNotIn('route', cues(clause)['active'])
        self.assertEqual(decide('A shooter. Find equipment.', margin=.25)[:2], ('R', 'S'))
        self.assertEqual(decide('A shooter. Recruit new heroes. Level up.')[:2], ('R', 'R'))

    def test_agent_and_automation_contrasts(self):
        self.assertEqual(decide('A shooter. Fire your weapon manually.')[:2], ('S', 'S'))
        for clause in ('Attacks fire on their own.', 'Your rifle fires automatically.',
                       'Your attack fires on its own.', 'Weapons fire automatically.', 'Auto-battle.'):
            self.assertEqual(decide('A shooter. '+clause), ('S', 'R', 'automatic_combat'), clause)
        self.assertEqual(controls('No auto-battle.'), [])
        self.assertEqual(controls('An automatic pistol.'), [])
        self.assertEqual(controls('Enemies fire weapons automatically.'), [])
        self.assertEqual(decide('A shooter. Aim manually or use auto-fire.')[2], 'mixed_control')
        self.assertEqual(decide('A shooter. You can use an automatic pistol.')[1], 'S')

    def test_broad_cue_needs_margin_and_right_partner(self):
        self.assertEqual(decide('Explore a metroidvania.', partner='A', margin=.5)[:2], ('R', 'R'))
        self.assertEqual(decide('Explore a metroidvania.', partner='A', margin=.51)[:2], ('R', 'A'))
        self.assertEqual(decide('Explore a metroidvania.', partner='S', margin=.51)[:2], ('R', 'R'))
        self.assertEqual(decide('Optional martial arts.', partner='A')[:2], ('R', 'R'))
        self.assertEqual(decide('Martial arts.', partner='A')[:2], ('R', 'A'))

    def test_fragment_alignment_duplicates_and_context(self):
        record = {'short_description': 'A shooter. An optional shooter.',
                  'about_the_game': 'A shooter. ' + ' ' * 833 + 'Choose' + ' more' * 45
                                    + 'a class.' + ' ' * 352}
        parts = guard.evidence(record)
        self.assertEqual(parts['active'], ['S'])
        self.assertEqual(len(parts['evidence']), 2)
        self.assertEqual(parts['evidence'][0], dict(cue='S', field='short', sentence=1,
                                                    clause=1, state='observed'))
        self.assertNotIn('text', parts['evidence'][0])

    def test_invalid_evidence_and_order(self):
        for signals in ({'active': ['S', 'S'], 'mixed': []}, {'active': [], 'mixed': ['A']},
                        {'active': ['X'], 'mixed': []}, {'active': ['S', 'A'], 'mixed': []}):
            with self.assertRaises(ValueError):
                guard.screen(signals, 'S', .5, .5)
        with self.assertRaises(ValueError):
            control.compare({}, 'S', {}, ['manual', 'manual'])

    def test_protected_outside_and_reverse_direction(self):
        self.assertEqual(decide('A shooter.', protected=True), ('R', 'R', 'protected'))
        self.assertEqual(decide('A shooter.', current='P'), ('P', 'P', 'outside_pair'))
        self.assertEqual(decide('', current='S', margin=-.5), ('R', 'R', 'toward_rpg'))
        self.assertEqual(decide('', current='R', margin=-.5), ('R', 'R', 'agrees'))

    def test_local_trial_validates_fields_and_no_external_data(self):
        sample = dict(tags=[122, 1774, 1, 2, 3], current='R', short_description='An arena shooter.')
        result = bench.inspect_local(sample)
        self.assertIsNone(result['suggestion'])
        self.assertEqual(result['mode'], 'profile')
        self.assertNotIn('short_description', result)
        self.assertEqual(set(bench.inspect_local(dict(sample, protected=True))['labels'].values()), {'R'})
        for extra in ({'current': 'Z'}, {'protected': 1}, {'title': 'S'}, {'appid': 123},
                      {'ranks': {}}, {'labels': 'S'}, {'short_description': 0}, {'tags': [122]}):
            with self.assertRaises(ValueError):
                bench.inspect_local({**sample, **extra})


class GeneralizationTests(TestCase):
    def test_fit_is_permutation_invariant_and_only_uses_training(self):
        expected = {'profile': .6100823688, 'combined': .4626747769}
        self.assertEqual(model.fit_cutoffs(), expected)
        data = model.prior._read('train')
        with patch.object(model.prior, '_read', return_value=data[::-1]) as mock:
            self.assertEqual(model.fit_cutoffs(), expected)
            mock.assert_called_once_with('train')

    def test_wrong_digest_and_identity(self):
        with patch.dict(bench.DIGESTS, probe='not a digest'), self.assertRaises(ValueError):
            bench.predict()
        with self.assertRaises(ValueError):
            bench.aligned({1: {}, 2: {}}, [[2, 'RN'], [1, 'SN']])
        with self.assertRaises(ValueError):
            bench.aligned({1: {}}, [[True, 'RN']])
        with self.assertRaises(ValueError):
            bench.aligned({1: {}}, [])

    def test_no_ratings_during_prediction(self):
        real = bench._read

        def clean(key):
            self.assertNotIn('ratings', key)
            return real(key)

        with patch.object(bench, '_read', side_effect=clean), patch.object(
                model.prior, 'ratings', side_effect=AssertionError):
            old, first, second = bench.predict()
            self.assertFalse(set(old).intersection(first | second))
            self.assertFalse(set(first).intersection(second))
            record = bench.report(next(iter(second)))
            self.assertNotIn('ref', record)
            self.assertIsNone(record['results']['combined']['suggestion'])

    def test_results_by_phase_and_cost_of_deferring(self):
        report = bench.report()
        self.assertEqual(report['history']['strict']['combined']['methods']['baseline']['lost_rpg'], 3)
        self.assertEqual(report['history']['strict']['combined']['methods']['evidence']['lost_rpg'], 0)
        for name, dimensions, gains, losses in (
                ('first', (82, 1, 81, 61, 11), (0, 32, 26, 15, 24), (0, 3, 2, 1, 1)),
                ('second', (43, 2, 41, 35, 6), (0, 22, 14, 9, 11), (0, 3, 0, 0, 0))):
            batch = report[name]
            group = batch['groups']['all']['combined']
            self.assertEqual((batch['sampled'], batch['related'], group['available'], group['scored'],
                              group['original_correct_rpg']), dimensions)
            self.assertIsNone(batch['groups']['4231_S'])
            self.assertEqual(tuple(m['gained'] for m in group['methods'].values()), gains)
            self.assertEqual(tuple(m['lost_rpg'] for m in group['methods'].values()), losses)
            for subgroup in filter(None, batch['groups'].values()):
                for row in subgroup.values():
                    self.assertEqual(row['scored'] + row['unknown'], row['available'])
                    original = row['methods']['retain']['matched']
                    for result in row['methods'].values():
                        self.assertEqual(result['matched'], original + result['gained'] - result['lost'])
                        self.assertEqual(result['changed'], sum(result[k] for k in (
                            'gained', 'lost', 'wrong_to_other_wrong', 'changed_unknown')))
                        self.assertEqual(result['uncorrected'], row['scored'] - original - result['gained'])

    def test_review_audit_partitions_all_changes_including_unknowns(self):
        report = bench.report()
        for name in ('first', 'second'):
            for mode, groups in report[name]['review_audit'].items():
                baseline = report[name]['groups']['all'][mode]['methods']['baseline']
                for key, field in (('total', 'changed'), ('unknown', 'changed_unknown'), ('gained', 'gained'),
                                   ('lost', 'lost'), ('wrong_to_other_wrong', 'wrong_to_other_wrong')):
                    self.assertEqual(sum(g[key] for g in groups.values()), baseline[field])
        audit = report['second']['review_audit']['combined']
        self.assertEqual(audit['threshold_only']['gained'], 5)
        self.assertEqual(audit['control_only']['gained'], 2)
        self.assertEqual(audit['neither']['lost'], 3)
        self.assertEqual(audit['both']['wrong_to_other_wrong'], 1)

    def test_retain_unresolved_disagreements_without_access_to_answers(self):
        _, first, second = bench.predict()
        for data, n in ((first, 52), (second, 30)):
            queue = bench.review_queue(data)
            self.assertEqual(len(queue), n)
            self.assertEqual(queue, bench.review_queue(dict(reversed(data.items()))))
            self.assertTrue(all(r['suggestion'] is None and 'ref' not in r for r in queue))
            self.assertTrue(all(not data[r['appid']]['related'] for r in queue))
            self.assertTrue(any(r['group'] == 'neither' for r in queue))
            i = queue[0]['appid']
            self.assertEqual(bench.review_queue({i: dict(data[i], protected=True)}), [])
            self.assertEqual(bench.review_queue({i: dict(data[i], related=True)}), [])
        refs = bench.aligned(second, bench._read('second-ratings'))
        with self.assertRaises(ValueError):
            bench.measure(second, {}, 'combined')
        refs[next(iter(second))] = 'R!unknown'
        with self.assertRaises(ValueError):
            bench.measure(second, refs, 'combined')
