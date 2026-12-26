"""Offline bilingual evidence, kept separate from all library and override writers."""
from collections import Counter
import re
import unicodedata

if __package__:
    from . import general_model as general
else:
    import general_model as general


CLASSES = general.CLASSES
LANGUAGES = ('en', 'zh')
ENCODERS = ('english', 'mini', 'e5')
HEADS = tuple(f'{encoder}_{n}' for encoder in ENCODERS for n in (854, 983))
CUES = ('circuit', 'ball', 'management')
_TRACK = re.compile(
    r'\b(?:racing|racers?|rally|motorsport|kart(?:ing)?|race ?cars?|circuits?|race ?tracks?)\b|'
    r'赛车|竞速|卡丁车|赛道|拉力赛|方程式')
_DRIVE = re.compile(
    r'\b(?:rac(?:e|ing) against (?:rivals?|opponents?|friends?|others?|players?)|driv(?:e|ing)|drift(?:ing)?|overtak(?:e|ing)|lap times?|'
    r'fastest lap|time trials?|finish line|behind the wheel|outrun)\b|驾驶|漂移|超车|冲线|圈速|计时赛|冲过终点')
_SPORT = re.compile(
    r'\b(?:soccer|football|basketball|hockey|baseball|tennis|golf|volleyball|cricket|badminton)\b|'
    r'足球|篮球|冰球|曲棍球|棒球|网球|高尔夫|排球|板球|羽毛球')
_PLAY = re.compile(
    r'\b(?:dribbl(?:e[sd]?|ing)|(?:dunk|kick|putt)(?:s|ed|ing)?|tackl(?:e[sd]?|ing) (?:a |the |your )?(?:opponents?|players?|defenders?)|'
    r'serving|score goals?|swing(?:s|ing)?|'
    r'hit the ball|shoot hoops|free throws?|hole[- ]in[- ]one|tee off|shoot the ball)\b|'
    r'射门|扣篮|运球|带球|传球|投篮|挥杆|击球|推杆|发球|挥拍|罚球|踢球|一杆进洞')
_MANAGE = re.compile(
    r'\b(?:manag(?:e[sd]?|ers?|ement|ing)|coach(?:ing)?|transfer market|team building|draft players|club owner)\b|'
    r'经理|经营|管理|执教|教练|转会市场|招募球员')
_EXCLUDE = re.compile(
    r"\b(?:not|no|never|without|instead of|optional|mini[- ]?games?|trailer|coming soon)\b|n['’]t\b|"
    r'并非|不是|无需|不能|没有|小游戏|预告片|即将')


def cues(text):
    """Require a sport and a matching action in one sentence. Keep management as a veto."""
    if not isinstance(text, str):
        raise ValueError('Expected a description')
    value = unicodedata.normalize('NFKC', text).lower()
    found = set()
    for clause in re.split(r'[.!?;\n。！？；]', value):
        if _MANAGE.search(clause):
            found.add('management')
        if _EXCLUDE.search(clause):
            continue
        if _TRACK.search(clause) and _DRIVE.search(clause):
            found.add('circuit')
        if _SPORT.search(clause) and _PLAY.search(clause):
            found.add('ball')
    return [k for k in CUES if k in found]


def _language(vectors, hints):
    if not isinstance(vectors, dict) or set(vectors) != set(HEADS):
        raise ValueError('Expect six independent score vectors')
    if not isinstance(hints, list) or hints != [k for k in CUES if k in hints]:
        raise ValueError('Unexpected activity evidence')
    scores = {k: general.scores(vectors[k]) for k in HEADS}
    result = {k: general.first(v) for k, v in scores.items()}
    result['blend'] = general.first({
        k: round((scores['mini_983'][k] + scores['e5_983'][k]) / 2, 8) for k in CLASSES
    })
    return result


def decide(current, protected, evidence):
    """Score both languages separately before simulating any change to the table."""
    if current not in (*CLASSES, '-') or type(protected) is not bool:
        raise ValueError('Invalid current class or protection')
    if not isinstance(evidence, dict) or set(evidence) != set(LANGUAGES):
        raise ValueError('Expected paired language inputs')
    choices = {}
    for lang in LANGUAGES:
        entry = evidence[lang]
        if not isinstance(entry, dict) or set(entry) != {'scores', 'cues'}:
            raise ValueError('Only numeric evidence and activity flags are allowed')
        choices[lang] = _language(entry['scores'], entry['cues'])
    eligible = not protected and current in CLASSES
    votes = Counter(choices[lang][k] for lang in LANGUAGES for k in ('mini_983', 'e5_983'))
    # The two models and their languages are dependent. Three votes are a review heuristic.
    winner = next((c for c in CLASSES if votes[c] >= 3), '?')
    flags = set().union(*(evidence[lang]['cues'] for lang in LANGUAGES))
    sport = bool(flags & {'circuit', 'ball'}) and 'management' not in flags
    labels = {'retain': current}
    for lang in LANGUAGES:
        for name, c in choices[lang].items():
            labels[f'{lang}_{name}'] = c if eligible and c != '?' else current
    labels['vote'] = winner if eligible and winner != '?' else current
    labels['sport'] = labels['vote']
    if eligible and winner == '?' and sport and votes['D'] >= 1:
        labels['sport'] = 'D'
    return dict(current=current, protected=protected, eligible=eligible, choices=choices,
                votes=dict(votes), winner=winner, sport=sport, labels=labels, suggestion=None)
