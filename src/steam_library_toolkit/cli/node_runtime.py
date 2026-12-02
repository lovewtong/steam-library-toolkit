"""Explicitly prepare the optional Node runtime without authenticating to Steam."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

MANAGED_MARKER = {'managed_by': 'steam-library-toolkit', 'version': 1}


def check_managed(directory):
    marker = directory / '.steam-library-runtime.json'
    if directory.exists() and any(directory.iterdir()):
        if not marker.is_file() or json.loads(marker.read_text(encoding='utf-8')) != MANAGED_MARKER:
            raise ValueError('Node directory is not managed by steam-library-toolkit; choose an empty directory.')

from steam_library_toolkit.paths import SOURCE_ROOT, node_home, node_manifests


def prepare(directory):
    directory = Path(directory).resolve()
    manifest, lock = node_manifests()
    if SOURCE_ROOT is not None and directory == SOURCE_ROOT.resolve():
        return directory  # Preserve the checkout's developer scripts and lockfile.
    marker = directory / '.steam-library-runtime.json'
    check_managed(directory)
    directory.mkdir(parents=True, exist_ok=True)
    package = json.loads(manifest.read_text(encoding='utf-8'))
    package.pop('scripts', None)
    (directory / 'package.json').write_text(json.dumps(package, indent=2) + '\n', encoding='utf-8')
    (directory / 'package-lock.json').write_bytes(lock.read_bytes())
    marker.write_text(json.dumps({'managed_by': 'steam-library-toolkit', 'version': 1}) + '\n', encoding='utf-8')
    return directory


def install_runtime(directory, executable):
    """Stage managed updates; retain the previous runtime until install and probe pass."""
    directory = Path(directory).resolve()
    if SOURCE_ROOT is not None and directory == SOURCE_ROOT.resolve():
        # A checkout owns its package manifests and follows normal developer npm semantics.
        return subprocess.run([executable, 'ci'], cwd=directory, check=False).returncode
    node = shutil.which('node')
    if not node:
        raise ValueError('Node.js is unavailable.')
    check_managed(directory)
    directory.parent.mkdir(parents=True, exist_ok=True)
    from steam_library_toolkit.storage.lock import file_lock
    with file_lock(directory.parent / f'.{directory.name}.runtime-install.lock'):
        check_managed(directory)
        stage = Path(tempfile.mkdtemp(prefix=f'.{directory.name}.runtime-stage-', dir=directory.parent))
        backup = None
        try:
            prepare(stage)
            result = subprocess.run([executable, 'ci'], cwd=stage, check=False)
            if result.returncode:
                return result.returncode
            probe = subprocess.run([node, '-e',
                "const r=require('node:module').createRequire(process.cwd()+'/package.json');"
                "for(const n of Object.keys(r('./package.json').dependencies)) r(n);"],
                cwd=stage, capture_output=True, timeout=30, check=False)
            if probe.returncode:
                raise ValueError('Installed Node dependencies failed the module probe; previous runtime retained.')
            if directory.exists():
                backup = Path(tempfile.mkdtemp(prefix=f'.{directory.name}.runtime-backup-', dir=directory.parent))
                backup.rmdir()  # This is the empty directory just created above.
            try:
                if backup is not None:
                    directory.rename(backup)
                stage.rename(directory)
            except BaseException:
                if backup is not None and backup.exists() and not directory.exists():
                    backup.rename(directory)
                raise
            if backup is not None:
                print(f'Previous Node runtime retained at: {backup}')
            return 0
        finally:
            if stage.exists():
                # Cleanup is restricted to the unique sibling staging directory.
                resolved = stage.resolve()
                if (resolved.parent != directory.parent or
                        not resolved.name.startswith(f'.{directory.name}.runtime-stage-')):
                    raise ValueError('Unsafe Node staging path; cleanup refused.')
                shutil.rmtree(resolved)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--install', action='store_true', help='Install pinned Node dependencies with npm ci (network access).')
    args = parser.parse_args()
    if not args.install:
        parser.print_help()
        return 0
    executable = shutil.which('npm.cmd') or shutil.which('npm')
    if not executable:
        parser.exit(1, 'npm is unavailable; install Node.js 22 first.\n')
    try:
        return install_runtime(node_home(), executable)
    except KeyboardInterrupt:
        parser.exit(130, 'Node installation cancelled.\n')
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as error:
        parser.exit(1, f'Cannot prepare Node runtime: {error}\n')


if __name__ == '__main__':
    raise SystemExit(main())
