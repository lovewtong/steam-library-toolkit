"""Audit the fixed predictions without private texts, IDs from the timing archive or taggers."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from research.scripts import benchmark_action_agency as bench, verb_review


class AgencyEvaluation(unittest.TestCase):
    def test_fixed_evidence_and_independent_replication(self):
        result = bench.run(draws=100)
        second = result['replication']
        for r, counts, hits, negative, excluded in (
                (result, (88, 82, 10), 29, 12, 1691), (second, (78, 66, 6), 36, 11, 1871)):
            summary = r['overall']
            self.assertEqual(tuple(summary[k] for k in ('positives', 'negatives', 'unresolved')), counts)
            self.assertEqual(r['paired']['games'], sum(counts[:2]))
            self.assertEqual(summary['methods']['ranked']['hits'], hits)
            self.assertEqual(summary['methods']['ranked']['false_on_negative'], negative)
            self.assertEqual(r['changes']['first']['losses'], 1)
            self.assertEqual(r['provenance']['verified_exclusions'], excluded)
            self.assertFalse(r['provenance']['archive_verified'])
            self.assertFalse(r['gates']['precision'])
        self.assertEqual(result['contrast']['ranked']['negative_errors'], 8)
        self.assertEqual(result['contrast']['revised']['negative_errors'], 0)
        self.assertEqual(result['contrast']['revised']['complete'], 32)
        self.assertEqual(result['contrast']['replay']['complete'], 33)
        self.assertEqual(result['revised_operability']['exact'], 51)
        self.assertEqual(result['subjects']['known'], 98)
        self.assertEqual(result['operability']['known'], 115)
        self.assertFalse(result['human_verified'] or result['production_enabled'])

    def test_disagreements_and_alternatives_do_not_change_primary_metric(self):
        row = bench._row(1, 12, dict(ranked=[5, 7]), [[[0, 2], [5, 7]], [[0, 2], [5, 7]]])
        missing = bench._row(2, 12, dict(ranked=[3, 5]), [[['?']], [[3, 5]]])
        stats = bench.summarize([row, missing], ('ranked',))
        self.assertEqual(stats['unresolved'], 1)
        method = stats['methods']['ranked']
        self.assertEqual((method['hits'], method['accepted_including_alternatives'], method['unverified']), (0, 1, 1))
        for bad in ([[1, 3], [2, 4]], [[2, 4], ['N']], [], [[1, 13]]):
            with self.assertRaises(ValueError):
                bench._row(1, 12, {}, [bad, [['N']]])

    def test_abstention_and_disagreement_are_different(self):
        probes = [(('?', '?'), [('P', 'Y'), ('P', 'N')]), (('P', 'Y'), [('?', 'Y'), ('?', 'Y')])]
        report = bench.attribution(probes, 0)
        self.assertEqual((report['known'], report['unresolved'], report['abstentions']), (1, 1, 1))
        self.assertIsNone(report['decided_accuracy'])
        self.assertEqual(bench.attribution(probes, 1)['exact'], 1)

    def test_invalid_evidence_and_unbound_replay(self):
        item = next(r for r in bench._load('frozen')['rows'] if r[5])
        for name, value in [('actor_span', [0, item[2]+1]), ('score', True),
                            ('span', ['N']), ('source', 'pos'), ('status', 'approved')]:
            bad = deepcopy(item)
            bad[5][0][name] = value
            with self.assertRaises(ValueError):
                bench._audit(bad)
        with self.assertRaises(ValueError):
            bench.samples([1])
        with self.assertRaises(ValueError):
            bench.verify_replay([dict(lang='zh', text='你建造木屋。')])

    def test_replay_includes_secondary_and_rejected_actions(self):
        real = bench.agency.inspect

        def change(snippets):
            result = real(snippets)
            c = next(c for r in result['rows'] for c in r['candidates'] if c['status'] != 'play')
            c['reasons'] = ['weak']
            c['actor_span'] = [999, 1000]
            return result

        with patch.object(bench.agency, 'inspect', side_effect=change), self.assertRaises(ValueError):
            bench.contrast()

    def test_private_comparison_requires_two_matching_slots(self):
        data = [dict(lang='zh', text='你收集石料。')]
        decks = verb_review.panels(data)
        a, b = [dict(decks[k]['deck'], rows=[dict(index=0, vote=[1, 3])]) for k in 'AB']
        self.assertIsNone(bench.compare(data, a)['evaluation'])
        with self.assertRaises(ValueError):
            bench.compare(data, a, a)
        result = bench.compare(data, a, b)
        self.assertFalse(result['independence_verified'])
        self.assertEqual(result['evaluation']['methods']['ranked']['hits'], 1)
        self.assertNotIn('石料', json.dumps(result, ensure_ascii=False))

    def test_cli_rejects_nulls_and_mixed_inputs(self):
        script = Path(bench.__file__).resolve()
        with tempfile.TemporaryDirectory() as work:
            path = Path(work)/'sample.json'
            path.write_text('null', encoding='utf8')
            for opts in (['--archive-ids', path], ['--input', path, '--a', path],
                         ['--input', path, '--replay', path], ['--replay', path, '--b', path]):
                out = subprocess.run([sys.executable, '-B', script, *opts], cwd=work, capture_output=True)
                self.assertEqual(out.returncode, 2)
                self.assertNotIn(b'Traceback', out.stderr)
