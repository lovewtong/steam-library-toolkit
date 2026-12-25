# 进阶用法

[中文 README](README.zh.md) · [English](USAGE.md)

## 运行历史（v1.4.0）

用 `steam-library history list --input games.json` 查看运行历史。
用 `steam-library history backup --input games.json --to backup-01` 备份当前运行。
用 `steam-library history restore --input backup-01/games.current.json --to recovered`
恢复到新目录。备份和恢复都会检查文件清单和哈希，备份包含账号、审计和快照数据。
中途中断可能留下不完整的目录，可换一个新目录重试。

之后有了新的运行，可用 `steam-library history prune --input games.json --backup backup-01/games.current.json`
预览清理这一份已经备份的旧运行。加 `--apply` 才执行。执行时会重新验证备份、账号、
当前指针以及本库其他运行的引用。如果其他库引用了这条运行，请保留备份。

在项目根目录运行命令。示例使用 README 中创建的 Windows 虚拟环境和当前 `main` 分支，账号和机器名占位符需自行替换。旧版本没有的功能另行标注。

## 安装后的命令与数据目录

八个根目录脚本仍可从源码运行。执行 `python -m pip install .` 后，同一套处理函数也可通过 `steam-library` 调用：

| 旧命令 | 安装后的命令 |
| --- | --- |
| `steam_collect.py` | `steam-library collect` |
| `steam_enrich.py` | `steam-library enrich` |
| `steam_reclassify.py` | `steam-library reclassify` |
| `steam_review_classification.py` | `steam-library review` |
| `steam_sync_collections.py` | `steam-library plan` |
| `steam_picker.py` | `steam-library picker` |
| `classify_games.py` | `steam-library classify` |
| `classify_steam_games.py` | `steam-library classify-five` |

每项也有独立可执行命令，例如 `steam-library-collect`、`steam-library-classify-five`。选定 Python 环境后，也可运行 `python -m steam_library_toolkit collect --help`。参数名称保持不变。

源码命令默认从仓库根目录读取配置、个人规则、缓存和输出；wheel 安装后默认使用当前工作目录，不向安装目录写入数据。启动命令前设置 `STEAM_LIBRARY_HOME` 可指定其他数据目录。显式指定的相对输入／输出路径仍相对于当前工作目录。

```powershell
# 使用安装了此包的环境中的可执行命令。
$env:STEAM_LIBRARY_HOME = 'C:\SteamLibraryData'
New-Item -ItemType Directory -Force $env:STEAM_LIBRARY_HOME
Set-Location $env:STEAM_LIBRARY_HOME
steam-library node --install
steam-library collect --local-session --no-store --strict-membership -o library.json
steam-library picker --serve --input library.json
```

源码环境继续用 `npm ci`。安装后的 `steam-library node --install` 使用包内锁文件，将依赖安装到 `<数据目录>/.steam_node`；可通过 `STEAM_LIBRARY_NODE_HOME` 指定独立 Node 目录，已有的非托管目录会被拒绝。安装需要网络，但不执行 Steam 认证。已有非标准位置的依赖也可通过 `NODE_PATH` 指定。Python API-only、快照导入和保存库处理不需要客户端桥接。

从 v1.3.1 起，程序会先在相邻临时目录安装托管运行环境，确认模块能加载后再切换。安装失败时保留原环境；成功时也会保留旧目录，并打印 `.runtime-backup-*` 备份路径，备份不会自动删除。源码目录中的 `npm ci` 仍按 npm 的正常行为原地替换依赖。

更新或恢复运行环境前先停止采集。可捕获的错误和 Ctrl+C 会在切换失败时恢复旧目录；两次目录重命名之间断电或被强制终止，仍可能需要手动恢复。若原目录缺失，先检查保留备份中的托管标记和包文件，再把备份重命名回原路径。若两个目录都存在，保留两者，确认使用哪一个后再移动。这只恢复 Node 依赖，游戏库运行记录和凭据另行保存。

内置规则、Schema、HTML 和桥接模块属于包资源。个人规则放在数据目录，不修改安装目录中的资源。wheel 排除账号文件、缓存、运行输出和 `node_modules`。旧根目录内部模块不再作为公开导入路径；Python 集成请使用 `steam_library_toolkit` 下的模块。八个常用旧 CLI 文件保留。

运行的 `producer` 证据包含包版本和安装内容核验后的构建标识。源码运行保留 checkout Git 信息；安装版的 Git 字段保持未知，并核对实际代码／资源。旧 wheel 可能没有构建标识。状态说明见[构建追溯](docs/guides/BUILD_PROVENANCE.md)，已发布版本的范围与验收记录见 [v1.3.0 范围](docs/releases/V1_3_RELEASE_PLAN.md)。

## 账号与来源

```powershell
# 仅本次进程复用 Windows 本地凭据，不保存。
.\.venv\Scripts\python.exe steam_collect.py --local-session --no-store --account YOUR_STEAMID64 -o outputs/library.json
# 或使用 Steam 手机 App 扫码，将授权保存在系统密钥环。
.\.venv\Scripts\python.exe steam_collect.py --login --no-store -o outputs/library.json
# 复用此前已保存的扫码授权。
.\.venv\Scripts\python.exe steam_collect.py --no-store -o outputs/library.json
```

客户端认证不强制要求 `config_local.json`。仅使用 API 时，将 `examples/config_local.example.json` 复制到数据目录并命名为 `config_local.json`，在本地填写 API Key 和 SteamID64。API-only 结果属于候选，不是已核验的当前客户端库。`--account` 覆盖配置中的账号，来源账号不一致会拒绝合并；不同账号使用独立输出目录。

`--machine MACHINE_NAME` 显式选择在线客户端；默认选择本机，不会随意选另一台设备。桌面已登录不代表辅助进程可以跳过自己的服务器连接和认证。

| 参数 | 行为 |
| --- | --- |
| `--strict-membership` | 要求客户端和已启用家庭来源可信，允许辅助来源降级 |
| `--strict` | 要求当前客户端和所有已启用的成员来源成功 |
| `--require-source web_api` | 额外要求指定辅助来源成功，可重复 |
| `--source client` | 选择客户端采集 |
| `--source api` | 仅使用 API，生成候选成员 |
| `--owned-only` | 使用传统 API 过滤，不保证完整性 |
| `--no-store` | 跳过商店元数据请求 |
| `--no-family` | 显式限定为客户端成员，需独立输出路径 |

`main` 的客户端采集还会核验家庭来源，加入符合共享资格的游戏。家庭核验失败会阻止发布；明确未加入家庭属于成功的空来源。可使用 `--require-source family_library`。详见[家庭采集](docs/guides/STEAM_FAMILIES.md)。严格成员策略不要求可选的元数据和时长来源成功。`--strict` 失败不会切换原有 current 指针。

## 候选数据与完整性

`GetClientAppList` 会检查响应结构、账号、机器会话和两次相同的 AppID 集合，但没有能证明语义完整性的协议完成标记。相对同账号上次客户端库或客户端与家庭合并库，未解释的移除比例超过 20% 会阻止发布；应核对变化后再调整 `--max-unexplained-removal-ratio`。

实时客户端不可用时，可由账号匹配快照或 Web API 提供历史／候选记录，默认写入独立 `.candidates.json` 目标和指针。`--allow-candidates` 允许将候选发布到指定路径；`--allow-candidate-membership` 则独立控制实验性的许可候选并集。两者都不能证明当前所有权。

## 快照

```powershell
.\.venv\Scripts\python.exe steam_collect.py --local-session --no-store --snapshot-out outputs/library.snapshot.json -o outputs/library.json
# 以下参数组合为离线导入，不使用凭据或网络。
.\.venv\Scripts\python.exe steam_collect.py --apps-file outputs/library.snapshot.json --no-api --no-store -o outputs/imported.json
```

快照保留账号、观察时间、完整性证据、条数和校验和。旧 `AppID 名称` 文本无法核验身份或年龄。快照的新鲜度描述数据年龄，不表示所有权是否已过期。

## 补全与缓存

```powershell
.\.venv\Scripts\python.exe steam_enrich.py --input outputs/library.json -o outputs/enriched.json --workers 2
.\.venv\Scripts\python.exe steam_enrich.py --input outputs/library.json -o outputs/sample.json --appid 550 --appid 730
.\.venv\Scripts\python.exe steam_enrich.py --input outputs/enriched.json -o outputs/refreshed.json --refresh-metadata --cache-dir outputs/store-cache
```

输入必须有有效运行指针和可信客户端成员，输出必须独立。`--appid` 限制请求范围，不限制输出成员。补全保留成员、应用类型、时长证据及原始采集时间，不重新核验所有权。

并发数为 1–4，共享请求启动间隔与冷却。缺失或非法字段保留旧值，明确空数组可以替换旧数组。请求成功不代表字段齐全；`metadata.state=partial` 表示请求覆盖不完整，不会因此删除游戏。

成功响应缓存七天，`not_found` 缓存六小时，临时错误使用更短有效期。未找到不代表永久下架。当前源码使用缓存 v7。详见[元数据语义](docs/guides/METADATA_ENRICHMENT.md)。

### 预览玩法建议

以下选项需要使用 v1.4.0 之后的源码。新商店请求会同时提取简介和长说明中的玩法依据。如果已有这些依据，直接对相应库运行第二条命令即可。

```powershell
.\.venv\Scripts\python.exe steam_enrich.py --input outputs/enriched.json --descriptions-only -o outputs/described.json
.\.venv\Scripts\python.exe steam_review_classification.py --input outputs/described.json --descriptions -o outputs/suggestions.local.json
```

第一条命令仅为缺少可用缓存的游戏请求公开商店。可重复传入 `--appid` 限定范围。旧版分类结果如与当前规则不一致，先用 `steam_reclassify.py` 另存新库。补描述会核对原分类，保留其他元数据，新增请求只写专用缓存。

第二条命令仅读取保存的运行，终端只列出建议改类项，导出文件包含完整待复核队列。加上 `--descriptions short` 可只看简介。多个目标类冲突、历史依据和已确认主类都不会产生改类建议。置信度表示证据强弱，没有做概率校准。建议不会自动应用。缓存和复核文件应留在本机。

用 `python steam_picker.py --serve --input outputs/described.json` 打开本地网页。选「玩法建议 → 建议改类」，再选置信度，可以查看原表主类、候选主类、命中词和对应的商店页面。网页与命令行的 `--descriptions full` 共用一份待复核清单。只有点击商店链接才会离开本地页面。旧库没有描述依据时不显示这组筛选。

要逐款处理，在上述网页命令末尾加 `--edit-classification`。「采纳建议」和「保留原类」只预填主类。填写依据、核对附加规则、预览并确认后，所选库才会生成新运行。两种选择都会确认该款游戏的主类。拿不准时关闭对话框，游戏会留在队列中。即使本次校正的游戏被筛掉，仍可从列表上方撤回最近一次校正。[复核流程和限制](docs/guides/CLASSIFICATION_REVIEW_QUEUE.md)

建议旁会列出支持它的字段。可以先看高置信度项，再把仅靠长说明和旁证的低置信度项与商店原文对照。在描述模式下，名称、类型和玩法标签单独出现时不会生成建议。详见[判断规则](docs/guides/CLASSIFICATION_RULES.md#玩法建议)。

若终端提示旧版描述依据，请把旧运行作为第一条命令的输入，输出到新路径，再对新运行执行第二条命令。有效的描述缓存可直接复用。旧运行只保留了命中的短语，无法据此重新判断上下文。

### 用本地 Steam 标签辅助复核

在源码目录中指定 Steam 安装目录下的 `appcache/appinfo.vdf`。下面先用 PowerShell 找文件，然后两条命令任选一条，分别用于导出清单和打开网页。输入需要是已核验的分类库。没补过描述的库也能查看标签。

```powershell
$cache = Join-Path (Get-ItemProperty 'HKCU:\Software\Valve\Steam').SteamPath 'appcache\appinfo.vdf'
.\.venv\Scripts\python.exe steam_review_classification.py --input outputs/enriched.json --appinfo "$cache" -o outputs/tags.local.json
.\.venv\Scripts\python.exe steam_picker.py --serve --input outputs/enriched.json --appinfo "$cache"
```

在「玩法建议」中查看前五位的玩法标签和完整描述的判断。只有标签支持时，建议置信度为低。标签与描述冲突时，仍可点「校正分类」自己判断。要预览、确认或撤回校正，在网页命令末尾加 `--edit-classification`。

`tag-preview-v2` 会解释哪些标签能和简介中的玩法并存。例如简介和标签都写了「平台解谜」，另有「平台跳跃」标签时，仍可看到原来的解谜建议。如果前五位还出现 FPS，就保留冲突。采纳前请确认哪种玩法占主导。

目前支持公开环境的 v41 缓存。缺失、损坏或超过 90 天的条目不会参与标签判断，仍可查看描述建议。时间指缓存里应用记录的更新时间。网页刷新时重新读取缓存，需要还原某次结果请保留导出的 JSON。

此选项不联网、不增加库成员，也不改变自动分类。缓存和复核文件请留在本机。用 `python tools/benchmark_store_tags.py` 可离线重跑[公开样本和误判案例](docs/validation/CLASSIFICATION_P3_8_2_20261212.md)。

### 根据商店描述推断主类

以下命令适用于含 `description-v3` 的源码版。输入可以是上一步另存的描述库，也可以是新版采集并补过商店信息的库。只采集了成员的库要先做普通补全。`--descriptions-only` 不会补入缺失的商店类型。

```powershell
.\.venv\Scripts\python.exe steam_reclassify.py --input outputs/described.json --use-descriptions -o outputs/inferred.json
.\.venv\Scripts\python.exe steam_picker.py --serve --edit-classification --input outputs/inferred.json
```

第一条命令离线另存新库，沿用源库冻结的 AppID 校正。若刚修改个人规则文件，先执行一次不带 `--use-descriptions` 的普通重建，再对新结果做推断。不加参数时沿用原来的类型和名称规则。推断库后续的网页校正和商店补全会沿用推断模式。若只补描述会改变冻结的分类依据，程序会停止，请先对原库补描述，再从新结果推断。

只有简介和长说明都明确指向同一类、还有已核验商店类型旁证的高置信建议才可能改类。冲突、历史、截断和弱证据不会触发改类。已有主类校正和已知名称规则优先。推断结果仍留在复核队列，展开「分类依据」可查看来源，点「校正分类」可按 AppID 预览、确认或撤回最近一次校正。每次确认会生成新运行。

选择「玩法建议 → 已按描述改类」可以只看实际改动的游戏，依据会自动展开。网页把旧标签「射击 (FPS/TPS)」显示为「射击」。只有明确的射击视角短语才会显示具体视角。保存的分类值、筛选键和收藏分组名沿用旧写法。主类变化会影响分组成员，使用前请核对导出的计划。上述命令均不写入 Steam。

## 检验分类质量

用 `python tools/benchmark_tag_holdout.py --summary` 可以离线比较前三位和前五位 Steam 标签。命令使用[单独抽取的 96 款公开游戏](docs/validation/CLASSIFICATION_P3_8_3_20261212.md)和两份 AI 参考标注。去掉 `--summary` 可查看混淆矩阵与逐类结果。

用 `python tools/benchmark_fusion.py --summary` 比较旧版、新版和仅看描述的结果。[对照报告](docs/validation/CLASSIFICATION_P3_8_4_20261212.md)分开列出了原开发样本、新抽取的普通组和混合玩法组。

要复现[证据权重与置信度实验](docs/validation/CLASSIFICATION_P3_8_5_20261212.md)，运行 `python tools/benchmark_calibration.py --summary`。把 `--summary` 换成 `--explain 383270` 可以逐项查看公开示例的标签位置、描述词、各项得分和不同门槛下的分类。实验只用仓库中的固定样本，不读取个人库，也不参与实际分类。

运行 `python tools/benchmark_core.py --summary` 查看[主要玩法与附属玩法的独立评测](docs/validation/CLASSIFICATION_P3_8_6_20261212.md)。用 `--explain 600990` 查看一款游戏的描述、标签位置、动作线索和保留或放弃建议的条件。省略参数可查看错误案例。猜中附属玩法仍算主类错误。

运行 `python tools/benchmark_roles.py --summary` 查看[玩法主次关系评测](docs/validation/CLASSIFICATION_P3_8_7_20261213.md)。用 `--explain 2073790` 查看逃脱目标如何影响解谜分类建议。省略参数可查看改类记录和所有未命中参考主类的游戏。实验不会改动个人库或默认规则。

运行 `python tools/benchmark_actions.py --summary` 查看[中英文动作识别评测](docs/validation/CLASSIFICATION_P3_8_8_20261213.md)。用 `--explain 1859280` 分别查看两种语言的线索。运行 `python tools/compare_action_locales.py` 比较同一批游戏采用中英文参考标注时的得分。两项工具均使用冻结的公开样本，不改动个人库。

运行 `python tools/benchmark_ablation.py --summary`，查看 108 款新样本中[哪些证据改变了分类建议](docs/validation/CLASSIFICATION_P3_8_9_20261213.md)。用 `--explain 1073870` 检查标签顺序的影响，用 `--locales` 比较同一批游戏的中英文参考标注。评测离线运行，默认分类规则保持不变。

运行 `python tools/benchmark_puzzle.py --summary`，在两组新游戏上分别检验[解谜目标和标签多数票](docs/validation/CLASSIFICATION_P3_8_10_20261213.md)。用 `--explain 2653790` 查看为什么寻找异常的任务会改变“步行模拟”的判断，用 `--locales` 对照同一批游戏的中英文参考。工具离线运行，不修改个人库。

运行 `python tools/benchmark_overlap.py --summary` 查看[标签重叠与主次玩法评测](docs/validation/CLASSIFICATION_P3_8_11_20261213.md)。用 `--explain 3044100` 查看哪些标签在重复表达同一玩法，用 `--locales` 复核不同语言的参考主类。运行 `python tools/overlap_language.py` 可查看需要复核语言的介绍。这些命令离线运行，不修改游戏库。

用 `python tools/benchmark_activity.py --explain 4996440` 查看主类在哪一步确定、后续证据能否改变判断。`--early` 列出所有提前定类的记录，隐藏评阅答案。`--summary` 分开汇总历史样本和新样本，详见[核心玩法评测](docs/validation/CLASSIFICATION_P3_8_12_20261213.md)。实验离线运行，不修改游戏库或人工校正。

想看动作或射击玩法和 RPG 标签重叠时，规则为什么会保留原判，可以在源码目录运行 `python tools/benchmark_rpg_pairs.py --summary`。把参数换成 `--explain 4089110` 查看单款依据，或用 `--review` 列出样本中待复核的游戏。加上 `--as-frozen` 可复现统一 ARPG 写法前的结果。[这组离线评测](docs/validation/CLASSIFICATION_P3_8_13_20261215.md)只读取固定样本。

运行 `python tools/benchmark_player_tasks.py --explain 3936450`，可以查看实验规则如何区分角色升级与玩家选择。换成 `--summary` 查看各批次结果，或用 `--review` 查看隐藏了评阅答案的待复核列表。[玩家行为评测](docs/validation/CLASSIFICATION_P3_8_14_20261215.md)逐项列出了新样本中的 17 款分歧。这些命令离线运行，不修改个人库。

运行 `python tools/benchmark_priority.py --table-review strict` 查看固定公开样本中哪些表格分类值得先核对。换成 `--explain 492860` 查看单款排序依据，或用 `--input examples/id2-priority.json` 离线试用文案规则。[复核排序实验](docs/validation/CLASSIFICATION_ID2_PRIORITY_20261217.md)介绍了样本和局限。这些命令不会修改个人库或人工校正。

运行 `python tools/benchmark_rpg_guard.py --review second` 查看第二批公开样本的分类分歧，用 `--input examples/id2-rpg-guard.json` 试验自动战斗如何影响判断。[RPG 分类复核](docs/validation/CLASSIFICATION_ID2_RPG_GUARD_20261219.md)分别统计误改和漏纠。工具只读。

用 `python tools/benchmark_multi.py --third combined` 找出第三候选改变了首选的公开样本，用 `--input examples/id2-multi.json` 离线试用轻量版。[多候选实验](docs/validation/CLASSIFICATION_ID2_MULTI.md)分别统计候选覆盖、改对、误改和暂缓。只读，不写入分类。

用 `python tools/benchmark_risk.py --summary` 比较漏改和误改的代价。用 `--review combined` 先查看第三候选胜出的游戏，或用 `--input examples/id2-risk.json` 离线试算。[风险校准实验](docs/validation/CLASSIFICATION_ID2_RISK.md)解释了各项指标和局限。所有命令只读。

用 `python tools/benchmark_general.py --summary` 对比八类游戏的分类结果。用 `--review reverse` 查看可能漏掉的 RPG，用 `--stress` 单独模拟原类为动作或射击的情形。命令只读回放公开样本，详见[八分类实验](docs/validation/CLASSIFICATION_ID2_GENERAL.md)。

用 `python tools/benchmark_bilingual.py --summary` 比较同一款游戏的中英文分类。用 `--review reverse` 按票数查看可能漏掉的 RPG。回放无需下载模型，试算新文案需要额外文件，详见[双语分类实验](docs/validation/CLASSIFICATION_ID2_BILINGUAL.md)。

用 `python tools/benchmark_gameplay.py --validation --summary` 查看新一批玩法对照。将 `--summary` 换成 `--review unconfirmed`，可查看缺少对应操作证据的模拟换类。两批实测和合成题分开计算，详见[玩法证据实验](docs/validation/CLASSIFICATION_ID2_GAMEPLAY.md)。

用 `python tools/benchmark_learning.py --summary` 比较训练样本和配对方式对玩法分类的影响。`--review` 列出待核对的分歧，结果不会写入游戏库。详见[训练与新游戏盲评](docs/validation/CLASSIFICATION_ID2_LEARNING.md)。

`python tools/benchmark_confidence.py --summary` 比较各策略的命中数，省略 `--summary` 查看误改和风险。`--review role` 复核疑似漏标 RPG，`--review role_loss` 查看可能被移出 RPG 的游戏。详见[选择性预测实验](docs/validation/CLASSIFICATION_ID2_CONFIDENCE.md)。

用 `python tools/benchmark_reliability.py --summary` 比较加入商店类型和标签前后的结果。用 `--review errors --budget 10` 查看最值得核对的十项原分类。单语输入、证据冲突与离线重放见[分类可靠性复验](docs/validation/CLASSIFICATION_ID2_RELIABILITY.md)。

要从固定公开样本中找出主类不在 RPG、但可能含有角色扮演玩法的游戏，可运行 `python tools/benchmark_role_evidence.py --review secondary --budget 20`。双语试算、资料缺失测试和匿名复核见 [RPG 主次玩法实验](docs/validation/CLASSIFICATION_ID2_ROLE.md)。

运行 `python tools/benchmark_core_gameplay.py --summary`，可用新一批公开游戏复验模拟资料缺失的训练方法。去掉 RPG 名称后模型还能识别哪些玩法，见[主类改判与纯文案识别](docs/validation/CLASSIFICATION_ID2_CORE.md)。

运行 `python tools/benchmark_source_role.py --summary`，可比较哪些方法更容易找出把 RPG 当作次要玩法的游戏。[来源对照](docs/validation/CLASSIFICATION_ID2_SOURCE_ROLE.md)把原来就归入 RPG 的游戏和可能漏标的游戏分开统计。实验不修改游戏库。

运行 `python tools/benchmark_role_recovery.py --summary`，查看原分类非 RPG 的游戏里有多少可能包含 RPG 玩法。[漏标评测](docs/validation/CLASSIFICATION_ID2_RECOVERY.md)区分真实资料和模拟隐藏资料两种情况。用 `--review any_role --budget 20` 代替 `--summary` 可列出前 20 个复核项。

运行 `python tools/benchmark_role_priority.py --review 20`，最多列出 20 款有多类证据支持的游戏。[复核优先级实验](docs/validation/CLASSIFICATION_ID2_PRIORITY.md)说明了入选条件、评阅分歧以及被遗漏的游戏。队列为空时，也可能有游戏包含 RPG 玩法。

运行 `python tools/cross_language.py --input examples/id2-core.json` 查看双语介绍中具体的玩法词句位置。用 `python tools/benchmark_cross_language.py --explain 2774690` 查看公开样本的证据来源。[双语玩法实验](docs/validation/CLASSIFICATION_ID2_CROSS_LANGUAGE.md)记录了单侧命中、分歧和遗漏。这些操作不会改动游戏分类。

用 `python tools/character_choices.py --input examples/id2-core.json` 检查职业选择和加点的动作、对象及排除原因。把命令中的 `character_choices.py` 换成 `character_review.py` 并加 `--html reading.html`，即可在浏览器中独立评阅。生成的页面含有输入原文，建议只在本地打开，关闭前导出进度。[盲评与复验说明](docs/validation/CLASSIFICATION_ID2_CHOICES.md)介绍了续评、评分和实验限制。

想看一款游戏是把 RPG 当作主玩法，还是只借用了部分机制，可运行 `python tools/gameplay_loops.py --input examples/id2-core.json`。结果保留中英文各自的证据位置，不修改游戏库。[RPG 主次判断实验](docs/validation/CLASSIFICATION_ID2_LOOPS.md)介绍了如何读结果、复算两批测试。

运行 `python tools/relation_policy.py --input examples/id2-core.json` 可查看角色成长在游戏里是主玩法还是附属机制，详见[玩法证据与离线复核](docs/validation/CLASSIFICATION_ID2_RELATIONS.md)。

想知道“收集金币来提升分数”里哪段是行动、哪段是目的，可以运行 `python tools/inspect_evidence.py --input examples/id2-evidence.json`。[玩法关系与独立复核](docs/validation/CLASSIFICATION_ID2_EVIDENCE.md)介绍了怎样在原文中标出依据、保存答卷并核对程序的判断。这两项实验都不会写回分类。

运行 `python tools/semantic_calibration.py --input examples/id2-frames.json --html example-report.html`，可以查看玩家的动作、受影响的对象和结果分别出现在原文哪里。[双人盲评说明](docs/validation/CLASSIFICATION_ID2_FRAMES.md)介绍了怎样分别保存两份判断、找出分歧并核对原句。对照页含原文，请留在本机。

想核对否定或例外影响了哪个动作，可以运行 `python tools/relation_fusion.py --input examples/id2-fusion.json --html scope-demo.html`。[局部关系复核说明](docs/validation/CLASSIFICATION_ID2_SCOPE_FUSION.md)介绍了同一句话中的不同解释和筛选依据。该工具离线运行，不改动分类。

运行 `python tools/inspect_endpoints.py --input examples/id2-endpoints.json --html endpoints.html` 可以并排核对新旧动作位置和表外动词。示例无需模型。[玩家动作识别实验](docs/validation/CLASSIFICATION_ID2_ENDPOINTS.md)记录了两次盲评和可选句法对照。

运行 `python tools/gameplay_events.py --input examples/id2-events.json --html events.html` 可查看[中文玩法事件图](docs/validation/CLASSIFICATION_ID2_EVENTS.md)，核对动作、对象、工具和前后关系。该实验不改变游戏分类。

运行 `python tools/player_verbs.py --input examples/id2-verbs.json` 可独立定位中文玩家动作。[动词边界实验](docs/validation/CLASSIFICATION_ID2_VERBS.md)提供双人选段复核、表外动作评测和可选的离线分词对照。

用 `python tools/action_agency.py --input examples/id2-agency.json --html agency.html` 逐句核对谁在行动、哪些操作可选、为何排除了其他候选。[动作归属实验](docs/validation/CLASSIFICATION_ID2_AGENCY.md)列出了复验结果与本地校正方法。

用 `python tools/event_structure.py --input examples/id2-structure.json --syntax --calibrate --html events.html` 检查执行者、对象、委托与触发关系。[玩法事件实验](docs/validation/CLASSIFICATION_ID2_STRUCTURE.md)说明了如何独立校正首选以及哪些结果仍待核实。

[玩法关系漏提实验](docs/validation/CLASSIFICATION_ID2_EDGE_RECALL.md)支持两人从原文独立标注动作对。运行 `python tools/benchmark_event_graph.py` 可复算三批结果。

在源码目录中运行以下命令，用 40 款固定的虚构游戏检验分类。无需登录 Steam 或提供个人游戏库。

```powershell
.\.venv\Scripts\python.exe -B tools/benchmark_unseen.py
```

命令输出 UTF-8 编码的 JSON。对照原表 `table`、假设采用全部建议的 `candidate` 和实际开启推断的 `applied`。看改类精确率 `changes.precision` 前，先看有几次改动能评分（`changes.scored`）。分母为零时输出 `null`。混淆矩阵 `confusion` 的行是参考主类，列是预测主类。宏平均 F1 对参考样本中出现的各类等权平均。

比较同一份队列的两个规则版本时，给 `tools/evaluate_description_preview.py` 加 `--metrics`，旧版结果在 `baseline` 下。只有从候选库单独开启推断重建后才传 `--applied`。清单、样本和评审标签请保存在本机。详见[配对示例与结果解读](docs/validation/CLASSIFICATION_P3_8_1_20261212.md)。

## 数据文件与备份

以 `-o outputs/library.json` 为例：

```text
outputs/
├── library.json                  # 兼容导出
├── library.audit.json            # 兼容审计导出
├── library.current.json          # 已提交运行的指针和哈希
└── .library.runs/
    └── <run_id>/                 # 游戏库、审计、分类和报告
```

整轮运行完成校验并持久化后才切换指针，读取时核验哈希并使用同一运行的产物。备份需同时保留**指针及其引用的隐藏运行目录**，单独复制平面 JSON 不构成已核验运行。不要编辑已有运行内部文件。

运行包含 `steam_library.audit.json`、`classified.json`、`classified.csv`、`classified.md`、`steam_library_classified.json`、实际校正规则、摘要以及可用快照／探测报告。此示例的失败诊断写到独立 `outputs/.library.failed-runs/` 目录。进程退出后锁文件可能保留，操作系统锁会释放；旧运行不会自动清理。

## 分类与浏览

```powershell
.\.venv\Scripts\python.exe classify_games.py -i outputs/enriched.json
.\.venv\Scripts\python.exe classify_steam_games.py -i outputs/enriched.json
.\.venv\Scripts\python.exe classify_games.py -i outputs/enriched.json --include-type game,demo
.\.venv\Scripts\python.exe steam_picker.py --input outputs/enriched.json --name BioShock --list
.\.venv\Scripts\python.exe steam_picker.py --serve --input outputs/enriched.json --port 8765 --no-browser
```

默认只分类明确为 `game` 的记录；`--include-type all` 包含其他和未知类型。候选输入需显式加 `--allow-candidates`。独立分类脚本写出平面文件，不会替换已核验运行中的冻结分类；需要应用校正时，用 `steam_reclassify.py` 生成新运行。

无论阅读哪种语言的文档，当前页面分类标签都使用中文。发布新运行后刷新浏览器。`--open INDEX` 会在 Steam 中启动游戏，不是预览操作。

v1.4.0 的页面可以按已观察时长、手柄支持、多人模式和所有权筛选。历史时长、旧格式未核验和未知时长可以单独筛选。启动时添加一个或多个 `--also-input other/library.json`，即可在这些库之间切换，选择器会显示各库的掩码账号和运行编号。

要校正已保存的运行，执行 `steam-library picker --serve --input outputs/corrected.json --edit-classification`。点「校正分类」，选择主类并填写依据，预览表格和网页两处变化，确认后会在所选输入路径生成新运行。只要该运行仍是当前运行，「撤回上次校正」就能预览并撤回最近一次网页校正。旧运行会保留。校正随已核验的源库进入补全与重分类结果，同账号在同一输出目标再次采集时也会沿用。暂时缺席的游戏回来后仍采用原校正。其他账号和独立采集目标各自保存规则。手柄及多人筛选只采用已核验 AppID 的字段观察。[校正规则示例](docs/guides/CLASSIFICATION_OVERRIDES.md)

再次从同一源库补全或重分类到已有输出时，程序会根据上次派生时的规则，保留两边对不同游戏的网页校正。如果两边对同一款游戏做了不同修改，或无法从历史记录确定应沿用哪条规则，命令会报告涉及的 AppID，保留目标库的当前运行。可以在两边核对该游戏的规则，或用新的输出路径单独查看源库结果。若把源库的旧备份放回原路径，刷新时会采用还原后的源规则。

分类复核清单已在 main 和 v1.1.0 及后续版本中，v1.0.0 不包含此命令：

```powershell
.\.venv\Scripts\python.exe steam_review_classification.py --input outputs/enriched.json
```

开发商／发行商筛选、首次观察日期和家庭采集已在 v1.2.0 和 `main`，v1.0.0 和 v1.1.0 不包含这些功能。上述安装包命令适用于 v1.3.0 及以后的版本，v1.2.0 使用根目录脚本。用法见[厂商说明](docs/guides/MANUFACTURER_FACETS.md)和[时间分类](docs/guides/TIME_CLASSIFICATION.md)。收藏计划使用 README 中的命令预览和导出，不要交给旧 Node 写回工具。

## 证据与故障排查

应用类型参考客户端、PICS、商店／缓存及历史证据，不能确认时保持未知。时长逐字段保留来源与冲突，区分未知、已知零值和历史值。客户端清单稳定不能解决所有未知时长，也不能证明库全集。

| 现象 | 检查方向 |
| --- | --- |
| `PYTHON_DEPENDENCY_MISSING` | 用运行脚本的同一个虚拟环境 Python 安装依赖 |
| `CLIENT_AUTH_UNAVAILABLE` | 桌面登录不一定有可复用缓存；检查所选账号，或改用 `--login` |
| `CM_CONNECT_TIMEOUT` / `WEB_SESSION_TIMEOUT` | 查看当前阶段与已有网络／代理配置；两者代表不同失败阶段 |
| `OUTPUT_BUSY` | 另一个进程持有输出锁，不要通过删除文件绕过 |
| 页面拒绝候选库 | 获取可信客户端运行，或显式允许浏览候选 |
| 元数据未知或补全为 `partial` | 查看逐应用字段状态和来源错误；缺失不等于不支持 |
| 页面仍显示旧数据 | 核对 `--input`、current 指针并刷新；平面文件不会替换已核验运行 |
| 家庭共享游戏缺失 | v1.1.0 没有家庭来源；v1.2.0 和 `main` 核验并合入符合共享资格的游戏，接口成功仍不证明全集覆盖。详见[家庭采集](docs/guides/STEAM_FAMILIES.md) |

可先运行 `--diagnose` 进行不读取凭据、不联网的检查。已配置的 HTTP(S) 代理会被使用，但不会打印地址或密码。不要分享含密钥的原始认证或代理诊断。详细说明见[审计整改](docs/validation/AUDIT_REMEDIATION.md)、[时间语义](docs/guides/TIME_FIELD_CONTRACT.md)和[版本迁移](RELEASE_NOTES.md)。
