# Security / 安全报告

## English

Please do not publish credentials or a working exploit in an issue or pull
request. This includes Steam tokens, cookies, API keys, QR authorization data,
local account files and full library/audit exports. Reproduce with synthetic
data when possible; share only the affected version, platform and sanitized
error details in public.

As checked on 2026-12-02, this repository has private vulnerability reporting
disabled and does not list a private security contact. If GitHub's **Report a
vulnerability** option becomes available on the repository's Security tab, use
it. Otherwise, open a non-sensitive issue asking the maintainer to establish a
private reporting channel. Do not include the exploit, account data or payload
in that request. Wait for the private channel before sending those details.

Once a private channel is available, useful details include the affected commit
or release, prerequisites, minimal reproduction, observed impact and any safe
workaround. Avoid testing against other users or accounts without permission.
If a credential has already been exposed, revoke or rotate it through the
provider; removing it from a comment or commit does not make it secret again.

There is no published security support or response-time commitment. Please
identify the exact version you tested; a release tag or passing CI is not a
security guarantee. Dependency checks consult current advisory databases, and
their coverage is described in the [dependency guide](docs/guides/DEPENDENCIES.md).

The browser server is intended for local use on `127.0.0.1`, not for public
hosting. Keep local account files and exports outside shared repositories.
Git ignore rules and the secret scanner are useful checks, but do not replace
reviewing the files you upload. Collection plans are export-only in the
supported workflow; the older writeback tools under `legacy/` are outside it.

## 简体中文

请不要在公开 Issue 或 PR 中粘贴凭据或可直接利用的攻击细节。这包括 Steam
token、Cookie、API key、二维码授权数据、本地账号文件，以及完整游戏库和
审计导出。尽量用虚构数据复现；公开内容只保留版本、系统和脱敏错误信息。

2026-12-02 核查时，仓库未启用私密漏洞报告，也没有公布私密安全联系渠道。
如果仓库 Security 页面之后出现 **Report a vulnerability**，请使用该入口。
否则，可先发一个不含敏感内容的 Issue，请维护者提供私密渠道。此时不要附
漏洞利用步骤、账号数据或攻击载荷，待私密渠道建立后再发送。

私密报告中请说明受影响的提交或版本、触发前提、最小复现、实际影响和可用的
临时规避方法。未经许可不要对他人或他人的账号进行测试。凭据一旦泄露，
应通过对应服务撤销或更换；只删除评论或提交不能恢复其保密性。

目前没有公布安全维护期限或响应时限承诺。请注明实际测试的版本；发布标签
和 CI 通过都不是安全保证。依赖审计的范围和限制见
[依赖指南](docs/guides/DEPENDENCIES.md)。

网页服务用于 `127.0.0.1` 本地访问，不应作为公网服务部署。账号文件和导出
数据不要放进共享仓库。Git 忽略规则和扫描工具不能代替上传前的人工检查。
当前受支持的收藏流程仅导出计划，`legacy/` 中的旧写回工具不在其中。
