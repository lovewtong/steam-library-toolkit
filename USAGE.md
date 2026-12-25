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
| `--strict` | Require the current client and all enabled membership providers to succeed |
| `--require-source web_api` | Also require the named auxiliary source; repeatable |
| `--source client` | Select client collection |
| `--source api` | Select API-only collection, producing candidate membership |
| `--owned-only` | Apply traditional API filters; not a completeness guarantee |
| `--no-store` | Skip store metadata requests |
| `--no-family` | Explicitly limit collection to client membership; use a separate output |

On `main`, client collection also checks the family source and adds eligible games. Family failure blocks publication; a confirmed non-member is a successful empty source. `--require-source family_library` is available. See [family collection](docs/guides/STEAM_FAMILIES.md). Strict membership policies do not require optional metadata or playtime providers to succeed. `--strict` failures leave the previous current pointer intact.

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

To compare the first three and first five Steam tag positions on a separate [96-game public sample](docs/validation/CLASSIFICATION_P3_8_3_20261212.md), run `python tools/benchmark_tag_holdout.py --summary`. The command uses frozen inputs. Drop `--summary` for confusion matrices and class-level results. The reference labels come from two AI reviews.

Run `python tools/benchmark_fusion.py --summary` to compare v1, v2 and descriptions alone. The [paired evaluation](docs/validation/CLASSIFICATION_P3_8_4_20261212.md) reports the original development set, a new general sample and a mixed-genre sample separately.

Run `python tools/benchmark_calibration.py --summary` to reproduce the [offline calibration experiment](docs/validation/CLASSIFICATION_P3_8_5_20261212.md). Replace `--summary` with `--explain 383270` to inspect tag positions, description hits, score contributions and decisions at each threshold. The experiment uses only frozen public examples. It never opens your library or changes the classifier.

Run `python tools/benchmark_core.py --summary` for the [primary gameplay comparison](docs/validation/CLASSIFICATION_P3_8_6_20261212.md). Use `--explain 600990` to inspect which tags, description hits and player actions support a suggestion. Omit the arguments for individual misses. A match to a secondary activity still counts as an incorrect primary label.

Run `python tools/benchmark_roles.py --summary` for the [gameplay role study](docs/validation/CLASSIFICATION_P3_8_7_20261213.md). Use `--explain 2073790` to see how an escape objective affects a puzzle suggestion. Run without options to list changed decisions and all scored misses. The experiment leaves your library and the default rules untouched.

Run `python tools/benchmark_actions.py --summary` for the [English and Chinese action study](docs/validation/CLASSIFICATION_P3_8_8_20261213.md). Use `--explain 1859280` to see the two language fields separately. Run `python tools/compare_action_locales.py` to see how changing the reference language affects scores on the same games. Both tools use frozen public examples and leave your library unchanged.

Run `python tools/benchmark_ablation.py --summary` to see [which evidence changed the suggested category](docs/validation/CLASSIFICATION_P3_8_9_20261213.md) on 108 new games. Use `--explain 1073870` to inspect tag order or `--locales` to compare English and Chinese ratings on the same games. These experiments run offline and leave the default classifier unchanged.

Run `python tools/benchmark_puzzle.py --summary` to compare [specific puzzle objectives and tag majorities](docs/validation/CLASSIFICATION_P3_8_10_20261213.md) on separate samples. Try `--explain 2653790` to see why spotting anomalies can outweigh a walking simulator tag line. Use `--locales` to compare the same decisions against both sets of ratings. This offline tool does not edit your library.

Run `python tools/benchmark_overlap.py --summary` for the [tag overlap and secondary category study](docs/validation/CLASSIFICATION_P3_8_11_20261213.md). Use `--explain 3044100` to trace related tags or `--locales` to compare primary ratings on the same games. Run `python tools/overlap_language.py` to flag descriptions for review. All commands run offline and leave your library unchanged.

To see why an earlier rule settled on a primary category, run `python tools/benchmark_activity.py --explain 4996440`. Use `--early` to list all early decisions without reference labels. The [activity study](docs/validation/CLASSIFICATION_P3_8_12_20261213.md) explains the separate development and exploratory results shown by `--summary`. This offline experiment leaves your classifications unchanged.

Run `python tools/benchmark_rpg_pairs.py --summary` from the checkout to compare games where RPG tags overlap with action or shooter tags. Replace `--summary` with `--explain 4089110` to trace one decision or `--review` to list unresolved games. Add `--as-frozen` to replay the results before the ARPG spelling fix. The [offline comparison](docs/validation/CLASSIFICATION_P3_8_13_20261215.md) reads only the bundled samples.

To trace how the experiment treats character growth and player choices, run `python tools/benchmark_player_tasks.py --explain 3936450`. Use `--summary` for results by sample or `--review` for the unresolved games without reference labels. The [player task study](docs/validation/CLASSIFICATION_P3_8_14_20261215.md) covers the 17 disagreements in the new sample. These commands run offline and leave your library unchanged.

For a fixed public sample, run `python tools/benchmark_priority.py --table-review strict` to see which table entries to check first. Use `--explain 492860` for the signals behind one ranking or `--input examples/id2-priority.json` to try the text rules offline. The [priority study](docs/validation/CLASSIFICATION_ID2_PRIORITY_20261217.md) explains the samples and limits. These commands leave your library and overrides untouched.

Run `python tools/benchmark_rpg_guard.py --review second` to inspect disagreements on a second public sample. Try `--input examples/id2-rpg-guard.json` to see why automatic combat matters. The [RPG study](docs/validation/CLASSIFICATION_ID2_RPG_GUARD_20261219.md) compares missed corrections with changes to RPGs that already matched the assessment. The tool is read-only.

Use `python tools/benchmark_multi.py --third combined` to find public examples where a third class changes the winner. Try `--input examples/id2-multi.json` for a lightweight offline run. The [multi-candidate study](docs/validation/CLASSIFICATION_ID2_MULTI.md) measures coverage, corrections, regressions and deferrals separately. No classifications are written.

Run `python tools/benchmark_risk.py --summary` to compare the cost of missed corrections and wrong changes. Use `--review combined` to check third candidates first, or `--input examples/id2-risk.json` for a local example. The [calibration study](docs/validation/CLASSIFICATION_ID2_RISK.md) covers assumptions and limits. All results are read-only.

Run `python tools/benchmark_general.py --summary` for the eight-class comparison. Use `--review reverse` to inspect possible missed RPGs, or `--stress` for simulated starting classes. The [eight-class study](docs/validation/CLASSIFICATION_ID2_GENERAL.md) explains the separate baselines. These commands only replay public samples.

Run `python tools/benchmark_bilingual.py --summary` to compare English and Simplified Chinese descriptions for the same games. Use `--review reverse` to see possible missed RPGs in vote order. The [paired comparison](docs/validation/CLASSIFICATION_ID2_BILINGUAL.md) covers offline replay, optional local models and observed errors.

Use `python tools/benchmark_gameplay.py --validation --summary` for the new gameplay sample. `--review unconfirmed` lists simulated changes without matching action cues. The [gameplay study](docs/validation/CLASSIFICATION_ID2_GAMEPLAY.md) explains the two draws and separate synthetic tests.

Run `python tools/benchmark_learning.py --summary` to compare training sets and opponent selection. `--review` lists disagreements without changing your library. See the [training and blind evaluation notes](docs/validation/CLASSIFICATION_ID2_LEARNING.md).

Run `python tools/benchmark_confidence.py --summary` to compare selective policies. Use `--review role` for potential missed RPGs and `--review role_loss` for possible removals. See the [confidence study](docs/validation/CLASSIFICATION_ID2_CONFIDENCE.md).

Run `python tools/benchmark_reliability.py --summary` to compare the same games with and without Steam tags. Use `--review errors --budget 10` to inspect ten possible table errors. The [reliability study](docs/validation/CLASSIFICATION_ID2_RELIABILITY.md) covers single-language inputs, source conflicts and offline replay.

Use `python tools/benchmark_role_evidence.py --review secondary --budget 20` to rank the fixed public sample for possible secondary RPG mechanics. The [RPG study](docs/validation/CLASSIFICATION_ID2_ROLE.md) explains the bilingual experiment, missing evidence tests and anonymous feedback.

Run `python tools/benchmark_core_gameplay.py --summary` to compare ordinary training with simulated missing metadata on a new public sample. The [core gameplay study](docs/validation/CLASSIFICATION_ID2_CORE.md) also tests what the models can infer from text after removing explicit RPG names.

Run `python tools/benchmark_source_role.py --summary` to compare rankings for games with secondary RPG mechanics. The [source study](docs/validation/CLASSIFICATION_ID2_SOURCE_ROLE.md) separates games already filed under RPG from possible omissions. These tools leave your library unchanged.

Run `python tools/benchmark_role_recovery.py --summary` to evaluate games currently filed outside RPG. The [missing-label study](docs/validation/CLASSIFICATION_ID2_RECOVERY.md) compares ordinary training with simulated loss of genre, tag and description evidence. Use `--review any_role --budget 20` for a read-only shortlist.

Run `python tools/benchmark_role_priority.py --review 20` to list up to 20 games with multiple sources of evidence. The [priority study](docs/validation/CLASSIFICATION_ID2_PRIORITY.md) explains the threshold, disagreements and missed games. An empty queue does not rule out RPG mechanics.

Run `python tools/cross_language.py --input examples/id2-core.json` to locate gameplay phrases in English and Chinese. Use `python tools/benchmark_cross_language.py --explain 2774690` to inspect the sources for a public example. The [bilingual study](docs/validation/CLASSIFICATION_ID2_CROSS_LANGUAGE.md) covers disagreements and missed actions. Both commands leave classifications unchanged.

Run `python tools/character_choices.py --input examples/id2-core.json` to inspect class and progression decisions. Use `character_review.py` in the same command with `--html reading.html` to open a separate blind review in your browser. Keep the generated file local because it contains source text. Export your work before closing the page. See [review and replication](docs/validation/CLASSIFICATION_ID2_CHOICES.md) for resuming and scoring.

Run `python tools/gameplay_loops.py --input examples/id2-core.json` to compare RPG declarations, character mechanics and competing activities in each language. The [RPG study](docs/validation/CLASSIFICATION_ID2_LOOPS.md) explains the evidence offsets and how to reproduce both tests offline. These scores never update your library.

Run `python tools/relation_policy.py --input examples/id2-core.json` to examine whether character progression is central or secondary. See the [gameplay evidence study](docs/validation/CLASSIFICATION_ID2_RELATIONS.md).

To trace the action and purpose in phrases like “collect coins to increase your score”, run `python tools/inspect_evidence.py --input examples/id2-evidence.json`. The [guide to independent evidence review](docs/validation/CLASSIFICATION_ID2_EVIDENCE.md) (in Chinese) shows how to highlight supporting words, save your answers and compare them with the rules. Both tools leave your classifications unchanged.

Run `python tools/semantic_calibration.py --input examples/id2-frames.json --html example-report.html` to inspect who acted and what changed. The [two-reader guide](docs/validation/CLASSIFICATION_ID2_FRAMES.md) (in Chinese) covers separate offline answer sheets and how to review disagreements. Keep the report private because it includes the supplied text.

To check which action a denial or exception affects, run `python tools/relation_fusion.py --input examples/id2-fusion.json --html scope-demo.html`. The [local evidence guide](docs/validation/CLASSIFICATION_ID2_SCOPE_FUSION.md) explains why alternatives are kept or withheld. This offline tool does not change classifications.

Run `python tools/inspect_endpoints.py --input examples/id2-endpoints.json --html endpoints.html` to compare the original and proposed action spans. The [endpoint study](docs/validation/CLASSIFICATION_ID2_ENDPOINTS.md) describes two blind panels and an optional offline parsing experiment. No weights are needed for the example.

Run `python tools/gameplay_events.py --input examples/id2-events.json --html events.html` to inspect [Chinese event graphs](docs/validation/CLASSIFICATION_ID2_EVENTS.md). This offline study leaves library classifications unchanged.

Use `python tools/player_verbs.py --input examples/id2-verbs.json` to locate the first playable action even when no goal or effect is stated. The [Chinese verb study](docs/validation/CLASSIFICATION_ID2_VERBS.md) includes a private two-reader workflow and optional offline segmentation comparisons.

Run `python tools/action_agency.py --input examples/id2-agency.json --html agency.html` to compare playable actions, actors and rejection reasons. [Action attribution](docs/validation/CLASSIFICATION_ID2_AGENCY.md) covers the offline benchmark and private review.

Run `python tools/event_structure.py --input examples/id2-structure.json --syntax --calibrate --html events.html` to inspect actors, objects, delegation and triggers. [Gameplay event evaluation](docs/validation/CLASSIFICATION_ID2_STRUCTURE.md) covers calibration and independent review.

[Measure missed gameplay relations](docs/validation/CLASSIFICATION_ID2_EDGE_RECALL.md) with two independent readings or run `python tools/benchmark_event_graph.py` to reproduce the offline comparison.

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
