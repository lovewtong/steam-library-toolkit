# 主类待复核清单

这是 v1.0.0 之后的首批分类质量改进：先把待核对的对象及证据列清楚，再人工判断是否需要修改。它不自动把表格与 picker 的差异判为错误，不批量接受名称推断，也不修改库、规则或 Steam。

## 查看与导出

```powershell
# 只读预览；默认展示前 20 项，不创建报告、锁文件或输出目录
.\.venv\Scripts\python.exe -B steam_review_classification.py --input outputs/v1/reclassified.json

# 全量保存到新的本地文件；limit 只控制终端展示，不截断导出
.\.venv\Scripts\python.exe -B steam_review_classification.py --input outputs/v1/reclassified.json --limit 10 -o outputs/review/queue-01.json
```

输入可以是库输出路径或 `.current.json`，必须有完整的已核验客户端成员运行、表格 `classified.json`、五维分类和冻结的校正规则。候选集合、可疑缩减、损坏或混合运行会被拒绝；老运行缺少所需产物时，应先按原流程采集或离线重建到独立输出。这里只分析保存时的分类，不读取当前个人规则、不重新认证或请求商店。

报告包含原 run_id、指针摘要、原 producer、成员观察时间、每个 AppID 的保存名称/genres、两套分类、字段依据及当时应用的人工规则。不导出完整账号或时长；但游戏清单和规则理由仍可能属于个人数据，应保存在被 Git 忽略的 `outputs` 目录。报告不是校正规则文件，不能直接覆盖 `classification_overrides.local.json`。

## 排序与含义

| 优先级 | 入队原因 | 需要判断的事情 |
|---|---|---|
| P1 | `primary_disagreement` | 表格主类映射到 picker 名称后仍不同；可能来自两套规则取舍，不一定有一方错误 |
| P1 | `primary_unknown` | 至少一方主类未知，或明确缺少依据 |
| P1 | `evidence_missing` | 保存产物缺少主类字段证据，不能补造“已审核” |
| P2 | `name_heuristic` | 五维主类依赖名称规则，需要核对确切 AppID 和玩法依据 |
| P3 | `primary_unreviewed` | 至少一方主类尚未人工确认，例如 genres 推断 |

“其他”有两种情况：缺少依据时的默认兜底会按 `primary_unknown` 入队；两套主类都明确标为 `reviewed` 的“其他”是有意的编辑选择，不再仅因名称为“其他”入队。例如开发纪实数字书仍保留采集到的应用类型，只人工确认其分类。其他差异、缺失证据和未知状态的入队条件不变。

原因允许重叠，汇总不能简单相加当作游戏总数。同优先级按 AppID 排序，方便重复核对。当前只做**主类复核**：未入队表示两套主类一致且都标记人工确认，并不证明 sub/vibe/intensity/slogan 或多人、手柄字段全部正确。

`reviewed` 表示保存规则声明的人工核对范围，不代表工具核验了引用来源。该工具不访问这些引用，也不为用户作出玩法判断。

## 在网页中逐款复核

本地网页和 `review --descriptions full` 核对同一份运行清单、账号、状态、AppID、分类产物及冻结规则。网页只加上每款待复核游戏的判断、命中词和来源信息，不下发完整描述或整份复核报告。旧库没有表格或冻结规则时仍可浏览已保存的五维分类，不能使用网页校正。有旧版描述记录时先[重新提取描述依据](METADATA_ENRICHMENT.md#玩法描述与离线建议)。

```powershell
.\.venv\Scripts\python.exe steam_picker.py --serve --input outputs/described.json
```

1. 从「玩法建议」选择「建议改类」，按置信度、厂商或名称缩小范围。对照命中词，点商店链接核对玩法和版本。同名游戏按 AppID 区分。
2. 默认只读。需要校正时停止服务，在同一命令末尾加 `--edit-classification` 重新启动。选「采纳建议」或「保留原类」，填写理由。若已有厂商等附加规则，也要核对并保留仍然适用的内容。
3. 点「预览变化」，检查表格主类、网页主类和受影响的细项。修改输入后须重新预览。只有确认后才生成新运行。保留原类也会改变字段依据。证据相互矛盾时，可关闭对话框，继续保留原推断。
4. 保存后先查看运行号和告警。若回读失败，请刷新核对，不要重复提交。最近一次校正仍是当前运行时，可在列表上方点「撤回上次校正」，再预览并确认。撤回也会新建运行。

## 用个人规则文件校正

1. 从 P1 开始按 AppID 核对作品身份和可靠玩法来源，同时查看报告里的两套结果及理由。
2. 确认需要改动时，依照 [AppID 校正说明](CLASSIFICATION_OVERRIDES.md) 编辑个人规则，写明 `main_category`、`reason`，只提供实际核对过的细项；无法判断的项目继续保留未知或推断。
3. 使用 `steam_reclassify.py --input 原库 -o 新库` 离线发布到独立输出，让 picker 指向新库，再对新库生成一份新的复核清单。不要修改旧运行内的分类文件或冻结规则。
4. 对比新旧清单的 run_id 和差异。已经解决的主类项会退出队列；原报告和原运行保留原判断，便于撤销或审查。

导出只接受新路径，拒绝已有文件、来源库兼容副本路径（即使副本缺失）、项目配置/校正规则、运行目录及 `.current.json` 保留路径。完整写入并刷盘临时文件后再次检查源指针，以同目录硬链接原子创建目标，绝不替换已有项；即使其他进程在检查后创建同名文件，也会失败并保留对方内容。两个并发导出只有一个能成功。文件系统不支持硬链接时明确失败，需改用支持的本地目录，不回退到可能覆盖目标的写法。默认预览无需写入，`-B` 用于抑制 Python 字节码缓存。

队列数量表示仍需核对的主类数量。已确认主类的游戏也可能有未经核对的细项。参见[高置信建议逐款复核记录](../validation/CLASSIFICATION_P3_5_20261212.md)和[中置信建议与多类别冲突的取舍](../validation/CLASSIFICATION_P3_6_20261212.md)。

## 查明描述为什么没有命中

在源码目录运行下面的命令，统计完整模式的待复核队列。默认只读取已保存的运行，输出汇总 JSON。表格中的主类来自该次运行。缺少描述、历史记录和规则版本过旧都单独计数，只有有效描述没有留下命中词才计入 `no_signal`。

```powershell
.\.venv\Scripts\python.exe -B tools/analyze_description_gaps.py --input outputs/described.json
```

要进一步区分词表缺口和语境过滤，先在查看正文前确定分组并单独保存文件的 SHA-256。分组文件是本地 JSON，四个键各对应一组整数 AppID，必须恰好覆盖这次运行的全部待复核项，每项只出现一次。以下示例适用于只有四款游戏的队列。

```json
{"dev":[101],"holdout":[102],"reserve":[103],"deferred":[104]}
```

只传 `--cohorts` 可先核对人数和 `cohorts_sha256`。加入 `--cache-dir` 时，用事先保存的摘要核对分组。不要根据临时改过的文件重新生成摘要。

```powershell
$frozenHash = Get-Content -Raw outputs/cohorts.sha256
.\.venv\Scripts\python.exe -B tools/analyze_description_gaps.py --input outputs/described.json --cohorts outputs/cohorts.json --cohorts-sha256 ($frozenHash.Trim()) --cache-dir outputs/cache
```

工具只读取开发组（`dev`）未命中项的本地商店描述。传入缓存根目录，工具会同时查找普通缓存和 `descriptions-v1`，不会联网、更新缓存或保存分类。请用独立的普通文件保存缓存副本。分组与队列不符、缓存文件使用符号链接或硬链接、找不到同次观察、缓存相互矛盾或运行指针变化时，整次统计失败。应检查原来的运行、分组和缓存副本。

核对来源时同时查看运行指针摘要、分组摘要和 `development_text.text_sha256`。最后一个值只标识这一次重放的开发组文本。旧审计只保存观察时间、字段状态和命中词等证据，无法单独证明正文逐字未变。保留原始缓存文件摘要可另行核对。分组清单和缓存含个人数据，请留在本地。

参见[一次完整的未命中分析](../validation/CLASSIFICATION_P3_7_1_20261212.md)。
