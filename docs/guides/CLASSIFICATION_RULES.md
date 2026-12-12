# 游戏库分类维护规则

最近游玩在 CSV/Markdown 中独立显示历史/未知/未核验状态，并保留来源和观察时间；不使用总时长状态代替日期状态。字段定义、零时间戳含义和 API null 契约见 [TIME_FIELD_CONTRACT.md](TIME_FIELD_CONTRACT.md)。

## 数据来源与流程

1. **采集**：Windows 已登录 Steam 时运行 `python steam_collect.py --local-session --no-store --strict`，核验客户端清单，并结合 Web API、许可与游玩记录生成库和来源审计。其他授权方式见 [README.md](../../README.md)。
   - `config_local.json` 为可选本地配置，不提交；无需为客户端授权配置 API Key。带账号的采集/审计产物也应留在本地。
2. **分类**：运行 `python classify_games.py`，优先加载 `steam_library.current.json` 指向的库并校验整轮产物，做主分类 + 多标签，输出：
   - `game_library_classified.csv`：表格数据，便于 Excel/脚本处理。
   - `game_library_classified.md`：Markdown 表格，便于文档展示。
   - 本文件：分类体系与维护规则说明。

默认只分类明确的 `game`，两个 Python 分类入口共用类型筛选逻辑。需要 Demo 时使用 `--include-type game,demo`。客户端不可用时采集默认另存候选库，分类候选需显式 `--allow-candidates`。自定义采集输出需通过 `-i` 指定，例如 `python classify_games.py -i steam_live_test.json`；不指定会读取默认库。

## 分类体系

- **主分类**：每款游戏仅一个，用于粗分（如 射击、动作/冒险、RPG、策略、模拟经营、休闲/益智、体育/竞速、独立/其他、其他）。
- **标签**：可多个，用于细粒度描述（如 单人、多人、合作、手柄、剧情、Roguelike、开放世界、像素/复古、恐怖、回合制、卡牌 等）。

## 如何修改分类结果

1. **改规则**：主类、标签和五维分类的实现都在 `src/steam_library_toolkit/classification/` 下，见下表。
   - **主分类**：按共用优先级对完整 genres 标签进行忽略大小写的精确匹配，不对名称做子串匹配。优先级：射击、RPG、策略、模拟、体育/竞速、动作/冒险、休闲/益智、独立/其他；无可识别标签为其他。该粗分类优先级是编辑选择，不是官方唯一分类。
   - **标签**：单人、多人、合作和手柄依据功能或布尔字段判断。玩法关键词只检查标题和每个类型，不跨字段拼词。Steam 集换式卡牌、回合通知等平台功能不参与玩法判断。
2. **改数据做实验**：存在运行指针时，直接修改平铺 `steam_library.json` 不会改变分类输入；修改运行目录中的文件则会导致哈希校验失败。请将库复制为独立文件（如 `library_manual.local.json`），确保旁边没有同名 `.current.json`，通过 `python classify_games.py -i library_manual.local.json` 单独测试。它属于人工编辑的实验输入，不再是已核验的采集结果；不要覆盖原运行目录。正式调整分类时优先修改规则并重新生成。
3. **手动覆盖**：使用 classification_overrides.local.json 按 AppID 校正并离线重建，见 [人工校正](CLASSIFICATION_OVERRIDES.md)。不要在分类入口另加一套特例。

## 规则定义位置

| 内容     | 位置 |
|----------|------|
| 主分类规则 | `classification/rules.py` → `GENRE_RULES` |
| 玩法词语和边界 | `classification/rules.py` → `GameplayText` |
| 标签规则 | `classification/tables.py` → `TAG_RULES` |
| 五维细分 | `classification/five.py` → `sub_from_name_and_genres` |
| 内置单款玩法依据 | `resources/rules/gameplay_evidence.json` |

上表路径相对于 `src/steam_library_toolkit/`。英文词按完整词或短语匹配，忽略大小写和常见连字符差异。比如 `Sports` 不会命中 `RTS`，`Returns` 不代表回合制。中文“灵魂”不能单独支持“类魂”。卡牌标签包括实际使用卡牌的辅助玩法，例如用线索牌还原事件。单有 `Deckbuilder` 仍可能描述骰子或物品构筑。

内置玩法依据按 AppID 精确匹配，可提供一个附加标签、一个细分或两者。每条记录写明判断理由，默认引用该 AppID 的公开商店页，其他来源使用 `reference` 指定。结果保留在 `classified.json` 的 `classification_evidence.fields.tags.appid_evidence` 和五维结果的 `fields.sub` 中。两者仍标为推断，不会确认主类或移出主类复核队列。显式人工细分优先。重建过程离线读取这些依据。

旧运行可继续查看。如需使用新规则或继续网页校正，请用 `steam-library reclassify --input steam_library.json -o rebuilt.json` 生成独立运行，核对后再选用。

内置 AppID 细分仅在五维分类没有命中已有名称规则、且推断主类不为“其他”时生效。手动更改五维主类会重置原细分，显式填写的人工细分始终优先。

## 玩法建议

默认只用开发者描述做[离线复核](METADATA_ENRICHMENT.md#玩法描述与离线建议)。`description-v3` 分别检查简介与长说明。每段每类至多保留一条证据，明确的类型短语优先。命中词可能是规范化表达，不能当作商店原文引用。局部上下文可排除部分帧率设置、否定句和附属玩法，例如 `FPS unlocker`、`not a puzzle game` 和“融入俯视角射击的塔防游戏”。复杂否定、比喻和多种玩法的主次仍需人工判断。

遇到没有列明类型的描述，程序还会寻找同一句中相距较近的成对操作。例如「选择职业」和「分配属性」可为 RPG 提供线索。只匹配到其中一项，或分别出现在简介和长说明里，都不成立。组合操作只用来提示复核，保存的是预定义短语，不保留中间的自由文本。具体规则见 [mechanics.py](../../src/steam_library_toolkit/classification/mechanics.py) 和 [descriptions.py](../../src/steam_library_toolkit/classification/descriptions.py)。

网页的「玩法建议」按完整模式展示[待复核清单](CLASSIFICATION_REVIEW_QUEUE.md#在网页中逐款复核)。采纳建议和保留原类都需要提供依据、预览并确认。确认主类不会自动确认细分流派、氛围、强度或推荐语。[高置信建议的逐款取舍](../validation/CLASSIFICATION_P3_5_20261212.md)列出了保留原类和暂缓判断的例子。

只有一个类别命中且主类未经确认时，程序才考虑改类建议。出现多个类别时记为冲突。射击通常只从动作/冒险提出。若商店明确列有动作类型，且简介直接提及射击玩法，其他主类也可收到建议。仅出现 FPS 或 TPS 缩写不足以放宽这一限制。

| 置信度 | 所需依据 |
|---|---|
| 高 | 简介与长说明同类，两段都有明确类型短语，且商店类型或名称支持该类 |
| 中 | 简介支持，未达到高置信度条件 |
| 低 | 仅长说明有明确短语，另有类型、名称或相关策略标签佐证 |

名称与商店类型只作旁证。`Indie` 不能佐证视觉小说。卡牌、即时战略、回合制标签只为策略提供弱支持，不能单独提至高置信度。单独出现在长说明里的 FPS、TPS、RTS、城市建造等弱词不推荐改类。导出文件的 `support` 列出支持来源，`suggestion_confidence` 只统计有改类建议的项目。以上等级没有做概率校准。[样本与回归结果](../validation/CLASSIFICATION_P3_4_20261212.md)

「射击游戏」或类魂风格词重复出现时，仍需核实核心玩法。商店的动作类型可以佐证把动作/冒险细化为射击。原类是策略或 RPG 时，即便同时有动作标签，改为射击的建议最高为中置信度。视角来自明确的第一人称、第三人称、俯视或侧视射击表述。出现不同视角时显示多视角，只有缩写或旧网页主类时显示未知。

## 可选的 Steam 标签证据

在复核或网页命令上指定 [`--appinfo`](../../USAGE.zh.md#用本地-steam-标签辅助复核)，才会读取本地应用缓存。上文的描述判断仍保留在 `description_preview`。额外的 `tag_preview` 使用独立的[玩法标签表](../../src/steam_library_toolkit/classification/tag_preview.py)，与表格分类器生成的中文标签分开。

只检查原始前五位，多个同类标签只算一次。只有标签时建议为低置信度，描述也命中同类时为中。缺少有效玩法标签时沿用描述判断。已确认主类受保护。网页按综合判断筛选和预填，确认时仍需人工说明理由。详见[缓存范围和时效](../validation/CLASSIFICATION_P3_8_2_20261212.md)。

`tag-preview-v1` 遇到多个主类就保留冲突。`tag-preview-v2` 仅在以下条件同时满足时保留一条中置信度的原描述建议。有效描述只指向一个主类，简介有明确的玩法词，前五位中恰有两个已识别的主类，其中一类有对应的具体标签，另一类的所有匹配标签都在下表允许的范围内。

| 简介中的玩法 | 必需的同类标签 | 可并存的另一类标签 | 额外要求 |
| --- | --- | --- | --- |
| 平台解谜 | Puzzle Platformer | Platformer、2D 或 3D Platformer、Precision Platformer、Metroidvania | 无 |
| 视觉小说 | Visual Novel 或 Interactive Fiction | Dating Sim | 无 |
| 回合制策略或战术 | Turn-Based Strategy 或 Turn-Based Tactics | Strategy RPG、Tactical RPG | 长说明也明确写回合制策略或战术，商店类型支持策略，原建议为高 |
| 第一或第三人称射击、刷宝射击 | Looter Shooter | Action RPG、MMORPG | 长说明也须明确写第一人称射击、第三人称射击或刷宝射击，商店类型支持动作，原建议为高 |

出现第三类、另有不兼容的玩法、描述本身互相冲突，或已经有名称特例或已采用的描述推断时，这些组合都不能解除冲突。旧导出按保存的版本重放。标签不参与自动写回。详见[新旧规则对照和反例](../validation/CLASSIFICATION_P3_8_4_20261212.md)。

## 离线推断

显式执行 [reclassify --use-descriptions](../../USAGE.zh.md#根据商店描述推断主类) 时，两套分类使用同一份判断。除高置信度外，还要求有效且未截断的描述、已核验的商店类型来源、正确的 AppID 和当前成员资格。仅有标题旁证不能自动应用。已有单款主类校正和五维名称规则不会被推断覆盖。所有改动另存为新运行。

- 表格的 `fields.main_category` 和五维的 `fields.primary` 都保存 `source=description_rules`、`state=inferred`、原主类、命中词、旁证、视角、规则版本、商店引用及观察时间。主类变化时重置推断细项并重新生成推荐语。推断不会写入校正文件或移出复核队列。
- 审计的 `description_policy` 标识本次模式。`classification.description_inferred` 统计实际改类，`description_unavailable` 统计全部参与分类的游戏中缺少当前有效描述的数量。后者包含已校正游戏，分母与复核队列不同。
- 网页的「分类依据」解释当前主类。「玩法建议」显示待评估的候选及暂缓原因。查看、校正、撤回、另存表格与导出收藏计划时，使用该次运行的分类。旧的射击分组名称继续沿用，防止已有收藏计划出现第二个同义组。
- 策略和模拟经营在网页上共用「策略/模拟」。在推断库中只确认表格主类时，原先因改类而重置的细项仍待核对。明确填写的细项优先，撤回后恢复原有判断。

详见[未见游戏的推断和回归](../validation/CLASSIFICATION_P3_7_20261212.md)，其中分别统计了建议、实际改类和人工复核范围。

## 输出字段说明

- **game_library_classified.csv / .md** 包含：游戏名、appid、总时长、最近游玩日期、主分类、标签（多标签用分号/顿号分隔）、是否多人、是否手柄支持；CSV 的 `run_id` 列与 Markdown 中的运行编号标记用于追溯采集版本。
- 总时长优先使用 Web API，其次为独立客户端时长来源，历史快照仅作历史证据。未知、明确 0 分钟、正时长和历史值分别显示，不把缺失时长当作 0；最近游玩来自 `rtime_last_played`（若有）。多人/手柄由商店数据推断，`--no-store` 采集可能缺少这些元数据。字段来源与冲突详情见采集审计和 `playtime_evidence`。

CSV 新增数值列 `playtime_minutes`（未知为空）及 `playtime_status`（unknown/known/historical），原 `playtime` 继续用于人读。`--include-type game, demo` 与 `game,demo` 等价。Action 不再直接代表射击，Indie 不再直接代表休闲；KNOWN 标签在生成时去除首尾空格。

CSV 面向表格软件导入：文本单元格去除前导空白后若以 `=`、`+`、`-` 或 `@` 开头，或原文以制表符/换行符开头，导出时会在原文前加单引号，避免作为公式解释。普通文本与数值列保持不变；原始库和分类 JSON 不改名。脚本需要精确原文时应读取 JSON，不要从 CSV 反推名称。

`steam-library picker --export-collections` 的 Markdown 收藏清单使用与 `--list` 相同的筛选结果，包含筛选条件、运行编号、成员观察时间及所选 AppID。空结果会导出明确的空清单，不退回整个库；`--intensity 未知` 可筛选尚未确定强度的游戏。

Markdown 表格和收藏清单把游戏名称、厂商、标签与分组标题作为普通文本输出：换行合并为空格，HTML 和 Markdown 标记转义，避免名称拆散表格或变成链接、图片。库与分类 JSON 保留原文。

旧格式库在分类和浏览前共用字段检查：AppID 必须唯一且有效；名称若存在必须是字符串；genres/categories 可缺失、为 null 或字符串数组。缺失的可选字段和未知时长仍可读取；格式错误会返回 `CLASSIFICATION_INPUT_INVALID`，不生成部分分类结果。

`steam-library picker --open` 在系统拒绝启动或找不到链接处理程序时返回非零退出码。退出码 0 表示链接已交给系统处理，实际能否启动仍由 Steam 判断。
