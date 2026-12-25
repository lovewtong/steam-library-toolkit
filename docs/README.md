# Documentation / 文档

Start with [README](../README.md) or [中文 README](../README.zh.md). Commands are in [Usage](../USAGE.md) / [用法](../USAGE.zh.md).

| Directory / 目录 | Contents / 内容 |
|---|---|
| [guides/](guides/) | Current feature guides / 当前功能说明 |
| [validation/](validation/) | Reviews and acceptance evidence, tied to the stated commits / 绑定具体提交的复审与验收记录 |
| [releases/](releases/) | Version scope and candidate records / 版本范围与候选记录 |
| [history/](history/) | Earlier proposals and retired workflows / 早期方案与旧流程 |

Useful references / 常用文档：

- [Architecture / 仓库结构](ARCHITECTURE.md)
- [Dependency maintenance / 依赖维护](guides/DEPENDENCIES.md)
- [Contributing / 贡献与评审](../CONTRIBUTING.md) · [Security / 安全报告](../SECURITY.md)
- [December comprehensive audit / 十二月全流程审核](validation/COMPREHENSIVE_AUDIT_20261202.md)
- [Layout regression / 结构整理验收](validation/REPOSITORY_LAYOUT.md)
- [Source package regression / 源码包化验收](validation/SOURCE_PACKAGE.md)
- [Classification rules / 分类规则](guides/CLASSIFICATION_RULES.md) · [Corrections / 人工校正](guides/CLASSIFICATION_OVERRIDES.md) · [Review queue / 复核清单](guides/CLASSIFICATION_REVIEW_QUEUE.md)
- [Classification benchmark / 分类评估与回归](validation/CLASSIFICATION_P3_8_1_20261212.md)
- [Steam tag evidence / 本地标签复核、论文依据与误判分析](validation/CLASSIFICATION_P3_8_2_20261212.md)
- [Independent tag comparison / 96 款公开游戏的标签位置对照](validation/CLASSIFICATION_P3_8_3_20261212.md)
- [Evidence fusion / 混合玩法的冲突处理与 124 款新样本](validation/CLASSIFICATION_P3_8_4_20261212.md)
- [Calibration experiment / 分类证据权重、置信度和 160 款独立抽样](validation/CLASSIFICATION_P3_8_5_20261212.md)
- [Core gameplay / 主次玩法、动作线索和 176 款新样本](validation/CLASSIFICATION_P3_8_6_20261212.md)
- [Gameplay roles / 核心与辅助玩法、叙事与解谜的 112 款定向评测](validation/CLASSIFICATION_P3_8_7_20261213.md)
- [Bilingual gameplay evidence / 29 款分类缺口与中英文动作识别评测](validation/CLASSIFICATION_P3_8_8_20261213.md)
- [Evidence ablation / 108 款新样本的证据消融、标签顺序与跨语言复核](validation/CLASSIFICATION_P3_8_9_20261213.md)
- [Puzzle objectives / 识别解谜任务与独立复测标签多数票](validation/CLASSIFICATION_P3_8_10_20261213.md)
- [Overlapping tags / 复合标签、主次玩法与历史样本隔离](validation/CLASSIFICATION_P3_8_11_20261213.md)
- [Core activities / 提前定类的 11 款游戏、主次玩法和新样本覆盖](validation/CLASSIFICATION_P3_8_12_20261213.md)
- [Action and shooter RPGs / 按实际标签分组，检查哪些游戏仍需人工判断](validation/CLASSIFICATION_P3_8_13_20261215.md)
- [Player tasks / 玩家与非玩家行为、升级与职业选择、17 款分歧](validation/CLASSIFICATION_P3_8_14_20261215.md)
- [Candidate evidence / RPG 标签组合、候选补位与等量对照](validation/CLASSIFICATION_ID2_CANDIDATES_20261216.md)
- [Model disagreements / 训练样本隔离、模型分歧与错改检查](validation/CLASSIFICATION_ID2_REVIEW_20261216.md)
- [Gameplay evidence / 操作与构筑、语义模型实测和 RPG 误改复核](validation/CLASSIFICATION_ID2_FACETS_20261217.md)
- [Gameplay classifiers / 玩法分类训练与对照](validation/CLASSIFICATION_ID2_LEARNING.md)
- [Confidence and selective prediction / 分类置信度与选择性预测](validation/CLASSIFICATION_ID2_CONFIDENCE.md)
- [Metadata reliability / 元数据可靠性与分类复验](validation/CLASSIFICATION_ID2_RELIABILITY.md)
- [Primary and secondary RPG mechanics / RPG 主次玩法与证据缺失](validation/CLASSIFICATION_ID2_ROLE.md)
- [Core gameplay replication / 主类改判与纯文案识别](validation/CLASSIFICATION_ID2_CORE.md)
- [Secondary RPG evidence / 次要玩法与来源依赖](validation/CLASSIFICATION_ID2_SOURCE_ROLE.md)
- [Missing RPG labels / RPG 玩法补漏与误报](validation/CLASSIFICATION_ID2_RECOVERY.md)
- [RPG evidence and review priority / RPG 证据与复核优先级](validation/CLASSIFICATION_ID2_PRIORITY.md)
- [Bilingual gameplay evidence / 双语玩法证据](validation/CLASSIFICATION_ID2_CROSS_LANGUAGE.md)
- [Character choices and blind review / 角色成长选择与双语盲评](validation/CLASSIFICATION_ID2_CHOICES.md)
- [Core RPG or secondary mechanics? / RPG 是主玩法吗？](validation/CLASSIFICATION_ID2_LOOPS.md)
- [Gameplay evidence and offline review / 玩法证据与离线复核](validation/CLASSIFICATION_ID2_RELATIONS.md)
- [Directed actions, goals and outcomes / 玩法关系与独立复核](validation/CLASSIFICATION_ID2_EVIDENCE.md)
- [Actions, state changes and independent review / 玩法语义结构与双人盲评](validation/CLASSIFICATION_ID2_FRAMES.md)
- [Local scope and candidate fusion / 局部语义范围与关系候选融合](validation/CLASSIFICATION_ID2_SCOPE_FUSION.md)
- [Player actions and open-vocabulary predicates / 玩家动作和表外谓词定位](validation/CLASSIFICATION_ID2_ENDPOINTS.md)
- [Chinese event graphs / 中文玩法事件图与角色核验](validation/CLASSIFICATION_ID2_EVENTS.md)
- [Chinese player verbs / 独立定位中文玩家动作](validation/CLASSIFICATION_ID2_VERBS.md)
- [Who performs an action? / 玩家动作归属与可操作性](validation/CLASSIFICATION_ID2_AGENCY.md)
- [Gameplay events and relations / 玩法事件、关系与校准](validation/CLASSIFICATION_ID2_STRUCTURE.md)
- [Missed gameplay relations / 玩法关系漏提、独立标注与复验](validation/CLASSIFICATION_ID2_EDGE_RECALL.md)
- [Review priority / 多维玩法与有限复核时间的排序验证](validation/CLASSIFICATION_ID2_PRIORITY_20261217.md)
- [RPG classification on unseen games / 新样本上的 RPG 误改与漏纠](validation/CLASSIFICATION_ID2_RPG_GUARD_20261219.md)
- [Multi-candidate review / 第三候选的收益与 RPG 误改风险](validation/CLASSIFICATION_ID2_MULTI.md)
- [Calibration and review costs / 分类代价、候选集合与剧情选择](validation/CLASSIFICATION_ID2_RISK.md)
- [Eight-class replay / 八分类与反向 RPG 复核](validation/CLASSIFICATION_ID2_GENERAL.md)
- [Bilingual classification / 中英文分类对照](validation/CLASSIFICATION_ID2_BILINGUAL.md)
- [Gameplay evidence and generalization / 玩法证据与泛化验证](validation/CLASSIFICATION_ID2_GAMEPLAY.md)
- [Metadata / 元数据补全](guides/METADATA_ENRICHMENT.md) · [Manufacturers / 厂商](guides/MANUFACTURER_FACETS.md)
- [Time / 首次观察时间](guides/TIME_CLASSIFICATION.md) · [Families / 家庭来源](guides/STEAM_FAMILIES.md)
- [Collection plans / 收藏计划](guides/STEAM_SYNC_README.md)
- [v1.3.0 prepublication acceptance / 发布前验收](validation/V1_3_RELEASE_ACCEPTANCE.md)
- [v1.4.0 release acceptance / 升级、回退与公开下载](validation/V1_4_RELEASE_ACCEPTANCE.md)
- [v1.3.1 upgrade and rollback / 候选升级与回退](validation/V1_3_1_RELEASE_ACCEPTANCE.md)
- [Build provenance / 构建追溯](guides/BUILD_PROVENANCE.md) · [v1.3.0 scope / 版本范围](releases/V1_3_RELEASE_PLAN.md)
- [Scenario evidence / 真实场景证据](validation/REAL_SCENARIO_VALIDATION.md) · [v1.2.0 candidate / 冻结候选](releases/V1_2_RELEASE_PLAN.md)

Most detailed guides are in Chinese. Historical reports describe their recorded versions, not an acceptance result for later changes.

专题说明以中文为主。历史报告只描述其中记录的版本，不代表后续变更已经验收。
