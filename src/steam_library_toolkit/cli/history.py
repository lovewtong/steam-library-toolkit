"""List library runs, back up a current generation, restore it, or prune a backed-up run."""
import argparse
from contextlib import ExitStack, suppress
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile

from steam_library_toolkit.paths import library_target
from steam_library_toolkit.storage.lock import collection_lock
from steam_library_toolkit.storage.runs import manifest_path, read_generation

PUBLISHED_FILES = frozenset({
    'steam_library.json', 'steam_library.audit.json', 'classified.json', 'classified.csv',
    'classified.md', 'steam_library_classified.json', 'classification_overrides.json', 'summary.json',
    'missing_from_web_api.json', 'playtime_probe.json', 'client.snapshot.json',
})


def linked(path):
    return path.is_symlink() or path.is_junction()


def input_target(value):
    path = Path(value)
    if linked(path):
        raise ValueError('Use the original library or pointer, not a link')
    target = library_target(path)
    pointer = manifest_path(target)
    if linked(target) or linked(pointer) or not pointer.is_file():
        raise ValueError('A current pointer without links is required')
    return target


def checked_manifest(source):
    pointer = manifest_path(source)
    raw = pointer.read_bytes()
    data = json.loads(raw)
    run = data['run_id']
    if (not isinstance(run, str) or run.endswith('.')
            or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}', run)):
        raise ValueError('Invalid run ID')
    parent = source.parent / ('.' + source.stem + '.runs')
    directory = parent / run
    if (linked(pointer) or linked(parent) or linked(directory)
            or data['path'] != directory.relative_to(source.parent).as_posix()):
        raise ValueError('Unexpected generation path')
    verify_files(directory, data['files'])
    names = ['classified.json', 'steam_library_classified.json']
    if 'client.snapshot.json' in data['files']:
        names.append('client.snapshot.json')
    _, payloads = read_generation(source, *names)
    if 'client.snapshot.json' in payloads:
        snapshot = payloads['client.snapshot.json']
        from steam_library_toolkit.storage.schema import validate_artifacts
        if not isinstance(snapshot, dict) or snapshot.get('steam_id') != data['steam_id'] or snapshot.get('run_id') != run:
            raise ValueError('Snapshot belongs to another account or run')
        validate_artifacts(payloads['steam_library.json'], payloads['steam_library.audit.json'], snapshot)
    if pointer.read_bytes() != raw:
        raise ValueError('Current pointer changed during verification')
    return directory, raw, data


def verify_files(directory, files):
    if not isinstance(files, dict) or not files or not directory.is_dir() or linked(directory):
        raise ValueError('Invalid generation')
    if set(files) - PUBLISHED_FILES:
        raise ValueError('Unexpected file in generation manifest')
    entries = list(directory.iterdir())
    if {p.name for p in entries} != set(files):
        raise ValueError('File list differs from manifest')
    for path in entries:
        if linked(path) or not path.is_file():
            raise ValueError('Unexpected entry in generation')
        with path.open('rb') as stream:
            if hashlib.file_digest(stream, 'sha256').hexdigest() != files[path.name]:
                raise ValueError('Generation checksum mismatch')


def copy_run(source, destination):
    # A backup has the normal library layout; restore uses the same checked copy.
    source = input_target(source)
    destination = Path(destination).resolve()
    if any(p.name.startswith('.') and p.name.casefold().endswith(('.runs', '.failed-runs'))
           for p in (destination, *destination.parents)):
        raise ValueError('Use a destination outside the run directories')
    with collection_lock(source):
        directory, raw, data = checked_manifest(source)
        with ExitStack() as rollback:
            def mkdir(path):
                path.mkdir()
                rollback.callback(remove_empty, path)

            def copy_file(src, dest):
                with src.open('rb') as reader, dest.open('xb') as writer:
                    rollback.callback(dest.unlink, missing_ok=True)
                    shutil.copyfileobj(reader, writer)

            mkdir(destination)
            new_dir = destination / data['path']
            mkdir(new_dir.parent)
            mkdir(new_dir)
            for name in data['files']:
                copy_file(directory / name, new_dir / name)
            verify_files(new_dir, data['files'])
            output = destination / source.name
            copy_file(new_dir / 'steam_library.json', output)
            copy_file(new_dir / 'steam_library.audit.json', output.with_suffix('.audit.json'))
            with tempfile.NamedTemporaryFile(dir=destination, delete=False) as temp:
                pending = Path(temp.name)
                rollback.callback(pending.unlink, missing_ok=True)
                temp.write(raw)
            pointer = manifest_path(output)
            publish_new_pointer(pending, pointer)
            rollback.pop_all()
            with suppress(OSError):
                pending.unlink(missing_ok=True)
            return pointer


def publish_new_pointer(pending, pointer):
    # Windows rename is exclusive. POSIX rename would replace an existing
    # file, so use the same no-overwrite hard link as the review exporter.
    if os.name == 'nt':
        pending.rename(pointer)
    else:
        os.link(pending, pointer)


def remove_empty(path):
    with suppress(OSError):
        path.rmdir()


def references(value, run):
    if isinstance(value, dict):
        return value.get('run_id') == run or any(references(v, run) for v in value.values())
    if isinstance(value, list):
        return any(references(v, run) for v in value)
    return False


def prune(source, backup, apply=False):
    source, backup = input_target(source), input_target(backup)
    if source == backup:
        raise ValueError('Use an independent backup')
    with collection_lock(source, extra_paths=(backup,)):
        active, _, current = checked_manifest(source)
        saved, _, manifest = checked_manifest(backup)
        run = manifest['run_id']
        target = active.parent / run
        if (run == current['run_id'] or manifest['steam_id'] != current['steam_id']
                or saved.is_relative_to(active.parent) or backup.is_relative_to(active.parent)):
            raise ValueError('Cannot prune current, foreign-account or non-independent backup')
        verify_files(target, manifest['files'])
        if any((target / name).samefile(saved / name) for name in manifest['files']):
            raise ValueError('Backup shares file identities with the run')
        for other in active.parent.iterdir():
            if other == target:
                continue
            if linked(other) or not other.is_dir():
                raise ValueError('Unexpected entry in run directory')
            for name in ('steam_library.audit.json', 'steam_library.json'):
                path = other / name
                if linked(path) or references(json.loads(path.read_bytes()), run):
                    raise ValueError('Another generation depends on this run or contains a link')
        if apply:
            # Atomically remove it from the history, then discard the verified files.
            # If interrupted, the independently validated backup remains restorable.
            retired = Path(tempfile.mkdtemp(prefix='.pruned-run-', dir=source.parent))
            moved = retired / run
            try:
                target.rename(moved)
                try:
                    verify_files(moved, manifest['files'])
                except BaseException:
                    moved.rename(target)
                    raise
                # Remove only files proven to be in the independent backup.
                # An unexpected addition remains in the retired directory.
                for name in manifest['files']:
                    (moved / name).unlink()
                moved.rmdir()
            finally:
                remove_empty(retired)
        return run


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest='action', required=True)
    for name in ('list', 'backup', 'restore', 'prune', 'diagnose'):
        action = actions.add_parser(name)
        action.add_argument('--input', required=True, type=Path, help='Library or current pointer')
        if name in ('backup', 'restore'):
            action.add_argument('--to', required=True, type=Path, help='New directory under an existing parent')
        if name == 'diagnose':
            action.add_argument('--attempt', required=True, help='Run ID from the failed-runs directory')
        if name == 'prune':
            action.add_argument('--backup', required=True, type=Path, help='Independent backup current pointer')
            action.add_argument('--apply', action='store_true', help='Remove the eligible backed-up run (default: preview)')
    args = parser.parse_args()
    try:
        if args.action == 'diagnose':
            from steam_library_toolkit.storage.failures import diagnose
            # Optimistic pointer verification in diagnose keeps even a mistyped path read-only.
            if linked(args.input):
                raise ValueError('Use the original library or pointer')
            print(json.dumps(diagnose(library_target(args.input), args.attempt), ensure_ascii=False))
        elif args.action == 'list':
            source = input_target(args.input)
            with collection_lock(source):
                current, _, _ = checked_manifest(source)
                for path in sorted(current.parent.iterdir()):
                    if path.is_dir() and not linked(path):
                        print(path.name, 'current (verified)' if path == current else 'historical (directory only)')
        elif args.action == 'prune':
            run = prune(args.input, args.backup, args.apply)
            print('Removed' if args.apply else 'Would remove', run)
        else:
            print(copy_run(args.input, args.to))
    except (ValueError, OSError, RuntimeError, TypeError, KeyError) as error:
        parser.exit(1, f'History operation failed: {error}\n')
