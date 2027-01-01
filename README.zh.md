# steam-library-toolkit

[![CI](https://github.com/lovewtong/steam-library-toolkit/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/lovewtong/steam-library-toolkit/actions/workflows/tests.yml)
[![许可证：MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

> 采集、审计和整理 Steam 游戏库，支持本地浏览与收藏计划导出。

[English](README.md) | **简体中文**

把 Steam 游戏库导出到本地，补全商店信息，再按玩法、氛围、开发商或发行商筛选。分类不合适时，可以按 AppID 修改规则，也可以将结果导出为收藏计划。

## 目录

- [安全](#安全)
- [背景](#背景)
- [安装](#安装)
- [用法](#用法)
- [版本](#版本)
- [已知限制](#已知限制)
- [文档](#文档)
- [维护者](#维护者)
- [参与贡献](#参与贡献)
- [许可证](#许可证)

## 安全

账号配置放在 `config_local.json`，个人分类规则放在 `classification_overrides.local.json`，这两个文件都已加入 Git 忽略列表。提交问题时，请去掉凭据、Cookie 和个人游戏库数据。

浏览页面只在 `127.0.0.1` 提供服务。本地登录使用已有 Steam 凭据，仅用于当前进程；扫码授权保存在系统凭据存储中。

## 背景

项目最初解决两个问题：`classify_games.py` 缺少运行入口，以及 `GetOwnedGames` 会漏掉部分客户端可见的游戏。现在采集会结合在线客户端清单、许可、Web API 和快照。审计文件记录各来源是否成功，以及字段的来源。

## 安装

使用 Windows，安装并登录 Steam。项目已在 Python 3.12／3.14 和 Node.js 22 下测试。需要安装环境时，可访问 [Python](https://www.python.org/downloads/)、[Node.js](https://nodejs.org/en/download) 和 [Git](https://git-scm.com/downloads) 下载页面。

以下 PowerShell 命令适用于 v1.5.0 标签。如果还找不到此标签，请按[最新公开版](https://github.com/lovewtong/steam-library-toolkit/releases/latest)的说明安装。已有该版本源码时，请在项目根目录从创建虚拟环境开始。

```powershell
git clone --branch v1.5.0 https://github.com/lovewtong/steam-library-toolkit.git
cd steam-library-toolkit
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-tested.txt
.\.venv\Scripts\python.exe -m pip install -e . --no-deps
npm.cmd ci
```

如果使用 wheel 安装包，下载 v1.5.0 的 wheel 后运行 `python -m pip install ./steam_library_toolkit-1.5.0-py3-none-any.whl`。使用客户端采集时，安装或升级 wheel 后请执行 `steam-library node --install` 更新桥接依赖。[下载发行包](https://github.com/lovewtong/steam-library-toolkit/releases/tag/v1.5.0)

源码运行时，默认配置、缓存和输出仍位于仓库根目录；wheel 安装后默认使用当前工作目录。启动命令前设置 `STEAM_LIBRARY_HOME` 可选择其他数据目录，显式 `--input`、`--output` 路径按原有方式处理。详见[安装后的用法](USAGE.zh.md#安装后的命令与数据目录)。

## 用法

以下命令都在项目根目录运行，保持 Steam 在线并登录。

### 采集与浏览

```powershell
.\.venv\Scripts\python.exe steam_collect.py --local-session --no-store --strict-membership -o outputs/library.json
.\.venv\Scripts\python.exe steam_enrich.py --input outputs/library.json -o outputs/enriched.json
.\.venv\Scripts\python.exe steam_picker.py --serve --input outputs/enriched.json --also-input outputs/library.json
```

第一条命令采集游戏库，同时生成审计和分类文件；第二条补全商店信息。大库第一次补全可能需要几分钟，后续会复用缓存。最后一条打开浏览页面，在终端按 `Ctrl+C` 停止服务。

`--strict-membership` 要求取得实时客户端清单，并成功核验家庭来源。只采集客户端时，使用 `--no-family` 和独立输出路径。本地认证失败时，把 `--local-session` 换成 `--login`，改用扫码登录。

在页面切换到 `library.json`，打开「库健康与采集历史」核对时长缺口、来源异常和历次采集。浏览补全后的商店资料时选 `enriched.json`。日志查询和备份见[使用说明](USAGE.zh.md)。

### 修改分类

按[校正规则说明](docs/guides/CLASSIFICATION_OVERRIDES.md)填写 `classification_overrides.local.json`，然后生成新结果：

```powershell
.\.venv\Scripts\python.exe steam_reclassify.py --input outputs/enriched.json -o outputs/corrected.json
.\.venv\Scripts\python.exe steam_picker.py --serve --input outputs/corrected.json
```

还可以查看需要复核的分类：

```powershell
.\.venv\Scripts\python.exe steam_review_classification.py --input outputs/corrected.json
```

采集并补全商店描述后，可以离线查看玩法建议。命令行加 `--descriptions`，或在本地网页按「玩法建议」和「置信度」筛选。浏览时不会改动分类或收藏。[补齐旧库描述和逐款校正](USAGE.zh.md#预览玩法建议)。

有些射击游戏在商店只写了「动作」。可以[用本地 Steam 标签辅助复核](USAGE.zh.md#用本地-steam-标签辅助复核)，查看命中的是哪个标签、排在第几位，以及和描述有没有冲突。

遇到还没有单款校正的游戏，可以[根据商店描述推断主类](USAGE.zh.md#根据商店描述推断主类)，结果另存为一份新库。展开网页里的「分类依据」就能查看命中词和商店类型。判断不合适时，可以逐款预览、校正和撤回。

### 导出收藏计划

在另一个终端中，填写采集账号的 SteamID64：

```powershell
$steamAccount = 'YOUR_STEAMID64'
.\.venv\Scripts\python.exe -B steam_sync_collections.py --input outputs/corrected.json --account $steamAccount --dry-run
.\.venv\Scripts\python.exe -B steam_sync_collections.py --input outputs/corrected.json --account $steamAccount --export-only -o outputs/collections.local.json
```

`--dry-run` 预览计划，`--export-only` 保存 JSON。导出前会检查保存的账号、游戏库和文件哈希，目前不写入 Steam 收藏。

加入 `--group-by developers publishers` 可按厂商分组；`--developer "NAME"`／`--publisher "NAME"` 按完整名称筛选。

可以用 `--first-seen-year 2026 --first-seen-month 10` 按年月筛选，计划支持 `first_seen_year`／`first_seen_month` 分组。这是保存记录中首次观察到客户端或家庭成员的时间，不是购买日期。历史继承和未知值说明见[时间分类](docs/guides/TIME_CLASSIFICATION.md)。

### 帮助

每个脚本都支持 `--help`。遇到依赖问题，可以先运行：

```powershell
.\.venv\Scripts\python.exe steam_collect.py --diagnose
```

这个检查不需要联网。账号选择、快照、缓存设置和故障排查见[进阶用法](USAGE.zh.md)。备份结果时，请同时保留 `.current.json` 指针及其引用的隐藏运行目录。

## 版本

v1.5.0 增加了库健康面板、逐款时长记录和采集尝试日志。可以核对两次采集之间的成员与许可变化，也可以从本机缓存补齐名称和类型。描述分类须显式开启。[v1.5.0 说明、升级与回退](docs/releases/V1_5_RELEASE_NOTES.md)

v1.4.0 支持在网页里校正分类、切换已保存的库，按时长、所有权、手柄或多人支持筛选游戏。`history` 命令可以备份和恢复已核验的运行，也可以先预览、再清理已备份的旧运行。[v1.4.0 说明与升级步骤](docs/releases/V1_4_RELEASE_NOTES.md)

v1.4.0 标签指向 `41028e1`。使用 829 条保存记录完成了安装包升级和回退，公开的六个附件均与冻结文件的校验值一致。[验收结果](docs/validation/V1_4_RELEASE_ACCEPTANCE.md) · [下载核验](releases/v1.4.0-publication.json)

回退到 v1.4.0 时，请使用原版 wheel 和升级前的完整数据备份。[v1.4.0 下载](https://github.com/lovewtong/steam-library-toolkit/releases/tag/v1.4.0)

## 已知限制

- 实时采集已在 Windows 单账号环境测试。Linux 和 macOS 有自动化测试，真实账号登录仍待测试。
- Steam 各来源可能有差异或遗漏。API 和快照降级数据会标为候选；缺失的时长和元数据保留为未知。
- 分类规则可能需要人工调整。开发商和发行商名称默认使用商店信息，也可以自行校正。
- 采集尝试按输出位置统计，可能混合不同账号。请为每个账号设置独立输出目录。多账号切换和临时权益仍待实测。目前浏览页面的分类标签使用中文。
- v1.1.0 可能漏掉 Steam Families 游戏。v1.2.0 加入了经过核验的家庭来源，见[家庭采集](docs/guides/STEAM_FAMILIES.md)和[账号场景](docs/validation/REAL_SCENARIO_VALIDATION.md)；仍不保证全家庭游戏完整或当前均可启动。
- 收藏计划仅支持导出，旧 Node／LevelDB 写回脚本不在支持流程内。
- 暂时无法提供准确购买日期。首次观察日期只描述工具可取得的历史记录。

## 文档

- [文档索引](docs/README.md)
- [进阶用法](USAGE.zh.md) · [Advanced usage](USAGE.md)
- [分类规则](docs/guides/CLASSIFICATION_RULES.md) · [个人校正](docs/guides/CLASSIFICATION_OVERRIDES.md) · [复核清单](docs/guides/CLASSIFICATION_REVIEW_QUEUE.md)
- [离线检验分类质量](USAGE.zh.md#检验分类质量)
- [元数据补全](docs/guides/METADATA_ENRICHMENT.md) · [开发商与发行商](docs/guides/MANUFACTURER_FACETS.md)
- [收藏计划](docs/guides/STEAM_SYNC_README.md) · [时间字段](docs/guides/TIME_FIELD_CONTRACT.md) · [时间分类](docs/guides/TIME_CLASSIFICATION.md)
- [发布说明](RELEASE_NOTES.md) · [稳定版范围](docs/releases/STABLE_RELEASE_SCOPE.md)
- 测试记录：[性能](docs/validation/R2_PERFORMANCE_BASELINE.md)、[Windows 使用流程](docs/validation/R3_WINDOWS_ACCEPTANCE.md)、[Bug 修复](docs/validation/AUDIT_REMEDIATION.md)
- [当前账号场景](docs/validation/REAL_SCENARIO_VALIDATION.md) · [v1.3.0 范围](docs/releases/V1_3_RELEASE_PLAN.md)

详细说明和测试记录目前主要使用中文。

## 维护者

[@lovewtong](https://github.com/lovewtong)。问题和建议可以提交到 [Issues](https://github.com/lovewtong/steam-library-toolkit/issues)。

## 参与贡献

报告问题时，请附上执行的命令、预期结果和错误信息。欢迎提交 PR。修改代码后运行：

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

修改命令或功能时，请同步中英文 README 和使用说明。评审和发布流程见[贡献指南](CONTRIBUTING.md)，敏感问题见[安全报告方式](SECURITY.md)。

依赖审计会访问公开的漏洞数据库。Python 审计、SDK 依赖覆盖的原因和兼容检查见[依赖维护](docs/guides/DEPENDENCIES.md)。[十二月审核](docs/validation/COMPREHENSIVE_AUDIT_20261202.md)记录了 v1.3.1 包含的修复和待验收事项。

根目录的八个 Python 脚本仍可直接运行。源码在 `src/steam_library_toolkit/`，包括浏览器页面、Schema、内置规则和 Node 桥接。示例在 `examples/`，开发检查工具在 `tools/`，离线实验在 [research/](research/README.md)，已停用的工具保留在 `legacy/`。详见[仓库结构](docs/ARCHITECTURE.md)。

## 许可证

[MIT](LICENSE) © 2026 Steam Collections Contributors。
