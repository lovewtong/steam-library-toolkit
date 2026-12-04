# Steam Library Toolkit v1.4.0

## 中文

### 游戏库与分类

- 用 `steam-library picker --serve --input games.json --edit-classification` 打开可编辑的库。选中游戏，填写校正依据，预览表格与网页中的分类，再确认保存。每次编辑都会生成一个新运行。只要这次编辑仍是当前运行，就可以在网页上撤回。
- 刷新派生库时，`enrich` 和 `reclassify` 按 AppID 比较源库、目标库与上次同步的规则。两边分别校正不同游戏时，两项修改都会保留。双方对同一游戏作出不同修改，或旧数据缺少判断撤回所需的历史时，命令报告 `BROWSER_RULES_CONFLICT` 和涉及的 AppID，当前库保持原样。可以核对两边的规则，也可以换一个输出路径查看源库结果。
- 在启动网页时添加 `--also-input other/games.json`，即可切换指定的库。选择器显示掩码账号和运行编号。页面增加了游玩时长、所有权、手柄与多人支持筛选，未知值可以单独查看。内置规则补充了《隐形守护者》《古剑奇谭网络版 海外版》和《火影忍者 疾风传 终极风暴4》的分类。

### 升级、备份与回退

从 v1.3.1 升级前，保存旧 wheel，复制整个数据目录，包括 `*.current.json`、隐藏的运行目录、个人规则和配置。在单独的 Python 3.12 或更新环境中安装 v1.4.0，先在数据副本上试用。下面是 Windows PowerShell 的例子，假设当前目录里有下载的 wheel，`data-copy` 是升级前复制的库。

```powershell
python -m venv .venv-140
.\.venv-140\Scripts\python.exe -m pip install .\steam_library_toolkit-1.4.0-py3-none-any.whl
.\.venv-140\Scripts\steam-library.exe history list --input .\data-copy\games.current.json
```

在装有 v1.4.0 的环境里，用 `steam-library history backup --input games.json --to backup-01` 备份当前运行。用 `steam-library history restore --input backup-01/games.current.json --to recovered` 恢复到新目录。两步都会核验文件清单和哈希。要清理已备份的旧运行，先用 `history prune` 预览，再决定是否加 `--apply`。这些备份包含账号和库数据，请妥善保存。完整数据目录备份还可保留个人配置及其他运行。回退时切回 v1.3.1 环境，或在另一环境重新安装 v1.3.1 wheel，使用升级前的备份。

现有真实账号验收覆盖 Windows 单账号和两款指定的 Steam 家庭游戏。其他系统真实登录、第二账号切换、Steam 客户端离线再上线和实际撤权仍待验证。逐款分类复核仍可继续使用网页校正。

## English

### Library and classification

- Open the editor with `steam-library picker --serve --input games.json --edit-classification`. Select a game, enter the reason for your correction and preview the table and browser categories together. Applying an edit creates a new run. You can undo it in the browser while that run is current.
- When refreshing a derived library, `enrich` and `reclassify` compare each AppID’s source and destination rules with the last sync. The refreshed library keeps edits to different games from both copies. If the two copies changed the same game differently, or an older run lacks the history needed to interpret an undo, the command reports `BROWSER_RULES_CONFLICT` with the affected AppIDs and keeps the current output. Compare the rules or choose a new output path to inspect the source results separately.
- Pass `--also-input other/games.json` when starting the picker to switch between the specified libraries. The selector shows each masked account and run ID. Filters now cover playtime, ownership, controller support and multiplayer, with separate options for unknown values. The built-in rules also update three games, AppIDs `998940`, `1541840` and `349040`.

### Upgrade, backup and rollback

Before upgrading from v1.3.1, keep the old wheel and copy the entire data directory, including `*.current.json`, hidden run directories, personal rules and configuration. Install the v1.4.0 wheel in a separate Python 3.12 or newer environment and try it with the data copy. The PowerShell example above assumes the wheel is in the working directory and the copied library is under `data-copy`.

In the v1.4.0 environment, use `steam-library history backup --input games.json --to backup-01` to back up the current run. Use `steam-library history restore --input backup-01/games.current.json --to recovered` to restore it to a new directory. Both commands verify the file list and hashes. To clean up a previously backed-up run, preview with `history prune` before adding `--apply`. Keep these backups private because they contain account and library data. A full data-directory backup also preserves configuration and other runs. To roll back, use the original v1.3.1 environment or reinstall its wheel in a separate environment, then open the pre-upgrade backup.

Live account checks cover one Windows account and two named Steam Families games. Live login on other systems, switching to a second account, Steam client offline recovery and revocation of access still need real-world verification. Individual games remain open to manual review in the picker.
