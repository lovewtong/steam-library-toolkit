"""Extract player activities from one anonymous description, without classification."""
import re
import unicodedata


ACTIVITY_CODES = ('growth_only', 'operate', 'race_goal', 'role_play', 'sport_play', 'tactics')

# Actions require an object or goal. Driving and the presence of a track are
# insufficient for race_goal. Character growth is independent of role choices.
_EN = {
    'race_goal': r'race (?:head[- ]to[- ]head )?(?:against |with |your |other )(?:your |other |real |ai ){0,2}'
                 r'(?:friends|rivals?|opponents?|drivers|racers|players|bots|cars)'
                 r'|(?:win|enter|compete in|participate in) (?:the |a |street |car |kart |off[- ]road |online ){0,3}races?'
                 r'|(?:beat|improve|break|set|chase|post) (?:your |the |a |best |fastest |new |own |record ){0,3}lap (?:times?|records?)'
                 r'|(?:set|drive|clock) (?:the |a )?fastest lap|(?:fight|compete|qualify) for pole position'
                 r'|(?:race to|be (?:the )?first to cross) the finish line|cross the finish line (?:first|ahead of \w+)'
                 r'|(?:overtake|outdrive|outrace) (?:your |other )?(?:rivals?|opponents?|drivers|racers)',
    'sport_play': r'play (?:a game of |competitive )?(?:soccer|football|basketball|baseball|tennis|hockey|golf|volleyball|badminton|rugby|cricket)'
                  r'(?![- ](?:manager|coach|tycoon|themed|management))'
                  r'|(?:dribble|pass|kick|serve|putt|shoot) (?:the |a )?ball|dribble past|shoot hoops|score (?:a )?goals?'
                  r'|(?:score|throw) (?:a )?touchdowns?|hit (?:a )?home runs?|save (?:a )?penalt(?:y|ies)',
    'operate': r'(?:deliver|transport|haul|ferry) (?:your |the |heavy |valuable |paying ){0,2}'
               r'(?:cargo|goods|freight|loads|packages|parcels|passengers)'
               r'|(?:drive|pilot|operate) (?:your |a |the )?(?:bus|train|truck|tram|taxi|trains|buses) (?:on (?:time|schedule)|to a timetable)'
               r'|(?:repair|fix|maintain|restore) (?:your |the |a |broken |old ){0,2}(?:cars?|trucks?|trains?|vehicles?|engines?)'
               r'|(?:manage|run|operate|own|coach|take charge of) (?:your |the |a |an |own ){0,2}'
               r'(?:(?:sports?|football|soccer|basketball|baseball|hockey|racing|motorsport) (?:team|club)s?'
               r'|teams?|clubs?|garages?|(?:auto |car )?repair shops?|(?:transport|trucking|bus|railway|logistics) (?:company|business|empire))'
               r'|(?:sign|trade|draft) (?:new |star )?players|(?:set|pick) (?:your |the )?starting line[- ]?up',
    'role_play': r'(?:choose|select|speciali[sz]e in|customi[sz]e) (?:your |a |the |character |starting ){0,2}'
                 r'(?:class(?:es)?|talents|skill trees?|character builds?|speciali[sz]ations?)'
                 r'|(?:choose|pick) from (?:\w+ ){1,3}classes|(?:spend|allocate|distribute|invest) (?:your )?(?:skill|stat|talent|attribute) points'
                 r'|(?:recruit|befriend) (?:new |unique |your )?companions|(?:assemble|form|build|customi[sz]e) (?:a |the |your |own ){0,2}'
                 r'(?:party(?! game)|team of heroes)'
                 r'|(?:choose|decide) (?:which quests? to (?:take|accept|pursue)|how to (?:complete|resolve|finish) (?:each |the |a )?quests?)'
                 r'|(?:choices|decisions) (?:that |will |can ){0,2}(?:change|affect|determine|shape|alter) (?:the |your )?'
                 r"(?:quest (?:outcomes?|endings?)|companions?['’] (?:fates?|loyalty)|character['’]s (?:story|destiny|fate))"
                 r'|(?:play as|take on the role of|create your) (?:\w+ ){1,5}(?:embark on|undertake|complete|accept) (?:\w+ ){0,2}quests',
    'growth_only': r'level up|(?:gain|earn|collect) (?:experience points|xp)|(?:level|upgrade) (?:your |a |the )?(?:hero|character|party|gear|equipment|weapons?)'
                   r'|(?:collect|find|gather|earn) (?:rare |epic |random |powerful ){0,2}loot'
                   r'|unlock (?:new |powerful |unique ){0,2}(?:skills|abilities|weapons|perks|upgrades|gear)',
    'tactics': r'(?:command|deploy|position|maneuver|manoeuvre|direct|move|lead) (?:your |an? |the |own |military |combat ){0,3}'
               r'(?:troops|units|army|armies|soldiers|battalions|squads?|fleets?|forces)'
               r'|(?:plan|set|choose|change) (?:your |the )?(?:battle formations?|flanking maneuvers?|ambushes)'
               r'|(?:manage|control|allocate|secure|capture) (?:your |the )?(?:strategic resources|supply lines|resource nodes)',
}
_ZH = {
    'race_goal': r'(?:与|跟|和|挑战)(?:其他|来自全球的?|你的?|众多|世界各地的?){0,2}(?:玩家|车手|对手|好友|朋友|赛车手|电脑|ai)'
                 r'(?:同场|在线|展开|进行|一同|激烈){0,2}(?:竞速|飙车|赛车对决)'
                 r'|(?:争夺|抢占|夺取)(?:发车)?杆位|(?:刷新|挑战|打破|跑出|提升|缩短|创造)(?:自己的?|最佳|最快|最短|赛道|单圈|个人){0,3}圈速'
                 r'|(?:率先|第一个|抢先)(?:冲过|到达|越过|冲出)终点|(?:参加|赢得|夺得)(?:街头|公路|越野|卡丁车|赛车)?(?:竞速赛|赛车比赛|拉力赛)'
                 r'|(?:在赛道上|驾驶赛车|驾驶卡丁车|超越对手)(?:[，, ]|并|奋力|激烈|与对手){0,3}争夺(?:第一|名次|冠军|领先)',
    'sport_play': r'踢足球|打(?:篮球|网球|排球|棒球|高尔夫|羽毛球|乒乓球)|射门|运球|带球过人|传球|投篮|扣篮|挥拍击球|扑出点球|挥杆击球',
    'operate': r'(?:运输|运送|接送|运载|搭载|配送|送达|交付)(?:各种|不同的?|你的?|大量|重要的?|沉重的?){0,2}(?:货物|货品|货运订单|乘客|旅客|包裹|快递)'
               r'|(?:按时|准时|按(?:照)?时刻表)(?:驾驶|开往|到站|发车|送达)|(?:维修|修理|修复|保养)(?:你的?|各种|损坏的?)?(?:汽车|卡车|车辆|引擎|发动机)'
               r'|(?:经营|运营|管理|接管|执教|组建)(?:你的?|自己的?|一支|一家|职业|足球|篮球|赛车|汽车){0,3}'
               r'(?:(?:足|篮|排|棒)?球队|赛?车队|俱乐部|修理厂|维修店|维修厂|车库|(?:物流|运输|货运|公交|铁路)公司)'
               r'|(?:签约|招募|交易|签下)(?:明星|新)?球员|(?:安排|调整|选择)首发阵容',
    'role_play': r'(?:选择|自选|挑选|定制|搭配|组合)(?:你的?|角色的?|初始|自己的?|不同的?){0,2}'
                 r'(?:职业(?!球|车|生涯|联赛|选手)|天赋|技能树|技能分支|技能组合)'
                 r'|(?:分配|投入|消耗)(?:你的?|角色的?)?(?:技能|属性|能力|天赋)点|(?:招募|结交)(?:不同的?|新的?|独特的?)?(?:同伴|伙伴|队友)'
                 r'|(?:组建|打造|培养)(?:你的?|自己的?|一支)?(?:冒险|英雄|勇者)队伍|(?:打造|构筑)(?:专属|自己的?|独特的?|角色)?流派'
                 r'|(?:决定|影响|改变)(?:每个|不同|支线|主线)?任务的?(?:走向|结果|结局|分支|完成方式)'
                 r'|选择(?:接受|完成|执行)(?:哪些|哪个)任务|决定如何完成任务'
                 r'|(?:扮演|创建)[\u4e00-\u9fff]{1,10}[, ]?(?:并|去)?(?:接受|接取|完成)(?:剧情|主线|支线|冒险|角色)任务',
    'growth_only': r'(?:获得|收集|积累|赚取)(?:经验值?|战利品|掉落物)|(?:拾取|搜集)(?:敌人掉落的?)?(?:装备|战利品|道具)'
                   r'|(?:提升|提高)(?:你的?|角色的?|英雄的?)?等级|升级(?:你的?|自己的?)?(?:角色|英雄|装备|武器|技能)|打怪升级'
                   r'|解锁(?:新的?|更多|强大的?|独特的?){0,2}(?:技能|能力|装备|武器|天赋)',
    'tactics': r'(?:指挥|部署|调度|调遣|调动|布置|操控)(?:你的?|自己的?|各类|不同的?|作战|战斗|战术|军事|一支){0,3}'
               r'(?:部队|军队|兵力|士兵|单位|小队|军团|舰队|兵种)'
               r'|排兵布阵|(?:调整|安排|布置|选择)(?:作战|战斗|战术)?阵型|(?:设下|布置)伏击'
               r'|(?:管理|控制|分配|争夺|占领|夺取)(?:关键的?)?(?:战略资源|资源点|补给线)',
}
_RULES = {
    'en': {k: re.compile(rf'\b(?:{v})\b(?! (?:system|tutorial|animation|sound effects?|mode)\b)') for k, v in _EN.items()},
    'zh': {k: re.compile(rf'(?:{v})(?!系统|游戏|模式|机制|动画|动作|功能|音效|特效|教程|辅助)') for k, v in _ZH.items()},
}

# Preserve lists and introductory modifiers across commas. A contrast or
# coordinated clause with an explicit player subject starts a fresh scope.
_BREAK = re.compile(r'[.!?;。…\r\n]+|\b(?:but|whereas|however|while|instead)\b(?! of)'
                    r'|但(?:是)?|然而|而是|而(?=你|玩家)|\band (?=you\b)')
_BLOCK = {
    'en': re.compile(r"\b(?:not(?! only)|no|never|neither|without|cannot|unable|instead of|rather than|optional(?:ly)?|mini[- ]?games?"
                     r"|side activit(?:y|ies)|cutscenes?|trailers?|watch|spectate|watching|automatic(?:ally)?|coming soon|planned)\b|n['’]t\b"),
    'zh': re.compile(r'不(?!仅|断|停|同|但)|并非|无需|无须|没有|禁止|无法|可选(?!择)|小游戏|过场|预告|观看|即将|自动'),
}
_OTHER = {
    'en': re.compile(r'(?<!against )(?<!against your )(?<!race )(?<!defeat )(?<!beat )'
                     r'\b(?:npcs?|enemies|enemy|opponents?|rivals?|bots?|ai|computer|boss(?:es)?|monsters?|other players?)\b'),
    'zh': re.compile(r'(?<!与)(?<!跟)(?<!和)(?<!击败)(?<!超越)(?<!打败)(?:npc|敌人|敌方|对手|怪物|电脑|机器人|boss|其他玩家)'),
}
_INCIDENTAL = {
    'en': re.compile(r'\b(?:in|as|during) (?:an? |the )?(?:optional|mini[- ]?game|side activity|cutscene|trailer)\b'),
    'zh': re.compile(r'仅限|只在|(?:作为|属于)(?:可选|小游戏|支线活动)'),
}


def extract(text: str, lang: str) -> list[str]:
    """Return sorted, unique action codes. Never return the source text."""
    if not isinstance(text, str) or lang not in ('en', 'zh'):
        raise ValueError('Expected plain text and language en or zh')
    value = unicodedata.normalize('NFKC', text).casefold().replace('‑', '-').replace('‐', '-')
    found = set()
    for part in _BREAK.split(value):
        clause = ' '.join(part.split())
        blocked = _BLOCK[lang].search(clause)
        other = _OTHER[lang].search(clause)
        for key, pattern in _RULES[lang].items():
            match = pattern.search(clause)
            if not match or (blocked and blocked.start() < match.end()) or (other and other.start() <= match.start()):
                continue
            tail = clause[match.end():].partition(',')[0]
            if not _INCIDENTAL[lang].search(tail):
                found.add(key)
    return sorted(found)
