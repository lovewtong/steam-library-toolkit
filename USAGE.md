# Advanced usage

[English README](README.md) · [简体中文](USAGE.zh.md)

## Run history (v1.4.0)

Use `steam-library history list --input games.json` to see runs. Back up the
current run with `steam-library history backup --input games.json --to backup-01`.
Restore it to a fresh directory with
`steam-library history restore --input backup-01/games.current.json --to recovered`.
Both copies verify the generation's file list and hashes. An interrupted copy
can leave an incomplete directory. Choose another new directory to retry.

After a later collection, preview retirement of the backed-up generation with
`steam-library history prune --input games.json --backup backup-01/games.current.json`.
Add `--apply` to remove that single generation. The command checks the saved
copy, account, active run and references in the other generations of this
library. Keep the backup if other libraries refer to the old run. Backups
contain the selected run and its audit, account and snapshot data.

Run commands from the project root. Examples use the Windows virtual environment created in the README and the current `main` branch. Replace account and machine placeholders before use. Features absent from older releases are marked separately.

### Does a failed collection still describe this library? (development version)

The failure message gives a path like `.games.failed-runs/<attempt-id>/diagnostic.json`.
Replace the example ID below with the 32-character directory name. Use the original
output path. This command reads local files only.

```sh
steam-library history diagnose --input games.json --attempt 0ab1274ed3da4d36a23bac167df10e06
```

Add `--summary` for a Chinese explanation and recovery guidance. This reads the
specified attempt without retrying collection. If another collection is active,
check the current library before acting on the older failure.

The default output is JSON. Check `error_code` and `stage`, then read `relation`.

- `same_baseline` means the account and requested scope matched at failure and the same membership observation is still active. If you edited a category after a family service failure, `run_changed` is `true` and `collected_at` still gives the original collection time. The failure says nothing about games being removed.
- `different_baseline` means another collection is active. The old failure cannot explain the current membership.
- `unknown` means the link could not be established. Check `association` for an authentication failure, an account or scope conflict, or missing evidence.

For a publication failure, check `publication_target` too. `candidates` means a
separate fallback file. Automatic updates require an existing candidate with a
valid manifest and the same nonempty account ID. For anonymous imports, use a
new output path. `--allow-candidates` explicitly permits
candidate data at the requested target and can replace its current library.

New verified collections store `collection_baseline` in the audit. Candidates have no
verified baseline. File dates cannot fill gaps in older libraries. An enriched or
reclassified copy, or a restored edit without the original collection, may carry
only inherited evidence (`inherited`). Diagnostics exclude Steam account IDs and
tokens and stay in the original directory when you back up a single generation.
These checks cover local consistency. Live entitlements require a new collection.

### Compare membership and license evidence (development version)

```sh
steam-library history changes --input games.json --summary
steam-library history changes --input games.json --appid 2183900
steam-library history changes --input games.json --previous backup-01/games.current.json
```

The first command prints a Chinese summary. The default is JSON. An AppID filter
limits the details and keeps library-wide counts. Use `--previous` to select an
earlier library or backup. Automatic comparison needs two published observations
and their saved files. The reader checks recorded hashes locally and never picks
a directory by its modification time.

- `added` and `absent` compare all AppIDs before considering type. Absence alone cannot establish a refund, removal or loss of rights.
- `shared_to_account` and `account_to_shared` require a reliable license channel in common. A family can have both personal and shared copies. An account license may be free or temporary.
- `ownership_unknown`, `ownership_conflict` and `ownership_incomparable` flag missing, contradictory or disjoint evidence. Client visibility alone cannot establish ownership. Type coverage changes use `app_type_resolved` and `app_type_unavailable`.
- `evidence_coverage` counts retained apps gaining or losing evidence from each license channel. It separates previously unknown ownership that is now supported, newly unknown ownership and unknowns in both observations. Conflicts and disjoint channels stay separate. These counts remain library-wide with `--appid`.
- `saved_fields` separately compares saved metadata and classifications for retained apps. With `--previous`, two runs from one collection can show local changes while membership counts remain `null`. Event counts can overlap.

Check `state` first. An unverified account, scope, chronology or original file
produces `unavailable` with a reason and `counts: null`. Browser edits and undo
retain the original observation. Enrichment, reclassification and failed attempts
do not establish a new one. Single-generation backups omit older files, so use two
independent original collection backups if needed. After a failed collection,
the comparison still describes published observations. Use `history diagnose`
to check that failure.

### Check your library in the browser (development version)

```sh
steam-library picker --serve --input games.json
```

The picker shows the last verified collection and any local correction in local time.
Expand the source list to see status and record counts. Sources can overlap.
A failure notice requires a matching collection, account and scope. If diagnostics
are missing or ambiguous, no notice appears.

For example, if the license service becomes available again, every app may gain
evidence even when the list stays the same. Check the source notes and confirmed
transitions first. An app with newly confirmed ownership still needs review for
the comparison because its previous ownership was unknown. The picker also warns
when the current license list is incomplete.

Click a count, search by title or AppID and expand a row to compare observations.
An unchanged total can hide replacements. The headline counts each app once across
membership, license transitions and type changes. Evidence updates and licenses
needing review have separate, potentially overlapping counts. The game filter uses
the current type, falling back to the previous type for absent apps. The game list
below has its own filters.

The same original collections as above are required. Invalid history leaves the
current list available. A pointer to a different library blocks viewing and editing.
Keep the original file names and adjacent run directory together. To switch libraries,
pass `--also-input other.json` at startup.

## Installed commands and data directories

The eight root scripts still work from a checkout. After `python -m pip install .`, the same handlers are available through `steam-library`:

| Old command | Installed command |
| --- | --- |
| `steam_collect.py` | `steam-library collect` |
| `steam_enrich.py` | `steam-library enrich` |
| `steam_reclassify.py` | `steam-library reclassify` |
| `steam_review_classification.py` | `steam-library review` |
| `steam_sync_collections.py` | `steam-library plan` |
| `steam_picker.py` | `steam-library picker` |
| `classify_games.py` | `steam-library classify` |
| `classify_steam_games.py` | `steam-library classify-five` |

Development builds also provide `steam-library-history` with the same arguments as `steam-library history`. Use `steam-library picker --input games.json --export-collections --guide-output guides/games.md` to choose a Markdown guide path. The default is still `steam_collections_guide.md`. Exporting the guide leaves Steam collections unchanged.

Each also has a direct executable, such as `steam-library-collect` or `steam-library-classify-five`. `python -m steam_library_toolkit collect --help` works with the selected Python environment. The argument names remain the same.

Source commands default to the checkout root for configuration, personal corrections, cache and output. Wheel commands default to the working directory; they do not store data beside the installed code. Set `STEAM_LIBRARY_HOME` before launching a command to choose another directory. Explicit relative input/output paths remain relative to the working directory.

```powershell
# Use executables from the environment where the package was installed.
$env:STEAM_LIBRARY_HOME = 'C:\SteamLibraryData'
New-Item -ItemType Directory -Force $env:STEAM_LIBRARY_HOME
Set-Location $env:STEAM_LIBRARY_HOME
steam-library node --install
steam-library collect --local-session --no-store --strict-membership -o library.json
steam-library picker --serve --input library.json
```

In a checkout, `npm ci` remains the normal Node setup. For an installed package, `steam-library node --install` uses the bundled lockfile and installs dependencies into `<data directory>/.steam_node`. Set `STEAM_LIBRARY_NODE_HOME` to choose a separate Node directory; existing unmanaged directories are rejected. Installation needs network access and does not authenticate to Steam. For a nonstandard existing dependency location, `NODE_PATH` is also supported. Python API-only, snapshot and saved-library workflows do not need the client bridge.

Since v1.3.1 the toolkit installs managed runtime updates in a temporary sibling directory and checks that the modules load before switching. A failed install keeps the existing runtime. Successful updates retain the previous directory at the printed `.runtime-backup-*` path; nothing removes these backups automatically. Source-checkout `npm ci` still replaces dependencies in place.

Stop collection before updating or restoring a runtime. Caught errors and Ctrl+C restore the previous directory if the switch fails; a power loss or forced process termination between directory renames may still need manual recovery. If the active directory is missing, inspect the retained backup's marker and package files, then rename that backup to the original runtime path. If both directories exist, preserve both and verify which one to use before moving anything. This procedure restores Node dependencies only; library runs and credentials are separate.

Built-in rules, schemas, HTML and bridge modules are package resources. Keep personal rules in the data directory; do not edit installed resources. Wheels exclude account files, cache, run outputs and `node_modules`. The old internal root modules are no longer public import paths; use `steam_library_toolkit` modules for Python integration. The eight supported old CLI entry files are retained.

Run `producer` evidence includes the package version and a verified installed build ID. Source runs retain checkout Git information; installed runs keep Git fields unknown and check their code/resource payload. Older wheels may have no build ID. See [build provenance](docs/guides/BUILD_PROVENANCE.md) for statuses and [v1.3.0 scope and acceptance](docs/releases/V1_3_RELEASE_PLAN.md) for the published release record.

## Accounts and sources

```powershell
# Reuse local Windows credentials for this process; do not save them.
.\.venv\Scripts\python.exe steam_collect.py --local-session --no-store --account YOUR_STEAMID64 -o outputs/library.json
# Alternatively, scan with the Steam mobile app and save authorization in the OS keyring.
.\.venv\Scripts\python.exe steam_collect.py --login --no-store -o outputs/library.json
# Reuse previously saved QR authorization.
.\.venv\Scripts\python.exe steam_collect.py --no-store -o outputs/library.json
```

`config_local.json` is optional for client authentication. For API-only use, copy `examples/config_local.example.json` to your data directory as `config_local.json` and configure your API key and SteamID64 locally. API-only results are candidates, not a verified current client library. `--account` overrides the configured account; mismatched source accounts are rejected. Use separate output directories for different accounts.

`--machine MACHINE_NAME` selects an online client explicitly. The default targets this machine, not an arbitrary other device. A signed-in desktop does not eliminate the helper's own server connection and authentication step.

| Option | Behavior |
| --- | --- |
| `--strict-membership` | Require verified client and enabled family sources; allow auxiliary-source degradation |
| `--strict` | Require the current client and all enabled collection sources, including licenses and playtime |
| `--require-source web_api` | Also require the named auxiliary source; repeatable |
| `--pics-timeout 30` | Wait up to 30 seconds for licenses after client authentication. Accepts 1–110 seconds. Other sources have separate timers. |
| `--source client` | Select client collection |
| `--source api` | Select API-only collection, producing candidate membership |
| `--owned-only` | Apply traditional API filters; not a completeness guarantee |
| `--no-store` | Skip store metadata requests |
| `--no-family` | Explicitly limit collection to client membership; use a separate output |

On `main`, client collection also checks the family source and adds eligible games. Family failure blocks publication; a confirmed non-member is a successful empty source. `--require-source family_library` is available. See [family collection](docs/guides/STEAM_FAMILIES.md). Strict membership policies do not require optional metadata or playtime providers to succeed. `--strict` failures leave the previous current pointer intact.

### Waiting for licenses

As soon as the web session is ready, the client, family and Web API checks run alongside the license cache (PICS) and playtime requests. PICS can supply ownership and app type evidence. By default the helper samples the license list and cache 30 seconds after authentication and every 15 seconds thereafter. If membership checks have succeeded and two consecutive samples show no visible progress, the helper can stop waiting as early as 45 seconds. The upper limit is 110 seconds. A server request may still be in flight when the local cache stops changing.

- For a verified member list, use `--strict-membership`. A license timeout marks the collection as degraded and excludes unverified licenses from ownership decisions.
- To require licenses, add `--require-source licenses`. This option, `--strict` and `--allow-candidate-membership` all keep the full 110-second limit and disable early stopping. Candidate union alone does not require licenses to succeed.
- An explicit `--pics-timeout` overrides the wait policy for PICS only, even in strict mode. When licenses are required, a timeout still preserves the previous library.

The bridge checks package evidence separately from application details. With `steam-user` 5.3.0, a PICS reply can contain an AppID with no payload. The bridge skips the empty payload and keeps verified packages. The audit field `sources.licenses.completeness.missing_appinfo` counts licensed apps without common PICS metadata, including apps with no returned details. It does not identify why the data was missing. It can include DLC and other apps outside the library. Client and family records can still supply names and types. Requiring licenses does not require complete application metadata.

The audit records durations in milliseconds under `client_timing`. Check `cm_ms` for connection time and `authenticated_ms` for total time after authentication. Web session, web requests, playtime and PICS durations can overlap. Do not add them. `PICS_LIST_TIMEOUT` means the license list did not arrive in time. `PICS_CACHE_TIMEOUT` means the list arrived but the cache was not ready. The presence of `pics_idle_cutoff_ms` indicates an early stop based on sampled progress. If strict collection fails, the local diagnostic retains source error codes and available timings.

## Where missing names and types come from

Use the same output path for successive collections. This example reads the local Steam cache on Windows and shows the latest five published observations.

```powershell
$cache = Join-Path (Get-ItemProperty 'HKCU:\Software\Valve\Steam').SteamPath 'appcache\appinfo'
steam-library collect --local-session --no-store --strict-membership --appinfo "$cache" -o games.json
steam-library history quality --input games.json --limit 5 --summary
```

- `collect --appinfo` accepts the [v42 shard directory](https://github.com/xPaw/SteamAppInfo#shard-files-version-42) or the older `appcache/appinfo.vdf` file (v41). Omit it to skip the cache. Only verified members with missing fields are looked up. A valid record must match its AppID and binary digest, with an entry timestamp in the past 30 days. This local freshness policy uses the entry time, independent of file modification time. Missing, stale or invalid records leave gaps open. The collector never changes existing names, types, membership, ownership or the exported client snapshot with this cache. Check `provenance` and `evidence.local_appinfo` for the fields used and the cache timestamp. The separate tag preview still requires a v41 file.
- For the original collection, `source_quality.pics.details` groups all unique licensed apps by final cache state. A later valid record wins over an earlier empty reply. Empty-body hints describe observed flags only. The collector skips changelist polling and does not follow host hints or retry the full library. `retained_apps` counts the overlap with the output. Within that group, `missing_types` counts raw gaps and `resolved_types` counts those supplied elsewhere. Check `types_from` for the breakdown. The same fields exist for names. `source_quality.types` and `source_quality.names` cover the whole output, including `unresolved` when present.
- `history quality` follows verified, same-account and same-scope references, newest first. It excludes failed attempts and avoids counting browser edits twice. The result cannot measure the success rate of all attempts. Omit `--summary` for JSON. Missing measurements are `null`. The default limit is 5, the maximum is 20, and the file budget is 256 MiB. A broken older link truncates the report. A changed pointer or unverifiable current observation yields no samples.

### Missing playtime and collection stability

```sh
steam-library history stability --input games.json --limit 10 --summary
steam-library history stability --input games.json --appid 123 --summary
```

Only an explicit zero means zero minutes. A license or shared copy says nothing about personal playtime. A complete response may omit the app or its total. A disabled or unavailable source leaves the lookup incomplete. The picker explains these cases, and the audit records the two personal sources separately. If they disagree, the Web API value takes precedence and both observations are preserved. Historical values stay historical.

The first command follows the same verified chain and limits as `history quality`. It counts UTC dates, published runs, and local failures linked to the exact collection and time window. Missing, malformed or excessive diagnostics (over 256 directory entries) limit the result. A normal publication following the latest matched failure shows recovery of the collection process. It cannot establish an overall success rate or recovery of a particular field.

The second command adds one application's observations. Omit `--summary` for JSON. Comparisons count apps that appear or disappear separately from lost or restored minutes. An absent app does not prove a revoked license. Conflicts, historical values and inconsistent evidence do not enter numeric changes. No old value is copied into a later run. Both commands are read-only. They do not schedule future collections.

### Did the collector finish?

```sh
steam-library history attempts --input games.json --days 7 --summary
steam-library history attempts --input games.json --days 30 --limit 20
```

Use `attempts` even if the first login failed and the library does not exist yet. It reads records for the requested **output path**, which may be shared by more than one account. Use a separate output for each account. The JSON includes a random run ID to use with `history diagnose --attempt` if a failure diagnostic was saved. An attempt ID alone does not associate an unauthenticated failure with a library.

Once CLI preflight and run initialization succeed, collection writes a small file in `.games.attempts/` before acquiring the output lock. It replaces that file when the command finishes. The record contains timing, requested scope, stage, source states, publication target, outcome and a fixed error code. It omits credentials, account IDs, game lists, paths and raw exception text. An unfinished record can indicate a running process, an abrupt exit or an unsuccessful final write. The current pointer remains authoritative if an interruption occurs after publication.

The report counts all readable attempts started in the rolling window (1–365 days, default 30). `--limit` controls only the recent examples (1–100, default 10). For each client scope, the numerator counts normal and degraded current-library publications. The denominator also includes failures and candidate fallbacks. Cancellations, lock conflicts and standalone candidate imports are separate. The report withholds rates for invalid or unfinished records and refuses to sample a directory with over 4,096 entries. This is a local activity log. Missing or deleted logs, older releases and preflight errors cannot be reconstructed. Backing up a generation does not copy these logs.

For account-verified changes use `history stability`. Check the alerts for source changes, missing members, lost observations or decreasing minutes. With `--appid`, a missing current total can show an earlier unconflicted personal observation separately. The search stops at absent members, inconsistent evidence and the verified history boundary. It never changes the current total.

### Inspect collection history in the picker

Run `steam-library picker --serve --input games.json` and open **库健康与采集历史**. Select the original collection or a browser correction that still references it. Candidate, enriched, reclassified and older unverified libraries have no health panel. Opening the game list does not trigger a history scan.

- **当前库历史** shows up to 5, 10 or 20 verified collections for one account and membership scope. Degraded publications have incomplete sources. Partial diagnostics can show verified failures but cannot establish the latest recovery. Timestamps use local time. Coverage counts distinct UTC dates with observations. A few dates do not demonstrate a month of reliability.
- **时长记录** opens a game’s personal observations from its card or the dropdown. When the current value is unknown, an earlier verified value appears separately with its source and timestamp. Library coverage counts all applications with current values, including explicit zeroes, divided by all applications. Source conflicts are flagged. Missing license details can concern applications outside this library.
- **采集尝试** covers a single output location over the last 7 or 30 days. Rates use the full window and the list shows up to 12 recent entries. Use the CLI above if a first attempt failed before a library existed. Keep separate outputs for different accounts.

### Back up and restore attempt logs

These commands handle the local attempt log only. Preview the copy, create it, verify it, then restore to a **new** directory. Both writing commands require the full `--apply` flag.

Create the local `outputs` directory first or use an existing location outside the repository. Logs contain activity times. Keep them private.

```sh
steam-library history archive-attempts --input games.json --to outputs/attempts.jsonl
steam-library history archive-attempts --input games.json --to outputs/attempts.jsonl --apply
steam-library history verify-attempts --input outputs/attempts.jsonl --days 30 --summary
steam-library history restore-attempts --input outputs/attempts.jsonl --to outputs/recovered-logs
steam-library history restore-attempts --input outputs/attempts.jsonl --to outputs/recovered-logs --apply
```

The backup checks the source twice and accepts 1–8,192 finished attempts. Investigate incomplete, invalid or changing records before retrying. Verification checks the entire file’s format, count and SHA-256 before filtering by time. The embedded checksum checks consistency but cannot authenticate the author.

After recovery, query `steam-library history attempts --input outputs/recovered-logs/games.json --summary`. The path locates the restored log. Recovery does not create a library, merge records or remove originals. Above 4,096 entries the picker and regular directory query still stop counting. Use `verify-attempts` to query the backup directly. Use existing parents, resolved paths and new names outside reserved outputs. Avoid symlinks and junctions, including linked temporary directories on macOS. Non-Windows destinations need hard-link support.

## Candidate data and completeness

`GetClientAppList` is checked for response shape, account, machine session and two matching AppID sets. It has no protocol completion marker that proves semantic completeness. An unexplained removal above 20% of the previous same-account client or client-and-family library blocks publication; only adjust `--max-unexplained-removal-ratio` after checking the change.

When the live client is unavailable, account-matched snapshots or the Web API can supply historical/candidate records. These normally go to a separate `.candidates.json` target and pointer. `--allow-candidates` permits candidate publication at the requested path; `--allow-candidate-membership` separately enables the experimental license-based candidate union. Neither proves current ownership.

## Snapshots

```powershell
.\.venv\Scripts\python.exe steam_collect.py --local-session --no-store --snapshot-out outputs/library.snapshot.json -o outputs/library.json
# Offline import; no credentials or network are used with these flags.
.\.venv\Scripts\python.exe steam_collect.py --apps-file outputs/library.snapshot.json --no-api --no-store -o outputs/imported.json
```

Snapshots preserve account, observation time, completeness evidence, record count and checksum. Legacy `AppID name` text imports cannot establish identity or age. A snapshot's freshness describes its age, not whether ownership has expired.

## Enrichment and caching

```powershell
.\.venv\Scripts\python.exe steam_enrich.py --input outputs/library.json -o outputs/enriched.json --workers 2
.\.venv\Scripts\python.exe steam_enrich.py --input outputs/library.json -o outputs/sample.json --appid 550 --appid 730
.\.venv\Scripts\python.exe steam_enrich.py --input outputs/enriched.json -o outputs/refreshed.json --refresh-metadata --cache-dir outputs/store-cache
```

Inputs must have a valid run pointer and trusted client membership. Outputs must be separate. `--appid` limits requests, not output membership. Enrichment preserves membership, application type, time evidence and the original collection time; it does not revalidate ownership.

Workers range from 1 to 4 and share a request-start interval and cooldown. Missing or invalid metadata retains prior values; an explicit empty array can replace a prior array. A successful request does not imply complete fields. `metadata.state=partial` reports incomplete request coverage without deleting games.

Successful responses are cached for seven days, `not_found` for six hours and transient failures for shorter periods. A not-found response does not prove permanent delisting. This checkout uses cache v7. See [metadata semantics](docs/guides/METADATA_ENRICHMENT.md).

### Preview gameplay suggestions

These options require a source checkout newer than v1.4.0. New store requests capture short and long description signals in the same response. Use the second command on its own if your run already has those signals.

```powershell
.\.venv\Scripts\python.exe steam_enrich.py --input outputs/enriched.json --descriptions-only -o outputs/described.json
.\.venv\Scripts\python.exe steam_review_classification.py --input outputs/described.json --descriptions -o outputs/suggestions.local.json
```

The first command contacts the public store for games missing usable cache entries. Repeat `--appid` to limit the batch. For an older classification engine, rebuild to a separate output with `steam_reclassify.py` first. Backfill verifies the saved classification and keeps all other metadata frozen. Description-only requests write to a separate cache directory.

The second command reads only the saved run. It shows suggested changes in the terminal and exports the full review queue to a new file. Use `--descriptions short` to ignore the long description. Multiple candidate categories, stale observations and reviewed primary categories do not trigger suggestions. Confidence labels describe the evidence source, not calibrated probabilities. No suggestions are applied. Keep your cache and reports private.

Run `python steam_picker.py --serve --input outputs/described.json`. Choose **玩法建议 → 建议改类** and a confidence level (**置信度**) to compare categories, see matching phrases and open the relevant Steam store page. The browser uses the same offline queue as `--descriptions full`. Runs without saved description evidence hide these filters.

Append `--edit-classification` to the browser command to review a game. **采纳建议** (adopt) and **保留原类** (keep) preselect the suggested or current table category. Enter your reason, check any extra fields and preview both views. Confirming creates a new run and marks the primary category as reviewed in either case. Close the dialog to leave an uncertain game in the queue. The undo control stays above the results even if the filters hide the game.

Each description suggestion lists the fields that support it. High confidence requires an explicit phrase in each description and a matching genre or title. A pair of gameplay actions can support a suggestion. In this mode, titles, genres and tags alone cannot generate one.

If the command reports an older evidence version, use that run as the input to the first command and choose a fresh output path. Then review the new run. Valid cached descriptions can be reused. The phrases saved in an old audit lack the context needed to evaluate the new rules.

### Review local Steam tags

In a source checkout, pass the path to the Steam client's `appcache/appinfo.vdf` file. Choose either command below. The first exports the queue to a new file and the second opens the local picker. Both require a verified library. A run without descriptions can still use tags.

```powershell
$cache = Join-Path (Get-ItemProperty 'HKCU:\Software\Valve\Steam').SteamPath 'appcache\appinfo.vdf'
.\.venv\Scripts\python.exe steam_review_classification.py --input outputs/enriched.json --appinfo "$cache" -o outputs/tags.local.json
.\.venv\Scripts\python.exe steam_picker.py --serve --input outputs/enriched.json --appinfo "$cache"
```

Only public-universe v41 caches are supported. The preview checks the first five tag positions alongside the full description. A tag alone gives a low-confidence suggestion. Missing, invalid or older-than-90-day records leave the description as the only evidence. Age refers to the cached app record. The browser reads the current cache on reload. Keep the JSON export for an exact replay.

`tag-preview-v2` can keep an existing description suggestion when the tags describe two parts of the same game. For example, if both the summary and a tag say “puzzle platformer”, a Platformer tag alone no longer cancels the puzzle suggestion. An additional FPS tag still leaves it open for review. Check the explanation and both sources before accepting a suggestion.

This option doesn't contact Steam, add games or change automatic classification. Add `--edit-classification` to the picker command to preview, confirm or undo a manual correction. Keep the cache and review files private. Run `python tools/benchmark_store_tags.py` for an offline comparison on [public examples and known errors](docs/validation/CLASSIFICATION_P3_8_2_20261212.md).

### Classify games from store descriptions

Use a source checkout with `description-v3`. Start with the described run above, or a new collection with store metadata. A run with only a membership list needs ordinary enrichment first. Description-only enrichment never fills in missing store genres.

```powershell
.\.venv\Scripts\python.exe steam_reclassify.py --input outputs/described.json --use-descriptions -o outputs/inferred.json
.\.venv\Scripts\python.exe steam_picker.py --serve --edit-classification --input outputs/inferred.json
```

This offline rebuild uses the corrections saved with the source. To pick up a new local rule file, run an ordinary rebuild first. Without the switch, rebuilding uses the usual genre and name rules. The inferred run also keeps its policy during browser edits and metadata enrichment. Refresh descriptions on the original library first and rebuild from it if a description-only refresh would change the frozen evidence.

Only a high-confidence suggestion backed by a verified store genre can change a primary category. Conflicting, stale, truncated or weak evidence cannot trigger this change. Existing primary corrections and known-title matches are protected. The review queue includes inferred results. In the picker, expand **分类依据** for the evidence. Use **校正分类** to preview and save a correction by AppID, or undo the last edit. Each confirmation creates a new local run.

Choose **玩法建议 → 已按描述改类** to see only applied changes and their evidence. The picker displays **射击** for the old **射击 (FPS/TPS)** value. A camera view requires an explicit shooter phrase. Saved values, filter keys and collection group names retain the old spelling. A category change can move a game between groups. Check the exported plan before using it. This command never writes to Steam.

## Check classification quality

For optional tag, calibration, action and relation studies, see [classification experiments](docs/research/README.md).

From a source checkout, run the fixed 40-game synthetic benchmark without Steam or a personal library.

```powershell
.\.venv\Scripts\python.exe -B tools/benchmark_unseen.py
```

The command prints UTF-8 JSON. Compare `table` (saved categories), `candidate` (accept every suggestion) and `applied` (actual opt-in decisions). Look at `changes.scored` before reading `changes.precision`. A zero denominator produces `null`. Each row of `confusion` is a reference category, each column a prediction. Macro F1 averages the categories present in the reference labels.

For two versions of the same review queue, add `--metrics` to `tools/evaluate_description_preview.py`. It also reports the previous version as `baseline`. Supply `--applied` only for a separate opt-in rebuild of the candidate. Keep the exports, sample and reviewer labels private. See the [paired example and limitations](docs/validation/CLASSIFICATION_P3_8_1_20261212.md).

## Files and backups

For `-o outputs/library.json`:

```text
outputs/
├── library.json                  # Compatibility export
├── library.audit.json            # Compatibility audit export
├── library.current.json          # Pointer and hashes for the committed run
└── .library.runs/
    └── <run_id>/                 # Library, audit, classifications and reports
```

The pointer changes only after the complete run is validated and durable. Readers verify hashes and load artifacts from the same run. Preserve the pointer **and its referenced hidden run directory** when backing up; the flat JSON alone is not a verified run. Do not edit files inside an existing run.

Runs include `steam_library.audit.json`, `classified.json`, `classified.csv`, `classified.md`, `steam_library_classified.json`, applied correction rules, summaries and available snapshots/probe reports. Failure diagnostics for this example use a separate `outputs/.library.failed-runs/` directory. Lock files may remain after exit; operating-system locks release when the process ends. Old runs are not automatically removed.

## Classification and browsing

```powershell
.\.venv\Scripts\python.exe classify_games.py -i outputs/enriched.json
.\.venv\Scripts\python.exe classify_steam_games.py -i outputs/enriched.json
.\.venv\Scripts\python.exe classify_games.py -i outputs/enriched.json --include-type game,demo
.\.venv\Scripts\python.exe steam_picker.py --input outputs/enriched.json --name BioShock --list
.\.venv\Scripts\python.exe steam_picker.py --serve --input outputs/enriched.json --port 8765 --no-browser
```

The classifiers select explicit `game` types by default. `--include-type all` includes other and unknown types; candidate inputs require `--allow-candidates`. Standalone classifiers write flat exports; they do not replace a verified run's frozen classifications. Use `steam_reclassify.py` to apply corrections to a new verified run.

The picker uses Chinese classification labels in both documentation modes. Refresh the browser after publishing a new run. `--open INDEX` launches a game in Steam; it is not a preview operation.

The v1.4.0 picker can filter by observed playtime, controller support, multiplayer support and ownership. Historical, unverified and unknown times have their own choices. Add one or more `--also-input other/library.json` arguments to switch between the specified libraries. The selector shows the masked account and run ID for each input.

To edit a saved run, start `steam-library picker --serve --input outputs/corrected.json --edit-classification`. Choose **校正分类**, select a category, enter the evidence and preview the changes in both classifiers. Confirmation publishes a new generation at the selected input. **撤回上次校正** previews and reverses the most recent browser edit while that generation is current. The browser keeps old generations. Corrections follow the verified source through enrichment and reclassification, and carry forward when collecting the same account at the same output. They also apply if a temporarily absent game returns. Other accounts and independent library targets keep their own rules. Controller and multiplayer values require an observation bound to the game’s AppID. [Correction examples](docs/guides/CLASSIFICATION_OVERRIDES.md)

When you refresh an existing output from the same source with `enrich` or `reclassify`, the rules from the last refresh serve as a baseline. Edits to different games carry forward from both libraries. If both copies changed the same game differently, or the available history cannot establish which rule to keep, the command reports the affected AppIDs and keeps the current output. Compare the rules for those games, or choose a new output path to see the source results separately. Restoring an older copy of the source to its original path makes its restored rules the input to the next refresh.

The review queue is available on main and in v1.1.0 or later, not v1.0.0:

```powershell
.\.venv\Scripts\python.exe steam_review_classification.py --input outputs/enriched.json
```

Developer/publisher filters, first-observation dates and family collection are available in v1.2.0 and on `main`, but are not included in v1.0.0 or v1.1.0. The package-installation commands above require v1.3.0 or later. Use the root scripts with v1.2.0. See [manufacturer usage](docs/guides/MANUFACTURER_FACETS.md) and [time classification](docs/guides/TIME_CLASSIFICATION.md). Use the README's commands to preview and export plans; do not pass them to legacy Node writers.

## Evidence and troubleshooting

Types use client, PICS, store/cache and historical evidence, leaving unresolved types unknown. Playtime retains per-field provenance and conflicts; unknown, known zero and historical values are distinct. Client-list stability cannot resolve all missing playtime or prove a complete library.

| Symptom | What to check |
| --- | --- |
| `PYTHON_DEPENDENCY_MISSING` | Install requirements using the same virtual-environment Python that runs the scripts |
| `CLIENT_AUTH_UNAVAILABLE` | A desktop login alone may lack usable cached credentials; check the selected account or use `--login` |
| `CM_CONNECT_TIMEOUT` / `WEB_SESSION_TIMEOUT` | Inspect the reported stage and existing network/proxy configuration; these are different failure stages |
| `OUTPUT_BUSY` | Another process holds the output lock; do not remove files to bypass it |
| Candidate data rejected by the picker | Obtain a verified client run, or explicitly opt into candidate browsing |
| Unknown metadata or `partial` enrichment | Read per-app field states and source errors; missing does not mean unsupported |
| Old data still displayed | Check `--input`, the selected current pointer and browser refresh; flat exports do not replace verified generations |
| Family-shared games missing | v1.1.0 lacks the family source. v1.2.0 and `main` check and merge eligible family games; endpoint success still does not prove full coverage. See [family collection](docs/guides/STEAM_FAMILIES.md) |

`--diagnose` is a credential-free, offline first check. Configured HTTP(S) proxies are used without printing their addresses or passwords. Do not share raw authentication or proxy diagnostics containing secrets. See [audit fixes](docs/validation/AUDIT_REMEDIATION.md), [time semantics](docs/guides/TIME_FIELD_CONTRACT.md) and [release migration](RELEASE_NOTES.md) for details.
