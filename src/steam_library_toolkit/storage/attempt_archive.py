"""Non-destructive snapshots of completed attempts. A checksum is not authentication."""
from contextlib import suppress
import hashlib
from itertools import islice
import json
import os
from pathlib import Path
import stat
import tempfile

from steam_library_toolkit.classification.overrides import unique_object
from steam_library_toolkit.paths import library_target
from steam_library_toolkit.sources.reconcile import utc_now
from steam_library_toolkit.storage import attempts as log
from steam_library_toolkit.storage.output_paths import validate_output_paths

MAX_RECORDS = 8192
FORMAT = 'steam-library-attempts-v1'
INVALID = 'Invalid, unfinished or inconsistent attempt history'
CHANGED = 'Attempt history changed during the operation. Retry with a stable source.'


def _path(value):
    path = Path(value).absolute()
    if os.name == 'nt' and any(':' in part or part.endswith((' ', '.'))
                               for part in path.parts[1:] if part != '..'):
        raise ValueError('Use a regular path without alternate data streams or ambiguous names')
    if any(log._linked(p) for p in (path, *path.parents)):
        raise ValueError('Use an independent path without links or junctions')
    return path.resolve()


def _destination(value, protected):
    path = _path(value)
    if not path.parent.is_dir() or path.exists():
        raise ValueError('Choose a new name under an existing directory')
    validate_output_paths([path], protected=protected)
    return path


def _protect_exports(library, output):
    # A candidate input must also protect the original library's siblings.
    # Check names even if no current pointer or compatibility files exist yet.
    if not output.parent.samefile(library.parent):
        return
    stem = library.stem.casefold()
    original = stem.removesuffix('.current').removesuffix('.candidates')
    reserved = {base + variant + suffix for base in (stem, original)
                for variant in ('', '.candidates')
                for suffix in ('.json', '.current.json', '.audit.json', '.snapshot.json')}
    if output.name.casefold() in reserved or output.name.casefold() == library.name.casefold():
        raise ValueError('Choose an archive outside the library and candidate export names')


def _stamp(info):
    # Windows lstat and fstat can disagree on ctime for the same unchanged file.
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _regular(path, limit=None):
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or getattr(info, 'st_file_attributes', 0) & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0x400)
            or (limit is not None and not 0 < info.st_size <= limit)):
        raise ValueError(INVALID)
    return _stamp(info)


def _line(value):
    return (json.dumps(value, sort_keys=True, separators=(',', ':')) + '\n').encode('ascii')


def _header(rows):
    digest = hashlib.sha256()
    for row in rows:
        digest.update(_line(row))
    return dict(format=FORMAT, records=len(rows), sha256=digest.hexdigest())


def _check(row, key, as_of):
    if (not isinstance(key, str) or not log._valid(row, key) or row['outcome'] == 'unfinished'
            or row['finished_at'] > as_of):
        raise ValueError(INVALID)


def _snapshot(root, as_of):
    """Read only the ledger, including for first failures with no library or pointer."""
    before = root.lstat()
    if log._linked(root) or not stat.S_ISDIR(before.st_mode):
        raise ValueError(INVALID)
    with os.scandir(root) as entries:
        names = sorted(entry.name for entry in islice(entries, MAX_RECORDS + 1))
    if not 1 <= len(names) <= MAX_RECORDS:
        raise ValueError(f'Expected 1–{MAX_RECORDS} completed attempts')
    stamps, rows = [_stamp(before)], []
    for name in names:
        key = name.removesuffix('.json')
        path = root / name
        if not log.RUN_ID.fullmatch(key) or name != key + '.json':
            raise ValueError(INVALID)
        stamps.append(_regular(path, log.MAX_BYTES))
        try:
            row = log._read_file(path, log.MAX_BYTES)
            _check(row, key, as_of)
        except log._INVALID:
            raise ValueError(INVALID) from None
        rows.append(row)
    if _stamp(root.lstat()) != stamps[0]:
        raise ValueError(CHANGED)
    return stamps, rows


def _load(path, as_of):
    """Canonical JSON Lines. Bound both individual lines and the whole archive."""
    limit = (MAX_RECORDS + 1) * log.MAX_BYTES
    stamp = _regular(path, limit)
    rows = []
    with path.open('rb') as stream:
        if _stamp(os.fstat(stream.fileno())) != stamp:
            raise ValueError(CHANGED)
        first = stream.readline(log.MAX_BYTES + 1)
        while raw := stream.readline(log.MAX_BYTES + 1):
            if len(rows) >= MAX_RECORDS or len(raw) > log.MAX_BYTES:
                raise ValueError(INVALID)
            try:
                row = json.loads(raw, object_pairs_hook=unique_object)
                key = row.get('run_id') if isinstance(row, dict) else None
                _check(row, key, as_of)
            except log._INVALID:
                raise ValueError(INVALID) from None
            if (rows and rows[-1]['run_id'] >= key) or raw != _line(row):
                raise ValueError(INVALID)
            rows.append(row)
        if _stamp(os.fstat(stream.fileno())) != stamp:
            raise ValueError(CHANGED)
    if _regular(path, limit) != stamp:
        raise ValueError(CHANGED)
    header = _header(rows)
    if not rows or first != _line(header):
        raise ValueError('Invalid attempt archive header, count or checksum')
    return stamp, header, rows


def verify_attempts(source, *, days=30, limit=10):
    window = log._window(days, limit)
    _, header, rows = _load(_path(source), window['as_of'])
    return dict(log._summarize(window, rows, limit), archive=header, integrity='sha256_match')


def archive_attempts(source, destination, *, apply=False):
    source = _path(source)
    library = _path(library_target(source))
    for path in {source, library}:
        if path.exists():
            _regular(path)
    output = _destination(destination, [source, library])
    _protect_exports(library, output)
    root = log.directory(library)
    now = utc_now()
    stamps, rows = _snapshot(root, now)
    header = _header(rows)

    def unchanged():
        if _snapshot(root, now) != (stamps, rows):
            raise ValueError(CHANGED)

    if apply:
        stream = tempfile.NamedTemporaryFile(dir=output.parent, delete=False)
        pending = Path(stream.name)
        try:
            with stream:
                stream.write(_line(header))
                for row in rows:
                    stream.write(_line(row))
                stream.flush()
                os.fsync(stream.fileno())
            if _load(pending, now)[1:] != (header, rows):
                raise ValueError(INVALID)
            unchanged()
            # Windows rename is exclusive. POSIX rename would overwrite the target.
            if os.name == 'nt':
                pending.rename(output)
            else:
                os.link(pending, output)
        finally:
            pending.unlink(missing_ok=True)
    else:
        unchanged()
    return dict(state='archived' if apply else 'preview', archive=header)


def restore_attempts(source, destination, *, apply=False):
    source = _path(source)
    output = _destination(destination, [source])
    now = utc_now()
    stamp, header, rows = _load(source, now)
    library = output / 'games.json'
    if apply:
        # Reserve an entirely new directory. Publish its sidecar only after readback.
        output.mkdir(mode=0o700)
        try:
            with tempfile.TemporaryDirectory(dir=output) as work:
                stage = Path(work)
                for row in rows:
                    with (stage / (row['run_id'] + '.json')).open('xb') as stream:
                        stream.write(_line(row))
                if _snapshot(stage, now)[1] != rows:
                    raise ValueError(INVALID)
                if _load(source, now) != (stamp, header, rows):
                    raise ValueError(CHANGED)
                target = log.directory(library)
                if target.exists() or log._linked(target):
                    raise ValueError('Restore destination changed')
                stage.rename(target)
        except BaseException:
            with suppress(OSError):
                output.rmdir()
            raise
    return dict(state='restored' if apply else 'preview', archive=header, library_input=str(library),
                live_query_limit=log.MAX_FILES)
