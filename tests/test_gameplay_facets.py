"""Keep review evidence separate from a change of primary category."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from research.scripts import benchmark_facets as bench


f = bench.facets


class GameplayFacetTests(TestCase):
    def test_combined_facets_and_attribution(self):
        record = f.inspect_store({
            'short_description': 'Dodge and shoot! Gain XP and loot.',
            'about_the_game': 'Dodge and shoot! Players can allocate stat points.',
        })
        self.assertEqual(record['facets'], list(f.CUES))
        self.assertTrue(record['choice'])
        self.assertEqual(len(record['evidence']), 3)
        self.assertEqual(record['evidence'][-1], {
            'field': 'about_the_game', 'sentence': 2, 'cues': ['build'], 'excluded': False, 'choice': True,
        })
        self.assertNotIn('text', str(record))

    def test_level_does_not_imply_a_choice(self):
        for text in ('Level up and find new gear.', 'Many classes and passive skills.',
                     'Pick a lock. Your class is assigned.', 'The system chooses a class.',
                     'Enemies choose a class.', 'Players cannot choose skills.',
                     'You choose a class automatically.', 'Select a class in the optional mode.',
                     'Customize your character appearance.', 'In the tutorial you choose skills.'):
            with self.subTest(text=text):
                self.assertFalse(f.inspect_store({'short_description': text})['choice'])
        self.assertTrue(f.inspect_store({'about_the_game': 'Choose a class.'})['choice'])

    def test_input_excludes_identity_and_predictions(self):
        for value in (None, {'appid': 1}, {'title': 'Choose skills'}, {'nli': True}, {'about_the_game': []}):
            with self.assertRaises(ValueError):
                f.inspect_store(value)
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'input.json'
            path.write_text('{"about_the_game":"a","about_the_game":"b"}', encoding='utf-8')
            with self.assertRaises(ValueError):
                bench.BASE.sample._read(path)

    def test_missing_scores_and_manual_protection(self):
        flags = dict(cue=True, choice=False, nli=None, srl=None)
        self.assertEqual(f.assess(f.RPG, f.ACTION, flags)['reason'], 'unresolved_cue')
        flags['srl'] = True
        self.assertEqual(f.assess(f.RPG, f.SHOOTER, flags)['reason'], 'build_conflict')
        self.assertEqual(f.assess(f.RPG, f.ACTION, flags, protected=True),
                         {'retained': f.RPG, 'reason': 'protected', 'suggestion': None})
        for bad in ({'cue': 1}, {'nli': 'unknown'}, {'cue': False, 'choice': True}, {'ratings': []}):
            with self.assertRaises(ValueError):
                f.assess(f.RPG, f.ACTION, {**flags, **bad})

    def test_protect_only_outgoing_rpg_and_keep_secondary_test_separate(self):
        signals = dict(cue=True, choice=False, srl=False, nli=False, split=True)
        for source, dest in ((f.RPG, f.ACTION), (f.RPG, f.SHOOTER), (f.RPG, '策略'), (f.ACTION, f.RPG)):
            trials = dict(prior=source, both_global=dest, guarded=source, conflict_free=source)
            outcome = bench.compare(trials, signals)
            self.assertEqual(outcome['trials']['union'], dest)
            expected = source if dest in (f.ACTION, f.SHOOTER) else dest
            self.assertEqual(outcome['trials']['split'], expected)
            self.assertEqual(outcome['review']['retained'], source)
            self.assertIsNone(outcome['review']['suggestion'])
        with self.assertRaises(ValueError):
            bench.compare(trials, {**signals, 'nli': None})

    def test_replay_digests_and_ratings_isolation(self):
        with patch.dict(bench.DIGESTS, signals='invalid'), self.assertRaisesRegex(ValueError, 'digest'):
            bench.benchmark()
        with patch.object(bench, 'previous_windows', return_value=set()), self.assertRaisesRegex(ValueError, 'metadata'):
            bench.benchmark()
        with patch.object(bench, '_labels', side_effect=AssertionError):
            self.assertEqual(set(bench.benchmark(2344520)), {'review', 'signals', 'trials'})
            with self.assertRaises(ValueError):
                bench.benchmark(-1)

    def test_never_convert_unknown_or_missing_to_negative(self):
        for records, refs, build in (({}, {}, {}), ({1: {}}, {2: None}, {}),
                                     ({1: {}}, {1: 'unknown'}, {}), ({1: {}}, {1: None}, {1: False})):
            with self.assertRaises(ValueError):
                bench.measure(records, refs, build)

    def test_fixed_cohorts_and_independent_unknowns(self):
        result = bench.benchmark()
        expected = {
            'history': (147, 132, 65, 78, 77), 'prior227': (227, 193, 97, 126, 124),
            'new40': (40, 35, 21, 24, 27), 'unrelated': (36, 31, 17, 22, 23),
            'unseen_window': (19, 18, 12, 10, 11), 'search_only': (17, 13, 5, 12, 12),
            'older': (22, 19, 13, 13, 14), 'recent': (14, 12, 4, 9, 9),
        }
        for name, (size, scored, *scores) in expected.items():
            row = result[name]
            self.assertEqual((row['available'], row['scored']), (size, scored))
            self.assertEqual([row['trials'][k]['matched'] for k in ('prior', 'both_global', 'union')], scores)
            for counts in row['trials'].values():
                self.assertEqual(counts['matched'], scores[0] + counts['gained'] - counts['lost'])
        fresh = result['unrelated']
        self.assertEqual(fresh['build_labels'], {'Y': 14, 'N': 14, '?': 8})
        self.assertEqual(fresh['detection']['union'], dict(tp=8, fp=1, fn=6, tn=13))
        self.assertEqual(fresh['trials']['union'], dict(matched=23, gained=8, lost=2, rpg=8, changes_unscored=2))
        records, meta, _ = bench._records()
        for i, item in meta.items():
            if not item['related']:
                self.assertEqual(records[i]['trials']['cue'], records[i]['trials']['union'])
                self.assertEqual(records[i]['signals']['choice'], records[i]['signals']['srl'])
