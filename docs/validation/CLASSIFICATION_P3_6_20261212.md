# P3-6 · 中置信度建议与多类别冲突

从合并 [P3-5](CLASSIFICATION_P3_5_20261212.md) 后的 `4f48542` 重建隔离基线。表格、五维分类、网页、498 条复核记录和默认收藏计划均与 `ae2719c` 的保存结果一致。本轮复核其中全部 74 条中置信度建议和 14 条冲突。

| 依据 | 采纳候选 | 保留原类 | 另选主类 | 暂缓 |
|---|---:|---:|---:|---:|
| 中置信度建议 | 53 | 14 | 3 | 4 |
| 多类别冲突 | — | 8 | 6 | 0 |

冲突项没有单一候选。84 条新规则只确认主类，分别记录 AppID、理由和引用。表格有 62 款改类，22 款确认原类。4 款暂缓的游戏没有新增规则。

## 证据与判断

对照简中请求缓存和新取得的英文请求，逐项检查身份、玩法和版本。88 份新响应的 AppID 均匹配，类型均为游戏。两组请求各有 88 份可用简介，长说明分别有 86 和 85 份。11 款的简介和长说明在两次请求中完全相同，语言参数无法保证得到不同译文。引用商店页面的判断同时参考了对应 AppID 的商店接口资料。

由 AI 分组独立初审后，逐款交叉核对。主类是本项目对主要玩法的编辑取舍。未进行逐款试玩或玩家盲评。查看[逐款输入与预期](../../tests/fixtures/classification-p3-medium-conflicts.json)和[规则理由](../../src/steam_library_toolkit/resources/rules/classification_overrides.json)。

### 建议以外的三个选择

| AppID | 游戏 | 原类 → 候选 → 复核结果 | 取舍 |
|---|---|---|---|
| 1192640 | [Mosaique Neko Waifus](https://store.steampowered.com/app/1192640/) | RPG → 独立/其他 → 休闲/益智 | 短篇叙事穿插在旋转图块解谜之间。谜题构成主要操作。 |
| 1634860 | [Minishoot' Adventures](https://store.steampowered.com/app/1634860/) | RPG → 射击 → 动作/冒险 | 双摇杆战斗结合能力解锁和连通区域探索。按探索闯关归类。 |
| 2124120 | [SULFUR](https://www.sulfur.tv/about) | RPG → 动作/冒险 → 射击 | 商店强调冒险，开发商明确将本作归为单人 FPS。 |

### 14 条冲突

| 取舍 | 游戏及 AppID | 主要依据 |
|---|---|---|
| 改为射击 | [Killing Floor](https://store.steampowered.com/app/1250/) 1250、[Deadfall Adventures](https://store.steampowered.com/app/231330/) 231330 | 前者在恐怖环境中合作抵御敌潮，后者以第一人称战斗贯穿遗迹探险。 |
| 改为策略 | [战场女武神 4](https://asia.sega.com/val/cht/system/inner.html?page=overview) 790820 | 由全局地图和有限指令点决定小队行动，瞄准在单次行动内进行。 |
| 改为动作/冒险 | [被虐的诺艾尔](https://store.steampowered.com/app/850000/) 850000 | 自由探索与战斗贯穿故事，卡牌属于特定章节。 |
| 改为模拟经营 | [庄园领主](https://store.steampowered.com/news/app/1363080/view/5850813762792298449?l=english) 1363080 | 开发者说明主要游玩时间用于城镇建设与管理。 |
| 改为休闲/益智 | [TerraScape](https://bitfallstudios.de/press/sheet.php?p=terrascape) 2290000 | 通过建筑的相邻位置和组合图案解题计分。 |
| 保留 RPG | [7 Days to Die](https://store.steampowered.com/app/251570/) 251570、[Bloodstained](https://store.steampowered.com/app/692850/) 692850、[Stygian](https://store.steampowered.com/app/779290/) 779290、[ENDER LILIES](https://store.steampowered.com/app/1369630/) 1369630、[ENDER MAGNOLIA](https://store.steampowered.com/app/2725260/) 2725260 | 角色、技能或装备构筑贯穿探索。Stygian 的人物信念和理智也会改变叙事选择。 |
| 保留策略 | [Worms W.M.D](https://store.steampowered.com/app/327030/) 327030、[Terra Nil](https://store.steampowered.com/app/1593030/) 1593030 | 分别围绕回合内的地形决策和分阶段的生态恢复计划。 |
| 保留动作/冒险 | [Haydee](https://store.steampowered.com/app/530890/) 530890 | 射击与平台跳跃服务于寻找路径和逃生。 |

### 为什么有四款暂缓

- [Tainted Grail: Conquest](https://store.steampowered.com/app/1199030/) 1199030 两次都只得到相同的英文简介。牌组构筑和 RPG 并列，现有信息不足以确定主次。
- [Silly Polly Beast](https://store.steampowered.com/app/1598780/) 1598780 的侧视与俯视战斗、[Night Raider](https://store.steampowered.com/app/2719290/) 2719290 的探索撤离玩法、[逃离鸭科夫](https://store.steampowered.com/app/3167020/) 3167020 的俯视撤离射击，都无法仅凭射击描述支持网页当前的「射击 (FPS/TPS)」标签。《逃离鸭科夫》的英文简介还将本作描述为生存 RPG。

部分作品的射击操作属于街机弹幕、横版闯关或生存动作。参照原规则 2964400 和 1714240 的分组，保留这类作品的动作主类，例如[茶杯头](https://studiomdhr.com/our-games/)和[Vectorium](https://store.steampowered.com/app/712870/)。日后调整射击视角显示时，需要单独核对已有规则、按主类筛选和收藏分组的兼容性。

## 隔离回放

- 按 AppID 对齐，忽略每次发布生成的运行编号。835 条原库记录、商店元数据和前 326 条规则保持一致。824 款游戏中，740 款的表格、五维分类和网页结果完全不变。
- 表格主类改变 62 款，网页主类及默认收藏计划归属改变 60 款。《风暴之城》和《庄园领主》从策略改为模拟经营，网页仍映射到「策略/模拟」。默认分组保持 364 个，未写入 Steam。
- 主类已有确认规则的游戏从 326 增至 410。待复核项从 498 降至 414。其余队列记录及顺序不变。剩余 14 条建议（高 1、中 4、低 9）、72 条与原类一致、22 条受限、303 条未命中、3 条缺少描述。
- 本轮样本涉及开发组 26 款、此前验证组 22 款、保留组 40 款。后续独立评估剩余 169 款。本轮没有调整通用算法，队列缩小和样本回归通过都不能证明全库准确率。
- 另修正了无描述运行的入口校验。分类表和冻结规则都在清单中时，读取也要核对运行及成员。缺少可选旧产物时仍可只读浏览。

在源码目录离线重放固定样本，包含 84 款已确认游戏和 4 款保留推断的对照项。

```powershell
.\.venv\Scripts\python.exe tools/review_classification_sample.py --sample-set p3-medium-conflicts
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_classification_p3*.py"
```

现有库若要使用新增规则，应[另存重分类结果](../guides/CLASSIFICATION_OVERRIDES.md)。个人或网页校正可能使结果不同。
