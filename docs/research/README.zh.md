# 分类研究命令

[English](README.md) · [返回使用指南](../../USAGE.zh.md) · [评测报告](reports.md)

以下命令在源码目录运行，仅用于离线实验和结果复核。研究脚本已从 `tools/` 迁至 [research/scripts/](../../research/README.md)。各轮样本与指标口径不同，实际启用范围以使用指南为准。

运行 `python -m tools.run_tests research` 可执行离线研究回归。[贡献指南](../../CONTRIBUTING.md)说明了如何分组和核对完整性。研究测试和样本保留在源码包中，安装版 wheel 不包含这些文件。

用 `python research/scripts/benchmark_tag_holdout.py --summary` 可以离线比较前三位和前五位 Steam 标签。命令使用[单独抽取的 96 款公开游戏](../validation/CLASSIFICATION_P3_8_3_20261212.md)和两份 AI 参考标注。去掉 `--summary` 可查看混淆矩阵与逐类结果。

用 `python research/scripts/benchmark_fusion.py --summary` 比较旧版、新版和仅看描述的结果。[对照报告](../validation/CLASSIFICATION_P3_8_4_20261212.md)分开列出了原开发样本、新抽取的普通组和混合玩法组。

要复现[证据权重与置信度实验](../validation/CLASSIFICATION_P3_8_5_20261212.md)，运行 `python research/scripts/benchmark_calibration.py --summary`。把 `--summary` 换成 `--explain 383270` 可以逐项查看公开示例的标签位置、描述词、各项得分和不同门槛下的分类。实验只用仓库中的固定样本，不读取个人库，也不参与实际分类。

运行 `python research/scripts/benchmark_core.py --summary` 查看[主要玩法与附属玩法的独立评测](../validation/CLASSIFICATION_P3_8_6_20261212.md)。用 `--explain 600990` 查看一款游戏的描述、标签位置、动作线索和保留或放弃建议的条件。省略参数可查看错误案例。猜中附属玩法仍算主类错误。

运行 `python research/scripts/benchmark_roles.py --summary` 查看[玩法主次关系评测](../validation/CLASSIFICATION_P3_8_7_20261213.md)。用 `--explain 2073790` 查看逃脱目标如何影响解谜分类建议。省略参数可查看改类记录和所有未命中参考主类的游戏。实验不会改动个人库或默认规则。

运行 `python research/scripts/benchmark_actions.py --summary` 查看[中英文动作识别评测](../validation/CLASSIFICATION_P3_8_8_20261213.md)。用 `--explain 1859280` 分别查看两种语言的线索。运行 `python research/scripts/compare_action_locales.py` 比较同一批游戏采用中英文参考标注时的得分。两项工具均使用冻结的公开样本，不改动个人库。

运行 `python research/scripts/benchmark_ablation.py --summary`，查看 108 款新样本中[哪些证据改变了分类建议](../validation/CLASSIFICATION_P3_8_9_20261213.md)。用 `--explain 1073870` 检查标签顺序的影响，用 `--locales` 比较同一批游戏的中英文参考标注。评测离线运行，默认分类规则保持不变。

运行 `python research/scripts/benchmark_puzzle.py --summary`，在两组新游戏上分别检验[解谜目标和标签多数票](../validation/CLASSIFICATION_P3_8_10_20261213.md)。用 `--explain 2653790` 查看为什么寻找异常的任务会改变“步行模拟”的判断，用 `--locales` 对照同一批游戏的中英文参考。工具离线运行，不修改个人库。

运行 `python research/scripts/benchmark_overlap.py --summary` 查看[标签重叠与主次玩法评测](../validation/CLASSIFICATION_P3_8_11_20261213.md)。用 `--explain 3044100` 查看哪些标签在重复表达同一玩法，用 `--locales` 复核不同语言的参考主类。运行 `python research/scripts/overlap_language.py` 可查看需要复核语言的介绍。这些命令离线运行，不修改游戏库。

用 `python research/scripts/benchmark_activity.py --explain 4996440` 查看主类在哪一步确定、后续证据能否改变判断。`--early` 列出所有提前定类的记录，隐藏评阅答案。`--summary` 分开汇总历史样本和新样本，详见[核心玩法评测](../validation/CLASSIFICATION_P3_8_12_20261213.md)。实验离线运行，不修改游戏库或人工校正。

想看动作或射击玩法和 RPG 标签重叠时，规则为什么会保留原判，可以在源码目录运行 `python research/scripts/benchmark_rpg_pairs.py --summary`。把参数换成 `--explain 4089110` 查看单款依据，或用 `--review` 列出样本中待复核的游戏。加上 `--as-frozen` 可复现统一 ARPG 写法前的结果。[这组离线评测](../validation/CLASSIFICATION_P3_8_13_20261215.md)只读取固定样本。

运行 `python research/scripts/benchmark_player_tasks.py --explain 3936450`，可以查看实验规则如何区分角色升级与玩家选择。换成 `--summary` 查看各批次结果，或用 `--review` 查看隐藏了评阅答案的待复核列表。[玩家行为评测](../validation/CLASSIFICATION_P3_8_14_20261215.md)逐项列出了新样本中的 17 款分歧。这些命令离线运行，不修改个人库。

运行 `python research/scripts/benchmark_priority.py --table-review strict` 查看固定公开样本中哪些表格分类值得先核对。换成 `--explain 492860` 查看单款排序依据，或用 `--input examples/id2-priority.json` 离线试用文案规则。[复核排序实验](../validation/CLASSIFICATION_ID2_PRIORITY_20261217.md)介绍了样本和局限。这些命令不会修改个人库或人工校正。

运行 `python research/scripts/benchmark_rpg_guard.py --review second` 查看第二批公开样本的分类分歧，用 `--input examples/id2-rpg-guard.json` 试验自动战斗如何影响判断。[RPG 分类复核](../validation/CLASSIFICATION_ID2_RPG_GUARD_20261219.md)分别统计误改和漏纠。工具只读。

用 `python research/scripts/benchmark_multi.py --third combined` 找出第三候选改变了首选的公开样本，用 `--input examples/id2-multi.json` 离线试用轻量版。[多候选实验](../validation/CLASSIFICATION_ID2_MULTI.md)分别统计候选覆盖、改对、误改和暂缓。只读，不写入分类。

用 `python research/scripts/benchmark_risk.py --summary` 比较漏改和误改的代价。用 `--review combined` 先查看第三候选胜出的游戏，或用 `--input examples/id2-risk.json` 离线试算。[风险校准实验](../validation/CLASSIFICATION_ID2_RISK.md)解释了各项指标和局限。所有命令只读。

用 `python research/scripts/benchmark_general.py --summary` 对比八类游戏的分类结果。用 `--review reverse` 查看可能漏掉的 RPG，用 `--stress` 单独模拟原类为动作或射击的情形。命令只读回放公开样本，详见[八分类实验](../validation/CLASSIFICATION_ID2_GENERAL.md)。

用 `python research/scripts/benchmark_bilingual.py --summary` 比较同一款游戏的中英文分类。用 `--review reverse` 按票数查看可能漏掉的 RPG。回放无需下载模型，试算新文案需要额外文件，详见[双语分类实验](../validation/CLASSIFICATION_ID2_BILINGUAL.md)。

用 `python research/scripts/benchmark_gameplay.py --validation --summary` 查看新一批玩法对照。将 `--summary` 换成 `--review unconfirmed`，可查看缺少对应操作证据的模拟换类。两批实测和合成题分开计算，详见[玩法证据实验](../validation/CLASSIFICATION_ID2_GAMEPLAY.md)。

用 `python research/scripts/benchmark_learning.py --summary` 比较训练样本和配对方式对玩法分类的影响。`--review` 列出待核对的分歧，结果不会写入游戏库。详见[训练与新游戏盲评](../validation/CLASSIFICATION_ID2_LEARNING.md)。

`python research/scripts/benchmark_confidence.py --summary` 比较各策略的命中数，省略 `--summary` 查看误改和风险。`--review role` 复核疑似漏标 RPG，`--review role_loss` 查看可能被移出 RPG 的游戏。详见[选择性预测实验](../validation/CLASSIFICATION_ID2_CONFIDENCE.md)。

用 `python research/scripts/benchmark_reliability.py --summary` 比较加入商店类型和标签前后的结果。用 `--review errors --budget 10` 查看最值得核对的十项原分类。单语输入、证据冲突与离线重放见[分类可靠性复验](../validation/CLASSIFICATION_ID2_RELIABILITY.md)。

要从固定公开样本中找出主类不在 RPG、但可能含有角色扮演玩法的游戏，可运行 `python research/scripts/benchmark_role_evidence.py --review secondary --budget 20`。双语试算、资料缺失测试和匿名复核见 [RPG 主次玩法实验](../validation/CLASSIFICATION_ID2_ROLE.md)。

运行 `python research/scripts/benchmark_core_gameplay.py --summary`，可用新一批公开游戏复验模拟资料缺失的训练方法。去掉 RPG 名称后模型还能识别哪些玩法，见[主类改判与纯文案识别](../validation/CLASSIFICATION_ID2_CORE.md)。

运行 `python research/scripts/benchmark_source_role.py --summary`，可比较哪些方法更容易找出把 RPG 当作次要玩法的游戏。[来源对照](../validation/CLASSIFICATION_ID2_SOURCE_ROLE.md)把原来就归入 RPG 的游戏和可能漏标的游戏分开统计。实验不修改游戏库。

运行 `python research/scripts/benchmark_role_recovery.py --summary`，查看原分类非 RPG 的游戏里有多少可能包含 RPG 玩法。[漏标评测](../validation/CLASSIFICATION_ID2_RECOVERY.md)区分真实资料和模拟隐藏资料两种情况。用 `--review any_role --budget 20` 代替 `--summary` 可列出前 20 个复核项。

运行 `python research/scripts/benchmark_role_priority.py --review 20`，最多列出 20 款有多类证据支持的游戏。[复核优先级实验](../validation/CLASSIFICATION_ID2_PRIORITY.md)说明了入选条件、评阅分歧以及被遗漏的游戏。队列为空时，也可能有游戏包含 RPG 玩法。

运行 `python research/scripts/cross_language.py --input examples/id2-core.json` 查看双语介绍中具体的玩法词句位置。用 `python research/scripts/benchmark_cross_language.py --explain 2774690` 查看公开样本的证据来源。[双语玩法实验](../validation/CLASSIFICATION_ID2_CROSS_LANGUAGE.md)记录了单侧命中、分歧和遗漏。这些操作不会改动游戏分类。

用 `python research/scripts/character_choices.py --input examples/id2-core.json` 检查职业选择和加点的动作、对象及排除原因。把命令中的 `character_choices.py` 换成 `character_review.py` 并加 `--html reading.html`，即可在浏览器中独立评阅。生成的页面含有输入原文，建议只在本地打开，关闭前导出进度。[盲评与复验说明](../validation/CLASSIFICATION_ID2_CHOICES.md)介绍了续评、评分和实验限制。

想看一款游戏是把 RPG 当作主玩法，还是只借用了部分机制，可运行 `python research/scripts/gameplay_loops.py --input examples/id2-core.json`。结果保留中英文各自的证据位置，不修改游戏库。[RPG 主次判断实验](../validation/CLASSIFICATION_ID2_LOOPS.md)介绍了如何读结果、复算两批测试。

运行 `python research/scripts/relation_policy.py --input examples/id2-core.json` 可查看角色成长在游戏里是主玩法还是附属机制，详见[玩法证据与离线复核](../validation/CLASSIFICATION_ID2_RELATIONS.md)。

想知道“收集金币来提升分数”里哪段是行动、哪段是目的，可以运行 `python research/scripts/inspect_evidence.py --input examples/id2-evidence.json`。[玩法关系与独立复核](../validation/CLASSIFICATION_ID2_EVIDENCE.md)介绍了怎样在原文中标出依据、保存答卷并核对程序的判断。这两项实验都不会写回分类。

运行 `python research/scripts/semantic_calibration.py --input examples/id2-frames.json --html example-report.html`，可以查看玩家的动作、受影响的对象和结果分别出现在原文哪里。[双人盲评说明](../validation/CLASSIFICATION_ID2_FRAMES.md)介绍了怎样分别保存两份判断、找出分歧并核对原句。对照页含原文，请留在本机。

想核对否定或例外影响了哪个动作，可以运行 `python research/scripts/relation_fusion.py --input examples/id2-fusion.json --html scope-demo.html`。[局部关系复核说明](../validation/CLASSIFICATION_ID2_SCOPE_FUSION.md)介绍了同一句话中的不同解释和筛选依据。该工具离线运行，不改动分类。

运行 `python research/scripts/inspect_endpoints.py --input examples/id2-endpoints.json --html endpoints.html` 可以并排核对新旧动作位置和表外动词。示例无需模型。[玩家动作识别实验](../validation/CLASSIFICATION_ID2_ENDPOINTS.md)记录了两次盲评和可选句法对照。

运行 `python research/scripts/gameplay_events.py --input examples/id2-events.json --html events.html` 可查看[中文玩法事件图](../validation/CLASSIFICATION_ID2_EVENTS.md)，核对动作、对象、工具和前后关系。该实验不改变游戏分类。

运行 `python research/scripts/player_verbs.py --input examples/id2-verbs.json` 可独立定位中文玩家动作。[动词边界实验](../validation/CLASSIFICATION_ID2_VERBS.md)提供双人选段复核、表外动作评测和可选的离线分词对照。

用 `python research/scripts/action_agency.py --input examples/id2-agency.json --html agency.html` 逐句核对谁在行动、哪些操作可选、为何排除了其他候选。[动作归属实验](../validation/CLASSIFICATION_ID2_AGENCY.md)列出了复验结果与本地校正方法。

用 `python research/scripts/event_structure.py --input examples/id2-structure.json --syntax --calibrate --html events.html` 检查执行者、对象、委托与触发关系。[玩法事件实验](../validation/CLASSIFICATION_ID2_STRUCTURE.md)说明了如何独立校正首选以及哪些结果仍待核实。

[玩法关系漏提实验](../validation/CLASSIFICATION_ID2_EDGE_RECALL.md)支持两人从原文独立标注动作对。运行 `python research/scripts/benchmark_event_graph.py` 可复算三批结果。
