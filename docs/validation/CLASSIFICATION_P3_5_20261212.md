# P3-5 · 高置信建议逐款复核与网页校正

本轮复核 [P3-4](CLASSIFICATION_P3_4_20261212.md) 完整模式下的 17 条高置信建议。基线为 `1b0a2ef`。按 AppID 对照已保存的简体中文描述、新取得的英文商店资料以及下表中的公开来源。17 份英文响应均返回所请求的 AppID 和游戏类型。另一次独立的 AI 复核给出了相同的主类取舍。以下结论属于本项目的编辑判断，未经过玩家盲评或逐款试玩。

## 逐款取舍

14 款采纳建议，2 款保留原类，1 款暂缓。表中最后一款仍按原规则推断。只有前 16 款增加了 AppID 主类规则。每条规则都包含理由和公开引用。

| 游戏与 AppID | 原表主类 | 建议 | 决定与主要依据 |
|---|---|---|---|
| [The Forest](https://endnightgames.com/games/the-forest) · 242760 | 模拟经营 | 动作/冒险 | 采纳。探索、搜集与抵御袭击，建造用于求生 |
| [The Long Dark](https://www.thelongdark.com/survival-mode/) · 305620 | 策略 | 动作/冒险 | 采纳。玩家在荒野中寻找路线、补给和庇护 |
| [Blackguards 2](https://store.steampowered.com/app/314830/) · 314830 | RPG | 策略 | 保留。战棋和角色成长并存，队伍培养与剧情选择贯穿战役 |
| [失落城堡](https://www.gameres.com/forum/t/768699) · 434650 | RPG | 动作/冒险 | 采纳。[英文商店](https://store.steampowered.com/app/434650/?l=english)也称动作 RPG，制作人口述强调横版动作的设计初衷 |
| [Into the Breach](https://subsetgames.com/itb.html) · 590380 | RPG | 策略 | 采纳。预判行动、改变站位以保护电网 |
| [Fantasy Girl](https://store.steampowered.com/app/1064730/) · 1064730 | RPG | 休闲/益智 | 采纳。移动拼图片块还原图像 |
| [Love wish](https://store.steampowered.com/app/1153430/) · 1153430 | 动作/冒险 | 休闲/益智 | 采纳。组合图案碎片过关 |
| [Seek Girl Ⅲ](https://store.steampowered.com/app/1191210/) · 1191210 | RPG | 休闲/益智 | 采纳。用单个或多个物体匹配剪影 |
| [Esports Godfather](https://store.steampowered.com/app/1278540/) · 1278540 | RPG | 策略 | 采纳。比赛中的选禁、阵容、卡牌与行动点决策 |
| [Pharaoh: A New Era](https://www.dotemu.com/games/pharaoh-a-new-era/) · 1351080 | 策略 | 模拟经营 | 采纳。建设城市，维持劳动力、粮食和贸易供给 |
| [Nyaruru Fishy Fight](https://store.steampowered.com/app/1478160/) · 1478160 | RPG | 动作/冒险 | 采纳。平台跳跃、区域探索和即时闪避 |
| [Machinika: Museum](https://store.steampowered.com/app/1507190/) · 1507190 | 动作/冒险 | 休闲/益智 | 采纳。通过观察、拆解和操作机械解谜 |
| [Lies of P](https://cdn.neowiz.com/neowiz-site/assets/ir-library/IR-Book-NWZ_2502E_NDR-pl4q9kh2.pdf#page=16) · 1627720 | RPG | 动作/冒险 | 保留。发行商明确列为类魂动作 RPG，角色构筑支持原主类 |
| [Silver Pines](https://store.steampowered.com/app/2333000/) · 2333000 | RPG | 动作/冒险 | 采纳。探索连通区域，寻找线索并在有限资源下求生 |
| [Heroes of Might and Magic: Olden Era](https://unfrozen.studio/press-kit/olden-era.php) · 3105440 | RPG | 策略 | 采纳。地图扩张、城镇发展、军队调度和回合战斗 |
| [The Angel's Devil Tail - One More Question 2](https://store.steampowered.com/app/4017820/) · 4017820 | RPG | 休闲/益智 | 采纳。以提问和排除假设还原事件 |
| [超时空方舟](https://www.alfinegames.com/) · 1188930 | RPG | 策略 | 暂缓。[开发者和商店](https://store.steampowered.com/app/1188930/)同时强调队伍成长和牌组构筑，现有资料不足以确定哪一类更合适 |

## 全库回放

在隔离副本上离线重分类，按 AppID 对齐并排除每次生成的运行编号。对照原始清单和缓存文件的 SHA-256。未登录 Steam、采集新成员、修改原库或写回 Steam。

- 835 条库记录和元数据保持一致。824 款游戏中，原有 310 条冻结规则原样保留。新增 16 条仅确认主类，其他 808 款的表格、五维分类和网页条目保持一致。
- 表格主类改变 14 款，网页主类和默认收藏计划分组归属改变 13 款。法老王的两种表格主类都映射到网页的「策略/模拟」。默认收藏分组仍为 364 个。主类发生变化时，原先依赖旧主类的细分流派等字段按原有机制退回待核对。
- 两端逐项对照通过。待复核项从 514 降至 498，余下 84 条建议（高 1、中 74、低 9），另有 72 条与原类一致、14 条冲突、22 条受限、303 条未命中、3 条缺少描述。
- Windows Chrome 使用隔离副本实测采纳、保留、预览、确认、筛选外撤回、只读库切换及窄屏筛选。两次撤回后核对所有库记录、两套分类、冻结规则和待复核清单。浏览器测试仅向本机回环服务发请求。
- 17 款中有 6 款来自开发组、6 款来自此前的验证组、5 款来自保留组。未来独立评估须排除已看的 5 款，剩余保留项为 209。未修改 `description-v2`，本轮取舍不能用来估计全库准确率，也未达到自动应用条件。

## 如何复核

在源码目录执行以下命令。第一条只用[固定样本](../../tests/fixtures/classification-p3-high.json)和[内置规则](../../src/steam_library_toolkit/resources/rules/classification_overrides.json)。后续命令需要已有的已核验库，请替换输入路径并使用独立输出。

```powershell
.\.venv\Scripts\python.exe tools/review_classification_sample.py --sample-set p3-high
.\.venv\Scripts\python.exe steam_reclassify.py --input outputs/described.json -o outputs/reviewed.json
.\.venv\Scripts\python.exe steam_review_classification.py --input outputs/reviewed.json --descriptions full
.\.venv\Scripts\python.exe steam_picker.py --serve --input outputs/reviewed.json
```

旧运行仍使用当次保存的规则。已有个人和网页校正可能使重建结果与上表不同。需要手动处理时，参见[网页复核步骤](../guides/CLASSIFICATION_REVIEW_QUEUE.md#在网页中逐款复核)。
