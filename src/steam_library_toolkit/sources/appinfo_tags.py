"""Read only requested game tag IDs from a local Steam appinfo.vdf v41."""
from hashlib import sha1
import os
from pathlib import Path
import stat
import struct
import time


_MAX_FILE = 256 * 1024 * 1024
_MAX_TABLE = 16 * 1024 * 1024
_MAX_ENTRY = 8 * 1024 * 1024
_MAX_ENTRIES = 500_000
_RANKS = {str(i).encode(): 2 for i in range(20)}
_FIELDS = {b'appinfo': {b'appid': 2, b'common': {b'type': 1, b'store_tags': _RANKS}}}
_WIDTH = {2: 4, 3: 4, 4: 4, 6: 4, 7: 8, 10: 8}


def _result(state, updated_at=None, tags=None):
    return {'state': state, 'tag_ids': tags or [], 'updated_at': updated_at}


def _project(data, keys):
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

    root = read_object(_FIELDS, 0)
    if pos != len(data):
        raise ValueError
    return root[b'appinfo']


def _entry(appid, state, stamp, now, digest, data, keys):
    if not 0 < stamp <= now or sha1(data, usedforsecurity=False).digest() != digest:
        return _result('invalid')
    try:
        info = _project(data, keys)
        if info[b'appid'] != appid:
            return _result('identity_mismatch')
        if state == 1:
            return _result('missing', stamp)
        common = info[b'common']
        if state != 2 or not common[b'type']:
            return _result('invalid')
        if common[b'type'].lower() != b'game':
            return _result('not_game', stamp)
        if b'store_tags' not in common:
            return _result('missing', stamp)
        indexed = common[b'store_tags']
        tags = [indexed[str(i).encode()] for i in range(len(indexed))]
        if len(set(tags)) != len(tags) or 0 in tags:
            return _result('invalid')
        return _result('present' if tags else 'empty', stamp, tags)
    except (IndexError, KeyError, ValueError, struct.error):
        return _result('invalid')


def _read(stream, size, appids, now):
    magic, universe, table = struct.unpack('<IIQ', stream.read(16))
    if (magic, universe) != (0x07564429, 1) or table < 20 or not 4 <= size - table <= _MAX_TABLE:
        raise ValueError
    stream.seek(table - 4)
    footer, count = struct.unpack('<II', stream.read(8))
    if footer or count > 250_000:
        raise ValueError
    raw = stream.read(size - table - 4)
    if len(raw) != size - table - 4 or raw.count(b'\0') != count:
        raise ValueError
    keys = raw.split(b'\0')
    if keys.pop() or len(set(keys)) != count or any(not k or len(k) > 4096 for k in keys):
        raise ValueError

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
            found[appid] = _entry(appid, state, stamp, now, digest, data, keys)
        pos = end
    if pos != table - 4:
        raise ValueError
    return {i: found.get(i, _result('missing')) for i in appids}


def _version(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def read_appinfo_tags(path: Path, appids: set[int], *, now=None):
    """Fail closed on changed or malformed files. A bad payload affects only its own ID."""
    if not appids:
        return {}
    try:
        try:
            before = path.stat()
        except FileNotFoundError:
            return {i: _result('missing') for i in appids}
        if not stat.S_ISREG(before.st_mode) or before.st_size > _MAX_FILE:
            raise ValueError
        with path.open('rb') as stream:
            if _version(os.fstat(stream.fileno())) != _version(before):
                raise ValueError
            result = _read(stream, before.st_size, appids, time.time() if now is None else now)
            if _version(os.fstat(stream.fileno())) != _version(before):
                raise ValueError
        if _version(path.stat()) != _version(before):
            raise ValueError
        return result
    except (OSError, ValueError, struct.error):
        return {i: _result('invalid') for i in appids}
