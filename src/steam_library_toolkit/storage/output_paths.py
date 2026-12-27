"""Reject output aliases before opening files or starting external work."""
from pathlib import Path


def _same_file(left, right):
    if left == right:
        return True
    try:
        return left.samefile(right)
    except (FileNotFoundError, OSError):
        return False


def protect_input_file(source, outputs):
    """Reject aliases, including paths that would create a directory at a missing input."""
    source = Path(source).resolve()
    for output in outputs:
        target = Path(output).resolve()
        if _same_file(source, target) or target.is_relative_to(source) or source.is_relative_to(target):
            raise ValueError('INPUT_OUTPUT_CONFLICT')


def in_run_folder(path):
    return any(p.name.startswith('.') and p.name.casefold().endswith(('.runs', '.failed-runs', '.attempts'))
               for p in (path, *path.parents))


def validate_cache_path(path):
    if in_run_folder(Path(path).resolve()):
        raise ValueError('OUTPUT_CONFLICT：商店缓存不能写入运行、失败诊断或尝试记录目录')


def validate_output_paths(outputs, *, sources=(), allowed_pointers=(), protected=(),
                          error_code='OUTPUT_CONFLICT'):
    """Protect source runs, reserved resources and pairwise output paths.

    Resolve symlinks and compare existing file identities as well as names. This
    guards accidental aliases, not malicious concurrent filesystem replacement.
    Only the publisher may explicitly allow its own atomic current pointer.
    """
    from steam_library_toolkit.paths import CONFIG_PATH, ROOT, RESOURCES, RULES_FILE
    from steam_library_toolkit.storage.runs import manifest_path, resolve_artifact

    targets = [Path(p).resolve() for p in outputs if p is not None]
    pointers = {Path(p).resolve() for p in allowed_pointers}
    reserved = {Path(p).resolve() for p in protected}
    reserved.update((CONFIG_PATH.resolve(), RULES_FILE.resolve(),
                     (ROOT / 'classification_overrides.local.json').resolve()))
    run_roots = set()
    for source in sources:
        if source is None:
            continue
        source = Path(source).resolve()
        pointer = source if source.name.endswith('.current.json') else manifest_path(source)
        library = pointer.with_name(pointer.name.removesuffix('.current.json') + '.json')
        reserved.update((source, pointer, library, library.with_suffix('.audit.json')))
        if pointer.exists():
            # Verify the manifest before using the directory as a protected root.
            directory = resolve_artifact(pointer).parent
            run_roots.add(directory.parent)
            reserved.update(p.resolve() for p in directory.iterdir() if p.is_file())

    def conflict():
        raise ValueError(f'{error_code}：输出不能覆盖输入、运行产物、配置或其他输出')

    for index, target in enumerate(targets):
        try:
            # A hard link can point into any older generation, even outside the
            # current manifest. In-place exporters must never follow that alias.
            if target.stat().st_nlink > 1:
                conflict()
        except FileNotFoundError:
            pass
        if (target.is_dir() or target.is_relative_to(RESOURCES.resolve())
                or in_run_folder(target)
                # Lock paths must remain stable files, even before their first acquisition.
                or any(p.name.casefold().endswith('.collect.lock') for p in (target, *target.parents))
                or any(target.is_relative_to(root) for root in run_roots)
                # Creating an export directory must not occupy a future input or sidecar.
                or any(target.is_relative_to(path) or _same_file(target, path) for path in reserved)
                or (target.name.casefold().endswith('.current.json') and target not in pointers)):
            conflict()
        for other in targets[:index]:
            if (_same_file(target, other) or target.is_relative_to(other)
                    or other.is_relative_to(target)):
                conflict()


def validate_publication_paths(output, *, audit_export=None, snapshot_export=None,
                               sources=(), error_code='OUTPUT_CONFLICT'):
    """Check the complete publication layout, including compatibility exports."""
    from steam_library_toolkit.storage.runs import manifest_path
    output = Path(output)
    pointer = manifest_path(output)
    validate_output_paths(
        [output, pointer, audit_export or output.with_suffix('.audit.json'), snapshot_export],
        sources=sources, allowed_pointers=[pointer], error_code=error_code)
