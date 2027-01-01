"""Build both archives and exercise an installed wheel outside the checkout.

Requires `build` plus the tested Python and Node dependencies. No Steam login or
Steam requests occur during the smoke checks; pip, npm and build isolation may
fetch dependencies. Temporary work stays outside the repository.
"""
import json
import fnmatch
import os
from pathlib import Path
import shutil
import runpy
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import venv
import zipfile

ROOT = Path(__file__).resolve().parents[1]
LEGACY = ['steam_collect', 'steam_enrich', 'steam_reclassify', 'steam_review_classification',
          'steam_sync_collections', 'steam_picker', 'classify_games', 'classify_steam_games']
PRIVATE_PATTERNS = ('*.jsonl', '*.local.json', 'config_local.json', '.env', '*.audit.json',
                    '*.snapshot.json', '*.current.json', '*.candidates.json')
CANARY = b'{"synthetic_private_canary":"distribution-check-only"}\n'

SMOKE = r'''
import importlib.metadata
import json, os, sys, threading
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.request import urlopen
from unittest.mock import patch
import steam_library_toolkit
from steam_library_toolkit.paths import ROOT, SOURCE_ROOT, RESOURCES, RULES_FILE, node_environment
from steam_library_toolkit.classification.overrides import load_overrides
from steam_library_toolkit.classification.tables import match_tags
from steam_library_toolkit.storage.schema import validate_artifacts
from steam_library_toolkit.storage.runs import publish_run, new_run_metadata
from steam_library_toolkit.sources.reconcile import SourceResult, reconcile
from steam_library_toolkit.sources.http import get_response
from steam_library_toolkit.web.server import PickerLibrary, create_server
from steam_library_toolkit.cli.reclassify import reclassify
from steam_library_toolkit.cli.review_classification import build_review
from steam_library_toolkit.cli.collections import build_plan
from steam_library_toolkit.cli.node_runtime import prepare
import subprocess

assert SOURCE_ROOT is None
assert ROOT == Path.cwd()
assert Path(steam_library_toolkit.__file__).is_relative_to(Path(sys.prefix))
assert RULES_FILE.is_file() and len(load_overrides()) >= 1
assert '卡牌' in match_tags({'appid': 646570, 'name': 'Fixture'})
rows, audit = reconcile([SourceResult('client_library',
    [{'appid': 550, 'name': 'Fixture', 'app_type': 'game'}],
    steam_id='76561198000000001', completeness={'verified': True})])
audit.update(new_run_metadata())
producer = audit['producer']
assert producer['git_commit'] is None and producer['dirty'] is None
assert producer['package_version'] == importlib.metadata.version('steam-library-toolkit')
assert producer['build_status'] == 'verified' and producer['build_id'].startswith('sha256:')
for row in rows:
    row.update(run_id=audit['run_id'], playtime_minutes=None)
validate_artifacts(rows, audit)
source = ROOT / 'library.json'
publish_run(source, rows, audit)
corrected = ROOT / 'corrected.json'
reclassify(source, corrected)
assert len(PickerLibrary(corrected).read()['games']) == 1
assert build_review(corrected)
assert build_review(corrected, descriptions='full')[0]['description_preview']['advisory_only'] is True
assert build_plan(corrected, '76561198000000001')
server = create_server(PickerLibrary(corrected), port=0)
thread = threading.Thread(target=server.serve_forever, daemon=True)
thread.start()
try:
    url = f'http://127.0.0.1:{server.server_port}'
    assert b'<html' in urlopen(url).read().lower()
    assert len(json.load(urlopen(url + '/api/library'))['games']) == 1
finally:
    server.shutdown(); server.server_close(); thread.join(timeout=2)

calls = []
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args): pass
    def do_GET(self):
        calls.append(1)
        self.send_response(503 if len(calls) == 1 else 200)
        self.send_header('Retry-After', '0'); self.end_headers()
        self.wfile.write(b'{"ok":true}')
server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
try:
    response = get_response(f'http://127.0.0.1:{server.server_port}', params={}, timeout=3, total_timeout=15)
    response.close()
    assert response.json() == {'ok': True} and len(calls) == 2
finally:
    server.shutdown(); server.server_close(); thread.join(timeout=2)
prepare(ROOT / '.steam_node')
env = node_environment()
subprocess.run(['node', '-e', "for (const n of ['steam-user','steam-session','undici']) require(n);"],
               cwd=RESOURCES / 'node_bridge', env=env, check=True, capture_output=True)
assert not (Path(steam_library_toolkit.__file__).parent / 'config_local.json').exists()
stamp = json.loads((RESOURCES / 'build-info.json').read_bytes())
assert producer['build_id'] == 'sha256:' + stamp['payload_sha256']
resource = RESOURCES / 'rules/CLASSIFICATION_RULES.md'
original = resource.read_bytes()
try:
    resource.write_bytes(original + b'\n')
    modified = new_run_metadata()['producer']
    assert modified['build_status'] == 'modified' and modified['build_id'] is None
finally:
    resource.write_bytes(original)
assert new_run_metadata()['producer'] == producer
print('Installed wheel: schemas, rules, run publication, classification, review, plan, HTML/API, HTTP retry and Node resolution passed.')
'''


def run(command, **kwargs):
    result = subprocess.run([str(part) for part in command], capture_output=True, text=True, encoding='utf-8', **kwargs)
    if result.returncode:
        raise RuntimeError(f'Command failed: {command[0]}\n{result.stdout}\n{result.stderr}')
    return result.stdout


def private_file(name):
    return any(fnmatch.fnmatchcase(name.lower(), pattern) for pattern in PRIVATE_PATTERNS)


def check_public_names(names):
    for name in names:
        parts = name.replace('\\', '/').lower().split('/')
        assert not any(part in ('node_modules', '.steam_cache', 'outputs', '.steam_node')
                       or part.endswith(('.runs', '.failed-runs', '.attempts')) for part in parts), f'Private directory in archive: {name}'
        assert not private_file(parts[-1]), f'Private file in archive: {name}'


def source_copy(target):
    """Snapshot public working files, then add synthetic ignored files outside the checkout."""
    if (ROOT / '.git').exists():
        names = run(['git', 'ls-files', '--cached', '--others', '--exclude-standard', '-z'], cwd=ROOT).split('\0')
    else:
        # An extracted sdist has no Git metadata; retain its declared public files.
        names = (ROOT / 'src/steam_library_toolkit.egg-info/SOURCES.txt').read_text(encoding='utf-8').splitlines()
    check_public_names(filter(None, names))
    safety = runpy.run_path(str(ROOT / 'tools/build_safety.py'))
    safety['reject_attempt_files'](ROOT / name for name in names if name)
    for name in filter(None, names):
        source = ROOT / name
        if source.is_file():
            destination = target / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
    for name in ('tests/.games.attempts/123.json', 'tests/fixtures/.other.attempts/456.json',
                 'tests/attempts.jsonl', 'src/steam_library_toolkit/resources/rules/.games.attempts/789.json',
                 'src/steam_library_toolkit/resources/rules/copy.JSONL'):
        canary = target / name
        canary.parent.mkdir(parents=True, exist_ok=True)
        canary.write_bytes(CANARY)
    # Direct builds may have the separately installed legacy tree on disk.
    nested = target / 'legacy/node_modules/distribution-canary/index.js'
    nested.parent.mkdir(parents=True, exist_ok=True)
    nested.write_bytes(CANARY)
    for directory in ('examples', 'tests/fixtures', 'research/tests/fixtures',
                      'src/steam_library_toolkit/resources/rules',
                      'src/steam_library_toolkit/resources/schemas'):
        for name in ('classification-canary.local.json', 'config_local.json', 'classification-canary.audit.json'):
            destination = target / directory / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(CANARY)


def package_bytes(path):
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        check_public_names(names)
        assert not any(CANARY in archive.read(name) for name in names if not name.endswith('/')), 'Private canary content in wheel'
        assert all(name.startswith(('steam_library_toolkit/', 'steam_library_toolkit-')) for name in names), names
        return {name: archive.read(name) for name in names if name.startswith('steam_library_toolkit/')}


def check_sdist(source, work, python, environment, build_source):
    """Run template consumers on the files actually shipped to source users."""
    target = work / 'unpacked'
    with tarfile.open(source) as archive:
        if any(not (m.isdir() or m.isfile()) for m in archive.getmembers()):
            raise ValueError('Unexpected special file in sdist')
        archive.extractall(target, filter='data')
    root, = target.iterdir()
    for name in ('CONTRIBUTING.md', 'SECURITY.md', 'legacy/package.json', 'legacy/package-lock.json',
                 'tools/run_tests.py', 'tests/research_modules.txt'):
        if not (root / name).is_file():
            raise ValueError(f'Missing from sdist: {name}')
    for module in (build_source / 'tests').glob('test_*.py'):
        if not (root / 'tests' / module.name).is_file():
            raise ValueError(f'Missing test module from sdist: {module.name}')
    # Some frozen experiments pin both code and data, including optional runs
    # that offline discovery alone cannot exercise.
    for pattern in ('research/__init__.py', 'research/README.md', 'research/scripts/*.py',
                    'research/scripts/*_review.html', 'research/tests/fixtures/classification-*.json'):
        for original in build_source.glob(pattern):
            if private_file(original.name):
                continue
            name = original.relative_to(build_source)
            if (root / name).read_bytes() != original.read_bytes():
                raise ValueError(f'Research file changed in sdist: {name}')
    env = {**environment, 'PYTHONPATH': os.pathsep.join([str(root), str(root / 'src')])}
    print(run([python, '-m', 'tools.run_tests', 'verify'], cwd=root, env=env).strip())
    modules = ['tests.test_' + k + '_review' for k in ('character', 'edge', 'evidence', 'relation', 'verb')]
    run([python, '-m', 'unittest', *modules, 'tests.test_release_safety', 'tests.test_delivery_contract'],
        cwd=root, env=env)
    print('Unpacked sdist: review, account guard and export checks passed.', run([python, 'tools/check_docs.py'], cwd=root, env=env).strip())


def check_node_payload(payload):
    prefix = 'steam_library_toolkit/resources/node_bridge/'
    manifest = json.loads(payload[prefix + 'package.json'])
    packages = json.loads(payload[prefix + 'package-lock.json'])['packages']
    if manifest['dependencies'] != packages['']['dependencies'] or 'scripts' in manifest:
        raise ValueError('Installed Node manifest and lock disagree')
    for name in ('classic-level', 'steam-categories', 'leveldown'):
        if name in manifest['dependencies'] or any(p.endswith('node_modules/' + name) for p in packages):
            raise ValueError(f'Legacy Node dependency in wheel: {name}')


def main():
    with tempfile.TemporaryDirectory(prefix='steam-package-') as temporary:
        work = Path(temporary)
        build_source = work / 'source'
        source_copy(build_source)
        artifacts = work / 'archives'
        run([sys.executable, '-m', 'build', '--outdir', artifacts, build_source])
        wheel = next(artifacts.glob('*.whl'))
        source = next(artifacts.glob('*.tar.gz'))
        # build's default wheel already comes from the sdist. Independently build
        # from a dirty build tree. Source exclusions must also survive leftovers
        # from an older build, not just freshly generated package data.
        stale = build_source / 'build/lib/steam_library_toolkit/resources/rules/stale-build.local.json'
        stale.parent.mkdir(parents=True, exist_ok=True)
        stale.write_bytes(CANARY)
        direct = work / 'direct'
        run([sys.executable, '-m', 'build', '--wheel', '--outdir', direct, build_source])
        payload = package_bytes(wheel)
        assert payload == package_bytes(next(direct.glob('*.whl'))), 'sdist/wheel resource drift'
        required = ['resources/web/steam_picker.html', 'resources/web/picker.js', 'resources/web/health.js',
                    'resources/rules/CLASSIFICATION_RULES.md',
                    'resources/rules/classification_overrides.json', 'resources/rules/gameplay_evidence.json',
                    'resources/node_bridge/package.json',
                    'resources/node_bridge/package-lock.json', 'sources/http_worker.py', 'resources/build-info.json']
        assert all('steam_library_toolkit/' + name in payload for name in required)
        check_node_payload(payload)
        with tarfile.open(source) as archive:
            names = archive.getnames()
            check_public_names(names)
            assert not any(CANARY in archive.extractfile(member).read() for member in archive.getmembers() if member.isfile()), 'Private canary content in sdist'
            assert all(any(name.endswith('/' + old + '.py') for name in names) for old in LEGACY)
            for public in ('docs/ARCHITECTURE.md', 'tests/test_picker_evidence.cjs', 'examples/config_local.example.json', 'legacy/classify_steam.js'):
                assert any(name.endswith('/' + public) for name in names), public
        environment = {k: v for k, v in os.environ.items() if k not in ('PYTHONPATH', 'STEAM_LIBRARY_HOME', 'STEAM_LIBRARY_NODE_HOME')}
        environment.update(PYTHONIOENCODING='utf-8', PYTHONDONTWRITEBYTECODE='1')
        target = work / 'venv'
        venv.EnvBuilder(with_pip=True).create(target)
        python = target / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
        user = work / 'user'
        user.mkdir()
        run([python, '-m', 'pip', 'install', '--upgrade', 'pip==26.3'], cwd=user, env=environment)
        run([python, '-m', 'pip', 'install', '-r', ROOT / 'requirements-tested.txt'], cwd=user, env=environment)
        check_sdist(source, work, python, environment, build_source)
        run([python, '-m', 'pip', 'install', '--no-deps', wheel], cwd=user, env=environment)
        run([python, '-m', 'steam_library_toolkit', 'node', '--install'], cwd=user, env=environment)
        print(run([python, '-c', SMOKE], cwd=user, env=environment).strip())
        expected = tomllib.loads((build_source / 'pyproject.toml').read_text(encoding='utf-8'))['project']
        version = run([python, '-c', "from importlib.metadata import version; print(version('steam-library-toolkit'))"],
                      cwd=user, env=environment).strip()
        if version != expected['version']:
            raise ValueError('Wrong installed version')
        commands = json.loads(run([python, '-c',
            'from steam_library_toolkit.cli.dispatch import COMMANDS; import json; print(json.dumps(COMMANDS))'],
            cwd=user, env=environment))
        for command, module in commands.items():
            entry = 'steam-library-' + command
            if expected['scripts'].get(entry) != 'steam_library_toolkit.cli.' + module + ':main':
                raise ValueError('Missing or incorrect standalone command: ' + entry)
            binary = python.with_name(entry + ('.exe' if os.name == 'nt' else ''))
            run([binary, '--help'], cwd=user, env=environment)
            run([python, '-m', 'steam_library_toolkit', command, '--help'], cwd=user, env=environment)
        binary = python.with_name('steam-library.exe' if os.name == 'nt' else 'steam-library')
        run([binary, 'history', '--help'], cwd=user, env=environment)
        print(f'Installed version {version}: {len(commands)} dispatch and standalone commands passed.')
        selected = work / 'selected'
        selected.mkdir()
        explicit = {**environment, 'STEAM_LIBRARY_HOME': str(selected)}
        # Windows runners use 8.3 temp names; macOS /var may resolve to /private/var.
        # Compare actual directory identity rather than two spelling variants.
        run([python, '-c', 'from steam_library_toolkit.paths import ROOT; import os; assert ROOT.samefile(os.environ["STEAM_LIBRARY_HOME"])'], cwd=user, env=explicit)
        # -S removes editable-package discovery. Only third-party modules are
        # restored explicitly; the compatibility entry must bootstrap src itself.
        dependency_paths = json.loads(run([sys.executable, '-c', 'import json,site; print(json.dumps(site.getsitepackages()))']))
        source_env = {**environment, 'PYTHONPATH': os.pathsep.join(dependency_paths)}
        for command in LEGACY:
            run([sys.executable, '-S', ROOT / (command + '.py'), '--help'], cwd=user, env=source_env)
        print(f'Distribution passed: {len(payload)} package files, private canaries excluded, sdist parity, installed commands and {len(LEGACY)} source compatibility entries.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
