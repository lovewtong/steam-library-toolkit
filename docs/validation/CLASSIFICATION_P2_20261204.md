# 按 AppID 复核 117 项名称推断

本批从主线 `7769660` 的分类规则出发。P2 表示表格和浏览页面的主类一致，但页面仍靠作品名称或系列名推断。逐款检查 117 份 Steam 商店资料，核对响应内部的 `steam_appid`、作品类型、标题与开发者玩法说明。重制版、增强版、系列外传和测试客户端各自使用自己的 AppID。

117 款都取得主类依据。实际库快照中，17 款的表格主类发生变化，另外 100 款保留原主类。页面有 8 款改变主类，因为表格的“策略”和“模拟经营”在页面都归入“策略/模拟”。19 款还取得了子类依据，其中 17 款修改子类文字，2 款保留原有文字。其余 98 款只确认主类。

## 玩法判断示例

| AppID | 作品 | 分类决定 |
|---|---|---|
| 244210 | Assetto Corsa | 从模拟经营移入体育/竞速。计时、练习、比赛和赛车周末都以驾驶赛车跑赛道为核心。[开发者介绍](https://assettocorsa.gg/assetto-corsa/) |
| 35140 | Batman: Arkham Asylum GOTY | 保留动作/冒险。年度版介绍列出自由连击、潜行制服敌人和侦探工具，将系列推断的“开放世界动作”细化为“潜行格斗与侦探解谜”。[商店资料](https://store.steampowered.com/api/appdetails?appids=35140&cc=us&l=english) |
| 308600 | Skillshot City | 保留动作/冒险，把“体育”改为“大逃杀/技能构筑”。开发团队在改名公告中指明旧名 Gene Shift Auto；同一 AppID 的玩法包括战圈收缩、组合技能和复活。[改名公告](https://store.steampowered.com/news/posts/?appids=308600&enddate=1759503138&feed=steam_community_announcements) · [商店资料](https://store.steampowered.com/api/appdetails?appids=308600&cc=us&l=english) |
| 555950 | Danganronpa Another Episode: Ultra Despair Girls | 按外传自身的持枪战斗归入第三人称射击。其他《弹丸论破》作品各自分类。[商店资料](https://store.steampowered.com/api/appdetails?appids=555950&cc=us&l=english) |
| 704510 | Mercury Fallen | 按地下基地建设、调度殖民者和管理资源，从表格的策略移入模拟经营。页面主类仍显示为“策略/模拟”。[商店资料](https://store.steampowered.com/api/appdetails?appids=704510&cc=us&l=english) |
| 1714240 | Soul Stalker | 保留动作/冒险。开发者描述的是同时使用四至六件武器抵御敌潮的弹幕生存 Roguelike，旧规则将其猜为“魂系”。[商店资料](https://store.steampowered.com/api/appdetails?appids=1714240&cc=us&l=english) |
| 2825530 | Beholder: Conductor | 玩家在列车上检查行李、监督乘客并维持秩序。归入模拟经营，撤下从系列背景套用的房东文案。[商店资料](https://store.steampowered.com/api/appdetails?appids=2825530&cc=us&l=english) |
| 3010070 | Man I Just Wanna Go Home | 按开发者描述的视觉小说、玩家选择和十三种结局归入叙事组，表格名称为“独立/其他”。[商店资料](https://store.steampowered.com/api/appdetails?appids=3010070&cc=us&l=english) |

移除了七条已产生误导性类别或文案的单款名称规则，涉及 Skillshot City、Soul Stalker、What the Fog、Operation: Polygon Storm、Beholder: Conductor、Spin Hero 和 Man I Just Wanna Go Home。同名的其他 AppID 不再继承这些旧判断。当前规则里的主类和经核对的子类带有来源；氛围、强度、推荐语继续使用各自的推断、生成或未知状态。

## 重放与范围

- 全部 117 款的公开商店标题、AppID、预期值、已核对字段和引用见[固定样本](../../tests/fixtures/classification-p2.json)。具体取舍写在[内置规则](../../src/steam_library_toolkit/resources/rules/classification_overrides.json)的 `reason` 中。固定样本使用公开标题，实际库另外用保存的显示名称重放。
- 在源码目录运行 `python tools/review_classification_sample.py --sample-set p2` 可离线检查两种视图。已有库可用 `steam-library reclassify --input 原库 -o 新库` 生成独立结果。[重新分类](../guides/CLASSIFICATION_OVERRIDES.md)
- 在同一份已保存快照上逐个 AppID 对比，835 条采集记录的业务字段和原运行 16 个文件的 SHA-256 保持一致。824 款游戏中，本批以外的 707 款保留原表格分类、页面分类和收藏分组。队列复查得到 P1 为 0、P2 为 0、P3 为 514。
- 修正了生成推荐语时忽略已核对子类的问题。本批 19 款和此前已核对子类的 134 款，现在会在卡片上显示具体子类。这 134 张历史卡片只改了推荐语，其余 573 张批次外卡片逐字段一致。自动生成的文字仍标记为 `generated`，用户填写的推荐语优先展示。
- 这次结论来自开发者资料和离线重放。混合玩法的主类是项目的编辑取舍，个人规则仍可覆盖。P3 项目和未核对的细分继续保留原有证据状态。
