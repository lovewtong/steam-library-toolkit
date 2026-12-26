"""Offline action cues for normalized store text. No scoring or classification.

An action can be shared by several genres. Its category is a review hint.
Local exclusions cannot resolve arbitrary narrative subjects or decide which
activity occupies most of a game. Unrecognized wording supplies no evidence.
"""
import re
import unicodedata


# Keep verbs close to specific objects or outcomes. No bare genre names,
# generic verbs ("explore", "fight"), or arbitrary free-text gaps.
_RULES = {
    'solve_puzzles': ('休闲/益智',
        r'(?:solve|solving|crack) (?:a |the )?(?:(?:logic|complex|challenging|intricate|environmental|physics) )?(?:puzzles?|riddles?)',
        r'(?:解开|解開|解答|破解|解決|解决)(?:各种|各種|一系列|复杂的?|逻辑|环境)?[谜謎](?:[题題]|[团團]|[语語])'),
    'match_tiles': ('休闲/益智',
        r'(?:match|matching) (?:three or more |three |3 |the |pairs of )?(?:tiles|gems|blocks|candies)',
        r'(?:配对|匹配|消除)(?:相同的?|同色的?|三个以上的?)?(?:方块|方塊|宝石|糖果|图块)'),
    'find_hidden_objects': ('休闲/益智',
        r'(?:find|spot|locate) (?:all )?(?:the )?hidden objects',
        r'(?:找出|寻找|找到)(?:所有)?隐藏的?(?:物品|物件|物体)'),
    'navigate_platforms': ('动作/冒险',
        r'(?:jump|leap|hop|dash) (?:between|across|over|from platform to) (?:moving |floating )?platforms?|navigate (?:tricky |challenging )?platforms',
        r'(?:在|从)?(?:移动|浮动|漂浮)?平台(?:之间|间)(?:来回)?跳[跃躍]|(?:跳过|跳跃穿过|跃过)(?:移动|浮动|漂浮)?平台'),
    'evade_attacks': ('动作/冒险',
        r"(?:dodge|parry|block|evade) (?:incoming |enemy |your opponent['’]s )?(?:attacks|blows|strikes)",
        r'(?:闪避|躲避|格挡|招架)(?:来自)?(?:敌人|对手|怪物|敌方)?的?(?:攻击|重击)'),
    'chain_combos': ('动作/冒险',
        r'(?:chain|execute|unleash|perform) (?:together )?(?:powerful |devastating )?combos',
        r'(?:打出|施展|使出|释放)(?:华丽的?|强力的?)?(?:连招|连击)'),
    'craft_shelter': ('动作/冒险',
        r'(?:build|craft|construct) (?:a |your |your own )?shelter (?:to survive|to stay alive)',
        r'(?:搭建|建造|修建)(?:避难所|庇护所)(?:以|来)?(?:生存|求生|活下去)'),
    'shoot_enemies': ('射击',
        r'(?:shoot|blast|gun down|shoot down) (?:(?:waves|hordes) of |the |your )?(?:enemies|foes|zombies|aliens|monsters|enemy ships)',
        r'(?:射击|射殺|射杀|击落|开火消灭)(?:一波波|成群的?)?(?:敌人|敌机|丧尸|僵尸|外星人|怪物)'),
    'shoot_targets': ('射击',
        r'(?:shoot|fire at|take aim and hit) (?:the |moving |multiple )?targets',
        r'(?:射击|开火击中|瞄准并射击)(?:移动的?|远处的?)?(?:目标|靶子)'),
    'command_units': ('策略',
        r'(?:command|deploy|mobilize|direct) (?:a |an |the |your |your own )?(?:army|armies|forces|troops|units|fleet|fleets)',
        r'(?:指挥|调遣|部署|调动)(?:你的|自己的|一支)?(?:军队|军团|部队|士兵|兵种|舰队|作战单位)'),
    'build_deck': ('策略',
        r'(?:build|assemble|customize|construct) (?:a |the |your |your own )?(?:powerful |unique |card )?deck(?! (?:of a ship|chairs?))',
        r'(?:构筑|组建|打造|组建出|组装)(?:你的|自己的|一套)?(?:专属|强大)?(?:卡组|牌组)'),
    'place_towers': ('策略',
        r'(?:build|place|upgrade) (?:your )?(?:defensive |defen[cs]e )towers',
        r'(?:建造|布置|放置|升级)(?:你的)?防[御禦]塔'),
    'manage_resources': ('策略',
        r'(?:manage|allocate|balance|distribute) (?:your |the )?(?:limited |scarce |strategic )?resources',
        r'(?:管理|分配|调配)(?:你的)?(?:有限的?|稀缺的?|战略)?资源'),
    'run_business': ('模拟经营',
        r'(?:run|manage|operate|expand) (?:a |the |your |your own )?(?:business|shop|store|restaurant|hotel|farm|company|factory|cafe|bakery|park)',
        r'(?:经营|运营|管理)(?:你的|自己的|一家|一座)?(?:商店|店铺|餐厅|饭店|农场|酒店|公司|工厂|咖啡馆|超市|公园)'),
    'grow_crops': ('模拟经营',
        r'(?:plant|grow|harvest|cultivate) (?:your |your own )?crops',
        r'(?:种植|收获|栽种)(?:各种|自己的)?农?作物'),
    'build_city': ('模拟经营',
        r'(?:build|plan|design|manage|expand) (?:a |the |your |your own )?(?:city|metropolis|colony|town|settlement)',
        r'(?:建造|规划|管理|建设|发展)(?:你的|自己的|一座)?(?:城市|城镇|小镇|殖民地)'),
    'level_character': ('RPG',
        r'(?:level up|level|develop) (?:your |a |the )?(?:characters?|heroes|hero|party members)',
        r'(?:升级|培养|提升|培育)(?:你的|自己的)?(?:角色|英雄)(?:等级|属性|能力)?'),
    'allocate_points': ('RPG',
        r'(?:allocate|spend|distribute|assign) (?:your )?(?:skill|stat|attribute|talent) points',
        r'(?:分配|投入|消耗)(?:你的)?(?:属性|技能|天赋|能力)点(?:数)?'),
    'choose_class': ('RPG',
        r'choose (?:your |a )?(?:character |starting )class|choose (?:your |a )class (?:and level up|and allocate|for your character)',
        r'(?:选择|挑选|解锁|切换)(?:你的)?(?:初始|角色|战斗)职业'),
    'race_rivals': ('体育/竞速',
        r'(?:race against|outrun|overtake) (?:your |other )?(?:rivals|racers|drivers|opponents)|race (?:on|around|across) (?:the |challenging )?(?:tracks|circuits)',
        r'(?:在)?赛道上(?:与对手)?(?:竞速|超车|漂移)|(?:驾驶|操控)赛车(?:竞速|漂移|超车)'),
    'beat_lap_times': ('体育/竞速',
        r'(?:beat|improve|set|break) (?:the |your |your best |a new )?(?:lap times?|lap records?|fastest lap)',
        r'(?:刷新|打破|挑战|提高)(?:你的|最佳|最快)?圈速'),
    'score_goals': ('体育/竞速',
        r'(?:score|scoring) (?:more |spectacular )?goals|shoot (?:the )?ball (?:into|through) the (?:net|hoop)',
        r'(?:踢球|射门|投篮|灌篮)(?:并)?得分|(?:将|把)(?:足球踢进球门|篮球投进篮筐)'),
    'make_story_choices': ('独立/其他',
        r'(?:make (?:meaningful )?(?:dialogue )?choices (?:that |to )?|(?:your |dialogue )choices (?:will )?)(?:shape|change|affect|determine|alter|influence|unlock) (?:the |your )?(?:story|narrative|plot|endings?|different endings|multiple endings)',
        r'(?:你的选择|对话选项|选择对白|选择对话|做出选择)(?:将会|将|会|来|从而)?(?:影响|改变|决定|解锁)(?:故事走向|剧情|结局|不同结局|多种结局)'),
}
ACTIONS = {action: rule[0] for action, rule in _RULES.items()}
_PATTERNS = {action: re.compile(rf'(?a:\b(?:{en})\b)|(?:{zh})')
             for action, (_, en, zh) in _RULES.items()}

_BREAK = re.compile(r'[.!?;。！？；\n]+|(?a:\b(?:but|yet|instead(?! of))\b)|但(?:是)?|而是|却')
_INCIDENTAL = re.compile(
    r'(?a:\b(?:mini[ -]?games?|side[ -]?(?:quests?|missions?)|optional(?:ly)?|bonus (?:game )?mode|'
    r'backstory|cutscenes?|years ago|once upon a time|used to|story of|watch(?:ing)?|spectate)\b)|'
    r'小[游遊][戏戲]|迷你[游遊][戏戲]|支[线線]|可[选選]|额外模式|背景故事|过场动画|剧情中|讲述|曾经|多年前|旁观')
_NEGATION = re.compile(
    r"(?a:\b(?:no|not|never|without|cannot|[a-z]+n['’]t|unlike|rather than|instead of|avoid)\b"
    r'(?! (?:only|just|merely)\b))|不(?!仅|但|止|同)|无需|無需|无须|没有|沒有|并非|並非|避免')


def signals(short_description='', about_the_game=''):
    """Return at most one canonical hit per action per field, short first."""
    hits = []
    for field, value in (('short_description', short_description), ('about_the_game', about_the_game)):
        if not isinstance(value, str):
            continue
        found = set()
        text = unicodedata.normalize('NFKC', value).casefold().replace('‑', '-').replace('‐', '-')
        for part in _BREAK.split(text):
            clause = ' '.join(part.split())
            if not clause or _INCIDENTAL.search(clause):
                continue
            # A negated list can span several coordinated verbs. Keep any
            # earlier positive actions, then resume at the next clause.
            negative = _NEGATION.search(clause)
            if negative:
                clause = clause[:negative.start()]
            for action, pattern in _PATTERNS.items():
                if action not in found and pattern.search(clause):
                    found.add(action)
        hits.extend({'field': field, 'category': category, 'action': action}
                    for action, category in ACTIONS.items() if action in found)
    return hits
