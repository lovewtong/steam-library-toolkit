# Classification experiments

[简体中文](README.zh.md) · [Back to usage](../../USAGE.md) · [Study reports](reports.md)

Run these optional experiments from a source checkout. Collecting, browsing and editing a library does not require them. Each study has its own sample and scoring rules. See the usage guide for features available in the product.

Run `python -m tools.run_tests research` for the offline regression suite. The
[contributing guide](../../CONTRIBUTING.md) explains where to put new tests and
how to check coverage against full discovery. Research tests and fixtures ship
in the source archive. They are excluded from the installed wheel.

To compare the first three and first five Steam tag positions on a separate [96-game public sample](../validation/CLASSIFICATION_P3_8_3_20261212.md), run `python tools/benchmark_tag_holdout.py --summary`. The command uses frozen inputs. Drop `--summary` for confusion matrices and class-level results. The reference labels come from two AI reviews.

Run `python tools/benchmark_fusion.py --summary` to compare v1, v2 and descriptions alone. The [paired evaluation](../validation/CLASSIFICATION_P3_8_4_20261212.md) reports the original development set, a new general sample and a mixed-genre sample separately.

Run `python tools/benchmark_calibration.py --summary` to reproduce the [offline calibration experiment](../validation/CLASSIFICATION_P3_8_5_20261212.md). Replace `--summary` with `--explain 383270` to inspect tag positions, description hits, score contributions and decisions at each threshold. The experiment uses only frozen public examples. It never opens your library or changes the classifier.

Run `python tools/benchmark_core.py --summary` for the [primary gameplay comparison](../validation/CLASSIFICATION_P3_8_6_20261212.md). Use `--explain 600990` to inspect which tags, description hits and player actions support a suggestion. Omit the arguments for individual misses. A match to a secondary activity still counts as an incorrect primary label.

Run `python tools/benchmark_roles.py --summary` for the [gameplay role study](../validation/CLASSIFICATION_P3_8_7_20261213.md). Use `--explain 2073790` to see how an escape objective affects a puzzle suggestion. Run without options to list changed decisions and all scored misses. The experiment leaves your library and the default rules untouched.

Run `python tools/benchmark_actions.py --summary` for the [English and Chinese action study](../validation/CLASSIFICATION_P3_8_8_20261213.md). Use `--explain 1859280` to see the two language fields separately. Run `python tools/compare_action_locales.py` to see how changing the reference language affects scores on the same games. Both tools use frozen public examples and leave your library unchanged.

Run `python tools/benchmark_ablation.py --summary` to see [which evidence changed the suggested category](../validation/CLASSIFICATION_P3_8_9_20261213.md) on 108 new games. Use `--explain 1073870` to inspect tag order or `--locales` to compare English and Chinese ratings on the same games. These experiments run offline and leave the default classifier unchanged.

Run `python tools/benchmark_puzzle.py --summary` to compare [specific puzzle objectives and tag majorities](../validation/CLASSIFICATION_P3_8_10_20261213.md) on separate samples. Try `--explain 2653790` to see why spotting anomalies can outweigh a walking simulator tag line. Use `--locales` to compare the same decisions against both sets of ratings. This offline tool does not edit your library.

Run `python tools/benchmark_overlap.py --summary` for the [tag overlap and secondary category study](../validation/CLASSIFICATION_P3_8_11_20261213.md). Use `--explain 3044100` to trace related tags or `--locales` to compare primary ratings on the same games. Run `python tools/overlap_language.py` to flag descriptions for review. All commands run offline and leave your library unchanged.

To see why an earlier rule settled on a primary category, run `python tools/benchmark_activity.py --explain 4996440`. Use `--early` to list all early decisions without reference labels. The [activity study](../validation/CLASSIFICATION_P3_8_12_20261213.md) explains the separate development and exploratory results shown by `--summary`. This offline experiment leaves your classifications unchanged.

Run `python tools/benchmark_rpg_pairs.py --summary` from the checkout to compare games where RPG tags overlap with action or shooter tags. Replace `--summary` with `--explain 4089110` to trace one decision or `--review` to list unresolved games. Add `--as-frozen` to replay the results before the ARPG spelling fix. The [offline comparison](../validation/CLASSIFICATION_P3_8_13_20261215.md) reads only the bundled samples.

To trace how the experiment treats character growth and player choices, run `python tools/benchmark_player_tasks.py --explain 3936450`. Use `--summary` for results by sample or `--review` for the unresolved games without reference labels. The [player task study](../validation/CLASSIFICATION_P3_8_14_20261215.md) covers the 17 disagreements in the new sample. These commands run offline and leave your library unchanged.

For a fixed public sample, run `python tools/benchmark_priority.py --table-review strict` to see which table entries to check first. Use `--explain 492860` for the signals behind one ranking or `--input examples/id2-priority.json` to try the text rules offline. The [priority study](../validation/CLASSIFICATION_ID2_PRIORITY_20261217.md) explains the samples and limits. These commands leave your library and overrides untouched.

Run `python tools/benchmark_rpg_guard.py --review second` to inspect disagreements on a second public sample. Try `--input examples/id2-rpg-guard.json` to see why automatic combat matters. The [RPG study](../validation/CLASSIFICATION_ID2_RPG_GUARD_20261219.md) compares missed corrections with changes to RPGs that already matched the assessment. The tool is read-only.

Use `python tools/benchmark_multi.py --third combined` to find public examples where a third class changes the winner. Try `--input examples/id2-multi.json` for a lightweight offline run. The [multi-candidate study](../validation/CLASSIFICATION_ID2_MULTI.md) measures coverage, corrections, regressions and deferrals separately. No classifications are written.

Run `python tools/benchmark_risk.py --summary` to compare the cost of missed corrections and wrong changes. Use `--review combined` to check third candidates first, or `--input examples/id2-risk.json` for a local example. The [calibration study](../validation/CLASSIFICATION_ID2_RISK.md) covers assumptions and limits. All results are read-only.

Run `python tools/benchmark_general.py --summary` for the eight-class comparison. Use `--review reverse` to inspect possible missed RPGs, or `--stress` for simulated starting classes. The [eight-class study](../validation/CLASSIFICATION_ID2_GENERAL.md) explains the separate baselines. These commands only replay public samples.

Run `python tools/benchmark_bilingual.py --summary` to compare English and Simplified Chinese descriptions for the same games. Use `--review reverse` to see possible missed RPGs in vote order. The [paired comparison](../validation/CLASSIFICATION_ID2_BILINGUAL.md) covers offline replay, optional local models and observed errors.

Use `python tools/benchmark_gameplay.py --validation --summary` for the new gameplay sample. `--review unconfirmed` lists simulated changes without matching action cues. The [gameplay study](../validation/CLASSIFICATION_ID2_GAMEPLAY.md) explains the two draws and separate synthetic tests.

Run `python tools/benchmark_learning.py --summary` to compare training sets and opponent selection. `--review` lists disagreements without changing your library. See the [training and blind evaluation notes](../validation/CLASSIFICATION_ID2_LEARNING.md).

Run `python tools/benchmark_confidence.py --summary` to compare selective policies. Use `--review role` for potential missed RPGs and `--review role_loss` for possible removals. See the [confidence study](../validation/CLASSIFICATION_ID2_CONFIDENCE.md).

Run `python tools/benchmark_reliability.py --summary` to compare the same games with and without Steam tags. Use `--review errors --budget 10` to inspect ten possible table errors. The [reliability study](../validation/CLASSIFICATION_ID2_RELIABILITY.md) covers single-language inputs, source conflicts and offline replay.

Use `python tools/benchmark_role_evidence.py --review secondary --budget 20` to rank the fixed public sample for possible secondary RPG mechanics. The [RPG study](../validation/CLASSIFICATION_ID2_ROLE.md) explains the bilingual experiment, missing evidence tests and anonymous feedback.

Run `python tools/benchmark_core_gameplay.py --summary` to compare ordinary training with simulated missing metadata on a new public sample. The [core gameplay study](../validation/CLASSIFICATION_ID2_CORE.md) also tests what the models can infer from text after removing explicit RPG names.

Run `python tools/benchmark_source_role.py --summary` to compare rankings for games with secondary RPG mechanics. The [source study](../validation/CLASSIFICATION_ID2_SOURCE_ROLE.md) separates games already filed under RPG from possible omissions. These tools leave your library unchanged.

Run `python tools/benchmark_role_recovery.py --summary` to evaluate games currently filed outside RPG. The [missing-label study](../validation/CLASSIFICATION_ID2_RECOVERY.md) compares ordinary training with simulated loss of genre, tag and description evidence. Use `--review any_role --budget 20` for a read-only shortlist.

Run `python tools/benchmark_role_priority.py --review 20` to list up to 20 games with multiple sources of evidence. The [priority study](../validation/CLASSIFICATION_ID2_PRIORITY.md) explains the threshold, disagreements and missed games. An empty queue does not rule out RPG mechanics.

Run `python tools/cross_language.py --input examples/id2-core.json` to locate gameplay phrases in English and Chinese. Use `python tools/benchmark_cross_language.py --explain 2774690` to inspect the sources for a public example. The [bilingual study](../validation/CLASSIFICATION_ID2_CROSS_LANGUAGE.md) covers disagreements and missed actions. Both commands leave classifications unchanged.

Run `python tools/character_choices.py --input examples/id2-core.json` to inspect class and progression decisions. Use `character_review.py` in the same command with `--html reading.html` to open a separate blind review in your browser. Keep the generated file local because it contains source text. Export your work before closing the page. See [review and replication](../validation/CLASSIFICATION_ID2_CHOICES.md) for resuming and scoring.

Run `python tools/gameplay_loops.py --input examples/id2-core.json` to compare RPG declarations, character mechanics and competing activities in each language. The [RPG study](../validation/CLASSIFICATION_ID2_LOOPS.md) explains the evidence offsets and how to reproduce both tests offline. These scores never update your library.

Run `python tools/relation_policy.py --input examples/id2-core.json` to examine whether character progression is central or secondary. See the [gameplay evidence study](../validation/CLASSIFICATION_ID2_RELATIONS.md).

To trace the action and purpose in phrases like “collect coins to increase your score”, run `python tools/inspect_evidence.py --input examples/id2-evidence.json`. The [guide to independent evidence review](../validation/CLASSIFICATION_ID2_EVIDENCE.md) (in Chinese) shows how to highlight supporting words, save your answers and compare them with the rules. Both tools leave your classifications unchanged.

Run `python tools/semantic_calibration.py --input examples/id2-frames.json --html example-report.html` to inspect who acted and what changed. The [two-reader guide](../validation/CLASSIFICATION_ID2_FRAMES.md) (in Chinese) covers separate offline answer sheets and how to review disagreements. Keep the report private because it includes the supplied text.

To check which action a denial or exception affects, run `python tools/relation_fusion.py --input examples/id2-fusion.json --html scope-demo.html`. The [local evidence guide](../validation/CLASSIFICATION_ID2_SCOPE_FUSION.md) explains why alternatives are kept or withheld. This offline tool does not change classifications.

Run `python tools/inspect_endpoints.py --input examples/id2-endpoints.json --html endpoints.html` to compare the original and proposed action spans. The [endpoint study](../validation/CLASSIFICATION_ID2_ENDPOINTS.md) describes two blind panels and an optional offline parsing experiment. No weights are needed for the example.

Run `python tools/gameplay_events.py --input examples/id2-events.json --html events.html` to inspect [Chinese event graphs](../validation/CLASSIFICATION_ID2_EVENTS.md). This offline study leaves library classifications unchanged.

Use `python tools/player_verbs.py --input examples/id2-verbs.json` to locate the first playable action even when no goal or effect is stated. The [Chinese verb study](../validation/CLASSIFICATION_ID2_VERBS.md) includes a private two-reader workflow and optional offline segmentation comparisons.

Run `python tools/action_agency.py --input examples/id2-agency.json --html agency.html` to compare playable actions, actors and rejection reasons. [Action attribution](../validation/CLASSIFICATION_ID2_AGENCY.md) covers the offline benchmark and private review.

Run `python tools/event_structure.py --input examples/id2-structure.json --syntax --calibrate --html events.html` to inspect actors, objects, delegation and triggers. [Gameplay event evaluation](../validation/CLASSIFICATION_ID2_STRUCTURE.md) covers calibration and independent review.

[Measure missed gameplay relations](../validation/CLASSIFICATION_ID2_EDGE_RECALL.md) with two independent readings or run `python tools/benchmark_event_graph.py` to reproduce the offline comparison.
