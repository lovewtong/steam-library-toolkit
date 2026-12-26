"""Synthetic replay of the P3-8.11 search frame and record checks."""
import hashlib
import json
import unittest
from unittest.mock import patch

from research.scripts import overlap_sample as sample


def windows():
    # JSON insertion order must not decide which query claims an AppID.
    return {str(q * 1000): [] for q in range(12, 0, -1)}


class OverlapSampleTests(unittest.TestCase):
    def setUp(self):
        self.fixture = self.enterContext(patch.object(sample, 'FIXTURE'))
        self.excluded = self.enterContext(patch.object(sample, 'excluded', return_value={99}))

    def load(self, frame, rows):
        self.fixture.read_bytes.return_value = json.dumps(dict(windows=frame, rows=rows)).encode()
        return sample.read()

    def test_query_boundaries_and_all_page_offsets(self):
        self.assertEqual(list(sample.STRATA), ['platform', 'arpg', 'shooter'])
        for group, start, tag, pairs in (
            ('platform', 1, 5537, [1664, 1625, 5379, 3877]),
            ('arpg', 5, 4231, [1646, 3955, 1774, 1628]),
            ('shooter', 9, 1774, [1625, 5395, 1646, 5379]),
        ):
            self.assertEqual(sample.QUERIES[start - 1:start + 3], tuple((group, tag, i) for i in pairs))
            self.assertEqual(sample.STRATA[group], tuple(1000 * q + offset for q in range(start, start + 4)
                                                         for offset in (0, 100, 200)))

    def test_first_occurrence_wins_even_before_filtering_across_groups(self):
        frame = windows()
        frame['1000'] = [[1, []], [2, [1664, 5537]], [3, [5537, 1625]], [99, [5537, 1625]]]
        frame['1100'] = [[1, [5537, 1625]]]
        frame['4000'] = [[2, [5537, 5379]]]
        frame['5000'] = [[i, [4231, 3955]] for i in (1, 2, 3, 4, 99)]
        frame['9000'] = [[i, [1774, 1663, 5537]] for i in (1, 2, 3, 4, 5, 99)]
        frame['10000'] = [[5, [1774, 1663, 4231]]]
        excluded = {99}
        self.assertEqual(sample.draw(frame, excluded),
                         [('platform', 1000, 3), ('arpg', 5000, 4), ('shooter', 9000, 5)])
        self.assertEqual(excluded, {99})

    def test_only_recognized_top_five_combinations_qualify(self):
        frame = windows()
        frame['4000'] = [[1, [5537, 1664, 19]], [2, [1664, 1625]], [3, [5537, 1774]],
                         [4, [19, 21, 492, 1646, 5537]], [5, [5537, 3877]]]
        frame['8000'] = [[6, [4231, 4434, 19]], [7, [4434, 1774]], [8, [4231, 1664]],
                         [9, [4231, 1743]], [10, [1663, 4231]]]
        # Shooter need not itself rank in the top five. Two narrow tags and
        # another class suffice, even without an outright shooter majority.
        frame['12000'] = [[11, [1774, 1625]], [12, [1774, 1663, 19, 21]], [13, [3814, 1663, 1774]],
                          [14, [3814, 1663, 1741, 1625, 1664]], [15, [1774, 4255, 3799]]]
        self.assertCountEqual(sample.draw(frame, set()), [
            ('platform', 4000, 4), ('platform', 4000, 5), ('arpg', 8000, 9), ('arpg', 8000, 10),
            ('shooter', 12000, 14), ('shooter', 12000, 15),
        ])

    def test_require_first_pages_and_validate_all_records_including_exclusions(self):
        missing = windows()
        del missing['8000']
        for invalid in (None, missing, {**windows(), '13000': []}, {**windows(), '1100': []},
                        {**windows(), '1000': [[1, []]], '1200': []},
                        {**windows(), '1000': [[1, []]], '1100': [[1, []]], '1200': [[1, []]], '1300': []},
                        {**windows(), '9000': [[1, []]] * 101}, {**windows(), '5000': None}):
            with self.subTest(frame=invalid), self.assertRaises(ValueError):
                sample.draw(invalid, set())
        for item in ([True, []], [1], [0, []], [2**32, []], [99, [False]], [99, [1, 1]],
                     [99, list(range(1, 7))], [99, 'raw'], [99, [0]], [99, [1.0]]):
            with self.subTest(item=item), self.assertRaises(ValueError):
                sample.draw({**windows(), '1000': [item]}, {99})

    def test_digest_order_per_group_no_reallocation_or_replacement_of_missing(self):
        frame, rows = windows(), []
        for group, base, count, tags in (('platform', 1000, 40, [5537, 1625]), ('arpg', 5000, 3, [4231, 1774]),
                                         ('shooter', 9000, 37, [1774, 1663, 1664])):
            ids = {4200000000 + base + i: base + (i % 3) * 100 + (i // 3 % 2) * 3000 for i in range(count)}
            for aid, start in ids.items():
                frame.setdefault(str(start), []).append([aid, tags])
            order = sorted(ids, key=lambda i: hashlib.sha256(('slt-p3-8.11-v1:' + str(i)).encode()).hexdigest())
            rows.extend(dict(appid=i, window=ids[i], group=group, state='network') for i in order[:24])
        raw = json.dumps(dict(windows=frame, rows=rows), indent=2).encode()
        self.fixture.read_bytes.return_value = raw.replace(b'\n', b'\r\n')
        self.assertEqual(sample.read(), (rows, dict(fixture_sha256=hashlib.sha256(raw).hexdigest(), excluded_ids=1)))
        for invalid in ([rows[1], rows[0], *rows[2:]], rows[:-1], rows + rows[:1],
                        [*rows[:-1], dict(rows[-1], appid=order[24], window=ids[order[24]])]):
            with self.assertRaises(ValueError):
                self.load(frame, invalid)

    def test_empty_strata_allowed_but_empty_draw_rejected(self):
        with self.assertRaises(ValueError):
            self.load(windows(), [])
        frame = {**windows(), '5000': [[1, [4231, 1646]], [99, [4231, 1774]]]}
        for reason in sample.puzzle_sample.actions.MISSING:
            row = dict(appid=1, window=5000, group='arpg', state=reason)
            self.assertEqual(self.load(frame, [row])[0], [row])
        for invalid in (dict(row, puzzle=[]), dict(row, state='unknown'), dict(row, appid=99)):
            with self.assertRaises(ValueError):
                self.load(frame, [invalid])

    def test_available_schema_and_first_tag_order(self):
        tags = [5537, 5379, 19, 21, 492]
        frame = {**windows(), '4000': [[1, tags], [1, tags[::-1]]]}
        row = dict(appid=1, window=4000, group='platform', state='available', genres=['Action'],
                   tags=tags, hits=[], actions=[], roles=[], labels=['RPG', 'RPG'], secondary=[None, None],
                   evidence={'en': [], 'zh': [], 'zh_fields': []}, puzzle=[])
        self.assertEqual(self.load(frame, [row])[0], [row])
        for invalid in (dict(tags=tags[::-1]), dict(roles=[{}]), dict(evidence={}), dict(puzzle='raw'),
                        dict(labels=[True, True]), dict(secondary=['RPG', None]), dict(title='raw'),
                        dict(window=4000.), dict(window=4300), dict(group='narrative'), dict(appid=True)):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.load(frame, [dict(row, **invalid)])

    def test_rules_and_duplicate_keys_checked_before_replay(self):
        with patch.object(sample.core.tag_preview, 'TOP', 4), self.assertRaises(ValueError):
            sample.read()
        self.fixture.read_bytes.assert_not_called()
        self.fixture.read_bytes.return_value = b'{"windows":{"1000":[], "1000":[]}, "rows":[]}'
        with self.assertRaises(ValueError):
            sample.read()
        self.excluded.assert_not_called()
