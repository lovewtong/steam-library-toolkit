"""Discard only this project's bounded, generated package build directory."""
from pathlib import Path
import shutil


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
