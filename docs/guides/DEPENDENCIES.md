# Dependency maintenance

Use `npm ci` for the checked-in lockfile, `npm test` for the offline contracts,
and `npm run audit:dependencies` for the current npm advisory database.
The audit checks both the supported bridge lockfile and the separate retired
scripts in [legacy](../../legacy/README.md). Root `npm ci` and wheel installations
only install the bridge dependencies. The dependency workflow checks Node and resolved Python requirements on every pull
request, on main, on release branches and version tags, and weekly. Ordinary
feature branches use the pull request checks to avoid reserving two hosted
runners for the same change. Moderate and higher npm findings, any Python findings, or
an incomplete Python dependency collection fail their jobs. There are no
exceptions. A failed registry request is not a successful audit.

```powershell
python -m pip install --upgrade pip==26.3
python -m pip install -r requirements-audit.txt
python -m pip_audit --strict --progress-spinner off -r requirements-tested.txt
```

For v1.5.0, install `urllib3>=2.8.1,<3` (tested with 2.8.1) for the
[streaming response fixes](https://github.com/urllib3/urllib3/releases/tag/2.8.1).
The Node bridge stays on the 6.x line of Undici and uses 6.29.2 for the
[redirect](https://github.com/nodejs/undici/security/advisories/GHSA-fgj4-8x8v-fqhm)
and [proxy](https://github.com/nodejs/undici/security/advisories/GHSA-5p8q-mfqp-v63m) fixes.
Use `npm ci` in a source checkout or rerun `steam-library node --install`
after upgrading an installed wheel.

The December 2026 development update required `urllib3>=2.8.0` and
`certifi>=2026.10.18`. That update selected urllib3 2.8.0 and certifi
2026.11.20. These address the maintainers' [urllib3 response streaming and proxy
advisories](https://github.com/urllib3/urllib3/releases/tag/2.8.0) and
[certifi CA removal](https://github.com/certifi/python-certifi/security/advisories/GHSA-6q48-6c7w-9gw2).
Pip 26.3 is verification/install tooling, not a runtime library dependency.
`requirements-tested.txt` pins selected runtime packages; it is not a complete
cross-platform lock. The Python CI audit resolves its transitive dependencies
on Linux; release validation should also audit each installed target environment.

The 2026-11-02 update keeps `steam-user` at 5.3.0 and updates `undici` to 6.29.1
and the resolved `ip-address` to 10.7.5. Two exact overrides are limited to
`steam-user` because its declared ranges do not yet select the fixed releases:

| Dependency | Override | Compatibility evidence |
| --- | --- | --- |
| `adm-zip` | `0.6.1` | SDK CDN ZIP decompression and malformed archive rejection |
| `steam-appticket` | `2.0.1` | CommonJS calls, unsigned-ticket rejection, synthetic encrypted v1/v2 tickets and SDK protobuf interoperability |

The app-ticket 2.x release raises its minimum Node version to 12.22 and ports
the implementation to TypeScript; this project tests on Node 22. The ZIP release
changes some filesystem extraction behavior, while the SDK path exercised here
reads the first archive entry in memory. See the maintainer notes for
[app-ticket 2.0](https://github.com/DoctorMcKay/node-steam-appticket/releases/tag/v2.0.0)
and [adm-zip 0.6.1](https://github.com/cthackers/adm-zip/releases/tag/v0.6.1).

`tests/test_dependency_contracts.cjs` also covers actual Undici proxy CONNECT,
HTTP retry and cancellation against loopback servers. These tests do not log in
to Steam or prove all SDK features compatible. A future SDK update should remove
the overrides once its own dependency ranges accept the fixed versions, then
repeat the contract and installed-package checks. Do not use
`npm audit fix --force`: its current suggestion downgrades the Steam SDK to 3.x.

Run `python tools/check_distribution.py` before release. It builds temporary
source and wheel archives with synthetic `*.local.json`, local configuration
and audit files placed in examples, fixtures and package-resource directories.
Both archives must exclude those names and contents. Git ignore rules alone do
not keep local data out of Python distributions.

The check also seeds a stale private file in `build/lib` before the direct
wheel build. Normal rebuilds discard only this project's generated package
directory below `build/`. A populated custom build destination or a linked build
directory is rejected; use a fresh destination instead. This prevents an older
build's files from entering the new wheel and its payload hash.

CI retains the three Python 3.12 platform jobs and adds Ubuntu/Python 3.14.
The required check named `offline (macos-latest)` normally uses a hosted Arm
runner. During a capacity incident, a maintainer may set the repository Actions
variable `MACOS_INTEL_RUNNER=true` to run the same tests and wheel installation
on GitHub's macOS 26 Intel runner. The job logs record the platform and CPU.
Removing the variable restores the default for subsequent runs.
Action references are pinned to verified upstream release commits; Dependabot
opens update proposals for actions, Python and npm. Updates still require
review and compatibility checks. No workflow changes repository settings or
automatically merges dependency updates.
