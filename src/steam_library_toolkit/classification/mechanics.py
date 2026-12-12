"""Bounded pairs of related actions. Neither action alone names a genre."""


def _pair(left, right, *, english=False):
    # Avoid connecting two sentences, a negated second action, or an optional mode.
    gap = (r'(?:(?!(?a:\b(?:not|no|never|without|cannot|instead|optional|mini[ -]?game|'
           r'side quest|but|unlike|[a-z]+n[’\']t)\b)|不|无|無|没|沒|并非|而是|小游戏|小遊戲|支线|可选)'
           r'[^.!?;。！？；\n])')
    if english:
        left, right = (rf'(?a:\b(?:{expr})\b)' for expr in (left, right))
    return rf'(?:{left}{gap}{{0,56}}?{right}|{right}{gap}{{0,56}}?{left})'


PAIRS = {
    '模拟经营': (
        ('雇用员工并管理收支', _pair(r'(?:聘请|招聘|招募|雇用|雇佣)(?:员工|店员|工人|职员)',
                                r'(?:管理收支|控制成本|制定价格|定价|调整价格|发放工资|支付工资|收支平衡)')),
        ('hire staff and set prices', _pair(r'hire (?:new )?(?:workers|employees|staff)',
                                      r'set (?:your )?prices|balance (?:your |the )?books|manage (?:your )?budget|pay wages',
                                      english=True)),
    ),
    'RPG': (
        ('选择职业并分配属性', _pair(r'(?:选择|挑选|解锁|切换)(?:初始|角色)?职业',
                               r'(?:分配|提升)(?:属性|技能点|能力点)')),
        ('choose a class and allocate skill points',
         _pair(r'choose (?:a |your )?(?:character )?class',
               r'(?:allocate|spend|assign) (?:your )?(?:skill|stat|attribute) points', english=True)),
    ),
    '策略': (
        ('指挥部队并占领据点', _pair(r'(?:指挥|部署|调遣)(?:军队|军团|部队|士兵|兵种|舰队)',
                                r'(?:夺取|占领|攻占|争夺|抢占)(?:阵地|据点|地盘|领地|资源点|要塞)')),
        ('command troops and capture territory',
         _pair(r'(?:command|deploy) (?:your )?(?:troops|forces|units|armies)',
               r'(?:capture|conquer|seize|control) (?:enemy )?(?:territory|territories|outposts|bases)', english=True)),
    ),
    '体育/竞速': (
        ('赛道上刷新圈速', _pair(r'(?:赛道|赛车|弯道|排位赛|计时赛)', r'(?:圈速|冲过终点|超车|漂移过弯)')),
        ('race on a track and beat your lap time',
         _pair(r'tracks?|circuits?|races?', r'lap times?|fastest lap|overtake (?:your )?rivals', english=True)),
    ),
    '射击': (
        ('瞄准并射击', _pair(r'(?:瞄准|瞄準)', r'(?:开枪|開槍|开火|射击|射擊|换弹)')),
        ('aim and shoot', _pair(r'aim|take aim|look down the sights', r'shoot|fire|reload', english=True)),
    ),
    '独立/其他': (
        ('选择对白改变结局', _pair(r'(?:选择|决定)(?:对白|台词|对话|回应)|对话选项',
                                r'(?:结局|故事走向|剧情分支)')),
        ('choose dialogue and unlock endings',
         _pair(r'(?:choose|pick) (?:your )?(?:dialogue|responses)|dialogue choices',
               r'endings?|branching (?:story|paths|narrative)', english=True)),
    ),
    '休闲/益智': (
        ('旋转拼块拼出图案', _pair(r'(?:旋转|移动|滑动|交换|翻转)(?:方块|拼块|拼片|拼图|格子)',
                               r'拼出|还原图案|消除方块|连成一线|最少的?步数')),
        ('slide tiles to match the pattern',
         _pair(r'(?:rotate|slide|swap|align) (?:the )?(?:tiles|pieces|blocks)',
               r'(?:match|recreate|complete|form) (?:a |the )?(?:pattern|image)|fewest moves', english=True)),
    ),
    '动作/冒险': (
        ('格挡并反击', _pair(r'格挡|招架|闪避', r'反击|连击|连招|处决')),
        ('parry and counterattack',
         _pair(r'parry|dodge', r'counterattack|counter-attack|counter attacks|combos?|riposte', english=True)),
    ),
}
