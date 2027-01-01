# v1.5.0 发布验收

公开时间（UTC）为 2027-01-01T13:28:19Z。下载和复现本次构建请使用 `v1.5.0` 标签。

[发行页与下载](https://github.com/lovewtong/steam-library-toolkit/releases/tag/v1.5.0) · [升级与回退步骤](../releases/V1_5_RELEASE_NOTES.md) · [候选清单](../../releases/v1.5.0-candidate.json) · [公开下载记录](../../releases/v1.5.0-publication.json)

## 源码与安装包

| 标识 | 值 |
| --- | --- |
| 带注释标签对象 | `73c19fd906e9a14face4ae950418809c2799cdac` |
| 标签指向的提交 | `6ff93789e4c08b76b0047aca8a636ad7bd5a7507` |
| Git 文件树 | `b27accd243e95604f572e79f32e45fe321a97da0` |
| v1.5.0 wheel 的 SHA-256 | `0b8cfea6784e186a76c435418f9f85a79e98b428a242b7bf566588b8c37fc3dc` |
| 安装内容的 SHA-256 | `75f64eff42fb76270eaaafe9efcca0c23b377e4d50f5da0f61b2116d31b04c9e` |
| 回退使用的 v1.4.0 wheel 的 SHA-256 | `61b96a3b67775c4f2e9a4d7eb332a864d9bc32b94885e7e6a0c0be301d1e6c2b` |

源码 ZIP 的 822 个文件逐个与冻结提交中的 Git blob 匹配。Python 源码包（sdist）包含这 822 个受版本控制的文件。从 sdist 构建 wheel，再与从同一份源码直接构建的 wheel 对照，85 个包文件的内容一致。独立重算的安装内容哈希与 wheel 声明一致。

在 Windows 的全新 Python 3.14.2 环境安装 wheel 后，`pip check` 通过。Node.js 22.19.0 下，`steam-library node --install` 和 `steam-library collect --diagnose` 验证了桥接依赖。10 组安装命令和 8 个旧源码入口均通过检查。解包 sdist 后运行 Python 测试，1,479 项通过，3 项因 Windows 符号链接权限跳过。Node 测试 104 项通过。

## 真实采集和补全

在 Windows 上使用同一个 Steam 账号，在独立目录中完成了默认采集、严格成员采集、关闭 Web API 采集和故障恢复后的严格来源采集。四次成功采集得到相同的 AppID 集合和许可归属。两款指定的借用游戏均显示为家庭共享。关闭 Web API 时，仅由该来源证明的零分钟记录变为未知。恢复来源后，这些记录重新显示为零分钟。

只为采集进程指定拒绝连接的回环代理，出现预期的 `NO_USABLE_SOURCE`。失败没有替换当前指针和库文件，认证前的失败也没有归到任一账号。恢复正常网络参数后，严格采集成功。

同一输入用两个工作线程完成冷、温缓存补全。两次均为 `partial`，商店未找到或返回 AppID 不匹配时保留原字段。两轮的成员、许可和个人时长一致。用本机 v42 缓存在内存副本中模拟字段缺失，过期条目未被采纳。v41 与 v42 另有 14 个合成用例通过。

## 升级、回退和恢复

在同一隔离环境完成 v1.4.0 → v1.5.0 → v1.4.0。按 AppID 核对旧库，业务字段、个人校正和未知时长均保留。重新分类会应用新版内置规则，升级前应保留完整数据副本。回退后旧版从升级前的备份读回原库和个人校正。模拟托管 Node 依赖安装失败后，原运行目录内容未变。

分别将库运行和采集尝试日志恢复到新目录，原始库文件及指针未变。日志按记录核对，恢复后的 JSON 格式可与原文件不同。合成测试验证了 4,096 条仍可实时统计，4,097 和 8,192 条需归档后查询，8,193 条超出归档和恢复上限。

浏览器测试用三个模拟账号覆盖分类预览、应用、撤销、过期页面冲突和切换后的历史显示。只读计时使用真实库副本和桌面 Chromium，手机宽度通过调整浏览器视口模拟。

## 持续集成与公开下载

主线通过 Linux、macOS 和 Windows 的 Python 3.12 测试、Linux 的 Python 3.14 测试以及 Python 和 npm 依赖审计。在发布标签上重跑以上六项检查，全部通过。

[主线测试](https://github.com/lovewtong/steam-library-toolkit/actions/runs/53109810098) · [主线依赖审计](https://github.com/lovewtong/steam-library-toolkit/actions/runs/53109810184) · [标签测试](https://github.com/lovewtong/steam-library-toolkit/actions/runs/53143855004) · [标签依赖审计](https://github.com/lovewtong/steam-library-toolkit/actions/runs/53143854977)

匿名访问发行页和最新版本入口，两者均指向 v1.5.0。六个附件下载后逐字节核对，内容和 SHA-256 与冻结候选一致。校验清单列出的另外五个附件也全部通过。另行下载 GitHub 自动生成的标签源码 ZIP，去掉各自的顶层目录后，822 个文件的路径和内容逐一相符。

GitHub 匿名 REST API 当时已达到请求上限。发行 ID、标签对象和文件树由已登录的 GitHub CLI 另行核对。网页及下载核验全程未使用登录凭据。

测试只覆盖单个 Windows 账号和有限时间内的样本，无法证明完整的 Steam 权益覆盖率或长期成功率。第二个真实账号切换、Linux 与 macOS 的实际登录、系统级断网恢复、自然权益撤销和连续 7 天、30 天观察仍待验证。
