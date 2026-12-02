# Contributing / 参与贡献

## English

Bug reports and small, focused pull requests are welcome. Describe the command
you ran, your Python/Node/OS versions, what you expected and what happened.
Use synthetic examples where possible. For security problems, follow
[SECURITY.md](SECURITY.md) before opening a public issue.

Work on a branch from `main`. The supported workflow is collection, audit,
metadata enrichment, classification corrections, local browsing and collection
plan export. Plans do not write collections to Steam. Changes to `legacy/`
must not silently make those older writers part of the supported workflow.

### Set up and check a change

Use Python 3.12 or later and Node.js 22. From a source checkout on Windows:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip==26.3
.\.venv\Scripts\python.exe -m pip install -r requirements-tested.txt
.\.venv\Scripts\python.exe -m pip install -e . --no-deps
.\.venv\Scripts\python.exe -m pip install build==1.6.1
npm ci

.\.venv\Scripts\python.exe -B -m unittest discover -s tests -p "test_*.py"
npm test
.\.venv\Scripts\python.exe tools/check_secrets.py
.\.venv\Scripts\python.exe tools/check_docs.py
.\.venv\Scripts\python.exe tools/check_distribution.py
git diff --check
```

On Linux/macOS, use `.venv/bin/python` in place of the Windows executable.
The tests use synthetic data and local HTTP servers; they do not require Steam
login. Installation and distribution checks download dependencies. The
distribution check builds temporary source/wheel archives, checks private-file
exclusion and exercises commands from the installed wheel.

Add a regression test for a behavior change or reproduced bug. Preserve the
root command compatibility entries and packaged resources. Keep the English
and Chinese README/usage instructions in sync when changing commands. Dependency
changes also need the Node and Python audits in the
[dependency guide](docs/guides/DEPENDENCIES.md).

### Make the evidence reviewable

In a pull request, explain the user-visible problem, the resulting behavior,
the checks you ran and any remaining limits. Include the commit and relevant
environment for results; if testing an uncommitted tree, say so. Keep changes
small enough to review and separate unrelated fixes.

Local tests, remote CI and live account validation are different evidence.
The configured CI matrix covers Python 3.12 on Windows/Linux/macOS and Python
3.14 on Linux. A local pass does not mean that remote jobs ran, and an offline
test does not prove Steam authentication, Families or entitlement changes work.
Live checks need an authorized account, isolated output paths and a sanitized
record of the scenario. Never commit account configuration, tokens or personal
library exports.

Before merging, review the diff and the CI results for the exact candidate.
The main branch requires a pull request, a branch up to date with main,
passing checks and resolved review threads. Under the single-maintainer policy,
the required independent approval count is zero. Force pushes and deletion are blocked.
Release checks and old acceptance records are linked from the
[documentation index](docs/README.md). Previous results apply to their recorded
versions, not automatically to a new candidate.

## 简体中文

欢迎提交问题和范围明确的 PR。报告问题时，请写明执行的命令、
Python/Node/操作系统版本、预期结果和实际结果，尽量用虚构数据复现。
涉及安全问题时，先阅读 [SECURITY.md](SECURITY.md)，不要直接公开细节。

从 `main` 新建分支。当前支持的流程是采集、审计、元数据补全、分类校正、
本地浏览和收藏计划导出；计划导出不会写入 Steam 收藏。不要通过修改
`legacy/`，悄悄将旧写回工具变成受支持的主流程。

上方命令可在 Windows 的源码目录中完成开发安装和检查；Linux/macOS
请将 Python 路径改成 `.venv/bin/python`。测试使用虚构数据和本地 HTTP
服务，无需登录 Steam；安装和分发检查需要下载依赖。分发检查会在临时目录
构建源码包和 wheel、检查私有文件是否被排除，并验证安装后的命令。
依赖改动还需执行[依赖指南](docs/guides/DEPENDENCIES.md)中的两类审计。

修改行为或修复已复现的问题时，请补相应回归测试，保留根目录旧命令入口
和包内资源。命令或用法变化需要同步更新中英文说明。PR 应说明问题、
改后的行为、验证结果和仍有的限制；结果应注明提交和环境，未提交的工作区
验证也要如实标明。无关改动请分开提交。

本地测试、远端 CI 和真实账号验证分别记录。当前 CI 配置覆盖三个系统的
Python 3.12，以及 Linux 的 Python 3.14。本地通过不代表远端已运行；
离线通过也不代表认证、家庭共享或权益变化已经实测。真实测试需使用已授权
账号、独立输出目录，并保留脱敏记录，不提交配置、凭据或个人游戏库数据。

合并前复核具体候选的差异和 CI。主分支要求经过 PR、同步最新主线、通过必要检查，
并解决评审讨论。按单人维护模式，独立批准数为 0。禁止强推和删除主分支。
发布和验收记录见[文档索引](docs/README.md)；历史结果只适用于其中注明的版本。
