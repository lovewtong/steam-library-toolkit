"""Shared genre mapping and gameplay evidence for the table and picker."""
from functools import lru_cache
import json
import re
import unicodedata

from steam_library_toolkit.classification.overrides import MAIN_TO_PRIMARY, correction, unique_object
from steam_library_toolkit.paths import RESOURCES

# More specific gameplay wins over broad Action/Adventure and Indie labels.
GENRE_RULES = (
    ('射击', ('Shooter', 'FPS', 'TPS', '射击')),
    ('RPG', ('RPG', 'JRPG', '角色扮演')),
    ('策略', ('Strategy', '策略')),
    ('模拟经营', ('Simulation', '模拟')),
    ('体育/竞速', ('Sports', 'Racing', '体育', '竞速')),
    ('动作/冒险', ('Action', 'Adventure', '动作', '冒险')),
    ('休闲/益智', ('Casual', 'Puzzle', '休闲', '益智', '解谜')),
    ('独立/其他', ('Indie', '独立')),
)


def genre_category(genres):
    labels = {label.strip().casefold() for label in (genres or []) if isinstance(label, str)}
    for category, aliases in GENRE_RULES:
        matched = sorted(labels.intersection(alias.casefold() for alias in aliases))
        if matched:
            return category, {'source': 'genre_rules', 'state': 'inferred', 'matched_genres': matched}
    return '其他', {'source': 'unknown', 'state': 'unknown', 'reason': 'no_recognized_genre'}


def genre_primary(genres):
    return MAIN_TO_PRIMARY[genre_category(genres)[0]]


# Keep the title and each genre separate. Steam features are never gameplay text.
CARD_TERMS = ('card game', 'card games', 'card battler', 'card battle', 'card based',
              '卡牌游戏', '卡牌对战', '卡牌构筑', '卡组构筑')
ROGUE_TERMS = ('roguelike', 'roguelite', 'rogue like', 'rogue lite', '肉鸽')
TURN_TERMS = ('turn based', '回合制', '回合策略', '回合战术')


def _normalize(text):
    text = unicodedata.normalize('NFKC', text.replace('™', ' ')).casefold()
    return re.sub(r'[\s‐‑‒–—-]+', ' ', text).strip()


@lru_cache(maxsize=128)
def _term_pattern(term):
    # A Chinese phrase may be embedded in a longer title without spaces.
    escaped = re.escape(_normalize(term))
    return re.compile(r'(?<!\w)' + escaped + r'(?!\w)' if term.isascii() else escaped)


class GameplayText:
    def __init__(self, name, genres):
        self.genres = {_normalize(g) for g in genres or () if isinstance(g, str)}
        self.fields = self.genres | {_normalize(name or '')}

    def matches(self, terms):
        return any(_term_pattern(term).search(field) for term in terms for field in self.fields)

    def card_play(self):
        # Bare Card/Deck in a title can mean hardware, platforms or a proper name.
        # A deckbuilder may use dice or items instead of cards.
        return bool(self.genres & {'card', 'cards', '卡牌', '集换式卡牌'}) or self.matches(CARD_TERMS)


@lru_cache(maxsize=1)
def _gameplay_rules():
    path = RESOURCES / 'rules/gameplay_evidence.json'
    return json.loads(path.read_text(encoding='utf-8'), object_pairs_hook=unique_object)


def gameplay_evidence(game):
    """Positive gameplay evidence only. This cannot approve a primary classification."""
    rule = correction(game, _gameplay_rules())
    if rule:
        return {'reference': f"https://store.steampowered.com/app/{game['appid']}/", **rule}
