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

### 这次失败影响了正在看的库吗？（开发版）

采集失败时，终端会打印 `.games.failed-runs/<尝试编号>/diagnostic.json` 的路径。
复制其中的 32 位目录名，替换下面的示例编号。用原来的输出路径查询，命令只读本地文件。

```sh
steam-library history diagnose --input games.json --attempt 0ab1274ed3da4d36a23bac167df10e06
```

加上 `--summary` 可查看中文说明和处理建议。命令只检查你指定的失败记录，不会重新采集。若提示已切换到另一次采集，请先核对当前库，旧错误不能说明当前采集失败。

默认输出 JSON。先看 `error_code` 和 `stage`，再看 `relation`。

- `same_baseline` 表示失败时已确认账号和采集范围，当前仍沿用同一次成员采集。比如家庭服务出错后又改过分类，`run_changed` 为 `true`，`collected_at` 仍是原来的采集时间。不能据此推断家庭游戏已移除。
- `different_baseline` 表示当前已是另一次采集，不能用这条旧诊断解释当前成员。
- `unknown` 表示无法确认关联。看 `association` 了解原因，例如未认证、账号冲突、范围变更或缺少原始审计。

发布失败时再看 `publication_target`。`candidates` 表示另存候选文件，自动更新要求已有候选库通过清单校验，且新旧账号编号都已提供并一致。匿名导入请换新输出路径。
显式使用 `--allow-candidates` 会允许候选数据替换指定路径上的正式库，请选独立路径。

新采集的 `collection_baseline` 随审计保存。候选库没有可信基线。旧库不会按文件时间补造记录。
另存的补全或重分类结果、只恢复了校正运行的单代备份，可能仅继承来源信息（`inherited`）。
诊断文件不含 Steam 账号或令牌，也不随单代备份复制。请保留原目录。校验只能检查本地记录的一致性，不能证明实时权益。

### 两次采集之间，哪些游戏和许可变了？（开发版）

```sh
steam-library history changes --input games.json --summary
steam-library history changes --input games.json --appid 2183900
steam-library history changes --input games.json --previous backup-01/games.current.json
```

第一条显示中文摘要。默认输出 JSON，`--appid` 只筛选明细，计数仍覆盖全部应用。第三条指定较早的原始库或备份。
命令只读本地文件。自动对比需要两次成功发布的可信采集，并保留对应的历史文件。程序依据采集时保存的文件哈希查找上一轮，不按目录时间挑选文件。

- `added` 和 `absent` 分别是新增和本次缺席的 AppID。先比较全部应用，再看类型。缺席本身不能证明退款、移除或失去许可。
- `shared_to_account` 和 `account_to_shared` 表示两次许可观测不同。两次都要有同一渠道的可靠证据。家庭中自己和他人都有副本时，本账号许可仍然成立。免费或限时许可也可能属于本账号。
- `ownership_unknown`、`ownership_conflict` 和 `ownership_incomparable` 分别表示缺证、冲突和前后没有共同渠道。客户端看得到游戏并不能单独证明归属。类型从未知变为已知记为 `app_type_resolved`，反向记为 `app_type_unavailable`。
- `evidence_coverage` 统计两次都在的应用。许可清单和家庭库各自记录本次多了或少了该来源证据的数量。归属未知分为本次已确认、仅本次未知和两次都未知。证据冲突及没有共同渠道的情况另计。即使使用 `--appid`，这些数字也覆盖全库。
- `saved_fields` 单独列出共同应用的元数据和分类结果差异。两个运行源于同一次采集时，可用 `--previous` 查看这些本地差异，成员统计仍为 `null`。同一款应用可以同时发生多种变化，不能将事件数相加作为游戏数。

账号、采集范围、时间顺序或原始文件不能核验时，返回 `state=unavailable` 和原因，`counts` 为 `null`。脚本应先检查 `state`。
网页校正和撤回会沿用原采集。补全、重分类和失败尝试不会成为新采集。单代备份不包含更早的文件，可以用两份独立的原始采集备份对比。最近一次采集如果失败，结果仍描述此前的成功采集，失败详情另用 `history diagnose` 查询。

### 在浏览器里核对游戏库（开发版）

```sh
steam-library picker --serve --input games.json
```

页面按本机时间显示最近成功采集和本地校正时间。「查看采集来源」列出各来源状态与记录数，同一应用可能出现在多个来源。只有能关联到本次采集、账号和范围一致的失败才显示提示。未出现提示也可能是缺少可核对的诊断记录。

例如，上次没有取得许可清单，这次恢复后，整库都可能显示「证据变化」。先看哪些来源补齐了，再看「名单、许可或类型变化」。一款应用上次归属未知、本次已确认时，前后仍缺少比较依据，因此保留在「许可待核对」中。若当前库的许可清单仍不完整，页面会提示稍后按相同范围重试。

点击变化数字，按名称或 AppID 查找，展开一行查看前后证据。应用总数相同时也可能有新增和缺席。名单、许可或类型变化按应用去重，证据变化和许可待核对单列，各组可能重叠。筛选「游戏」时采用本次类型，缺席项沿用上次类型。明细与下方的游戏筛选互不影响。

比较使用上面介绍的两次原始采集。历史缺失或损坏时只显示当前库。当前指针指向别的库时会拒绝读取和校正，请保留原来的文件名和相邻运行目录。需要切换时加 `--also-input other.json`，页面只读取启动时指定的库。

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

开发版提供独立入口 `steam-library-history`，与 `steam-library history` 使用相同参数。用 `steam-library picker --input games.json --export-collections --guide-output guides/games.md` 可以指定本地对照清单的位置。省略 `--guide-output` 时仍写入 `steam_collections_guide.md`。这条命令只导出 Markdown，不修改 Steam 收藏。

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
| `--strict` | 要求当前客户端和所有已启用的采集来源成功，包括许可和游玩记录 |
| `--require-source web_api` | 额外要求指定辅助来源成功，可重复 |
| `--pics-timeout 30` | 客户端认证后，最多等 30 秒获取许可。可设 1–110 秒，其他来源独立计时 |
| `--source client` | 选择客户端采集 |
| `--source api` | 仅使用 API，生成候选成员 |
| `--owned-only` | 使用传统 API 过滤，不保证完整性 |
| `--no-store` | 跳过商店元数据请求 |
| `--no-family` | 显式限定为客户端成员，需独立输出路径 |

`main` 的客户端采集还会核验家庭来源，加入符合共享资格的游戏。家庭核验失败会阻止发布；明确未加入家庭属于成功的空来源。可使用 `--require-source family_library`。详见[家庭采集](docs/guides/STEAM_FAMILIES.md)。严格成员策略不要求可选的元数据和时长来源成功。`--strict` 失败不会切换原有 current 指针。

### 为什么还在等待许可

网页授权就绪后，客户端与家庭清单、Web API 核验会和许可缓存（PICS）、游玩记录并行。PICS 可补充归属与应用类型。默认从认证成功后第 30 秒开始，每 15 秒检查一次许可列表和缓存。如果成员来源已经核验，连续两次采样没有可见进展，最早在第 45 秒结束辅助等待。缓存仍在变化时会继续等，最长 110 秒。采样只能反映本地可见进度，上游可能仍在处理请求。

- 只要求成员清单可信，可以用 `--strict-membership`。许可超时会标记本轮降级，未核验的记录不会进入权益判断。
- 需要许可完整，可用 `--require-source licenses`。它和 `--strict`、`--allow-candidate-membership` 默认都保留 110 秒等待上限，跳过提前结束策略。其中候选并集选项本身不强制许可成功。
- 指定 `--pics-timeout` 会覆盖默认等待策略。它只控制 PICS，包括严格模式。要求许可成功时，超时仍会保留原库。

审计的 `client_timing` 以毫秒计时。连接耗时为 `cm_ms`，认证后的总耗时为 `authenticated_ms`。网页授权、网页请求、游玩记录和 PICS 的耗时可能重叠，请勿相加。`PICS_LIST_TIMEOUT` 表示没有及时收到许可列表，`PICS_CACHE_TIMEOUT` 表示已经收到列表，缓存未能及时就绪。出现 `pics_idle_cutoff_ms` 表示本次按采样进度提前结束。严格采集失败时可在本地失败诊断中查看来源错误码和已有计时。

许可包与应用详情分开核验。在 `steam-user` 5.3.0 中，部分 PICS 响应只有 AppID，没有详情正文。桥接会跳过空正文，保留可用的许可包。审计的 `sources.licenses.completeness.missing_appinfo` 统计有效许可关联应用中缺少 PICS 通用详情的数量，包含未返回详情的应用，无法据此判断具体原因。该数量可能包含 DLC 等库外应用。请结合客户端或家庭清单判断名称和类型。仅要求许可完整不会强制获取每一项应用详情。

## 核对名称、类型和来源质量

连续采集时沿用同一输出路径。下面的 PowerShell 命令读取 Windows 本机 Steam 缓存，再查看最近 5 次已发布采集。

```powershell
$cache = Join-Path (Get-ItemProperty 'HKCU:\Software\Valve\Steam').SteamPath 'appcache\appinfo'
steam-library collect --local-session --no-store --strict-membership --appinfo "$cache" -o games.json
steam-library history quality --input games.json --limit 5 --summary
```

- `collect --appinfo` 接受 [v42 分片目录](https://github.com/xPaw/SteamAppInfo#shard-files-version-42) 或旧版 `appcache/appinfo.vdf` 文件（v41）。省略时不读本机缓存。只有已核验成员仍缺名称或类型时才查找。缓存记录须通过 AppID 和二进制摘要校验。工具用条目更新时间判断新鲜度，只采用最近 30 天的记录，文件修改时间无关。缺失、失效、过期的字段保留未知。已有字段、成员、归属和导出的客户端快照保持原样。可在 `provenance` 和 `evidence.local_appinfo` 查看补了什么、缓存何时更新。独立的标签预览仍需 v41 文件。
- 原始采集审计中的 `source_quality.pics.details` 按最终缓存状态统计全部许可应用，每个 AppID 只算一次。后续收到的有效详情优先于先前的空响应。空正文标记只说明观察到了什么。采集器关闭变更列表轮询，不跟随响应中的主机提示，也不重拉整库。`retained_apps` 是许可应用与输出库的交集。其中 `missing_types` 是 PICS 原本缺类型的数量，`resolved_types` 是其他来源补足的数量，`types_from` 列出补足来源。名称也有对应统计。查看全库最终情况时，用 `source_quality.types` 和 `source_quality.names`，仍缺的字段记为 `unresolved`。
- `history quality` 从新到旧沿已校验的历史引用查看同账号、同范围的采集。失败尝试不计入样本，网页校正和撤回也不会重复计数，因此无法据此计算全部尝试的成功率。去掉 `--summary` 可读 JSON，缺失指标为 `null`。默认 5 次，最多 20 次，文件预算 256 MiB。遇到断链时只返回已核验部分，当前指针变动或当前采集无法核验时不返回样本。

### 查询缺失时长和采集稳定性

```sh
steam-library history stability --input games.json --limit 10 --summary
steam-library history stability --input games.json --appid 123 --summary
```

只有个人来源明确返回 0，时长才是零。拥有许可或可从家庭库借用都无法说明你玩过多久。来源正常返回时，也可能没有这款应用或没有总时长字段。如果来源被关闭或请求失败，查询就不完整。页面会解释这些情况，审计文件按来源分别记录。两个个人来源数值冲突时优先显示 Web API，同时保留两份观测。历史快照单独标记。

第一条命令沿用 `history quality` 的核验范围和读取上限，统计覆盖的 UTC 日期、正常及降级发布次数。只有能关联到原采集和对应时间段的本地失败记录才会计入。诊断缺失、损坏或目录项超过 256 个时，统计会注明限制。最近一次匹配失败后恢复正常发布，只能说明采集流程恢复，无法证明所有字段都已恢复，也无法计算全部尝试的成功率。

第二条命令可把 `123` 换成要查的 AppID。去掉 `--summary` 可读 JSON。应用新增和本次未见单独统计，不能据此断定失去许可。来源冲突、历史值和证据不一致的记录不参与分钟数增减比较。程序不会把过去的时长填入本次缺失的记录。两条命令只读，不会启动定时采集。

### 采集有没有跑完？

```sh
steam-library history attempts --input games.json --days 7 --summary
steam-library history attempts --input games.json --days 30 --limit 20
```

即使第一次登录就失败、库文件还没生成，也可以查 `attempts`。它按**请求的输出路径**统计。多个账号共用路径时记录会混在一起，建议每个账号使用独立输出。JSON 中的随机运行编号可以交给 `history diagnose --attempt` 查找已保存的失败诊断。未认证的失败不会因为路径相同就归入当前账号。

命令行参数、路径和运行初始化检查通过后，程序会在获取输出锁前向 `.games.attempts/` 写一份小文件，结束时原子替换。文件保留时间、请求范围、阶段、来源状态、发布目标、结果和固定错误码，不保存账号、凭据、游戏列表、路径或原始异常文本。未确认结束可能表示仍在运行、进程突然退出，或结束记录写入失败。若发布后导出中断，以当前运行指针为准。

默认按开始时间回看最近 30 天，可选 1–365 天。`--limit` 只控制展示的明细数量，默认 10 条，最多 100 条。含家庭库和仅客户端分开统计。正式库发布次数包括正常与降级发布，分母另计失败和退回候选库的尝试。用户取消、锁占用和独立候选导入单列。遇到损坏或未确认结束的记录时不显示比例。目录超过 4,096 项时停止统计。此前版本、参数校验失败和已丢失的记录无法追溯。运行备份不包含这份本地日志。

要判断同账号的库变化，使用 `history stability`。来源覆盖变化、应用本次未见、时长丢失或减少时会提示核对。加 `--appid` 后，如果本次时长未知，可单独查看上一次无冲突的个人时长及观察时间。查到成员缺席、证据不一致或历史核验边界就停止，不把旧值填入本次结果。

### 在浏览器中查看采集历史

运行 `steam-library picker --serve --input games.json`，选择“库健康与采集历史”。请打开原始采集输出或沿用它的网页校正版本。候选库、独立补全与重分类结果，以及无法核验原始采集的旧库，仍可按各自的浏览规则使用。页面只在展开面板后读取历史，关闭面板不影响游戏列表。

- **当前库历史**按相同账号和采集范围回看最近 5、10 或 20 次可核验采集。时间轴中的降级表示有来源不完整。诊断不全时，只显示能核验的关联失败，不推断最近恢复时间。界面显示本机时间，覆盖天数按有采集记录的 UTC 日期计数。只有几个日期的记录不能说明整月稳定。
- **时长记录**可从游戏卡片或面板里的选择框打开。本次未知时，旧的个人时长单独显示，含出处和观察时间。全库覆盖率按所有应用统计，分子是有本次数值的应用，包含明确的零分钟。来源冲突单独提示。许可清单中的详情缺口可能涉及库外应用。
- **采集尝试**回看同一输出位置近 7 或 30 天的日志，最多展示最近 12 条，比例使用整个所选窗口。首次采集失败还没有库时，请直接使用上面的命令行查询。切换账号请使用不同的输出路径。

### 备份和恢复采集尝试

以下命令只处理本地尝试日志。预览、创建副本、核验，再恢复到一个**不存在**的目录。备份和恢复都要完整写出 `--apply` 才会创建文件。

请先创建本机的 `outputs` 目录，或改用仓库外已存在的目录。日志包含活动时间，请勿提交或公开分享。

```sh
steam-library history archive-attempts --input games.json --to outputs/attempts.jsonl
steam-library history archive-attempts --input games.json --to outputs/attempts.jsonl --apply
steam-library history verify-attempts --input outputs/attempts.jsonl --days 30 --summary
steam-library history restore-attempts --input outputs/attempts.jsonl --to outputs/recovered-logs
steam-library history restore-attempts --input outputs/attempts.jsonl --to outputs/recovered-logs --apply
```

备份会重复核对全部记录，接受 1 至 8,192 条已结束的尝试。正在采集、记录损坏或读取过程中发生变化时，请先排查再重试。核验命令检查整个文件的格式、条数和 SHA-256，然后按时间窗口统计。摘要一致只能说明内容自洽，无法证明文件来自谁。

恢复后可用 `steam-library history attempts --input outputs/recovered-logs/games.json --summary` 查询。该路径用来定位日志，恢复不会创建游戏库、合并到现有库或清除原件。超过 4,096 条时，网页和普通目录查询仍会停止统计，请使用 `verify-attempts` 直接查询备份。请使用真实路径和已存在的父目录，避开符号链接、联接点和保留的输出名称。在 macOS 等系统上，若临时目录是链接，请改用解析后的实际路径。非 Windows 平台的目标卷需要支持硬链接。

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

标签对照、置信度、动作与关系等离线实验已整理到[分类研究命令](docs/research/README.zh.md)。日常使用可以跳过。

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
