# Steam Library Toolkit v1.5.0

[中文](#中文) · [English](#english)

## 中文

### 从一次采集查到具体游戏

在本地浏览器中打开**原始采集库**，选择「库健康与采集历史」。如果同时打开了补全库，请先切回采集库。

- **当前库历史**回看同账号、同采集范围最近 5、10 或 20 次已核验的采集。展开明细可以检查来源、许可清单等待时间和应用详情缺口。分类校正与撤回不会增加采集次数。
- **时长记录**把本次未知与明确的零分钟分开。本次未知时，如果能追溯到可信的个人记录，页面会把旧值、来源和时间单独列出，不会回填本次结果。
- **采集尝试**按输出位置查看近 7 或 30 天的记录，可能包含不同账号和认证前失败。不同账号请使用不同目录。日志损坏或有未确认结束的尝试时，页面暂停计算发布率。

首次登录就失败也可以用 `steam-library history attempts --input games.json --summary` 查询。若已有失败诊断，使用 `steam-library history diagnose --input games.json --attempt <运行编号>` 检查它是否与当前库相关。

### 采集、补全与分类

- 客户端采集核对本人和 Steam 家庭清单。`--strict-membership` 允许辅助来源降级。需要许可来源成功时加 `--require-source licenses`。`--pics-timeout` 可单独设置许可等待上限，范围为 1–110 秒。使用 `history changes`、`history quality` 和 `history stability` 核对成员、来源和时长变化。
- `collect --appinfo` 可从本机 v41 文件或 v42 分片目录补齐**已核验成员**缺少的名称和类型。它不会新增成员或更改许可归属。标签预览仍需 v41 文件。
- 用 `review --descriptions` 查看已保存的商店玩法依据。要按描述推断主类，显式执行 `reclassify --use-descriptions` 并另存结果。已校正的主类优先。研究模型不参与默认分类。重建后请检查分组，收藏计划仅供导出。

### 从 v1.4.0 升级或回退

1. 保留旧环境和原版 wheel。退出采集和编辑，复制完整数据目录，包括指针、隐藏运行目录、个人规则和配置。备份留在本机。`history backup` 只复制一轮运行。
2. 用 Python 3.12 或更高版本在独立环境安装 v1.5.0。下方 PowerShell 示例假设已有下载的 wheel 和完整数据副本 `data-copy`，其中的采集输出为 `games.json`。仅查看历史无需登录 Steam。
3. 旧库缺少可核验的采集基线时，部分历史功能不可用。可在新目录重新采集建立基线。回退时打开新终端，切回 v1.4.0 环境和升级前的数据目录。

```powershell
python -m venv .venv-150
.\.venv-150\Scripts\python.exe -m pip install .\steam_library_toolkit-1.5.0-py3-none-any.whl
.\.venv-150\Scripts\python.exe -m pip check
$env:STEAM_LIBRARY_HOME = (Resolve-Path .\data-copy).Path
.\.venv-150\Scripts\steam-library.exe history list --input .\data-copy\games.json
.\.venv-150\Scripts\steam-library.exe picker --serve --input .\data-copy\games.json
```

本次依赖补丁将 urllib3 的最低版本提高到 2.8.1，Node.js 桥接锁定 undici 6.29.2。仅更新 Python 包不会刷新已安装的 Node 依赖。需要客户端采集时，在上面的终端按 `Ctrl+C` 停止浏览服务，安装 Node.js 22 后运行以下两条命令。即使 v1.4.0 已安装过桥接依赖，也要在实际使用的数据目录重新运行 `steam-library node --install`。自定义 Node 目录时请保留对应设置。源码用户改用 `npm.cmd ci`。只使用快照、Web API 或本地库时无需 Node。

```powershell
$env:STEAM_LIBRARY_NODE_HOME = Join-Path $env:STEAM_LIBRARY_HOME '.steam_node'
.\.venv-150\Scripts\steam-library.exe node --install
```

### 日志与已知限制

`steam-library history archive-attempts` 备份采集尝试，`steam-library history verify-attempts` 校验并查询备份，`steam-library history restore-attempts` 将日志恢复到新目录。备份和恢复默认预演，完整指定 `--apply` 才创建副本。日志不能恢复游戏库。目录查询最多 4,096 项，备份支持 1–8,192 条已结束的有效记录。超出目录上限时直接查询备份。内置 SHA-256 用于检查内容一致性，无法证明备份来源。

Steam 各来源可能遗漏游戏或个人时长。家庭清单中的游戏不一定随时可玩。多账号切换、Linux 与 macOS 真实登录、系统断网恢复、自然权益变动和连续 7 天或 30 天的稳定性仍待验证。

## English

### Follow a collection down to one game

In the picker, select the **original collection** and open **库健康与采集历史**. If you opened an enriched copy as well, switch back to the collection first.

- **当前库历史** shows up to 5, 10 or 20 verified collections for the same account and scope. Expand a row to inspect sources, license wait time and missing application details. Edits and undo operations do not add collections.
- **时长记录** distinguishes a missing observation from an explicit zero. If the current value is unknown, the picker shows any verified prior value, source and time separately. It leaves the current value unchanged.
- **采集尝试** covers the last 7 or 30 days at one output location. Attempts can include different accounts and failures before authentication. Use a separate directory for each account. Damaged or unfinished records suppress publication rates.

Even if the first login failed, try `steam-library history attempts --input games.json --summary`. If the collector saved a diagnostic, use `steam-library history diagnose --input games.json --attempt <run-id>` to check whether it relates to the current library.

### Collection, enrichment and classification

- Client collection checks the personal and Steam Families lists. With `--strict-membership`, auxiliary sources may degrade. Add `--require-source licenses` to require a successful license source. Set `--pics-timeout` to limit that wait to 1–110 seconds. Use `history changes`, `history quality` and `history stability` to inspect membership, sources and playtime over time.
- `collect --appinfo` can fill missing names and types for verified members from a local v41 file or v42 shard directory. Membership and license attribution stay unchanged. Tag previews still need the v41 file.
- Run `review --descriptions` to inspect saved store evidence. To infer categories from descriptions, explicitly run `reclassify --use-descriptions` with a separate output. Reviewed primary categories take precedence. Research models stay outside the default classifier. Check the groups after rebuilding. Collection plans are export-only.

### Upgrade from v1.4.0 or roll back

1. Keep the old environment and wheel. Stop collection and editing, then copy the entire data directory, including pointers, hidden run directories, personal rules and configuration. Keep this backup private. `history backup` copies one run.
2. Use a separate Python 3.12 or newer environment. The PowerShell example above assumes the wheel and a complete data copy under `data-copy` with a collection called `games.json`. Reading history requires no Steam login.
3. Older libraries without a verifiable baseline may lack history features. Collect to a new directory to start a baseline. To roll back, open a fresh terminal and switch to the v1.4.0 environment and pre-upgrade data directory.

This dependency patch raises the urllib3 minimum to 2.8.1 and pins undici 6.29.2 in the Node.js bridge lockfile. Updating the wheel alone leaves an existing Node runtime untouched. For client collection, stop the picker with `Ctrl+C`, install Node.js 22 and run the second PowerShell block above in the same session to refresh the isolated runtime. Repeat `steam-library node --install` in the data directory you will use, even if you prepared it under v1.4.0. Keep any custom Node directory setting for that installation. From a source checkout, run `npm.cmd ci` instead. Snapshots, Web API-only collection and local browsing need no Node runtime.

### Attempt logs and limitations

Use `steam-library history archive-attempts` to copy the log, `steam-library history verify-attempts` to verify and query the archive, and `steam-library history restore-attempts` to recover the log in a new directory. Backup and recovery default to a preview and require the full `--apply` flag to create a copy. A log cannot restore a game library. Directory queries stop above 4,096 entries. Archives support 1–8,192 valid, completed records. Query the archive directly above the directory limit. The embedded SHA-256 checks consistency without authenticating the source.

Steam sources can omit games or personal playtime. A family listing cannot guarantee playability. Real account switching, Linux and macOS sign-in, system-level connectivity recovery, natural access changes and continuous 7- or 30-day operation still need validation.
