"""Integrity checks for the replay. Live contrasts exercise the actual extractors."""
import unittest
from unittest.mock import patch

from research.scripts import benchmark_scope_fusion as study


class ScopeReplayTests(unittest.TestCase):
    def test_matched_pools_and_blind_partition(self):
        panels = study.samples()
        h, f = panels['history'], panels['fresh']
        self.assertEqual((len(h), len(f)), (552, 96))
        self.assertEqual(len({r['id'] for r in f}), 96)
        self.assertFalse({r['id'] for r in h} & {r['id'] for r in f})
        for r in h + f:
            self.assertTrue(all(c in r['raw'] for c in r['original']))
            self.assertTrue(r['selected'] == ['N'] or r['selected'] in r['allowed'])

    def test_no_reassigned_or_reused_games(self):
        frozen, ratings = study._load('frozen'), study._load('ratings')
        original = ratings['rows'][0][0]
        for key in (ratings['rows'][1][0], frozen['rows'][0][0], True):
            ratings['rows'][0][0] = key
            with patch.object(study, '_load', side_effect={'frozen': frozen, 'ratings': ratings}.__getitem__):
                with self.assertRaises(ValueError):
                    study.samples()
        ratings['rows'][0][0] = original
        ratings['parent'] = 'wrong'
        with patch.object(study, '_load', side_effect={'frozen': frozen, 'ratings': ratings}.__getitem__):
            with self.assertRaises(ValueError):
                study.samples()

    def test_checks_scope_decision_and_support(self):
        a = ['R', [15, 21], [2, 7]]
        c = [a, ['frames'], 'allow', ['clear'], [0, 24]]
        self.assertEqual(study._candidates(24, [a], a, [c]), ([a], [a]))
        for bad in ([c, c], [[*c[:-1], [0, 19]]], [[a, ['local_frames'], *c[2:]]],
                    [[a, ['unknown'], *c[2:]]], [[a, ['frames'], 'block', ['negated'], c[-1]]],
                    [[['G', [3, 6], [5, 9]], *c[1:]]], []):
            with self.assertRaises(ValueError):
                study._candidates(24, [a], a, bad)

    def test_unresolved_rows_not_scored_and_coverage_not_mistaken_for_hits(self):
        report = study.run(draws=60)
        self.assertEqual(report['reference'], 'paired AI')
        self.assertFalse(report['production_enabled'])
        self.assertEqual(report['fresh']['unresolved'], 7)
        self.assertEqual(report['fresh']['breakdown'], dict(
            no_candidates=13, wrong_candidates=9, filtered=2, not_selected=0, hit=8))
        for section in ('history', 'fresh'):
            item = report[section]
            self.assertEqual(sum(item['breakdown'].values()), item['positives'])
            self.assertLessEqual(item['methods']['selected']['hits'], item['pool']['allowed']['covered'])
            self.assertGreaterEqual(item['pool']['raw']['covered'], item['pool']['original']['covered'])
            self.assertEqual(item['paired']['expanded']['draws'], 60)
        self.assertFalse(report['gates']['precision'])
        self.assertFalse(report['gates']['contrast'])
        self.assertEqual(report['contrast']['selected']['denied_errors'], 0)
        self.assertEqual(report['contrast']['given_endpoints']['base'], 32)
        self.assertNotEqual(report['contrast']['given_endpoints'], report['contrast']['selected'])
