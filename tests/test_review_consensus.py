"""Exercise candidate supplements, model abstention and the frozen disagreement audit."""
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

from research.scripts import benchmark_review as bench


review = bench.review
A, S, R = '动作/冒险', '射击', 'RPG'
LEX = 'ASRTPMND'
RANKS = {'lex': LEX, 'fp': LEX, 'q8': 'RSATPMND'}


def example():
    return {
        'retained': R, 'visible': [R, A], 'reason': 'insufficient_activity',
        'evidence': {R: [{'source': 'fallback'}], A: [{'source': 'genre', 'value': 'Action'}]},
    }


class ReviewTests(TestCase):
    def test_supplements_do_not_rewrite_the_old_decision_or_order(self):
        row = bench.prior.model.store_features({
            'tags': [122, 597, 4231, 5395, 3871], 'genres': ['RPG'],
            'about_the_game': 'An adventure shooting game.',
        })
        before = deepcopy(row)
        result = bench.inspect(row)
        self.assertEqual(row, before)
        self.assertNotIn('comparison', result)
        old, new = result['baseline'], result['expanded']
        self.assertEqual(old['visible'], [R, A])
        self.assertEqual(new['visible'], [R, A, S])
        self.assertEqual(new['retained'], old['retained'])
        self.assertNotIn(S, old['evidence'])
        self.assertEqual(new['evidence'][S], [{
            'source': 'style', 'language': 'en', 'field': 'about_the_game', 'cue': 'shooter_style',
        }])

    def test_negative_example_and_spare_slots(self):
        for text in ('Not a shooting game.', 'A shooting game in an optional mode.'):
            row = bench.prior.model.store_features({
                'tags': [122, 597, 4231, 5395, 3871], 'genres': ['RPG'], 'about_the_game': text,
            })
            result = bench.inspect(row)
            self.assertNotIn(S, result['expanded']['visible'])
        row = bench.prior.model.store_features({
            'tags': [21, 4231, 4106, 5547, 1697], 'genres': ['RPG', 'Strategy', 'Adventure', 'Adventure'],
        })
        result = bench.inspect(row)
        self.assertEqual(result['expanded']['visible'], result['baseline']['visible'])
        self.assertEqual(result['expanded']['remaining'], [A])
        self.assertEqual(result['expanded']['evidence'][A], [{'source': 'genre_hint', 'value': 'Adventure'}])

    def test_only_review_hints_and_no_quantized_vote(self):
        row = example()
        result = review.compare(row, RANKS)
        self.assertEqual(result['retained'], R)
        self.assertEqual(result['suggestion'], A)
        self.assertEqual(result['support'], row['evidence'][A])
        self.assertEqual(result['trials']['q8'], R)
        self.assertIsNone(review.compare(row, RANKS, protected=True)['suggestion'])
        alt = dict(RANKS, fp='RSATPMND', q8=LEX)
        self.assertEqual(review.compare(row, alt)['reason'], 'disagree')
        self.assertEqual(review.compare(row, dict(RANKS, lex=None))['reason'], 'missing_or_tied')
        restricted = review.compare(row, dict(RANKS, fp='SARTPMND'))
        self.assertEqual(restricted['reason'], 'restricted_only')
        self.assertEqual(restricted['trials']['both_visible'], A)
        self.assertEqual(restricted['trials']['both_global'], R)

    def test_do_not_promote_conflicts_or_weak_support(self):
        for reason in ('supported', 'description_conflict', 'competing_activities', 'outside_pair'):
            self.assertEqual(review.compare(dict(example(), reason=reason), RANKS)['reason'], 'preserve_rule')
        for source in ('tag', 'style', 'genre_hint', 'fallback'):
            row = example()
            row['evidence'][A] = [{'source': source}]
            self.assertEqual(review.compare(row, RANKS)['reason'], 'no_support')
        for source in ('genre', 'description'):
            row = example()
            row['evidence'][R].append({'source': source})
            result = review.compare(row, RANKS)
            self.assertIsNone(result['suggestion'])
            self.assertEqual(result['reason'], 'explicit_conflict')
            self.assertEqual(result['competing'], [{'source': source}])
            self.assertEqual(result['trials']['guarded'], A)
            self.assertEqual(result['trials']['conflict_free'], R)

    def test_invalid_rankings_and_misaligned_keys_are_rejected(self):
        for rank in ('', 'A', 'ASRTPMNA', 'ASRTPMNDX', True, {}):
            with self.subTest(rank=rank), self.assertRaises(ValueError):
                review.decode(rank)
        for values in (dict(RANKS, reference=A), dict(RANKS, appid=42), {'lex': LEX}):
            with self.assertRaises(ValueError):
                review.compare(example(), values)
        with self.assertRaises(ValueError):
            review.compare(example(), RANKS, protected=1)
        for rows in ([], [{'appid': True}], [{'appid': -1}]):
            with self.assertRaises(ValueError):
                bench.sample.rankings(rows, "baseline_brief")
        with patch.object(bench.sample, 'RANKS_SHA256', 'wrong'), self.assertRaises(ValueError):
            bench.sample.rankings([], "baseline_brief")
        with self.assertRaises(ValueError):
            bench.measure({}, {0: None}, {})

    def test_unknowns_are_unscored_and_wrong_to_wrong_is_not_a_gain(self):
        row = example()
        row['pair'] = 'action_rpg'
        record = {'baseline': row, 'expanded': row, 'comparison': review.compare(row, RANKS)}
        results = bench.measure({1: record, 2: record}, {1: S, 2: None}, {'action_rpg': S})
        self.assertEqual(results['scored'], 1)
        stats = results['trials']['lex']
        self.assertEqual((stats['gained'], stats['lost'], stats['changed_both_wrong']), (0, 0, 1))
        self.assertEqual((stats['changes'], stats['changes_unscored']), (2, 1))

    def test_reproduce_original_references_and_disclose_failures(self):
        report = bench.benchmark()
        earlier, probe = report['development'], report['previous']
        self.assertEqual([earlier['scored'], probe['scored']], [132, 31])
        for sample, expected in ((earlier, [65, 81, 89, 87]), (probe, [14, 23, 20, 19])):
            trials = sample['trials']
            self.assertEqual([trials[k]['matched'] for k in ('prior', 'lex', 'fp', 'q8')], expected)
            for counts in trials.values():
                self.assertEqual(counts['matched'], trials['prior']['matched'] + counts['gained'] - counts['lost'])
                self.assertEqual(counts['changes'], sum(counts[k] for k in (
                    'changes_unscored', 'gained', 'lost', 'changed_both_wrong')))
            coverage = sample['coverage']
            for k in ('slots', 'slots_all'):
                self.assertEqual(coverage['expanded'][k], coverage['matched'][k])
        self.assertEqual([probe['coverage'][k]['included'] for k in ('original', 'expanded', 'matched')],
                         [28, 30, 29])
        self.assertEqual(earlier['trials']['guarded']['lost'], 13)
        self.assertEqual(probe['trials']['guarded']['lost'], 0)
        self.assertEqual(earlier['trials']['conflict_free']['changes'], 1)
        self.assertEqual(probe['trials']['conflict_free']['changes'], 0)
        self.assertEqual(bench.benchmark(3167810)['expanded']['visible'], [R, A, S])

    def test_single_rating_is_separate_from_orders_and_identity_free_inputs(self):
        rows, digest, related = bench.sample.probe()
        self.assertEqual(len(rows), 40)
        self.assertEqual(len(related), 2)
        self.assertFalse(any('ratings' in r or 'labels' in r or 'title' in r for r in rows))
        self.assertEqual([r['appid'] for r in rows], [v[2] for v in bench.sample.draw()])
        ratings = bench.prior.previous.activity_sample.single_review
        with self.assertRaises(ValueError):
            ratings(rows, digest, path=bench.prior.REVIEW)
        with patch.object(bench.sample, 'FEATURES_SHA256', ''), self.assertRaises(ValueError):
            bench.sample.probe()
        with self.assertRaises(ValueError):
            bench.benchmark(trial='invented')
        with self.assertRaises(ValueError):
            bench.benchmark(-1)

    def test_new_study_reports_mixed_outcomes_and_family_exclusions(self):
        expected = {
            'baseline_brief': (82, 21, 20, 20),
            'baseline_short_first': (79, 22, 22, 20),
            'grouped_brief': (82, 20, 21, 20),
            'grouped_short_first': (80, 23, 23, 21),
            'extended_brief': (80, 21, 23, 22),
            'extended_short_first': (78, 23, 25, 23),
        }
        self.assertEqual(set(bench.sample.TRIALS), set(expected))
        for name, matches in expected.items():
            report = bench.benchmark(trial=name)
            panels = [report[p] for p in ('development', 'previous', 'probe', 'separate')]
            self.assertEqual([p['scored'] for p in panels], [132, 31, 30, 28])
            self.assertEqual(tuple(p['trials']['both_global']['matched'] for p in panels), matches)
            self.assertEqual([report['groups'][g]['scored'] for g in ('action_rpg', 'shooter_rpg')], [19, 11])
            for key in ('original', 'expanded', 'matched'):
                self.assertEqual(report['probe']['coverage'][key]['included'], 28)
        # The high-scoring trial still damages a correct RPG call and changes three unknowns.
        chosen = bench.benchmark(trial='extended_short_first')
        result = chosen['probe']['trials']['both_global']
        self.assertEqual((result['gained'], result['lost'], result['changes_unscored']), (8, 1, 3))
        self.assertEqual(chosen['development']['trials']['both_global']['lost'], 17)
        self.assertEqual(chosen['probe']['trials']['conflict_free']['changes'], 0)

    def test_unscored_only_never_reports_a_gain(self):
        row = dict(example(), pair='action_rpg')
        record = {'baseline': row, 'expanded': row, 'comparison': review.compare(row, RANKS)}
        result = bench.measure({1: record}, {1: None}, {'action_rpg': S})
        self.assertEqual(result['scored'], 0)
        self.assertEqual(result['trials']['lex']['gained'], 0)
        self.assertEqual(result['trials']['lex']['changes_unscored'], 1)
