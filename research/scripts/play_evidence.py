"""Read-only, language-specific action cues from plain game descriptions."""
import re
import unicodedata


CUES = ('play_ball', 'drive_race', 'manage_team', 'recruit', 'budget',
        'melee', 'traverse', 'aim', 'fire', 'barrage', 'build', 'quest_choice', 'grow')

# Match actions with their objects. A sport, weapon or progression system alone
# says little about what the player controls. Generic driving also needs a race.
_EN = {
    'play_ball': r'play (?:soccer|football|basketball|baseball|tennis|hockey|golf|volleyball)(?![- ](?:manager|coach|themed))'
                 r'|(?:dribble|pass|kick|hit|serve|shoot|putt) (?:the |a )?ball|dribble past|score goals?|shoot hoops|slam[- ]dunk',
    'drive_race': r'drive|drift(?! racing)|overtake|take the wheel|(?:get|sit) behind the wheel'
                  r'|race (?:against (?:your )?(?:rivals?|opponents?|friends?|other players)|(?:your|a|the) (?:cars?|karts?))',
    'manage_team': r'(?:manage|coach|run|take charge of) (?:your |a |the |an )?(?:own )?'
                   r'(?:(?:football|soccer|basketball|baseball|hockey|sports?|racing|race|motorsport) )?(?:team|club|squad|roster)s?'
                   r"(?!['’]s| (?:budget|finances|payroll))"
                   r'|(?:set|pick|choose) (?:your |the )?(?:starting )?line[- ]?up',
    'recruit': r'(?:recruit|sign|draft|scout|trade|buy|sell|transfer) (?:your |new |star |top |the best ){0,2}'
               r'(?:players?|athletes?|drivers?|footballers?|rookies?)|(?:negotiate|handle|manage) (?:player )?transfers?',
    'budget': r"(?:balance|manage|set|control|plan|allocate) (?:your |a |the )?(?:(?:club|team)(?:['’]s)? |transfer |wage ){0,2}"
              r'(?:budget|finances|payroll|salary cap)',
    'melee': r'(?:swing|wield|slash with) (?:a |your |the )?(?:swords?|blades?|axes?)|slash (?:through|your way)'
             r'|punch (?:and|or) kick|parry (?:incoming |enemy )?(?:attacks?|blows?|strikes?)'
             r'|(?:engage|fight) in (?:melee|close[- ]quarters|hand[- ]to[- ]hand)(?: combat)?'
             r'|(?:perform|chain|execute|unleash|string together) (?:\w+ ){0,2}combos?',
    'traverse': r'(?:jump|leap|hop) (?:across|between|over|from|onto) (?:\w+ ){0,2}(?:platforms?|gaps?|obstacles?|pits?|roofs?)'
                r'|(?:climb|scale|run up) (?:\w+ ){0,2}(?:walls?|cliffs?|ledges?)|(?:sneak|creep|slip) (?:past|through|behind)',
    'aim': r'take aim|manually aim|aim (?:at|down sights|and (?:fire|shoot(?! hoops))|(?:your |the |a )?(?:guns?|rifles?|weapons?|bow))',
    'fire': r'open fire|pull the trigger|aim(?: \w+){0,3},? (?:and|then) (?:shoot(?! hoops)|fire)'
            r'|(?:shoot|fire) (?:at|(?:your |the |a |an |enemy |machine ){0,2}'
            r'(?:weapons?|guns?|rifles?|pistols?|bullets?|missiles?|projectiles?|enemies|enemy|targets?|monsters?|zombies?|barrage))'
            r'|gun down|manually (?:fire|shoot)',
    'barrage': r'(?:dodge|evade|weave through|avoid|unleash|fire|survive) (?:\w+ ){0,4}'
               r'(?:bullet (?:hell|patterns?|curtains?|barrages?)|(?:barrages?|waves?|storms?|hail) of (?:enemy )?bullets)',
    'build': r'(?:spend|assign|allocate|distribute|invest) (?:your |earned |available ){0,2}'
             r'(?:(?:skill|talent|attribute|stat|ability) points?|points (?:in|into|on|to|across) (?:your )?(?:skills|stats|attributes))'
             r'|(?:choose|select|pick|customi[sz]e|combine|mix and match) (?:a |your |the |character |starting |own ){0,3}'
             r'(?:class(?:es)?|skill (?:trees?|paths?)|talents?|speciali[sz]ations?|character builds?)'
             r"|(?:craft|customi[sz]e|tailor|combine|mix and match) (?:your |own |unique |character['’]s ){0,3}"
             r'(?:skills|abilities)(?! (?:system|menu|screen))'
             r'|(?:choose|pick|select) from (?:\w+ ){1,3}classes',
    'quest_choice': r'(?:choose|decide) (?:which quests? to (?:take|accept|pursue)|how to (?:complete|resolve|finish) (?:each |a |the )?quests?)'
                    r'|(?:choices|decisions) (?:that |will |can ){0,2}(?:change|affect|determine|shape|alter) (?:the |your )?'
                    r'(?:quest (?:outcomes?|endings?)|outcomes? of (?:your |the )?quests?)',
    'grow': r'(?:level up|develop|grow|train|raise) (?:your |a |the |own ){0,2}(?:characters?|heroes|hero|party|companions?)'
            r'|level (?:your |a |the )?(?:characters?|heroes|hero|party) up|(?:gain|earn) (?:experience|xp) to (?:level up|grow stronger)',
}
_ZH = {
    'play_ball': r'踢足球|打(?:篮球|网球|排球|棒球|高尔夫|羽毛球)|射门|运球|带球过人|传球|投篮|扣篮|罚球|挥杆|挥拍击球',
    'drive_race': r'驾驶(?!员|舱|模拟|体验)|开着|操控(?:赛车|卡丁车)|漂移|超车|争夺杆位|冲过终点',
    'manage_team': r'(?:执教|经营|管理|运营|组建|带领|接管)(?:你的?|自己的?|一支|一家|足球|篮球|赛车|职业|顶级|梦幻){0,3}'
                   r'(?:球队|俱乐部|车队)(?!的?(?:转会|薪资)?(?:预算|财务|工资帽))|(?:安排|调整|制定|选择)(?:首发|比赛)?阵容',
    'recruit': r'(?:招募|签约|签下|交易|买卖|引进|选拔|挖掘)(?:新的?|顶尖|明星|优秀的?)?(?:球员|球星|选手|车手)'
               r'|(?:处理|安排|操作|谈判|进行)(?:球员)?转会',
    'budget': r'(?:管理|平衡|控制|分配|制定|规划)(?:你的?|球队|俱乐部|车队|的|转会|薪资){0,3}(?:预算|财务|工资帽)',
    'melee': r'挥(?:舞|动)?(?:你的?|手中(?:的)?|长|巨)?剑|挥拳|拳打脚踢|近身(?:格斗|搏斗|肉搏|战斗|攻击)'
             r'|(?:进行|展开|使用)近战|格挡(?:反击|敌人?的?攻击)|(?:施展|打出|使出|衔接)(?:华丽的?)?(?:连招|连击)',
    'traverse': r'(?:跳|跃|跨)(?:过|上|到|越)(?:各种|移动的?|一个个)?(?:平台|障碍|深坑|鸿沟|陷阱)'
                r'|平台(?:之?间|上)(?:来回|不断)?跳跃|攀(?:爬|登)(?:墙壁?|岩壁|悬崖)|潜行(?:绕过|躲避|穿过|潜入|接近|暗杀)|潜入敌营',
    'aim': r'手动瞄准|瞄准(?:敌人?|对手|怪物|目标|要害|头部|靶心|并|后|开火|射击|[、,]|$)',
    'fire': r'开火|扣动扳机|手动射击|瞄准(?:敌人|目标)?(?:并|后)?射击|(?:射击|扫射|射杀)(?:敌人?|目标|对手|怪物|僵尸)'
            r'|(?:向|朝|对)(?:敌人?|目标|怪物)(?:进行)?射击|(?:射出|发射)(?:子弹|炮弹|导弹)',
    'barrage': r'(?:躲避|闪避|避开|穿越|穿梭于|发射|释放|打出)(?:敌人的?|敌方|密集的?|致命的?|漫天的?|层层){0,3}弹幕',
    'build': r'(?:分配|投入|消耗|使用)(?:你的?|角色的?|获得的?|自由){0,2}(?:技能|属性|天赋|能力)点(?:数)?'
             r'|(?:选择|挑选|自选|定制|组合|搭配)(?:你的?|角色的?|不同的?|初始|自己的?|多种){0,2}'
             r'(?:职业(?!球|联赛|车队|生涯)|天赋|技能树|技能分支|技能组合)'
             r'|(?:定制|自定义|组合|搭配)(?:专属的?|独特的?|你的?|角色的?|自己的?|多种){0,2}技能(?!点|菜单|界面)'
             r'|(?:从|在)[一二三四五六七八九十百多\d]+(?:种|个)(?:不同的?)?职业中(?:自由|进行)?(?:挑选|选择)'
             r'|(?:打造|构筑)(?:专属|自己的?|独特的?|角色)?流派',
    'quest_choice': r'(?:决定|影响|改变)(?:每个|不同|支线|主线)?任务的?(?:走向|结果|结局|分支|完成方式)'
                    r'|选择(?:接受|完成|执行)(?:哪些|哪个)任务|决定如何完成任务',
    'grow': r'(?:培养|培育|养成|训练|升级)(?:你的?|自己的?|队伍中的?)?(?:角色|英雄|同伴)'
            r'|提升(?:你的?)?(?:角色|英雄|同伴)(?:的)?等级|(?:获得|积累)经验(?:值)?(?:来|并|以)?升级',
}

_RULES = {
    'en': {k: re.compile(rf'\b(?:{v})\b') for k, v in _EN.items()},
    'zh': {k: re.compile(rf'(?:{v})(?!系统|游戏|模式|机制|动画|动作|功能|音效|特效|教程|辅助)') for k, v in _ZH.items()},
}
_RACE = {
    'en': re.compile(r'\b(?:rac(?:e|es|ing|ers?)|race ?cars?|motorsport|rally|karts?|circuits?|race ?tracks?|lap times?|finish line)\b'),
    'zh': re.compile(r'赛车|竞速|卡丁车|赛道|拉力赛|方程式|比赛圈速'),
}

# Keep lists together so a leading negation, optional mode or NPC still
# governs coordinated actions. Start again at an independent contrast.
_BREAK = re.compile(r'[.!?;。…\r\n]+|\b(?:but|whereas|however|while)\b|但(?:是)?|然而|而是|而(?=你|玩家)')
_SKIP = {
    'en': re.compile(r"\b(?:not|no|never|neither|without|cannot|unable|instead of|rather than|optional(?:ly)?|mini[- ]?games?"
                     r"|side activities|cutscenes?|trailers?|watch|watching|coming soon|planned|automatic(?:ally)?|auto[- ](?:aim|fire))\b|n['’]t\b"),
    'zh': re.compile(r'不(?!仅|断|停|同|但)|并非|无需|无须|没有|禁止|可选(?:的|模式|活动|玩法)|小游戏|过场|预告|观看|即将|自动'),
}
# A target ("aim at enemies", "瞄准敌人") is not a new subject. Otherwise
# stop accepting actions from the first likely non-player actor onwards.
_OTHER = {
    'en': re.compile(r'(?<!at )(?<!shoot )(?<!past )\b(?:npcs?|enemies|enemy|opponents?|bots?|ai|boss(?:es)?|monsters?|other players?)\b'
                     r'(?! (?:attacks|blows|strikes|bullets|projectiles)\b)'),
    'zh': re.compile(r'(?<!准)(?<!向)(?<!朝)(?<!对)(?<!击)(?<!杀)(?:npc|敌人|敌方|对手|怪物|电脑|机器人|boss|其他玩家)(?!的?(?:攻击|弹幕|子弹))'),
}


def cues(text: str, lang: str) -> list[str]:
    """Return only the ordered names of observed actions, never the prose."""
    if not isinstance(text, str) or lang not in ('en', 'zh'):
        raise ValueError('Expected plain text and language en or zh')
    value = unicodedata.normalize('NFKC', text).casefold().replace('‑', '-').replace('‐', '-')
    found = set()
    for part in _BREAK.split(value):
        clause = ' '.join(part.split())
        if not clause or _SKIP[lang].search(clause):
            continue
        other = _OTHER[lang].search(clause)
        for key, pattern in _RULES[lang].items():
            match = pattern.search(clause)
            if not match or (other and match.start() >= other.start()):
                continue
            if key != 'drive_race' or _RACE[lang].search(clause):
                found.add(key)
    return [key for key in CUES if key in found]
