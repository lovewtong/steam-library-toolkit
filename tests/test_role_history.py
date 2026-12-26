"""Check role training coverage and isolation against each frozen public replay."""
import hashlib
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from research.scripts import benchmark_reliability as latest, role_history as history


class RoleHistoryTests(unittest.TestCase):
    def test_exclusion_includes_every_draw_without_reading_assessments_or_cues(self):
        read = Path.read_bytes

        def inputs_only(path):
            self.assertTrue(path.name.endswith('-sampling.json') or path.name in {
                'classification-general-development.json', 'classification-general-calibration.json',
                'classification-general-holdout.json'}, path.name)
            return read(path)

        with patch.object(Path, 'read_bytes', inputs_only):
            ids = history.all_ids()
        old = latest.old
        expected = old.prior.history() | {r[0] for source in (old.prior, old, latest)
                                          for r in source._read('sampling')}
        self.assertEqual(ids, expected)
        self.assertEqual(len(ids), 1983)

    def test_replay_matches_original_table_both_readings_and_only_the_four_shared_heads(self):
        with patch.object(latest.model, 'parameters', side_effect=AssertionError):
            folds = history.historical()
        self.assertEqual(list(map(len, folds)), [111, 85, 37, 69, 169, 187])
        self.assertEqual(len(set().union(*folds)), 658)
        self.assertEqual([sum(latest.BASE.consensus(r['marks'][:2]) != '?' for r in f.values())
                          for f in folds], [96, 72, 34, 60, 142, 161])
        self.assertEqual(sum(r['protected'] for f in folds for r in f.values()), 2)
        self.assertEqual(sum(r['current'] == '-' for f in folds for r in f.values()), 2)

        fixtures = latest.model.PARAMS.parent
        tags = dict(json.loads((fixtures / 'classification-reliability-history.json').read_bytes())['rows'])
        cues = dict(json.loads((fixtures / 'classification-role-history.json').read_bytes())['rows'])
        self.assertEqual((len(tags), len(cues)), (495, 697))
        for (source, parts, args), fold in zip(history.SOURCES, folds, strict=True):
            raw = source.predict(*args)
            marks = source.assess(raw, *args)
            genres = {i: g for part in parts for i, _, _, g, *_ in source._read(part)}
            self.assertEqual(list(fold), [i for i in raw if not raw[i]['related']])
            for i, original in raw.items():
                observed = original['tags'] if source is latest else tags.pop(i)
                signals = cues.pop(i)
                if original['related']:
                    continue
                result = original['result']
                evidence = {'en': {}, 'zh': {}}
                for lang in evidence:
                    view = original['evidence'][lang]
                    for model in ('mini', 'e5'):
                        scores = (view['scores'][model + '_983'] if source is history.bilingual
                                  else view[model]['scores'])
                        evidence[lang][model] = {'scores': scores}
                self.assertIs(fold[i]['protected'], result['protected'])
                self.assertEqual(fold[i], dict(current=result['current'], protected=result['protected'],
                                               genres=genres[i], tags=observed, cues=signals,
                                               marks=marks[i], evidence=evidence))
        self.assertFalse(tags or cues)

    def test_reusing_a_failed_draw_or_training_game_is_rejected(self):
        failed = next(i for i, *_, status in latest.old._read('sampling') if status.startswith('zh_'))
        trained = latest.BASE._read('development')[0][0]
        for i in (failed, trained):
            draw = [[i, '', '', '', 'related']]
            with patch.object(latest, '_read', return_value=draw), self.assertRaises(ValueError):
                history.all_ids()

    def test_changed_or_duplicate_histories_cannot_silently_replace_data(self):
        body = json.dumps({'rows': [[1, []], [1, []]]}).encode()
        with patch.object(Path, 'read_bytes', return_value=body):
            for name in ('role', 'reliability'):
                with self.assertRaises(ValueError):
                    history._history(name, '0' * 64)
                with self.assertRaises(ValueError):
                    history._history(name, hashlib.sha256(body).hexdigest())

    def test_related_games_require_cues_and_correct_alignment_before_exclusion(self):
        read = history._history
        related = next(i for i, *_, state in history.bilingual._read('sampling') if state == 'related')

        def swapped(name, digest):
            rows = read(name, digest)
            if name == 'role':
                rows[1] = rows.pop(related)
            return rows

        with patch.object(history, '_history', swapped), self.assertRaises(ValueError):
            history.historical()

    def test_related_flag_and_secondary_reading_must_be_valid(self):
        read = history.bilingual._read
        for target in ('holdout', 'assessment'):
            def changed(part):
                rows = read(part)
                if part == target == 'holdout':
                    rows[0][5] = not rows[0][5]
                if part == target == 'assessment':
                    rows[0][1] = 'RRYX'
                return rows

            with patch.object(history.bilingual, '_read', changed), self.assertRaises(ValueError):
                history.historical()
