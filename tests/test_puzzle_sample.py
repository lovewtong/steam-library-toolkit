"""Replay synthetic P3-8.10 windows without reading new Steam pages or ratings."""
import hashlib
import json
import unittest
from unittest.mock import patch

from research.scripts import puzzle_sample as sample


def windows():
    return {str(q * 1000): [] for q in range(12, 0, -1)}


class PuzzleSampleTests(unittest.TestCase):
    def test_first_occurrence_precedes_filter_and_crosses_strata(self):
        frame = windows()
        frame['1000'] = [[1, [1664]], [2, [5900, 6129]], [3, [1664, 11014]], [4, [3799]]]
        frame['1100'] = [[1, [1664, 3799]], [2, [1664, 3799]]]
        frame['7000'] = [[i, [1774, 4255, 1625]] for i in (1, 2, 3, 4, 5)]
        frame['10000'] = [[5, [4231, 4434, 1664]]]
        excluded = {3}
        self.assertEqual(sample.draw(frame, excluded), [('narrative', 1000, 2), ('majority', 7000, 5)])
        self.assertEqual(excluded, {3})

    def test_strict_majority_counts_only_recognized_tags_and_needs_a_second_class(self):
        frame = windows()
        frame['12000'] = [
            [1, [1774, 4255, 19, 21]],          # one recognized class
            [2, [1774, 4255, 1625, 1664]],      # plurality, exactly half
            [3, [1664, 6129, 3799]],            # no shooting, RPG or action
            [4, [19, 21, 492]],                 # no recognized tags
            [5, [19, 1664, 6129, 4231, 21]],    # 2/3, RPG is the minority
            [6, [1625, 5379, 1664]],
            [7, [1774, 1663, 4255, 1664, 3799]],
        ]
        self.assertCountEqual(sample.draw(frame, set()), [('majority', 12000, i) for i in (5, 6, 7)])

    def test_pages_are_bounded_contiguous_and_required_for_all_queries(self):
        frame = windows()
        del frame['6000']
        for invalid in (frame, {**windows(), '1100': [[2, [1664, 3799]]]}, {**windows(), '1200': []}, {**windows(), '13000': []},
                        {**windows(), '1100': [], '1200': [], '1300': [], '1400': []},
                        {**windows(), '12000': [[1, []]] * 101}, {**windows(), '7100': None}):
            with self.subTest(keys=list(invalid)), self.assertRaises(ValueError):
                sample.draw(invalid, set())
        for item in ([True, []], [1], [0, []], [1, [False]], [1, [1, 1]], [1, list(range(1, 7))], [1, 'raw']):
            with self.subTest(item=item), self.assertRaises(ValueError):
                sample.draw({**windows(), '1000': [item]}, {1})

    def test_rank_across_all_pages_and_keep_missing_games(self):
        frame, rows = windows(), []
        for group, base, tags in (('narrative', 1000, [1664, 3799]), ('majority', 7000, [1774, 1663, 1664])):
            ids = {4200000000 + base + i: base + 100 * (i % 4) for i in range(60)}
            for aid, start in ids.items():
                frame.setdefault(str(start), []).append([aid, tags])
            order = sorted(ids, key=lambda i: hashlib.sha256(('slt-p3-8.10-v1:' + str(i)).encode()).hexdigest())
            rows.extend(dict(appid=i, window=ids[i], group=group, state='network') for i in order[:48])
        raw = json.dumps(dict(windows=frame, rows=rows)).encode() + b'\n'
        with patch.object(sample, 'FIXTURE') as fixture:
            fixture.read_bytes.return_value = raw.replace(b'\n', b'\r\n')
            fresh, meta = sample.read()
            self.assertEqual(fresh, rows)
            self.assertEqual(meta, dict(fixture_sha256=hashlib.sha256(raw).hexdigest(), excluded_ids=6053))
            for invalid in ([rows[1], rows[0], *rows[2:]], rows[:-1], rows + rows[:1]):
                fixture.read_bytes.return_value = json.dumps(dict(windows=frame, rows=invalid)).encode()
                with self.assertRaises(ValueError):
                    sample.read()

    def test_only_first_search_tags_are_valid_and_both_groups_are_required(self):
        tags = [1664, 3799, 19, 21, 492]
        frame = {**windows(), '1000': [[1, tags], [1, tags[::-1]]], '7000': [[2, [1774, 1663, 1664]]]}
        row = dict(appid=1, window=1000, group='narrative', state='available', genres=['RPG'],
                   tags=tags, hits=[], actions=[], roles=[], labels=['RPG', 'RPG'], secondary=[None, None],
                   evidence={'en': [], 'zh': [], 'zh_fields': []}, puzzle=[])
        missing = dict(appid=2, window=7000, group='majority', state='too_few_tags')
        rows = [row, missing]
        with patch.object(sample, 'excluded', return_value=set()), patch.object(sample, 'FIXTURE') as fixture:
            fixture.read_bytes.side_effect = lambda: json.dumps(dict(windows=frame, rows=rows)).encode()
            self.assertEqual(sample.read()[0], rows)
            for invalid in (dict(tags=tags[::-1]), dict(roles=[{}]), dict(evidence={}), dict(puzzle='raw'),
                            dict(title='raw'), dict(window=1000.), dict(group='majority'), dict(appid=True)):
                rows[0] = dict(row, **invalid)
                with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                    sample.read()
            rows[:] = [row, dict(missing, puzzle=[])]
            with self.assertRaises(ValueError):
                sample.read()
            rows.pop()
            frame['7000'] = []
            with self.assertRaises(ValueError):
                sample.read()

    def test_previous_frame_digest_is_pinned(self):
        original = sample.previous.sample.FIXTURE.read_bytes()
        with patch.object(sample.previous.sample, 'FIXTURE') as fixture:
            fixture.read_bytes.return_value = original + b' '  # Same IDs and rows, different digest.
            with self.assertRaises(ValueError):
                sample.excluded()

    def test_locale_only_reads_also_require_the_frozen_rules(self):
        with patch.object(sample.core.tag_preview, 'TOP', 4), self.assertRaises(ValueError):
            sample.read()

    def test_duplicate_json_keys_are_rejected(self):
        with patch.object(sample, 'FIXTURE') as fixture, patch.object(sample, 'excluded') as excluded:
            fixture.read_bytes.return_value = b'{"windows": {"1000": [], "1000": []}, "rows": []}'
            with self.assertRaises(ValueError):
                sample.read()
            excluded.assert_not_called()
