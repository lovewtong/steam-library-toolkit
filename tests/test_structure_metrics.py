"""Check the public first-freeze scores independently of any subsequent extractor."""
from copy import deepcopy
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from research.scripts import structure_metrics as metrics


class StructureMetrics(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = metrics.run()

    def test_exact_first_pick_and_paired_games(self):
        report = self.report
        overall, paired = report['overall'], report['paired']
        self.assertEqual([s['total'] for s in report['strata']], [48, 48, 48, 36])
        self.assertEqual((overall['positives'], overall['negatives'], overall['unresolved']), (88, 79, 13))
        self.assertEqual((paired['games'], paired['seed'], paired['draws']), (167, 331, 5000))
        self.assertEqual((paired['method'], paired['baseline']), ('selected', 'previous'))
        self.assertAlmostEqual(paired['delta'], 70/176 - 70/179)
        self.assertAlmostEqual(paired['ci95'][0], -0.0372670807)
        self.assertAlmostEqual(paired['ci95'][1], 0.0511183946)
        for method, negatives, alternatives in (('previous', 27, 43), ('selected', 23, 41)):
            scores = overall['methods'][method]
            self.assertEqual((scores['hits'], scores['false_on_negative'], scores['unverified']), (35, negatives, 9))
            self.assertEqual(scores['accepted_including_alternatives'], alternatives)
        self.assertFalse(report['gates']['gain'] or report['gates']['precision'])
        self.assertFalse(report['human_verified'] or report['production_enabled'])
        self.assertEqual(json.loads(json.dumps(report, allow_nan=False)), report)

    def test_distinct_probe_denominators_and_no_supplement_pooling(self):
        for key, known, abstain, exact in (('subjects', 112, 29, 66), ('operability', 149, 46, 64)):
            observed = self.report[key]
            self.assertEqual((observed['known'], observed['abstentions'], observed['exact']), (known, abstain, exact))
            self.assertEqual(observed['unresolved'], 157-known)
            self.assertEqual(observed['decided_accuracy'], exact/(known-abstain))
            self.assertEqual(observed['decision_coverage'], (known-abstain)/known)
        for key, n, known, exact in (('relations', 26, 22, 12), ('supplement', 7, 6, 4)):
            observed = self.report[key]
            self.assertEqual((observed['probes'], observed['known'], observed['exact']), (n, known, exact))
            self.assertEqual(observed['unresolved'], n-known)
            self.assertEqual(observed['precision'], exact/known)
        self.assertFalse(self.report['gates']['relation_support'])
        self.assertEqual(self.report['relations']['confusion']['N']['T'], 1)
        self.assertEqual(self.report['relations']['confusion']['R']['A'], 1)

    def test_agreed_absence_is_an_error_and_agreed_unknown_is_unresolved(self):
        kinds = ('delegate', 'trigger', 'resource', 'purpose', 'sequence', 'parallel')
        probes = [metrics._link_probe([dict(kind=k)], 0, [v, v]) for k, v in zip(kinds, 'DTRPSA', strict=True)]
        probes.extend([('D', ['N', 'N']), ('P', ['?', '?']), ('S', ['S', 'T'])])
        stats = metrics._relations(probes, 12)
        self.assertEqual((stats['exact'], stats['known'], stats['unresolved']), (6, 7, 2))
        self.assertEqual((stats['coverage'], stats['precision']), (9/12, 6/7))
        self.assertIsNone(metrics._relations(probes[-2:], 2)['precision'])

    def test_laplace_estimates_share_exactly_the_matched_resolved_subset(self):
        scores = self.report['calibration']
        self.assertEqual((scores['known'], scores['unresolved'], scores['missing'], scores['changed']), (149, 8, 1, 9))
        self.assertEqual((scores['missing_known'], scores['changed_known']), (0, 9))
        self.assertEqual((scores['eligible'], scores['scored'], scores['accepted']), (147, 140, 0))
        self.assertEqual(scores['groups']['review'], dict(probability=7/42, eligible=44, unresolved=2, yes=10, no=32))
        self.assertEqual(scores['base_probability'], 43/117)
        self.assertAlmostEqual(scores['brier'], 0.2241707875)
        self.assertAlmostEqual(scores['global_brier'], 0.2334846540)
        probes = [(('?', '?'), [('P', 'Y'), ('O', 'Y')], 'review'),
                  (('P', 'Y'), [('P', 'N'), ('P', 'N')], 'review'),
                  (('P', 'Y'), [('P', 'Y'), ('P', 'Y')], None),
                  (('P', 'Y'), [('P', '?'), ('P', '?')], 'play')]
        scores = metrics._calibration(probes)
        self.assertEqual((scores['eligible'], scores['scored']), (2, 1))
        self.assertAlmostEqual(scores['brier'], (1-7/42)**2)
        self.assertAlmostEqual(scores['global_brier'], (1-43/117)**2)
        self.assertIsNone(metrics._calibration(probes[1:])['brier'])

    def test_exclusions_and_digest(self):
        self.assertEqual(self.report['provenance'], dict(verified_exclusions=2021, planned_exclusions=2033,
                                                        archive_verified=False))
        with self.assertRaises(ValueError):
            metrics.samples([1])
        # Same planned size after adding the 180 + 150 prior games, but wrong membership.
        fake = set(range(1, 2033-180-150+1))
        with patch.object(metrics.ba, '_history', return_value=fake), self.assertRaisesRegex(ValueError, 'archive'):
            metrics.samples([1])
        data = (Path(__file__).resolve().parents[1] / 'research/tests/fixtures/classification-structure331-frozen.json').read_bytes()
        with patch.object(Path, 'read_bytes', return_value=data.replace(b'\r\n', b'\n').replace(b'\n', b'\r\n')):
            self.assertEqual(len(metrics.load('frozen')['rows']), 180)
        with patch.object(Path, 'read_bytes', return_value=data+b' '), self.assertRaises(ValueError):
            metrics.load('frozen')

    def test_unpack_and_validate_all_evidence(self):
        row = next(r for r in metrics.load('frozen')['rows'] if len(r[6]) > 1)
        events, links = metrics.unpack(row[5], row[6])
        self.assertEqual([list(e.values()) for e in events], row[5])
        self.assertEqual([list(link.values()) for link in links], row[6])
        self.assertNotIn('calibration', events[0])
        for key, bad in (('span', [True, 3]), ('actor', 'world'), ('actor_span', [0, 99]),
                         ('object_span', events[0]['span']), ('tool_span', [3, 3]), ('control', 'unknown'),
                         ('status', 'review'), ('prior_status', 'old'), ('reasons', [])):
            with self.subTest(key=key), self.assertRaises(ValueError):
                metrics._evidence([dict(events[0], **{key: bad}), *events[1:]], links, row[2])
        for key, bad in (('left', False), ('left', -1), ('right', links[-1]['left']),
                         ('right', len(events)), ('kind', 'other'), ('cue', [0, row[2]+1])):
            with self.subTest(key=key), self.assertRaises(ValueError):
                metrics._evidence(events, [*links[:-1], dict(links[-1], **{key: bad})], row[2])

    def test_reject_unbound_misaligned_or_changed_records_after_loading(self):
        fixtures = {k: metrics.load(k) for k in ('frozen', 'supplement', 'ratings')}
        rows = fixtures['frozen']['rows']
        k = next(i for i, r in enumerate(rows) if r[6])
        for name, path, bad in (
                ('ratings', ('parent',), 'x'), ('ratings', ('supplement',), 'x'),
                ('ratings', ('rows', 0, 0), rows[1][0]), ('ratings', ('rows', k, 3), ['A', 'X']),
                ('frozen', ('rows', k, 7), False), ('frozen', ('rows', k, 8), False),
                ('frozen', ('rows', k, 2), 361), ('frozen', ('rows', k, 4), ['N']),
                ('supplement', ('rows', 0, 4), -1), ('supplement', ('parent',), 'x')):
            altered = deepcopy(fixtures)
            target = altered[name]
            for key in path[:-1]:
                target = target[key]
            target[path[-1]] = bad
            with self.subTest(name=name, path=path), patch.object(metrics, 'load', side_effect=altered.__getitem__):
                with self.assertRaises(ValueError):
                    metrics.samples()
        fixtures['supplement']['rows'][0][0] = fixtures['ratings']['extra'][0][0] = rows[0][0]
        with patch.object(metrics, 'load', side_effect=fixtures.__getitem__), self.assertRaises(ValueError):
            metrics.samples()
