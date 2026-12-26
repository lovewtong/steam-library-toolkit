"""Score the frozen development set and check reference isolation on synthetic rows."""
from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from research.scripts import benchmark_puzzle as b


A, P, N = b.model.actions.A, b.model.P, b.model.N


def example(aid, labels, text='Report anomalies.'):
    return dict(appid=aid, genres=['Action'], tags=[3799, 11014, 1664, 19, 21], state='available',
                labels=labels, roles=[], hits=[], evidence=b.model.actions.signals(text),
                puzzle=b.model.signals(text))


class PuzzleScoring(unittest.TestCase):
    def test_development_baseline_and_majority_are_the_original_predictions(self):
        rows, digest = b.development()
        self.assertEqual(digest, 'a25076df94eb16f84aa8d9b18e7c96999f3895808d5028f5ee23b2028fd434aa')
        result = b.evaluate(rows)
        self.assertEqual((result['selected'], result['available'], result['scored']), (108, 98, 90))
        self.assertEqual([result['policies'][k]['correct'] for k in b.POLICIES], [41, 51, 46, 56])
        for row in rows:
            if row['state'] != 'available':
                self.assertEqual(b.explain(row), {'appid': row['appid'], 'state': row['state']})
                continue
            actual = b.explain(row)['choices']
            old = b.sample.previous.explain(row)['choices']
            for k in ('full', 'majority'):
                self.assertEqual(actual[k], old[k])
        conflict = next(e for e in result['examples'] if e['appid'] == 4584180)
        self.assertEqual(conflict['reason'], 'conflicting_objectives')
        self.assertEqual(set(conflict['choices'].values()), {N})

    def test_development_cannot_reorder_or_replace_earlier_references(self):
        original = json.loads(b.DEVELOPMENT.read_bytes())
        changed = deepcopy(original)
        changed['records'][0].append({'labels': [N, N]})
        for invalid in (changed, dict(original, source_sha256='0' * 64),
                        dict(original, records=original['records'][1:]),
                        dict(original, records=original['records'][::-1]),
                        dict(original, records=original['records'] + [original['records'][0]])):
            with patch.object(b, 'DEVELOPMENT') as path, self.assertRaises(ValueError):
                path.read_bytes.return_value = json.dumps(invalid).encode()
                b.development()

    def test_rated_unrated_and_conflicts_are_accounted_for_separately(self):
        rows = [example(i, labels) for i, labels in enumerate(
            ([P, P], [A, A], [N, N], [None, P], [A, P]), start=1)]
        rows.append(dict(appid=6, state='age_screen'))
        initial = deepcopy(rows)
        g = b.evaluate(rows)
        self.assertEqual([g[k] for k in ('selected', 'available', 'low', 'disagree', 'scored')], [6, 5, 1, 1, 3])
        d = g['policies']['objective']['vs_full']
        self.assertEqual([d[k] for k in ('assigned', 'changed', 'improved', 'regressed',
                                        'different_miss', 'unscored')], [5, 3, 1, 1, 1, 2])
        self.assertEqual(rows, initial)
        with self.assertRaises(ValueError):
            b.evaluate(rows * 2)

    def test_only_common_references_can_contribute_to_paired_scores_or_changes(self):
        rows = [example(i, labels) for i, labels in enumerate(
            ([P, P], [N, N], [None, P], [A, P], [A, A], [P, P]), start=1)]
        result = b.evaluate(rows, ratings={1: [N, N], 2: [N, N], 3: [P, P], 4: [A, A], 5: [P, A]})
        self.assertEqual((result['with_chinese'], result['paired'], result['different_references']), (5, 2, [1]))
        for language, expected in [('en', [0, 1, 1, 1]), ('zh', [0, 0, 2, 0])]:
            policies = result[language]
            self.assertEqual([policies[k]['correct'] for k in b.POLICIES], expected)
            self.assertEqual(policies['objective']['vs_full']['assigned'], 2)
            self.assertEqual(policies['objective']['vs_full']['unscored'], 0)
        empty = b.evaluate(rows, ratings={})
        self.assertEqual(empty['paired'], 0)
        self.assertIsNone(empty['zh']['objective']['vs_full']['exact_p'])
