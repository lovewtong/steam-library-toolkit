# P3-2 玩法标签与细分回归

以主线 `c108075` 保存的运行作为基线。先校验运行文件，再用同一份输入离线重分类，按 AppID 对齐全部 824 款游戏。原始库共 835 条记录，11 条非游戏记录不参与分类。以下数字只描述这份快照。

## 修复前后

| 检查项 | 原结果 | 新结果 |
|---|---:|---:|
| 卡牌标签 | 423 | 40 |
| 即时战略标签 | 6 | 1 |
| 回合制标签 | 1 | 2 |
| P3 中细分未知 | 502 | 504 |
| P3 主类待复核 | 514 | 514 |
| 已有主类校正 | 310 | 310 |

413 款的表格标签发生变化，6 款的五维细分发生变化，两者重叠 3 款。合计 416 款有值变化，28 款只更新依据，380 款除运行编号外逐字段一致。两套主类、氛围、强度、推荐语、单人、多人、合作和手柄标签均保持原值。

## F13 平台功能与玩法分离

旧规则下，从功能列表单独去掉集换式卡牌，419 款失去卡牌标签。其中 22 款有独立玩法依据，保留标签。另有 4 款原先还会命中标题词，调整后也保留。其余 397 款撤下缺乏支持的标签，另外补入 14 款。现在对全部游戏分别添加、移除中英文卡牌功能和回合通知，标签保持不变。

卡牌标签包含能影响决策的卡牌机制，例如[构筑牌组](https://store.steampowered.com/app/646570/)和[用卡片重构事件](https://store.steampowered.com/app/2132560/)。[骰子构筑](https://store.steampowered.com/app/1755830/)和[背包布局](https://store.steampowered.com/app/2427700/)单独不足以支持卡牌结论。此次撤销只表示现有依据不足，仍可能漏掉未补证的卡牌玩法。

## F14 标题边界与细分

原 6 个即时战略标签全部命中过单词内的 `rts`。[Forts](https://store.steampowered.com/app/410900/) 有开发者提供的独立 RTS 依据，其余 5 个撤销。[Frail Hearts](https://store.steampowered.com/app/1412890/) 改用回合制标签。[文明 VI](https://newsroom.2k.com/games/sid-meiers-civilization-vi) 的回合制依据来自发行商。

| 游戏 | 原细分 | 新细分及理由 |
|---|---|---|
| OPUS：灵魂之桥、灵魂石幸存者 | 类魂 | 多种元素，单字“魂”不足以判断，状态回到未知 |
| Risk of Rain Returns | 回合策略/战术 | 多种元素，Returns 不表示回合制，状态回到未知 |
| [KARDS](https://store.steampowered.com/app/544810/) | 多种元素 | 卡牌，标题中有完整的“卡牌游戏” |
| [ARK: Survival Of The Fittest](https://store.steampowered.com/app/407530/) | 生存建造 | 生存竞技，部落竞争直至最后一队胜出 |
| [Chamber Survival](https://store.steampowered.com/app/2943780/) | 生存建造 | 密室逃脱，开发者说明目标是逃出房间 |

只有上表 6 款移动了默认收藏计划的细分组。旧的“回合策略/战术”组原有 1 款，变空后不再导出。核心玩法、氛围和强度分组不变。未向 Steam 写入收藏。

## 验证边界

- 比较两轮清单、采集字段、成员来源、冻结校正、表格 JSON、CSV、Markdown、页面读取结果、默认收藏计划及主类复核队列。表格只允许标签及其依据变化，五维只允许细分及其依据变化，另排除新生成的运行编号。原运行 16 个文件的 SHA-256 均保持不变。
- [回归用例](../../tests/test_classification_gameplay.py)覆盖词语边界、平台功能、标题与类型隔离、AppID 精确匹配、个人校正优先级及内置依据。可用 `python -m unittest discover -s tests -p "test_classification*.py"` 离线复跑。
- [内置玩法依据](../../src/steam_library_toolkit/resources/rules/gameplay_evidence.json)仅补充已找到公开说明的条目。默认商店页之外的来源单独记录。全量差异核验衡量规则影响范围，不能代替逐款玩法标注，也不能据此算出全库准确率。
