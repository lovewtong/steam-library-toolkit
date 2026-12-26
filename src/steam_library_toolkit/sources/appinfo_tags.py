"""Read selected Steam tag IDs (v41) or app details (v41 and v42)."""
from collections import defaultdict
from hashlib import sha1
import os
from pathlib import Path
import stat
import struct
import time
import unicodedata
from zlib import crc32

from steam_library_toolkit.sources.reconcile import app_type, known_name


_MAX_FILE = 256 * 1024 * 1024
_MAX_TABLE = 16 * 1024 * 1024
_MAX_ENTRY = 8 * 1024 * 1024
_MAX_ENTRIES = 500_000
_RANKS = {str(i).encode(): 2 for i in range(20)}
_TAG_FIELDS = {b'appinfo': {b'appid': 2, b'common': {b'type': 1, b'store_tags': _RANKS}}}
_DETAIL_FIELDS = {b'appinfo': {b'appid': 2, b'common': {b'type': 1, b'name': 1}}}
_MAX_DETAIL_AGE = 30 * 86400
_WIDTH = {2: 4, 3: 4, 4: 4, 6: 4, 7: 8, 10: 8}


def _result(state, updated_at=None, **fields):
    return {'state': state, **fields, 'updated_at': updated_at}


def _project(data, keys, projection):
    """Traverse binary KeyValues without retaining unrelated fields or strings."""
    pos = 0

    def read_object(fields, depth):
        nonlocal pos
        if depth > 32:
            raise ValueError
        result = {}
        while True:
            kind = data[pos]
            pos += 1
            if kind == 8:
                return result
            key = keys[struct.unpack_from('<I', data, pos)[0]]
            pos += 4
            expected = fields.get(key)
            if key in result or (fields is _RANKS and expected is None):
                raise ValueError
            if expected is not None and kind != (0 if isinstance(expected, dict) else expected):
                raise ValueError
            if kind == 0:
                value = read_object(expected if expected is not None else {}, depth + 1)
            elif kind == 1:
                end = data.index(b'\0', pos)
                value = data[pos:end] if expected is not None else None
                pos = end + 1
            else:
                value = struct.unpack_from('<I', data, pos)[0] if expected is not None else None
                pos += _WIDTH[kind]
            if expected is not None:
                result[key] = value

    root = read_object(projection, 0)
    if pos != len(data):
        raise ValueError
    return root[b'appinfo']


def _text(raw, limit):
    if not raw or len(raw) > limit * 4:
        return None
    try:
        value = raw.decode('utf-8')
    except UnicodeDecodeError:
        return None
    if len(value) > limit or any(unicodedata.category(c) in ('Cc', 'Cf', 'Zl', 'Zp') for c in value):
        return None
    return value.strip() or None


def _details(appid, common, stamp):
    name = _text(common.get(b'name'), 512)
    if not known_name(name, appid):
        name = None
    kind = app_type(_text(common.get(b'type'), 64))
    if kind == 'unknown':
        kind = None
    if not name and not kind:
        return _result('missing', stamp)
    return _result('present', stamp, name=name, app_type=kind)


def _entry(appid, state, stamp, now, digest, data, keys, projection):
    if not 0 < stamp <= now or sha1(data, usedforsecurity=False).digest() != digest:
        return _result('invalid')
    try:
        info = _project(data, keys, projection)
        if info[b'appid'] != appid:
            return _result('identity_mismatch')
        if state == 1:
            return _result('missing', stamp)
        if state != 2:
            return _result('invalid')
        if projection is _DETAIL_FIELDS:
            if now - stamp > _MAX_DETAIL_AGE:
                return _result('stale', stamp)
            return _details(appid, info.get(b'common', {}), stamp)
        common = info[b'common']
        if not common[b'type']:
            return _result('invalid')
        if common[b'type'].lower() != b'game':
            return _result('not_game', stamp)
        if b'store_tags' not in common:
            return _result('missing', stamp)
        indexed = common[b'store_tags']
        tags = [indexed[str(i).encode()] for i in range(len(indexed))]
        if len(set(tags)) != len(tags) or 0 in tags:
            return _result('invalid')
        return _result('present' if tags else 'empty', stamp, tag_ids=tags)
    except (IndexError, KeyError, ValueError, struct.error):
        return _result('invalid')


def _keys(raw, count):
    if count > 250_000 or raw.count(b'\0') != count:
        raise ValueError
    keys = raw.split(b'\0')
    if keys.pop() or len(set(keys)) != count or any(not k or len(k) > 4096 for k in keys):
        raise ValueError
    return keys


def _read(stream, size, appids, now, projection):
    magic, universe, table = struct.unpack('<IIQ', stream.read(16))
    if (magic, universe) != (0x07564429, 1) or table < 20 or not 4 <= size - table <= _MAX_TABLE:
        raise ValueError
    stream.seek(table - 4)
    footer, count = struct.unpack('<II', stream.read(8))
    if footer or count > 250_000:
        raise ValueError
    raw = stream.read(size - table - 4)
    if len(raw) != size - table - 4:
        raise ValueError
    keys = _keys(raw, count)

    found = {}
    seen = set()
    pos = 16
    while pos < table - 4:
        stream.seek(pos)
        appid, entry_size, state, stamp = struct.unpack('<IIII', stream.read(16))
        end = pos + 8 + entry_size
        if not appid or appid in seen or len(seen) >= _MAX_ENTRIES:
            raise ValueError
        seen.add(appid)
        if not 60 < entry_size <= _MAX_ENTRY or end > table - 4:
            raise ValueError
        if appid in appids:
            # Skip the private and text metadata. Only the binary hash covers this payload.
            stream.seek(pos + 48)
            digest = stream.read(20)
            data = stream.read(entry_size - 60)
            if len(data) != entry_size - 60:
                raise ValueError
            found[appid] = _entry(appid, state, stamp, now, digest, data, keys, projection)
        pos = end
    if pos != table - 4:
        raise ValueError
    return {i: found.get(i, _result('missing')) for i in appids}


def _version(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _checked_stat(path):
    info = path.stat(follow_symlinks=False)
    attributes = getattr(info, 'st_file_attributes', 0)
    if (stat.S_ISLNK(info.st_mode) or attributes & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0x400)
            or (stat.S_ISREG(info.st_mode) and info.st_nlink != 1)):
        raise ValueError
    return info


def _read_stable(path, before, reader, *args):
    with path.open('rb') as stream:
        if _version(os.fstat(stream.fileno())) != _version(before):
            raise ValueError
        result = reader(stream, before.st_size, *args)
        if _version(os.fstat(stream.fileno())) != _version(before):
            raise ValueError
    return result


# v42 format: https://github.com/xPaw/SteamAppInfo#shard-files-version-42
def _shard_id(appid):
    value = ((appid ^ (appid >> 16)) * 0x85ebca6b) & 0xffffffff
    value = ((value ^ (value >> 13)) * 0xc2b2ae35) & 0xffffffff
    return (value ^ (value >> 16)) & 0xff


def _read_shard(stream, size, shard, appids, now):
    header = stream.read(44)
    (magic, universe, number, shards, count, index_size, key_count,
     key_size, data_size, index_crc, header_crc) = struct.unpack('<11I', header)
    if ((magic, universe, number, shards) != (0x0756442a, 1, shard, 256)
            or crc32(header[:40]) != header_crc or count > _MAX_ENTRIES
            or not 80 * count <= index_size <= _MAX_TABLE or key_size > _MAX_TABLE
            or 44 + index_size + key_size + data_size != size):
        raise ValueError
    index = stream.read(index_size)
    strings = stream.read(key_size)
    if (len(index) != index_size or len(strings) != key_size
            or crc32(strings, crc32(index)) != index_crc):
        raise ValueError
    keys = _keys(strings, key_count)
    pos = 0
    seen = set()
    spans = []
    for _ in range(count):
        appid, offset, length, summary = struct.unpack_from('<4I', index, pos)
        pos += 16
        if (not appid or appid in seen or _shard_id(appid) != shard
                or summary < 64 or pos + summary > index_size
                or length > _MAX_ENTRY or offset + length > data_size):
            raise ValueError
        seen.add(appid)
        stamp, prerelease = struct.unpack_from('<4xI8xB', index, pos)
        spans.append((offset, length, appid, stamp, prerelease))
        pos += summary
    if pos != index_size:
        raise ValueError
    rows = {i: _result('missing') for i in appids}
    start = 44 + index_size + key_size
    end = 0
    for offset, length, appid, stamp, prerelease in sorted(spans):
        if offset != end:
            raise ValueError
        end = offset + length
        if appid not in appids:
            continue
        if length <= 20 or prerelease not in (0, 1):
            rows[appid] = _result('invalid')
            continue
        stream.seek(start + offset)
        digest = stream.read(20)
        data = stream.read(length - 20)
        if len(data) != length - 20:
            raise ValueError
        rows[appid] = _entry(appid, 1 if prerelease else 2, stamp, now, digest, data, keys, _DETAIL_FIELDS)
    if end != data_size:
        raise ValueError
    return rows


def _read_shards(directory, original, appids, now):
    groups = defaultdict(set)
    for appid in appids:
        groups[_shard_id(appid)].add(appid)
    rows = {}
    remaining = _MAX_FILE
    snapshots = []
    for shard, ids in sorted(groups.items()):
        path = directory / f'appinfo_{shard:02x}.vdf'
        try:
            try:
                before = _checked_stat(path)
            except FileNotFoundError:
                rows.update({i: _result('missing') for i in ids})
                continue
            if not stat.S_ISREG(before.st_mode) or before.st_size > remaining:
                raise ValueError
            remaining -= before.st_size
            rows.update(_read_stable(path, before, _read_shard, shard, ids, now))
            snapshots.append((path, _version(before), ids))
        except (OSError, ValueError, struct.error):
            rows.update({i: _result('invalid') for i in ids})
    # A previous shard can be replaced while later shards are being read.
    for path, version, ids in snapshots:
        try:
            if _version(_checked_stat(path)) != version:
                raise ValueError
        except (OSError, ValueError):
            rows.update({i: _result('invalid') for i in ids})
    current = _checked_stat(directory)
    if (original.st_dev, original.st_ino) != (current.st_dev, current.st_ino):
        raise ValueError
    return rows


def _read_file(path, appids, now, projection):
    """Fail closed on changed or malformed files. A bad payload affects only its own ID."""
    if not appids:
        return {}
    try:
        try:
            before = _checked_stat(path) if projection is _DETAIL_FIELDS else path.stat()
        except FileNotFoundError:
            return {i: _result('missing') for i in appids}
        now = time.time() if now is None else now
        if projection is _DETAIL_FIELDS and stat.S_ISDIR(before.st_mode):
            return _read_shards(path, before, appids, now)
        if not stat.S_ISREG(before.st_mode) or before.st_size > _MAX_FILE:
            raise ValueError
        result = _read_stable(path, before, _read, appids, now, projection)
        after = _checked_stat(path) if projection is _DETAIL_FIELDS else path.stat()
        if _version(after) != _version(before):
            raise ValueError
        return result
    except (OSError, ValueError, struct.error):
        return {i: _result('invalid') for i in appids}


def read_appinfo_tags(path: Path, appids: set[int], *, now=None):
    """Read game tags without applying the optional details freshness policy."""
    rows = _read_file(path, appids, now, _TAG_FIELDS)
    for row in rows.values():
        row.setdefault('tag_ids', [])
    return rows


def read_appinfo_details(path: Path, appids: set[int], *, now=None) -> dict[int, dict]:
    """Read names and types up to 30 days old from a v41 file or v42 shard directory."""
    return _read_file(path, appids, now, _DETAIL_FIELDS)
