"""Replay synthetic search windows, including missing and conflicting detail pages."""
import hashlib
import json
import unittest
from unittest.mock import patch

from research.scripts import ablation_sample as sample


def windows():
    return {str(k): [] for k in reversed(sample.WINDOWS)}


class AblationSampleTests(unittest.TestCase):
    def test_first_occurrence_precedes_filtering_and_rpg_needs_a_second_class(self):
        frame = windows()
        frame['1000'] = [[1, [1664]], [2, [5900, 6129]], [3, [1664, 11014]]]
        frame['1100'] = [[1, [1664, 3799]]]
        frame['4000'] = [[2, [1774, 1625]], [4, [4255, 5379]]]
        frame['7000'] = [[5, [4231]], [6, [4231, 6129]], [7, [4231, 1774]], [8, [4231, 1646]]]
        frame['8000'] = [[4, [4231, 3814]], [9, [1774, 1646]]]
        excluded = {3}
        result = sample.draw(frame, excluded)
        self.assertEqual(excluded, {3})
        self.assertEqual(result[:2], [('narrative', 1000, 2), ('combat', 4000, 4)])
        self.assertCountEqual(result[2:], [('rpg', 7000, 7), ('rpg', 7000, 8)])

    def test_bad_windows_and_public_rows_are_rejected(self):
        for entry in ([True, []], [1, [0]], [1, [1, 1]], [1, list(range(1, 7))], [1, 'free text']):
            with self.subTest(entry=entry), self.assertRaises(ValueError):
                sample.draw({**windows(), '9000': [entry]}, set())
        frame = windows()
        del frame['8000']
        with self.assertRaises(ValueError):
            sample.draw(frame, set())
        row = dict(appid=1, window=9000, group='rpg', state='available', genres=['RPG'],
                   tags=[4231, 1646, 19, 21, 492], hits=[], actions=[], roles=[], labels=['RPG', 'RPG'],
                   secondary=[None, None], evidence={'en': [], 'zh': [], 'zh_fields': []})
        sample.verify(row)
        for invalid in (dict(roles=[{}]), dict(evidence={}), dict(group='combat'), dict(appid=False),
                        dict(window=9000.), dict(title='raw'), dict(state='no_english')):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                sample.verify(dict(row, **invalid))

    def test_rank_across_windows_then_retain_missing_rows_without_replacement(self):
        frame, rows = windows(), []
        for n, (group, tags) in enumerate((('narrative', [1664, 5900]), ('combat', [1774, 5379]),
                                           ('rpg', [4231, 1646]))):
            starts = sample.STRATA[group]
            ids = {4200000000 + 100*n + i: starts[i % len(starts)] for i in range(60)}
            for aid, window in ids.items():
                frame[str(window)].append([aid, tags])
            order = sorted(ids, key=lambda i: hashlib.sha256(('slt-p3-8.9-v1:' + str(i)).encode()).hexdigest())
            rows.extend(dict(appid=i, window=ids[i], group=group, state='no_english') for i in order[:36])
        with patch.object(sample, 'FIXTURE') as fixture:
            fixture.read_bytes.side_effect = lambda: json.dumps(dict(windows=frame, rows=rows)).encode()
            old, newer, fresh, meta = sample.prepare()
            self.assertEqual((len(old), len(newer), meta['excluded_ids']), (112, 72, 5202))
            self.assertEqual(fresh, rows)
            rows[0], rows[1] = rows[1], rows[0]
            with self.assertRaises(ValueError):
                sample.prepare()
