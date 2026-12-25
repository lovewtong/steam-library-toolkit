"""Reproduce frozen candidate statistics and test failure modes without trained models."""
from copy import deepcopy
import hashlib
import json
import unittest
from unittest.mock import patch

from research.scripts import benchmark_action_endpoints as study


class EndpointBenchmarkTests(unittest.TestCase):
    def test_frozen_panels_and_contrast_are_distinct(self):
        report = study.run(50)
        self.assertFalse(report['production_enabled'])
        self.assertEqual(report['reference'], 'paired AI')
        self.assertEqual(report['development']['total'], 648)
        a, b = report['fresh'], report['replication']
        self.assertEqual((a['total'], b['total']), (160, 120))
        self.assertEqual((a['unresolved'], b['unresolved']), (19, 13))
        self.assertEqual((a['paired']['previous']['games'], b['paired']['previous']['games']), (141, 107))
        self.assertEqual(a['lost'], 0)
        self.assertEqual(a['added'], dict(total=6, unverified=1, correct=1, negative=2, wrong_edge=2))
        self.assertEqual(a['endpoints']['source']['unlisted']['total'], 12)
        self.assertEqual(b['unlisted']['total'], 16)
        self.assertEqual(b['methods']['syntax']['hits'], 14)
        self.assertEqual(report['contrast']['selected']['total'], 48)
        self.assertFalse(report['gates']['transfer'])
        self.assertEqual(report['contrast']['selected']['denied_pair_hits'], 0)
        self.assertEqual(report['contrast']['selected']['negative_errors'], 2)
        self.assertFalse(report['provenance']['archive_verified'])
        self.assertFalse(report['provenance']['source_match']['dependency_probe'])
        self.assertEqual(report['provenance']['public_excluded'], 937)
        self.assertEqual(report['provenance']['planned_excluded'], 949)

    def test_forged_archive_is_not_accepted(self):
        panels = study.samples()
        for ids in ([], list(range(1, 825)), [True] * 824):
            with self.assertRaises(ValueError):
                study._provenance(panels, ids)

    def test_archive_membership_and_merged_exclusions_are_both_checked(self):
        panels = study.samples()
        public = sorted(study._exclusions(r['id'] for r in panels['development']))
        synthetic = public[:812] + list(range(10**12, 10**12 + 12))
        swapped = synthetic[1:] + [public[812]]
        merged = sorted(set(public).union(synthetic))
        self.assertEqual(merged, sorted(set(public).union(swapped)))
        pin = hashlib.sha256(json.dumps(synthetic, separators=(',', ':')).encode()).hexdigest()
        frozen, repeat = study._load('frozen'), study._load('repeat')
        frozen['plan']['exclusion_digest'] = hashlib.sha256(('predicate327|' + str(merged)).encode()).hexdigest()
        with patch.object(study, 'ARCHIVE_SHA256', pin), patch.object(
                study, '_load', side_effect=dict(frozen=frozen, repeat=repeat).__getitem__):
            self.assertTrue(study._provenance(panels, synthetic[::-1])['archive_verified'])
            with self.assertRaisesRegex(ValueError, 'membership'):
                study._provenance(panels, swapped)
            frozen['plan']['exclusion_digest'] = 'wrong digest'
            with self.assertRaisesRegex(ValueError, 'Wrong archive'):
                study._provenance(panels, synthetic)

    def test_no_mixed_answer_panels_or_changed_history(self):
        frozen, answers = study._load('frozen'), study._load('ratings')
        for field, value in (('parent', 'bad digest'), ('reference', 'human')):
            altered = dict(answers, **{field: value})
            with patch.object(study, '_load', side_effect=dict(frozen=frozen, ratings=altered).__getitem__):
                with self.assertRaises(ValueError):
                    study.samples()
        bad = deepcopy(answers)
        bad['rows'][0][-1] = [['N'], ['N']]
        with patch.object(study, '_load', side_effect=dict(frozen=frozen, ratings=bad).__getitem__):
            with self.assertRaises(ValueError):
                study.samples()

    def test_oov_and_missing_evidence_cannot_be_forged(self):
        row = next(r for r in study.samples()['fresh'] if r['selected'] != r['previous'])
        for field, value in [('selected', ['N']), ('candidates', []), ('vocab', [[1], []])]:
            with self.assertRaises(ValueError):
                study._validate(dict(row, **{field: value}))
        bad = deepcopy(row)
        bad['candidates'][0][-1] = [0, 1]
        with self.assertRaises(ValueError):
            study._validate(bad)

    def test_replication_rejects_reused_games_and_malformed_verb_bounds(self):
        panels = study.samples()
        repeat, ratings = study._load('repeat'), study._load('replication')
        for mutate in ('game', 'range', 'match'):
            data, ref = deepcopy(repeat), deepcopy(ratings)
            row = data['rows'][0]
            if mutate == 'game':
                row[0] = ref['rows'][0][0] = panels['fresh'][0]['id']
            elif mutate == 'range':
                row[-3] = [[1, row[3]+1]]
            else:
                row[-2] = not row[-2]
            with patch.object(study, '_load', side_effect=dict(repeat=data, replication=ref).__getitem__):
                with self.assertRaises(ValueError):
                    study.replication(panels, 50)

    def test_replication_rejects_one_verb_covering_both_endpoints(self):
        panels = study.samples()
        repeat, ratings = study._load('repeat'), study._load('replication')
        row = next(r for r in repeat['rows'] if r[4] == ['N'] and r[-2])
        row[-4] = []
        row[-3] = [[0, row[3]]]
        with patch.object(study, '_load', side_effect=dict(repeat=repeat, replication=ratings).__getitem__):
            with self.assertRaisesRegex(ValueError, 'Wrong parser support'):
                study.replication(panels, 50)

    def test_partial_answer_sheets_are_bound_to_slots_and_not_used_as_predictions(self):
        snippets = [dict(text='You polish the mirror to dazzle the ghost.', lang='en'),
                    dict(text='You polish the gem to dazzle the ghost.', lang='en')]
        forms = []
        for slot, panel in study.human_panels.panels(snippets).items():
            rows = [dict(index=j, value='N' if i == 0 or slot == 'A' else '?', note='hidden-note')
                    for j, i in enumerate(panel['order'])]
            forms.append(dict(panel['deck'], rows=rows))
        self.assertIsNone(study.compare(snippets, forms[0], None)['scores'])
        report = study.compare(snippets, *forms)
        self.assertFalse(report['independence_verified'])
        self.assertEqual(report['scores']['unresolved'], 1)
        self.assertEqual(report['scores']['methods']['selected']['unverified'], 1)
        self.assertNotIn('hidden-note', str(report))
        with self.assertRaises(ValueError):
            study.compare(snippets, *forms[::-1])
