"""Build directory safety and release input guards."""
from pathlib import Path
import shutil


def reject_attempt_files(paths):
    """Fail closed if a log was renamed to a public-looking package resource."""
    for path in paths:
        path = Path(path)
        if any(p.lower().endswith('.attempts') for p in path.parts) or path.suffix.lower() == '.jsonl':
            raise ValueError('PRIVATE_ATTEMPT_DATA: remove local attempt logs from the distribution')
        # The archive writer emits a canonical sorted JSON header even with custom extensions.
        if path.is_file():
            with path.open('rb') as stream:
                if stream.read(64).startswith(b'{"format":"steam-library-attempts-v1",'):
                    raise ValueError('PRIVATE_ATTEMPT_DATA: remove renamed attempt archives')


def prepare_package_build(source, build_lib):
    source = Path(source).resolve()
    build_lib = Path(build_lib)
    if not build_lib.is_absolute():
        build_lib = source / build_lib
    target = build_lib / 'steam_library_toolkit'
    # Temporary paths on Windows can use an 8.3 spelling of the source root.
    # Inspect the lexical components before resolving away links below it.
    for path in (target, *target.parents):
        if path.exists() and path.samefile(source):
            break
        if path.is_symlink() or path.is_junction():
            raise ValueError('BUILD_OUTPUT_UNSAFE: use a build directory without symlinks or junctions')
        if path.exists() and path.resolve() in source.parents:
            break
    # The normal build tree is disposable. Custom build destinations must be
    # empty: do not recursively remove files outside the project's build root.
    if not target.exists() and not target.is_symlink():
        return
    build_root = source / 'build'
    resolved = target.resolve()
    if not resolved.is_relative_to(build_root) or resolved == build_root:
        raise ValueError('BUILD_OUTPUT_UNSAFE: use an empty build directory without symlinks or junctions')
    if not target.is_dir():
        raise ValueError('BUILD_OUTPUT_UNSAFE: package build target is not a directory')
    # resolved was checked against the absolute project build root immediately
    # above; shutil.rmtree does not traverse child symlinks/junctions.
    shutil.rmtree(target)
