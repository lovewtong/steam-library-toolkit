# v1.4.0 发布验收

v1.4.0 于北京时间 2026-12-04 21:26:55 公开发布。标签指向提交 `41028e1f2b2dfa3a8b863d28771a159848692b52`，源码树为 `22967619df93aef337ab1b078dca4ab33fac15ce`。[版本与下载](https://github.com/lovewtong/steam-library-toolkit/releases/tag/v1.4.0) · [候选清单](../../releases/v1.4.0-candidate.json) · [公开下载记录](../../releases/v1.4.0-publication.json)

## 安装包

源码 ZIP 中的 198 个文件逐个与该提交的 Git blob 匹配。从源码 ZIP 构建 sdist，再从 sdist 构建 wheel。直接从同一份源码构建的 wheel 含有相同的 59 个包文件。独立重算的内容哈希与安装包声明一致。

| 校验项 | SHA-256 |
| --- | --- |
| v1.4.0 wheel | `61b96a3b67775c4f2e9a4d7eb332a864d9bc32b94885e7e6a0c0be301d1e6c2b` |
| 安装内容 build ID | `262f2ce3e902673df137c566ddd6f819f36c700dd3fb6948291e29b52ac9227e` |
| 升级与回退使用的 v1.3.1 wheel | `078b13525c469046c05e8a5c54910b0d6833e63fcfaf347cd8c36bfea11d1069` |

在 Windows 的全新 Python 3.14.2 环境安装 v1.4.0 wheel 后，`pip check` 通过。使用 Node 22.19.0 安装托管依赖后，`collect --diagnose` 确认客户端桥接模块可用。

## 从 v1.3.1 升级再回退

在同一隔离环境先安装 v1.3.1 正式 wheel，再升级到 v1.4.0。新版本读取旧库，在独立目录重建分类，并保留已有的个人规则。按 AppID 核对 829 条库记录的业务字段，818 款游戏、441 条共享记录和 460 条未知个人时长记录均与升级前一致。表格和网页的分类只在三个 AppID（349040、998940、1541840）上发生变化，与这两个版本的内置规则变更完全吻合。

使用 v1.4.0 的 `history backup` 和 `history restore` 将重建后的当前运行恢复到新目录。原指针、备份指针、恢复指针逐字节一致，两份副本中清单列出的 11 个文件均通过 SHA-256 校验。重新安装 v1.3.1 后，旧版本能读回升级前备份，并复现原先的个人校正。升级前核验的 14 个原件及备份文件哈希仍然匹配。

另在 835 条记录的真实库副本上通过网页接口预览、应用分类校正。重复重分类保留了两款游戏各自的修改。源库撤回后，再次补全保留目标库的独立校正。两边对同一款游戏作出不同修改时，重分类和补全均提示冲突，当前指针和已有运行保持原样。这一轮使用 1 个已有缓存条目。源指针和产物共 12 个文件，前后哈希一致。

## 远端检查及公开下载

主线提交和标签分别通过 Linux、macOS、Windows 上的 Python 3.12，Linux 上的 Python 3.14，以及 Python 和 npm 两项依赖审计。四个测试环境均通过分发检查。[主线测试](https://github.com/lovewtong/steam-library-toolkit/actions/runs/47341103625) · [主线依赖审计](https://github.com/lovewtong/steam-library-toolkit/actions/runs/47341103591) · [标签测试](https://github.com/lovewtong/steam-library-toolkit/actions/runs/47343033792) · [标签依赖审计](https://github.com/lovewtong/steam-library-toolkit/actions/runs/47343033718)

匿名 HTTPS 请求读取了公开发布页与全部六个附件。每个附件与冻结文件逐字节一致，`SHA256SUMS.txt` 中列出的五个摘要也逐一匹配。另外匿名下载了 GitHub 自动生成的标签源码 ZIP，按相对路径对齐后，全部 198 个文件的内容哈希与冻结源码匹配。[标签源码 ZIP](https://github.com/lovewtong/steam-library-toolkit/archive/refs/tags/v1.4.0.zip)

单账号 Windows 家庭库的历史证据和本次离线升级演练分别记录。第二账号切换、其他系统的实际 Steam 登录、Steam 客户端离线恢复和实际撤权仍待实测。
