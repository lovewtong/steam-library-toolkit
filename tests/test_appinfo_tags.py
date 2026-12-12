"""Synthetic v41 files only. No Steam account, live cache or network required."""
from hashlib import sha1
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from steam_library_toolkit.sources import appinfo_tags


KEYS = [b'appinfo', b'appid', b'common', b'type', b'store_tags', b'other', b'01',
        *(str(i).encode() for i in range(21))]


def field(key, value):
    if isinstance(value, list):
        kind, data = 0, b''.join(value) + b'\x08'
    elif isinstance(value, int):
        kind, data = 2, struct.pack('<I', value)
    else:
        kind, data = 1, value + b'\0'
    return struct.pack('<BI', kind, KEYS.index(key)) + data


def payload(tags=((0, 8), (1, 44)), *, inner=10, kind=b'Game', extra=()):
    common = [field(b'type', kind)]
    if tags is not None:
        common.append(field(b'store_tags', [field(str(k).encode(), v) for k, v in tags]))
    return field(b'appinfo', [field(b'appid', inner), field(b'common', common), *extra]) + b'\x08'


def entry(data, *, outer=10, stamp=90, state=2):
    return (struct.pack('<IIII32x', outer, 60 + len(data), state, stamp)
            + sha1(data, usedforsecurity=False).digest() + data)


def cache(*entries, magic=0x07564429, universe=1):
    records = b''.join(entries) + bytes(4)
    return (struct.pack('<IIQ', magic, universe, 16 + len(records)) + records
            + struct.pack('<I', len(KEYS)) + b'\0'.join(KEYS) + b'\0')


class AppinfoTagsTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'appinfo.vdf'

    def read(self, content, ids=(10,)):
        self.path.write_bytes(content)
        return appinfo_tags.read_appinfo_tags(self.path, set(ids), now=100)

    def check_invalid(self, content):
        self.assertEqual(self.read(content), {10: {'state': 'invalid', 'tag_ids': [], 'updated_at': None}})

    def test_requested_ids_only_numeric_ranks_ignore_unrelated_data(self):
        unrelated = field(b'other', [field(b'store_tags', [field(b'0', 99)]), field(b'other', b'private')])
        data = payload([(i, i + 500) for i in reversed(range(20))], kind=b'game', extra=[unrelated])
        content = cache(entry(payload(inner=11), outer=11), entry(data))
        self.assertEqual(self.read(content, (10, 12)), {
            10: {'state': 'present', 'tag_ids': list(range(500, 520)), 'updated_at': 90},
            12: {'state': 'missing', 'tag_ids': [], 'updated_at': None}})
        self.assertEqual(self.path.read_bytes(), content)
        self.assertEqual(self.read(content, ()), {})

    def test_absence_empty_non_game_and_identity_mismatch_never_contribute_tags(self):
        self.assertEqual(appinfo_tags.read_appinfo_tags(self.path, {10})[10]['state'], 'missing')
        for data, state, expected in (
            (payload(None), 2, 'missing'), (payload([]), 2, 'empty'),
            (payload(kind=b'DLC'), 2, 'not_game'), (payload(inner=11), 2, 'identity_mismatch'),
            (payload(), 1, 'missing'), (payload(), 3, 'invalid')):
            with self.subTest(expected=expected):
                row = self.read(cache(entry(data, state=state)))[10]
                self.assertEqual((row['state'], row['tag_ids']), (expected, []))

    def test_one_bad_hash_never_overrides_another_game(self):
        damaged = bytearray(entry(payload()))
        damaged[-8] ^= 1
        result = self.read(cache(damaged, entry(payload(inner=11), outer=11)), (10, 11))
        self.assertEqual(result[10], {'state': 'invalid', 'tag_ids': [], 'updated_at': None})
        self.assertEqual(result[11], {'state': 'present', 'tag_ids': [8, 44], 'updated_at': 90})

    def test_tag_list_rejects_duplicates_gaps_wrong_types_and_overflow(self):
        for tags in ([(0, 0)], [(0, 3), (1, 3)], [(0, 3), (0, 4)], [(0, 3), (2, 4)],
                     [(0, 3), ('01', 4)], [(0, b'4')], [(i, i + 1) for i in range(21)]):
            with self.subTest(tags=tags):
                self.check_invalid(cache(entry(payload(tags))))

    def test_invalid_binary_objects_even_when_checksum_matches(self):
        deep = field(b'other', 1)
        for _ in range(35):
            deep = field(b'other', [deep])
        for data in (payload()[:-1], payload() + b'\x08', payload(inner=b'10'),
                     payload(extra=[field(b'appid', 11)]), payload(extra=[deep]),
                     payload(extra=[struct.pack('<BI', 1, 999)]), payload(extra=[b'\xff' + bytes(4)]),
                     payload(kind=b''), field(b'appinfo', [field(b'appid', 10)]) + b'\x08'):
            self.check_invalid(cache(entry(data)))
        for timestamp in (0, 101):
            self.check_invalid(cache(entry(payload(), stamp=timestamp)))

    def test_rejects_broken_header_table_footer_and_ambiguous_records(self):
        record = entry(payload())
        content = cache(record)
        footer = 16 + len(record)
        for broken in (b'', cache(record, magic=0x07564428), cache(record, universe=2),
                       content[:-1], content + b'\0', cache(record, record),
                       content[:footer] + bytes([1]) + content[footer + 1:],
                       content[:20] + bytes(4) + content[24:], content[:8] + b'\xff' * 8 + content[16:]):
            self.check_invalid(broken)
        for limit in ('_MAX_FILE', '_MAX_ENTRY', '_MAX_TABLE'):
            with patch.object(appinfo_tags, limit, 10):
                self.check_invalid(content)
        with patch.object(appinfo_tags, '_MAX_ENTRIES', 1):
            self.check_invalid(cache(record, entry(payload(inner=11), outer=11)))

    def test_incomplete_or_changing_snapshot_drops_all_results(self):
        content = cache(entry(payload()))
        self.path.write_bytes(content)
        replacement = self.path.with_suffix('.new')
        replacement.write_bytes(content)
        for after in (replacement.stat(), FileNotFoundError()):
            with patch.object(Path, 'stat', side_effect=[self.path.stat(), after]):
                result = appinfo_tags.read_appinfo_tags(self.path, {10, 11}, now=100)
            self.assertEqual([row['state'] for row in result.values()], ['invalid', 'invalid'])
        with patch.object(Path, 'open', side_effect=PermissionError('private details')):
            result = appinfo_tags.read_appinfo_tags(self.path, {10})
        self.assertEqual(result, {10: {'state': 'invalid', 'tag_ids': [], 'updated_at': None}})
