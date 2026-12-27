"""Synthetic v42 cache shards only."""
from hashlib import sha1
from pathlib import Path
import stat
import struct
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zlib import crc32

from steam_library_toolkit.sources import appinfo_tags
from test_appinfo_tags import KEYS, payload


def record(appid, *, name=b'Title', kind=b'Game', inner=None, summary=64, stamp=90,
           prerelease=0, corrupt=False, offset=None):
    data = payload(inner=inner or appid, name=name, kind=kind)
    digest = bytes(20) if corrupt else sha1(data, usedforsecurity=False).digest()
    metadata = struct.pack('<II8xB', 12345, stamp, prerelease).ljust(summary, b'\xff')
    return appid, metadata, digest + data, offset


def shard(*records, number=0x90, universe=1, count=256, keys=KEYS):
    index = bytearray()
    data = bytearray()
    for appid, metadata, body, offset in records:
        start = offset if offset is not None else len(data)
        index.extend(struct.pack('<4I', appid, start, len(body), len(metadata)))
        index.extend(metadata)
        data.extend(body)
    strings = b''.join(key + b'\0' for key in keys)
    header = struct.pack('<10I', 0x0756442a, universe, number, count, len(records),
                         len(index), len(keys), len(strings), len(data), crc32(index + strings))
    return header + struct.pack('<I', crc32(header)) + index + strings + data


class AppinfoShardsTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        # Known fmix32 buckets: 10, 335 and 590 -> 90. 11 -> 04. 730 -> 2e.
        self.first = self.root / 'appinfo_04.vdf'
        self.other = self.root / 'appinfo_90.vdf'
        self.first.write_bytes(shard(record(11, kind=b'Software'), number=4))
        self.other.write_bytes(shard(record(10), record(335, summary=66), record(590, summary=76)))

    def read(self, *ids, now=100):
        return appinfo_tags.read_appinfo_details(self.root, set(ids), now=now)

    def test_only_requested_shards_and_ids_are_read(self):
        extra = self.root / 'appinfo_2e.vdf'
        extra.write_bytes(shard(record(730, name='测试'.encode(), summary=72), number=0x2e))
        with (patch.object(Path, 'open', autospec=True, side_effect=Path.open) as opened,
              patch.object(Path, 'iterdir', side_effect=AssertionError('directory scan'))):
            rows = self.read(10, 590, 730, 12)
        self.assertCountEqual([call.args[0] for call in opened.call_args_list], [self.other, extra])
        self.assertEqual(set(rows), {10, 590, 730, 12})
        self.assertEqual(rows[730], {'state': 'present', 'updated_at': 90, 'name': '测试', 'app_type': 'game'})
        self.assertEqual(rows[590]['state'], 'present')
        self.assertEqual(rows[12], {'state': 'missing', 'updated_at': None})
        self.assertEqual(appinfo_tags.read_appinfo_tags(self.root, {10})[10]['state'], 'invalid')

    def test_invalid_metadata_and_payload_cannot_supply_details(self):
        for bad, state in ((record(10, corrupt=True), 'invalid'), (record(10, stamp=101), 'invalid'),
                           (record(10, inner=11), 'identity_mismatch'), (record(10, prerelease=1), 'missing'),
                           (record(10, prerelease=2), 'invalid')):
            self.other.write_bytes(shard(bad, record(335, summary=68)))
            rows = self.read(10, 335, 590)
            self.assertEqual(rows[10]['state'], state)
            self.assertEqual(set(rows[10]), {'state', 'updated_at'})
            self.assertEqual(rows[335]['state'], 'present')
            self.assertEqual(rows[590]['state'], 'missing')
        self.assertEqual(self.read(335, now=90 + 30 * 86400 + 1)[335], {'state': 'stale', 'updated_at': 90})

    def test_structural_damage_is_isolated_to_one_shard(self):
        valid = shard(record(10))
        for broken in (valid[:43], valid[:-1], valid + b'\0', valid[:40] + bytes(4) + valid[44:],
                       valid[:60] + b'!' + valid[61:], shard(record(10), universe=2), shard(record(10), count=1),
                       shard(record(10), number=1), shard(record(10, summary=63)), shard(record(10), record(10)),
                       shard(record(10), record(11)), shard(record(10), record(335, offset=1)),
                       shard(record(10, offset=1000)), shard(record(10), keys=KEYS + [KEYS[0]])):
            self.other.write_bytes(broken)
            rows = self.read(10, 11)
            self.assertEqual(rows[10], {'state': 'invalid', 'updated_at': None})
            self.assertEqual(rows[11]['app_type'], 'application')

    def test_size_limit_applies_to_all_requested_shards_combined(self):
        total = self.first.stat().st_size + self.other.stat().st_size
        with patch.object(appinfo_tags, '_MAX_FILE', total - 1):
            rows = self.read(10, 11)
            self.assertEqual(rows[11]['state'], 'present')
            self.assertEqual(rows[10]['state'], 'invalid')
            self.assertEqual(self.read(10)[10]['state'], 'present')

    def test_first_shard_replaced_during_second_read(self):
        read = appinfo_tags._read_shard

        def replacing(stream, size, number, appids, now):
            if number == 0x90:
                new = self.root / 'replacement'
                new.write_bytes(self.first.read_bytes())
                new.replace(self.first)
            return read(stream, size, number, appids, now)

        with patch.object(appinfo_tags, '_read_shard', side_effect=replacing):
            rows = self.read(10, 11)
        self.assertEqual(rows[11]['state'], 'invalid')
        self.assertEqual(rows[10]['state'], 'present')

    def test_hard_link_is_not_read(self):
        alias = self.root / 'original'
        self.other.rename(alias)
        self.other.hardlink_to(alias)
        self.assertEqual(self.read(10)[10]['state'], 'invalid')

    def test_reparse_points_links_and_permissions_fail_closed_before_open(self):
        link = SimpleNamespace(st_mode=stat.S_IFLNK)
        junction = SimpleNamespace(st_mode=stat.S_IFDIR, st_file_attributes=0x400)
        root = self.root.stat()
        for effects in ([link], [junction], [root, link, root], [root, PermissionError(), root]):
            with (patch.object(Path, 'stat', side_effect=effects) as check,
                  patch.object(Path, 'open', side_effect=AssertionError('unexpected read'))):
                self.assertEqual(self.read(10)[10]['state'], 'invalid')
                check.assert_called_with(follow_symlinks=False)

    def test_concurrent_directory_replacement_drops_all_results(self):
        original = appinfo_tags._checked_stat
        calls = 0

        def checked(path):
            nonlocal calls
            if path == self.root:
                calls += 1
                if calls == 2:
                    return self.root.parent.stat()
            return original(path)

        with patch.object(appinfo_tags, '_checked_stat', side_effect=checked):
            self.assertEqual({row['state'] for row in self.read(10, 11).values()}, {'invalid'})
