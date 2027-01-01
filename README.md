# steam-library-toolkit

[![CI](https://github.com/lovewtong/steam-library-toolkit/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/lovewtong/steam-library-toolkit/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

> Collect, audit and organize your Steam library with local browsing and collection-plan exports.

**English** | [简体中文](README.zh.md)

Export your Steam library to local files, add store metadata and browse games by genre, mood, developer or publisher. You can adjust classifications per AppID and export a collection plan.

## Table of Contents

- [Security](#security)
- [Background](#background)
- [Install](#install)
- [Usage](#usage)
- [Versions](#versions)
- [Limitations](#limitations)
- [Documentation](#documentation)
- [Maintainers](#maintainers)
- [Contributing](#contributing)
- [License](#license)

## Security

Account settings belong in `config_local.json`; personal corrections belong in `classification_overrides.local.json`. Both are ignored by Git. Keep credentials, cookies and personal library exports out of bug reports.

The browser interface runs on `127.0.0.1`. Local-session authentication uses your existing Steam credentials for the current process; QR authorization is saved in the OS credential store.

## Background

This started with two problems: `classify_games.py` had no entry point, and `GetOwnedGames` missed some games visible in the Steam client. Collection now uses the online client list alongside licenses, the Web API and snapshots. The audit files record which sources succeeded and where each value came from.

## Install

Use Windows with Steam installed and signed in. The project has been tested with Python 3.12/3.14 and Node.js 22. See the download pages for [Python](https://www.python.org/downloads/), [Node.js](https://nodejs.org/en/download) and [Git](https://git-scm.com/downloads).

These PowerShell commands target the v1.5.0 tag. If the tag is not available yet, see the [latest published version](https://github.com/lovewtong/steam-library-toolkit/releases/latest) for installation instructions. If you already have the source, start at the virtual environment step in the project root.

```powershell
git clone --branch v1.5.0 https://github.com/lovewtong/steam-library-toolkit.git
cd steam-library-toolkit
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-tested.txt
.\.venv\Scripts\python.exe -m pip install -e . --no-deps
npm.cmd ci
```

For a wheel installation, download the v1.5.0 wheel and run `python -m pip install ./steam_library_toolkit-1.5.0-py3-none-any.whl`. For client collection, run `steam-library node --install` after installing or upgrading the wheel to refresh the bridge dependencies. [Release downloads](https://github.com/lovewtong/steam-library-toolkit/releases/tag/v1.5.0)

In a source checkout, default configuration, cache and output paths remain at the repository root. An installed wheel uses the current working directory. Set `STEAM_LIBRARY_HOME` before starting a command to choose another data directory; explicit `--input` and `--output` paths retain their usual meaning. See [installed usage](USAGE.md#installed-commands-and-data-directories).

## Usage

Run these commands from the project root, with Steam online and signed in.

### Collect and browse

```powershell
.\.venv\Scripts\python.exe steam_collect.py --local-session --no-store --strict-membership -o outputs/library.json
.\.venv\Scripts\python.exe steam_enrich.py --input outputs/library.json -o outputs/enriched.json
.\.venv\Scripts\python.exe steam_picker.py --serve --input outputs/enriched.json --also-input outputs/library.json
```

The first command collects the library and creates its audit and classification files. The second adds store metadata. A large library can take several minutes on the first pass; later runs reuse the cache. The last command opens the browser interface. Press `Ctrl+C` in the terminal to stop the server.

`--strict-membership` requires a live client list and a checked family source. Use `--no-family` with a separate output for client-only collection. If local authentication fails, use `--login` instead of `--local-session` to sign in with a QR code.

Select `library.json` in the picker and open **库健康与采集历史** to check missing playtime, source failures and past collections. Choose `enriched.json` to browse store metadata. See the [usage guide](USAGE.md) for attempt logs and backups.

### Adjust classifications

Add your rules to `classification_overrides.local.json`, following the [correction guide](docs/guides/CLASSIFICATION_OVERRIDES.md), then rebuild to a new output:

```powershell
.\.venv\Scripts\python.exe steam_reclassify.py --input outputs/enriched.json -o outputs/corrected.json
.\.venv\Scripts\python.exe steam_picker.py --serve --input outputs/corrected.json
```

You can also inspect classifications that need review:

```powershell
.\.venv\Scripts\python.exe steam_review_classification.py --input outputs/corrected.json
```

Once you have saved store descriptions, add `--descriptions` or filter by suggestion and confidence in the local browser. Both use saved store evidence offline. Browsing leaves categories and collections unchanged. [Fill gaps in older runs and review individual games](USAGE.md#preview-gameplay-suggestions).

If Steam lists a shooter under Action, try [reviewing local Steam tags](USAGE.md#review-local-steam-tags). The preview shows the tag positions and flags disagreements with the description.

For a game without an AppID correction, try [description-based classification](USAGE.md#classify-games-from-store-descriptions) in a separate output. The picker shows which phrases and store genres support the result. You can correct one game, preview the change and undo it.

### Export a collection plan

In another terminal, set the SteamID64 of the account you collected:

```powershell
$steamAccount = 'YOUR_STEAMID64'
.\.venv\Scripts\python.exe -B steam_sync_collections.py --input outputs/corrected.json --account $steamAccount --dry-run
.\.venv\Scripts\python.exe -B steam_sync_collections.py --input outputs/corrected.json --account $steamAccount --export-only -o outputs/collections.local.json
```

`--dry-run` previews the plan; `--export-only` saves it as JSON. The tool checks the saved account, library and file hashes before export. It does not write collections to Steam.

Add `--group-by developers publishers` for manufacturer groups, or `--developer "NAME"` / `--publisher "NAME"` to filter by an exact name.

Filter by `--first-seen-year 2026 --first-seen-month 10` and group plans by `first_seen_year` / `first_seen_month`. These dates refer to the first saved observation of a client or family member, not the purchase date. See [time classification](docs/guides/TIME_CLASSIFICATION.md) for history and unknown values.

### Help

Each script supports `--help`. For dependency problems, start with:

```powershell
.\.venv\Scripts\python.exe steam_collect.py --diagnose
```

This check runs offline. See [advanced usage](USAGE.md) for account selection, snapshots, cache settings and troubleshooting. Keep the `.current.json` pointer and its hidden run directory together when backing up results.

## Versions

v1.5.0 adds a library health panel, per-game playtime history and attempt logs. Compare membership and license evidence across collections or fill missing names and types from a local Steam cache. Description-based classification is opt-in. [v1.5.0 notes, upgrade and rollback](docs/releases/V1_5_RELEASE_NOTES.md)

v1.4.0 adds browser classification edits, filters for playtime, ownership, controller and multiplayer support, and a selector for saved libraries. The `history` command backs up and restores verified runs and can prune a backed-up run after a preview. [v1.4.0 notes and upgrade instructions](docs/releases/V1_4_RELEASE_NOTES.md)

The v1.4.0 tag points to `41028e1`. Upgrade and rollback were checked with 829 saved records, and all six public release assets matched the frozen checksums. [Acceptance results](docs/validation/V1_4_RELEASE_ACCEPTANCE.md) · [Download verification](releases/v1.4.0-publication.json)

To roll back to v1.4.0, use the original wheel and your complete pre-upgrade data backup. [v1.4.0 downloads](https://github.com/lovewtong/steam-library-toolkit/releases/tag/v1.4.0)

## Limitations

- Live collection has been tested on Windows with one account. Linux and macOS have automated tests, but live account login still needs testing.
- Steam sources can disagree or omit entries. API and snapshot fallbacks are marked as candidates; missing playtime and metadata stay unknown.
- Classification rules sometimes need manual correction. Developer and publisher names follow the store listing unless you override them.
- Attempt logs cover an output location and may include multiple accounts. Use a separate directory per account. Account switching and expiring access still need testing. The browser's classification labels are currently in Chinese.
- v1.1.0 can miss Steam Families games. v1.2.0 adds a checked family source; see [family collection](docs/guides/STEAM_FAMILIES.md) and the [scenario report](docs/validation/REAL_SCENARIO_VALIDATION.md). This does not guarantee that every family game is collected or playable.
- Plans are export-only. The older Node/LevelDB writers are not part of the supported workflow.
- Exact purchase dates are not available. First-observation dates only describe the saved history available to the tool.

## Documentation

- [Document index](docs/README.md)
- [Advanced usage](USAGE.md) · [进阶用法](USAGE.zh.md)
- [Classification rules](docs/guides/CLASSIFICATION_RULES.md) · [Personal corrections](docs/guides/CLASSIFICATION_OVERRIDES.md) · [Review queue](docs/guides/CLASSIFICATION_REVIEW_QUEUE.md)
- [Run the offline classification benchmark](USAGE.md#check-classification-quality)
- [Metadata enrichment](docs/guides/METADATA_ENRICHMENT.md) · [Developers and publishers](docs/guides/MANUFACTURER_FACETS.md)
- [Collection plans](docs/guides/STEAM_SYNC_README.md) · [Time fields](docs/guides/TIME_FIELD_CONTRACT.md) · [Time classification](docs/guides/TIME_CLASSIFICATION.md)
- [Release notes](RELEASE_NOTES.md) · [Stable scope](docs/releases/STABLE_RELEASE_SCOPE.md)
- Test reports: [performance](docs/validation/R2_PERFORMANCE_BASELINE.md), [Windows workflow](docs/validation/R3_WINDOWS_ACCEPTANCE.md), [bug fixes](docs/validation/AUDIT_REMEDIATION.md)
- [Current account scenarios](docs/validation/REAL_SCENARIO_VALIDATION.md) · [v1.3.0 scope](docs/releases/V1_3_RELEASE_PLAN.md)

The detailed guides and test reports are mostly in Chinese.

## Maintainers

[@lovewtong](https://github.com/lovewtong). Questions and bugs can go in [Issues](https://github.com/lovewtong/steam-library-toolkit/issues).

## Contributing

Please include the command you ran, the expected result and the error message when reporting a bug. Pull requests are welcome. For code changes, run:

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -p "test_*.py"
npm test
npm run audit:dependencies
.\.venv\Scripts\python.exe tools/check_secrets.py
.\.venv\Scripts\python.exe tools/check_docs.py
.\.venv\Scripts\python.exe -m pip install build==1.6.1
.\.venv\Scripts\python.exe tools/check_distribution.py
git diff --check
```

Keep the English and Chinese README and usage guides in sync when changing commands or behavior. See [contribution guidelines](CONTRIBUTING.md) for the review and release workflow and [security reporting](SECURITY.md) for sensitive findings.

Dependency auditing queries public advisory services. See [dependency maintenance](docs/guides/DEPENDENCIES.md) for Python auditing, SDK overrides and compatibility checks. The [December audit](docs/validation/COMPREHENSIVE_AUDIT_20261202.md) covers the fixes included in v1.3.1 and the remaining acceptance work.

The eight Python scripts at the root still work. The package lives in `src/steam_library_toolkit/`, including the browser page, schemas, built-in rules and Node bridge. See `examples/` for sample inputs, `tools/` for development checks and [research/](research/README.md) for offline experiments. Retired utilities live in `legacy/`. See the [repository layout](docs/ARCHITECTURE.md).

## License

[MIT](LICENSE) © 2026 Steam Collections Contributors.
