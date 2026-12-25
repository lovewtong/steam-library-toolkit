# ID2-3.6　哪些 RPG 值得重新核对？

**维持表格现有分类，只提供复核线索。** [上一轮](CLASSIFICATION_ID2_PRIORITY_20261217.md)的组合模型会把部分原本与评阅相符的 RPG 改成动作或射击。新加的分数门槛和文案检查能减少这种损失，也会错过可纠正的游戏。两批样本的取舍不同，暂不接入默认分类或写回。

## 复算

在源码目录用项目的 Python 环境运行，无需 Steam 登录、网络、模型下载或新依赖。

```powershell
python research/scripts/benchmark_rpg_guard.py
python research/scripts/benchmark_rpg_guard.py --summary
python research/scripts/benchmark_rpg_guard.py --review second
python research/scripts/benchmark_rpg_guard.py --explain 5641410
python research/scripts/benchmark_rpg_guard.py --input examples/id2-rpg-guard.json
python -m unittest discover -s tests -p "test_rpg_guard.py"
```

- [复算工具](../../research/scripts/benchmark_rpg_guard.py)默认输出历史回放、两批新样本、年份和标签组，以及分歧的事后核对 `review_audit`。空组为 `null`。`--summary` 只报两批的总体比较。
- `--review first` 和 `--review second` 列出组合模型与内置表格的所有可复核分歧。按支持改类的检查项数和分数绝对值降序，同分用固定散列。两种检查共用特征，不能当作两次独立投票。保留两项都不支持的分歧。反向改成 RPG 的情形另列，未验证反向保护。
- `--explain` 显示单个公开样本的原类、候选、分数贡献、命中线索和各方案的假设结果。`--review`、`--explain` 和预测过程都不读取评阅答案。所有结果均为离线对照，`suggestion` 恒为 `null`。
- `--input` 可换成[匿名示例](../../examples/id2-rpg-guard.json)同格式的新游戏。传入 `current`（A 动作/冒险、S 射击、R 角色扮演，或 T、P、M、N、D、未知 `-`）及符合研究条件的五个不重复正整数标签。可选 `short_description`、`about_the_game` 英文文字和布尔值 `protected`。人工已定类的样本需显式设为 `true`。此入口只跑轻量版，定位短介、长介首尾中的句和分句。不会读取用户校正、游戏名称或 AppID。未观察到线索时无法推断游戏里没有该机制。

## 如何降低误改的代价

复用[内置表格规则](../../research/scripts/priority_table.py)和商店类型得到当前主类。已知名称、内置 AppID 校正或明确受保护的记录保持原类。原类在候选之外也不改。这里的候选限定为动作/冒险与 RPG、射击与 RPG。仅保护从 RPG 转出的方向。反向仍沿用旧预测，这两批组合模型的复核队列里没有反向样本。

| 方案 | RPG 与模型有分歧时如何处理 |
| --- | --- |
| retain | 保留当前表格主类 |
| baseline | 假设直接采用旧二选一模型的选择，用来测量风险 |
| threshold | [分数门槛](../../research/scripts/rpg_guard_model.py)要求偏向动作或射击的分数严格超过历史参考点 |
| evidence | [初版文案检查](../../research/scripts/rpg_guard.py)要求有对应动作或射击活动。否定、敌人行为、可选内容等受限证据不能独立支持改类。遇到语境冲突、主动选择成长路线或多项成长信号时保留 RPG。单项提示还需超过门槛 |
| control | 第一批后加入[玩家操作检查](../../research/scripts/rpg_control.py)。自动攻击或手动与自动并存时暂缓。扩充近战、跳跃和瞄准等表述，实时战斗等宽泛提示还需超过门槛，单独的装备提示减弱。与 threshold 和 evidence 分别比较 |

沿用 185 款历史样本上的岭回归和已有参数。轻量版 `profile` 使用文案和标签。组合版 `combined` 额外使用 TF-IDF 和 MiniLM 的八类名次差。把训练编号按 `SHA256("id2-36-fold-v1:" + 十进制编号)` 排序，位置从 0 开始对 5 取余。每折只用其余四折拟合，汇总参考主类为 RPG 的 62 个折外分数。取升序第 `ceil(0.9 × (62 + 1)) = 57` 个，分别为 0.6100823688 和 0.4626747769。正分越大越倾向动作或射击。折间模型有差异，新旧人群也不同，这些值没有概率或覆盖保证。

## 抽样与评阅

- 从无需登录的美国区英文 Steam 商店公开搜索页取已发行且日期不晚于 2026-12-18 的作品。前五标签中含 4231，或含 122 且无 4231，其余强标签只指向 A 或只指向 S。仅用于研究，122 的正式映射未改。两批都先固定方法、打乱顺序，再看限长文案，遮去编号、标签与模型结果并尽量遮名。正文仍可能泄露名称。先保存单次 AI 评阅，再运行推理。允许主类在候选外或无法判断，另记是否可主动决定成长路线。
- 第一批先排除 15,710 个旧编号，按发行日倒序查 40 个窗口。各层按 `SHA256("steam-id2-36-v1:" + 编号)` 升序。122 两组各取 36，4231 两组上限各 12，实际只有动作组 10 款。对照 1,411 款旧样本的名称、系列及文案关联，排除 1 款。结果用于开发 control。
- 第二批在查看新文案前固定 control，并排除含首批搜索窗口在内的 16,405 个编号。换用英文名称倒序和不同偏移查 24 个窗口。按 `SHA256("steam-id2-36-b:" + 编号)` 升序，122 两组各取 22，4231 上限各 8，实际未取得。44 款中 1 款缺英文文案，未补样。与 1,493 款历史样本比对，排除 2 款关联作品。
- 关联排查沿用前轮规则，仍可能漏掉同系列。主类评阅和模型主要依据同源文案，尚无独立人工或实际游玩验证。未见过指本项目训练和前轮采样窗口未使用这些编号，无法排除预训练模型接触过相关内容。

| 窗口 | 抽到 | 可读 | 排除关联后 | 2025 年及以后发行 | 能给出主类 | 参考在候选内 | 当前类可参与对照 | 原已相符的 RPG |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 第一批 | 82 | 82 | 81 | 68 | 61 | 50 | 77 | 11 |
| 第二批 | 44 | 43 | 41 | 6 | 35 | 34 | 39 | 6 |

两批共保留 122 款，26 款主类未知。原表格分别有 75/81、36/41 为 RPG。特意取容易冲突的游戏，组合与年份差异很大。第二批仅 3 款较新的游戏能给出主类。两个窗口都缺 4231 与射击交叉样本。这里无法判断全库准确率、未来新作效果或其他语言的表现。

## 组合模型的取舍

新增指原来与评阅不同、假设改后相符。损失指原来相符、改后不同，本表损失全部来自 RPG。改后仍错与未知改动另计。漏纠为原本不符却仍未改对的总数，含改后仍错。相符分母包含能给出主类的全部游戏，保留候选外的结果。

| 批次 | 方案 | 新增 | 损失 | 改后仍错 | 未知改动 | 漏纠 | 相符 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 第一批 | retain | 0 | 0 | 0 | 0 | 48 | 13/61 |
| 第一批 | baseline | 32 | 3 | 4 | 13 | 16 | 42/61 |
| 第一批 | threshold | 26 | 2 | 1 | 6 | 22 | 37/61 |
| 第一批 | evidence | 15 | 1 | 0 | 1 | 33 | 27/61 |
| 第一批 | control（开发回放） | 24 | 1 | 0 | 2 | 24 | 36/61 |
| 第二批 | retain | 0 | 0 | 0 | 0 | 27 | 8/35 |
| 第二批 | baseline | 22 | 3 | 1 | 4 | 5 | 27/35 |
| 第二批 | threshold | 14 | 0 | 1 | 2 | 13 | 22/35 |
| 第二批 | evidence | 9 | 0 | 1 | 2 | 18 | 17/35 |
| 第二批 | control | 11 | 0 | 1 | 2 | 16 | 19/35 |

旧严格组的 16 款可评记录中，baseline 新增 9、损失 3，threshold 新增 7、损失 1，evidence 新增 4、损失 0。该组已用于发现问题。第二批中 control 比 evidence 多纠正 2 款，但比单用门槛少 3 款。三种保护在第二批都保住了 6 款原本相符的 RPG，其中只有 3 款面临旧模型误改。样本太少，不能承诺零误改。

轻量版第二批 baseline 新增 24、损失 4，threshold 为 7、0，evidence 为 7、0，control 为 9、0。第一批轻量版的四组数字依次为 33、4，12、0，14、1，21、0（开发回放）。新增更多和损失更少是两个需要同时观察的目标。

## 为什么仍要看分歧

第二批有 30 项组合模型分歧。事后逐项核对得到以下结果，未知仍占用复核时间。只取两项检查都支持的记录会漏掉 13 款潜在纠正。

| 分歧 | 数量 | 可纠正 | 会损失 | 改后仍错 | 无法判断 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 门槛和玩家操作都支持 | 12 | 9 | 0 | 1 | 2 |
| 只有门槛支持 | 5 | 5 | 0 | 0 | 0 |
| 只有玩家操作支持 | 2 | 2 | 0 | 0 | 0 |
| 两项均暂缓 | 11 | 6 | 3 | 0 | 2 |

- 第一批 [Floor Zero: Hunters](https://store.steampowered.com/app/5641410/) 同时描述砍杀、自动出招和角色培养。control 避免了 evidence 的误改，却在 [PLATE](https://store.steampowered.com/app/3545620/) 上因实时战斗和较高分数忽略怪物培养。两版各损失 1 款，具体对象不同。
- 第二批 [Starship Saboteur Prototype](https://store.steampowered.com/app/1014240/) 的文案支持潜入或交火。两种检查都支持从 RPG 改为射击，单次评阅选了候选之外的动作/冒险。只调整分数无法修补候选缺失。
- 下一轮应先用独立评阅者复核这些例子，再取未参与开发的角色养成、自动战斗、交叉玩法和其他语言样本。应同时衡量候选覆盖、误改、漏纠与复核成本。不要在这两批答案上挑选生产阈值。

## 复现边界和文献

[第一批特征](../../research/tests/fixtures/classification-rpg-guard-probe.json)、[第二批特征](../../research/tests/fixtures/classification-rpg-guard-second.json)、[操作检查](../../research/tests/fixtures/classification-rpg-guard-control.json)和[旧组回放](../../research/tests/fixtures/classification-rpg-guard-replay.json)只保存公开衍生信息。[第一批评阅](../../research/tests/fixtures/classification-rpg-guard-ratings.json)和[第二批评阅](../../research/tests/fixtures/classification-rpg-guard-second-ratings.json)分别绑定样本摘要，工具校验六份夹具及编号顺序。仓库可以复算拟合、比较及分组，不含原始商店文案、账号、搜索快照或神经网络权重，无法从零重建历史页面及其评阅。

分开报告两次取样与发行年份，参考 [WILDS，ICML 2021](https://proceedings.mlr.press/v139/koh21a.html)。按参考类单列分数，借鉴 [Ding 等，NeurIPS 2023](https://proceedings.neurips.cc/paper_files/paper/2023/hash/cb931eddd563f8d473c355518ce8601c-Abstract-Conference.html) 的问题设置。没有使用论文中的覆盖保证。对玩家、敌人和自动行为做[最小差异测试](../../tests/test_rpg_guard.py)，参考 [McCoy 等，ACL 2019](https://aclanthology.org/P19-1334/) 和 [Gardner 等，Findings of EMNLP 2020](https://aclanthology.org/2020.findings-emnlp.117/)。这些论文提供实验设计思路，游戏分类效果来自本项目的对照。
