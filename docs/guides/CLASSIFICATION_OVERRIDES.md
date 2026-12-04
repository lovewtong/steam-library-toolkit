# 按 AppID 校正分类

人工校正只修改分类展示，不改变库成员、应用类型、时长或采集时间。修改名称或使用本地化名称不会影响 AppID 匹配。

包内 `src/steam_library_toolkit/resources/rules/classification_overrides.json` 保存有来源的内置规则；数据目录中的 `classification_overrides.local.json` 保存个人偏好，已被 Git 忽略。可将 `examples/classification_overrides.example.json` 复制到数据目录并命名为 `classification_overrides.local.json` 后编辑。文件必须为 schema_version=1，apps 的键是规范十进制 AppID。源码默认数据目录仍是仓库根目录；安装后默认使用当前工作目录，可用 `STEAM_LIBRARY_HOME` 指定其他目录。

玩法规则必须提供 `main_category`、`reason`，可选 `reference`、`sub`、`vibe`、`intensity`、`slogan`。也可提供 developers/publishers 名称数组；仅校正厂商时可省略 main_category，但仍须 reason，也不能单独填写玩法细项。详见 [厂商维度](MANUFACTURER_FACETS.md)。字符串会去掉首尾空白；不接受重复键、未知字段、空理由、无效 AppID 或时长/成员字段。`intensity` 只能是低、中、高。本地条目整体替换同 AppID 的内置条目，未填写的字段不会暗中继承内置校正。

| main_category（表格） | primary（picker） |
|---|---|
| 射击 | 射击 (FPS/TPS) |
| 动作/冒险 | 动作/冒险 |
| RPG | 角色扮演 (RPG) |
| 策略、模拟经营 | 策略/模拟 |
| 休闲/益智 | 解谜/休闲 |
| 体育/竞速 | 体育/竞速 |
| 独立/其他 | 独立/叙事 |
| 其他 | 其他 |

表格主分类决定 picker 主分类的映射，所以一条校正不会在两个入口分别定义互相矛盾的主分类。基础 genres 映射共用 `src/steam_library_toolkit/classification/rules.py`；五维的 KNOWN 名称启发式仍可优先于 genres，不等于两套输出已完全统一。

主类改变时，未指定的 sub/vibe 重置为“待核对”、intensity 为“未知”，推荐语重新生成。只修改 sub 时，未指定推荐语也重新生成。主类不变时可以保留旧细项，但证据继续标为规则推断，不能当成人工确认。显式提供的字段优先。

classification_evidence.fields 为每个五维字段（表格为 main_category/tags）分别记录 source/state/reason/reference；state 为 reviewed、inferred、unknown 或 generated。只有规则明确提供的字段标 reviewed，reference 只属于这些字段；它表示规则声明的审核范围，不证明引用自身已被程序验证。表格 tags 继续来自规则，主类校正不会把 tags 也标为人工确认。

## 应用到现有库

可先用 [主类待复核清单](CLASSIFICATION_REVIEW_QUEUE.md) 查看保存分类的差异、未知项及名称规则依据，再决定需要校正哪些 AppID。该清单不会自动接受或写入规则。

```powershell
.\.venv\Scripts\python.exe steam_reclassify.py --input steam_enriched.json -o steam_reclassified.json
.\.venv\Scripts\python.exe steam_picker.py --serve --input steam_reclassified.json
```

重建完全离线，需要已有可信客户端成员运行及其 current.json 指针，输出必须独立。每个新运行保存实际命中的 `classification_overrides.json`，纳入产物哈希校验；审计记录 override_count、父运行和 classification_rebuild 操作。五维 JSON 保留 classification_evidence；新增 classified.json 保存完整表格结果与逐字段依据，纳入 manifest 哈希。picker API 及页面的“分类依据”展示各字段状态；旧产物缺少字段证据时不补造人工审核记录。CSV 的既有列保持兼容，理由可在运行规则文件中按 AppID 查询。

修改本地规则不会重写旧运行；必须重新分类或重新采集/补全，再让 picker 使用新目标。独立的两个分类脚本也使用同一规则，但其平面输出不会自动替换 picker 已核验的运行。

## 当前覆盖与限制

从 v1.4.0 起，可以在本地网页逐款校正和撤回，命令见[中文使用说明](../../USAGE.zh.md)。同一次确认同步更新表格和五维分类，每个 AppID 仍采用一条完整规则。会继承上次规则的附加字段，可在「其他已核对字段」中修改或删除过时的理由引用、细项与厂商值。请在预览中查看整条规则。若保存分类与当前版本重算结果有差异，编辑前先对旧库执行一次上述独立重分类。

内置规则现有 310 条。最近一次核对了 117 项曾依赖名称推断的主类，其中 19 项也核实了子类。页面生成推荐语时会使用已经核对的子类，用户填写的推荐语优先展示。[P2 分类复核与样本](../validation/CLASSIFICATION_P2_20261204.md)

此前固定的 155 项复核清单已逐款取得主类依据。12 月 4 日的 P1 批次增加了 25 条主类规则，其中两款来自补充样本。[P1 逐款来源与版本核对](../validation/CLASSIFICATION_FOLLOWUP_20261204.md) · [批次 02 记录](../validation/CLASSIFICATION_BATCH_02.md)

R1 的 31 款中，Petz Catz 2 按 Windows 原版商店与手册确认，Endless halo 按原商店的说明与实机画面确认，另有 4 款沿用历史证据。注册样本覆盖所有内置规则的改名与字段证据检查。早期的“其他 14→3”记录了另一批历史产物。[R1 原始记录](../validation/R1_CLASSIFICATION_REVIEW.md) · [批次 01](../validation/CLASSIFICATION_BATCH_01.md) · [早期核对记录](../validation/CLASSIFICATION_REVIEW.md)

其余 KNOWN 规则仍通过名称推断，匹配时检查词边界并规范化商标和空白。未知时长研究和自动收藏写回仍为后续工作。元数据字段状态、类别 ID 与并发设置见[补全说明](METADATA_ENRICHMENT.md)。
