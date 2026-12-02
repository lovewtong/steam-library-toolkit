# v1.3.1 候选升级与回退验收

2026-12-02 在 Windows 上验收 `39c7b55335ed1c0bbeb74ddaa16ea22d73ff24ed`（tree `633f094e4fed3e7bed5a387de619045804baa0f4`）。这个提交在审核后的修复、Windows Python 3.12 兼容修改上加入 1.3.1 版本号和双语说明。此前试制的 `0f67d1b` 已作废。

## 构建

从该提交导出源码 ZIP，逐文件核对归档内 187 个 Git blob。从归档构建 sdist，再由 sdist 构建 wheel。另行直接构建 wheel，56 个包文件逐字节一致。重新计算安装内容的 SHA-256 并与 `build-info.json` 对照后，在全新 Windows Python 3.14.2 环境安装正式 wheel，`pip check`、Node 22.19.0 托管依赖安装和 `collect --diagnose` 均成功。安装版 producer 返回 `build_status=verified`。

| 项目 | SHA-256 |
| --- | --- |
| 候选 wheel | `078b13525c469046c05e8a5c54910b0d6833e63fcfaf347cd8c36bfea11d1069` |
| 安装内容 build ID | `36e8dead53708211e9a2161c28e348e05c45f365c4f230de650d84177223234b` |
| v1.3.0 正式 wheel | `475e71b2b7009b9d09be294312fc5408bd2fdac0b58bc98516b42b73ac9fcf29` |

## 升级与恢复

1. 从 v1.3.0 原有运行复制 current 指针、完整隐藏运行目录和兼容导出。核对 14 个文件的 SHA-256，逐一验证 manifest 内容。
2. 在隔离环境安装已公布哈希的 v1.3.0 正式 wheel。旧软件读取旧库，核验该运行 producer 的 build ID 与实际安装内容一致。
3. 在同一环境升级为 v1.3.1，读取旧库，执行 `steam-library reclassify` 写入新输出。按 AppID 核对所有原始业务字段，含来源、时长、首次观察时间和权益。除了新生成的 `run_id` 外，829 条数据的哈希全部一致。新审计正确引用旧 producer。
4. 表格、Picker 和收藏计划都返回相同的 818 款游戏。441 条共享记录、460 条未知时长保持一致。在数据副本应用个人分类规则，再撤回并重建，完整的分类内容恢复。
5. 降级并重新安装原 v1.3.0 正式 wheel，以旧软件读取旧备份，与升级前的比对结果一致。再次核对原件和备份的 14 个文件，哈希全部匹配。

本次数据使用 v1.3.0 当时保存的真实历史运行。实际安装版完成了数据迁移演练。当前账号的权益变化、其他平台登录和全库商店补全性能另需对应场景的证据。

## 附件

该 SHA 的远端验证可在 [Offline contracts](https://github.com/lovewtong/steam-library-toolkit/actions/runs/46907128069) 和 [Dependency audit](https://github.com/lovewtong/steam-library-toolkit/actions/runs/46907128213) 查看。合并或发布时应核对两个运行的最终结果。

六件附件于北京时间 2026-12-03 00:07:57 公开发布，分别是源码 ZIP、sdist、wheel、双语说明、脱敏验收记录和 `SHA256SUMS.txt`。使用匿名 HTTPS 请求重新下载公开页面与六件附件，下载字节逐一匹配本地冻结文件，校验清单中的五条摘要也与附件相符。标签指向文首的候选 SHA，发布前主线与标签各有六项 CI 检查通过。[候选清单](../../releases/v1.3.1-candidate.json) · [发布核验](../../releases/v1.3.1-publication.json)
