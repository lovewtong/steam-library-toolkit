"""Table classification and rendering, independent of command argument parsing."""
import json
import csv
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from steam_library_toolkit.sources.reconcile import atomic_text
from steam_library_toolkit.classification.rules import (
    GameplayText, ROGUE_TERMS, TURN_TERMS, gameplay_evidence, genre_category,
)


# 标签：可多选，用于细粒度描述
TAG_RULES = [
    {"tag": "单人", "condition": "single"},           # 支持单人
    {"tag": "多人", "condition": "multiplayer"},     # is_multiplayer True
    {"tag": "合作", "condition": "coop"},            # categories 含 Co-op
    {"tag": "手柄", "condition": "controller"},      # is_controller True
    {"tag": "剧情", "keywords": ["剧情", "Story", "叙事", "Visual Novel", "视觉小说"]},
    {"tag": "Roguelike", "keywords": ROGUE_TERMS},
    {"tag": "开放世界", "keywords": ["开放世界", "Open World", "沙盒", "Sandbox"]},
    {"tag": "像素/复古", "keywords": ["像素", "Pixel", "复古", "Retro", "2D"]},
    {"tag": "恐怖", "keywords": ["恐怖", "Horror", "惊悚"]},
    {"tag": "回合制", "keywords": TURN_TERMS},
    {"tag": "即时战略", "keywords": ["RTS", "即时战略", "Real-Time Strategy"]},
    {"tag": "卡牌", "condition": "card_play"},
    {"tag": "模拟", "keywords": ["模拟", "Simulation", "管理", "建造"]},
]


def load_library(path: Path) -> list:
    """加载 steam_library.json。"""
    if not path.exists():
        raise FileNotFoundError(f"未找到 {path}，请先用 steam-library collect（源码也可用 steam_collect.py）生成游戏库 JSON。")
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def match_main_category(game: dict) -> str:
    """只使用明确的类型标签；名称特例通过 AppID 校正维护。"""
    return genre_category(game.get('genres'))[0]


def match_tags(game: dict) -> list[str]:
    return _tags_and_evidence(game)[0]


def _tags_and_evidence(game):
    text = GameplayText(game.get('name'), game.get('genres'))
    categories = [c.casefold() for c in game.get('categories') or () if isinstance(c, str)]
    conditions = {
        'single': game.get('is_multiplayer') is False or any('single-player' in c or '单人' in c for c in categories),
        'multiplayer': game.get('is_multiplayer') is True,
        'coop': any('co-op' in c or '合作' in c for c in categories),
        'controller': game.get('is_controller') is True,
        'card_play': text.card_play(),
    }
    fact = gameplay_evidence(game) or {}
    evidence = {'source': 'tag_rules', 'state': 'inferred'}
    if 'tag' in fact:
        evidence['appid_evidence'] = {k: fact[k] for k in ('tag', 'reason', 'reference')}
    tags = []
    for rule in TAG_RULES:
        if (rule['tag'] == fact.get('tag') or conditions.get(rule.get('condition'))
                or text.matches(rule.get('keywords', ()))):
            tags.append(rule['tag'])
    return list(dict.fromkeys(tags)), evidence


def classify_library(library: list, overrides=None) -> list[dict]:
    """对每款游戏赋予主分类与标签。"""
    from steam_library_toolkit.classification.overrides import load_overrides, correction, evidence
    from steam_library_toolkit.classification.manufacturers import manufacturer_fields
    from steam_library_toolkit.sources.observation import first_seen_fields
    from steam_library_toolkit.sources.membership import membership_fields
    overrides = load_overrides() if overrides is None else overrides
    result = []
    for g in library:
        rule = correction(g, overrides)
        manufacturers = manufacturer_fields(g, rule)
        rule = rule if rule and 'main_category' in rule else None
        main = rule['main_category'] if rule else match_main_category(g)
        tags, tag_evidence = _tags_and_evidence(g)
        result.append({
            "run_id": g.get("run_id"),
            "appid": g.get("appid"),
            "name": g.get("name"),
            "playtime_minutes": g.get("playtime_minutes") if g.get("playtime_available", True) else None,
            "playtime_available": g.get("playtime_available", g.get("playtime_minutes") is not None),
            "app_type": g.get("app_type", "unknown"),
            **manufacturers,
            **first_seen_fields(g),
            **membership_fields(g),
            "playtime_state": g.get("playtime", {}).get("state"),
            **last_played_fields(g),
            "main_category": main,
            "classification_evidence": {
                **(evidence(rule) if rule else genre_category(g.get('genres'))[1]),
                'fields': {
                    'main_category': {**evidence(rule), 'state': 'reviewed'} if rule else genre_category(g.get('genres'))[1],
                    'tags': tag_evidence,
                }},
            "tags": tags,
            "is_multiplayer": g.get("is_multiplayer"),
            "is_controller": g.get("is_controller"),
        })
    return result


def last_played_fields(game):
    """The timestamp's own evidence governs its display, independently of total playtime."""
    evidence = game.get('playtime_evidence', {}).get('rtime_last_played')
    if isinstance(evidence, dict):
        state = evidence.get('state', 'unknown')
        value = evidence.get('value') if state != 'unknown' else None
        iso = datetime.fromtimestamp(value, timezone.utc).isoformat().replace('+00:00', 'Z') if value else None
        source, observed = evidence.get('source'), evidence.get('observed_at')
    else:
        value, iso = game.get('last_played_at'), game.get('last_played_iso')
        state = 'unverified' if value is not None or iso else 'unknown'
        source, observed = None, None
    return {'last_played_at': value, 'last_played_iso': iso, 'last_played_status': state,
            'last_played_source': source, 'last_played_observed_at': observed}


def last_played_str(row):
    state = row.get('last_played_status', 'unverified' if row.get('last_played_iso') else 'unknown')
    if state == 'unknown':
        return '未知'
    value = '无时间记录' if row.get('last_played_at') == 0 else (row.get('last_played_iso') or '')[:10] or '未知'
    prefix = '历史 ' if state == 'historical' else '未核验 ' if state == 'unverified' else ''
    return prefix + value


def playtime_str(minutes: int, available=True, state=None) -> str:
    if not available or minutes is None:
        return "未知"
    if state == "historical":
        return "历史 " + playtime_str(minutes)
    if minutes == 0:
        return "0 分钟"
    if minutes < 60:
        return f"{minutes} 分钟"
    h, m = divmod(int(minutes), 60)
    if m:
        return f"{h}h {m}m"
    return f"{h}h"


def spreadsheet_text(value):
    """Quote formula-like text for spreadsheet import, without changing source values."""
    if isinstance(value, str) and (value.startswith(('\t', '\r', '\n'))
                                  or value.lstrip().startswith(('=', '+', '-', '@'))):
        return "'" + value
    return value


def write_csv(classified: list[dict], path: Path) -> None:
    """输出 CSV 表格；公式前缀仅在 CSV 文本单元格中加单引号。"""
    rows = []
    rows.append(["appid", "name", "playtime", "last_played", "main_category", "tags", "multiplayer", "controller", "run_id", "playtime_minutes", "playtime_status",
                 "last_played_at", "last_played_status", "last_played_source", "last_played_observed_at",
                 "developers", "publishers", "first_seen_at", "first_seen_status", "first_seen_source", "ownership", "membership_source"])
    for r in classified:
        tags_str = ";".join(r["tags"]) if r["tags"] else ""
        last = last_played_str(r)
        multi = "是" if r.get("is_multiplayer") else ("否" if r.get("is_multiplayer") is False else "")
        ctrl = "是" if r.get("is_controller") else ("否" if r.get("is_controller") is False else "")
        known = r.get('playtime_available', True) and r['playtime_minutes'] is not None
        status = 'historical' if known and r.get('playtime_state') == 'historical' else 'known' if known else 'unknown'
        rows.append([r['appid'], r['name'], playtime_str(r['playtime_minutes'], known, r.get('playtime_state')),
                     last, r['main_category'], tags_str, multi, ctrl, r.get('run_id'),
                     r['playtime_minutes'] if known else None, status,
                     r.get('last_played_at'), r.get('last_played_status', 'unknown'),
                     r.get('last_played_source'), r.get('last_played_observed_at'),
                     json.dumps(r.get('developers'), ensure_ascii=False), json.dumps(r.get('publishers'), ensure_ascii=False),
                     r.get('first_seen_at'), r.get('first_seen_status', 'unknown'), r.get('first_seen_source'),
                     r.get('ownership', 'unknown'), r.get('membership_source')])
    with atomic_text(path, encoding="utf-8-sig", newline="") as stream:
        csv.writer(stream).writerows([spreadsheet_text(value) for value in row] for row in rows)


def write_md_table(classified: list[dict], path: Path, run_id=None) -> None:
    """输出 Markdown 表格。"""
    from steam_library_toolkit.classification.text import markdown_text
    from html import escape
    marker = str(run_id or (classified[0].get('run_id') if classified else None) or 'legacy')
    lines = [
        "# 游戏库分类结果",
        "<!-- run_id: " + escape(marker).replace('\r', ' ').replace('\n', ' ') + " -->",
        "",
        "基于 `steam_library.json` 自动分类，主分类 + 多标签。维护规则见 `docs/guides/CLASSIFICATION_RULES.md`。",
        "",
        "| 游戏名 | appid | 总时长 | 最近游玩 | 主分类 | 标签 | 多人 | 手柄 | 最近游玩状态 | 来源 | 观察时间 | 开发商 | 发行商 | 首次观察 UTC | 首次观察状态 | 所有权 | 成员来源 |",
        "|--------|-------|--------|----------|--------|------|------|------|--------------|------|----------|--------|--------|--------------|--------------|--------|----------|",
    ]
    for r in classified:
        last = last_played_str(r)
        tags_str = "、".join(r["tags"]) if r["tags"] else "-"
        multi = "是" if r.get("is_multiplayer") else ("否" if r.get("is_multiplayer") is False else "-")
        ctrl = "是" if r.get("is_controller") else ("否" if r.get("is_controller") is False else "-")
        time_evidence = [r.get(k) or '-' for k in
                         ('last_played_status', 'last_played_source', 'last_played_observed_at')]
        manufacturer_text = ['未知' if r.get(k) is None else '、'.join(r[k]) if r[k] else '明确未列出'
                             for k in ('developers', 'publishers')]
        observation = [r.get('first_seen_at') or '未知', r.get('first_seen_status', 'unknown')]
        membership = [{'account_license': '本账号许可', 'shared': '家庭共享'}.get(r.get('ownership'), '未知'),
                      {'client_library': '客户端清单', 'family_library': '家庭库清单'}.get(r.get('membership_source'), '未核验')]
        cells = [r['name'] or '', r['appid'],
                 playtime_str(r['playtime_minutes'], r.get('playtime_available', True), r.get('playtime_state')),
                 last, r['main_category'], tags_str, multi, ctrl, *time_evidence,
                 *manufacturer_text, *observation, *membership]
        lines.append('| ' + ' | '.join(markdown_text(value) for value in cells) + ' |')
    lines.extend(["", f"共 {len(classified)} 条分类记录。", ""])
    with atomic_text(path) as stream:
        stream.write("\n".join(lines))


def print_summary(classified: list[dict]) -> None:
    """打印主分类统计。"""
    by_cat = defaultdict(int)
    for r in classified:
        by_cat[r["main_category"]] += 1
    print("\n主分类统计:")
    for cat, count in sorted(by_cat.items(), key=lambda x: -x[1]):
        print(f"  {cat}: {count}")
