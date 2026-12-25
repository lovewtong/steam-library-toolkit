"""Synthetic two-reader exports. These fixtures contain no observed human labels."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from research.scripts import evidence_review, human_panels as hp


def samples(n=9):
    return [dict(lang='zh', text=f'🧭找路，找路以回家。{i} AppID=123456') for i in range(n)]


def export(panel, votes):
    rows = []
    for j, i in enumerate(panel['order']):
        vote = votes[i]
        row = dict(index=j, value=vote[0] if vote else '', note='PRIVATE')
        if vote and len(vote) == 3:
            row.update(source=vote[1], target=vote[2])
        rows.append(row)
    return dict(panel['deck'], rows=rows)


class HumanPanels(unittest.TestCase):
    def test_distinct_deterministic_masked_decks_keep_map_private(self):
        for n in (1, 2, 9):
            source = samples(n)
            slots = hp.panels(source)
            self.assertEqual(slots, hp.panels(source))
            self.assertNotEqual(slots['A']['deck']['digest'], slots['B']['deck']['digest'])
            if n > 1:
                self.assertNotEqual(slots['A']['order'], slots['B']['order'])
            for slot, data in slots.items():
                self.assertEqual(sorted(data['order']), list(range(n)))
                page = evidence_review.render(data['deck'])
                payload = json.loads(page.split('id="data">')[1].split('</script>')[0])
                self.assertEqual(payload.keys(), {'digest', 'study', 'rows'})
                self.assertEqual(payload['study'], f'id2-325-{slot}')
                masked = evidence_review.deck(source)['rows']
                self.assertEqual(payload['rows'], [masked[i] for i in data['order']])
                self.assertNotIn('AppID', page)
                self.assertNotIn('123456', page)
                self.assertIn("connect-src 'none'", page)

    def test_two_readers_restore_order_and_distinguish_pending_reasons(self):
        snippets = samples()
        slots = hp.panels(snippets)
        goal = ['G', [4, 6], [7, 9]]
        left = [goal, ['N'], None, ['?'], ['N'], goal, goal, ['?'], ['R', [7, 9], [1, 3]]]
        right = [['G', [5, 6], [7, 8]], ['N'], None, None, goal,
                 ['G', [1, 3], [7, 9]], ['G', [7, 9], [4, 6]], ['?'], ['R', [7, 9], [1, 3]]]
        a, b = export(slots['A'], left), export(slots['B'], right)
        original = deepcopy([a, b])
        result = hp.compare(snippets, a, b)
        self.assertEqual([a, b], original)
        self.assertEqual(result['rows'], [[x, y] for x, y in zip(left, right, strict=True)])
        self.assertEqual(result['summary'], dict(total=9, agreed=3, missing=1, single=1, uncertain=1,
                                                 question_marks=3, type_disagreement=1, span_disagreement=2))
        self.assertEqual(result['needs_review'], dict(missing=[2], single=[3], uncertain=[7],
                                                     type_disagreement=[4], span_disagreement=[5, 6]))
        self.assertFalse(result['independence_verified'])
        self.assertNotIn('PRIVATE', str(result))
        self.assertNotIn('找路', str(result))

    def test_absent_readers_do_not_produce_negatives_or_agreement(self):
        source = samples(3)
        slots = hp.panels(source)
        votes = [['N'], None, ['?']]
        for slot in slots:
            result = hp.compare(source, **{slot.lower(): export(slots[slot], votes)})
            self.assertEqual(result['summary']['agreed'], 0)
            self.assertEqual(result['needs_review']['single'], [0, 2])
            self.assertEqual(result['needs_review']['missing'], [1])
            self.assertEqual(result['summary']['question_marks'], 1)
        self.assertEqual(hp.compare(source)['rows'], [[None, None]] * 3)

    def test_reject_swapped_copied_and_older_answers_even_for_one_snippet(self):
        source = samples(1)
        slots = hp.panels(source)
        a = export(slots['A'], [['N']])
        b = export(slots['B'], [['N']])
        old = dict(evidence_review.deck(source), rows=a['rows'])
        for wrong in (b, dict(b, study=a['study']), old, dict(old, study=a['study']),
                      dict(a, extra=True), dict(a, rows=[]), [], False):
            with self.assertRaises(ValueError):
                hp.compare(source, wrong, b)
        with self.assertRaises(ValueError):
            hp.compare(source, a, a)
        with self.assertRaises(ValueError):
            hp.compare([dict(source[0], text=source[0]['text'].replace('123456', '654321'))], a, b)

    def test_reject_reordered_inputs_and_invalid_votes(self):
        source = samples(3)
        slots = hp.panels(source)
        a = export(slots['A'], [['?'], ['N'], None])
        with self.assertRaises(ValueError):
            hp.compare(source[::-1], a)
        for changes in (dict(index=False), dict(value='G', source=[4, 6], target=[5, 9]),
                        dict(value='R', source=[4, 6], target=[12, 14]), dict(value='X'),
                        dict(note='x'*241), dict(score=1)):
            broken = deepcopy(a)
            broken['rows'][0].update(changes)
            with self.assertRaises(ValueError):
                hp.compare(source, broken)

    def test_cli_new_directory_private_progress_and_malformed_files(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source, output, answers = root/'原文.json', root/'盲评', root/'答卷.json'
            source.write_text(json.dumps(samples(1)), encoding='utf-8-sig')

            def run(*args):
                return subprocess.run([sys.executable, '-B', hp.__file__, '--input', source, *args],
                                      capture_output=True)

            result = run('--html-dir', output)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(sorted(p.name for p in output.iterdir()), ['A.html', 'B.html'])
            (output/'A.html').write_text('KEEP', encoding='utf-8')
            self.assertNotEqual(run('--html-dir', output).returncode, 0)
            self.assertEqual((output/'A.html').read_text(encoding='utf-8'), 'KEEP')
            data = export(hp.panels(samples(1))['A'], [['N']])
            answers.write_text(json.dumps(data), encoding='utf-8')
            result = run('--a', answers)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout), hp.compare(samples(1), data))
            self.assertNotIn(b'PRIVATE', result.stdout + result.stderr)
            self.assertNotEqual(run('--a', answers, '--b', answers).returncode, 0)
            self.assertNotEqual(run('--html-dir', root/'more', '--a', answers).returncode, 0)
            self.assertFalse((root/'more').exists())
            for raw in ('null', json.dumps(data).replace('"index": 0', '"index": 0,"index": 0')):
                answers.write_text(raw, encoding='utf-8')
                result = run('--a', answers)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, b'')
                self.assertNotIn(b'PRIVATE', result.stderr)


if __name__ == '__main__':
    unittest.main()
