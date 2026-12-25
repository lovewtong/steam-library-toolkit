# Offline classification research / 离线分类研究

[中文命令](../docs/research/README.zh.md) · [English commands](../docs/research/README.md) · [Reports / 报告](../docs/research/reports.md)

## 简体中文

这里保存用于复现实验的脚本、评审页面模板和固定样本。日常采集、浏览和分类校正无需运行这些实验。开发环境的安装步骤见[贡献指南](../CONTRIBUTING.md)。

在仓库根目录运行以下命令。第一条用固定样本复核标签预览，第二条运行研究回归。

```sh
python research/scripts/benchmark_tag_holdout.py --summary
python -m tools.run_tests research
```

- `scripts/` 内的评审脚本会读取同目录的 HTML 模板。
- `tests/fixtures/` 存放研究专用样本和实验参数。部分历史报告锁定了文件哈希。
- 产品和研究共用的样本保留在 [tests/fixtures/](../tests/fixtures/)。共享评测函数保留在 [tools/](../tools/)。
- Python 测试仍从仓库根目录的 [tests/](../tests/) 发现。分组清单见 [research_modules.txt](../tests/research_modules.txt)。

旧版本中的研究命令使用 `tools/<脚本名>.py`。在当前版本改用 `research/scripts/<脚本名>.py`，原参数不变。复现特定提交的结果时，请使用该提交对应的命令和样本。

## English

This directory contains scripts, review templates and frozen inputs for offline
experiments. The installed application does not need these files. See the
[contributing guide](../CONTRIBUTING.md) for setup. Run the two commands above
from the checkout root to replay a tag benchmark and run the research tests.

Keep HTML templates next to the scripts that read them. Research samples and
parameters live in `tests/fixtures/` here. Several reports pin file hashes.
Shared inputs stay in the top-level [tests/fixtures/](../tests/fixtures/) and
shared evaluation helpers in [tools/](../tools/). Python test modules stay in
the top-level [tests/](../tests/) for full discovery.

For research commands copied from older releases, replace `tools/<name>.py`
with `research/scripts/<name>.py` and keep the arguments. When reproducing a
historical result, use the commands and inputs from its recorded revision.
