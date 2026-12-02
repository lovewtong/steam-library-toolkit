"""Validated AppID corrections shared by both classifiers; no library fields are edited."""
import json
from pathlib import Path

from steam_library_toolkit.paths import ROOT, BUILTIN_RULES_FILE
MAIN_TO_PRIMARY = {'射击': '射击 (FPS/TPS)', '动作/冒险': '动作/冒险', 'RPG': '角色扮演 (RPG)',
                   '策略': '策略/模拟', '模拟经营': '策略/模拟', '休闲/益智': '解谜/休闲',
                   '体育/竞速': '体育/竞速', '独立/其他': '独立/叙事', '其他': '其他'}


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('CLASSIFICATION_OVERRIDE_INVALID：重复字段或 AppID')
        result[key] = value
    return result


def read_rules(path):
    try:
        data = json.loads(Path(path).read_text(encoding='utf-8-sig'), object_pairs_hook=unique_object)
    except ValueError:
        raise ValueError('CLASSIFICATION_OVERRIDE_INVALID：校正规则格式无效') from None
    return validated_rules(data)


def validated_rules(data):
    try:
        if (not isinstance(data, dict) or set(data) != {'schema_version', 'apps'}
                or type(data['schema_version']) is not int or data['schema_version'] != 1
                or not isinstance(data['apps'], dict)):
            raise ValueError()
        result = {}
        from steam_library_toolkit.sources.metadata import MANUFACTURER_FIELDS, manufacturer_names
        allowed = {'main_category', 'reason', 'reference', 'sub', 'vibe', 'intensity', 'slogan', *MANUFACTURER_FIELDS}
        for appid, rule in data['apps'].items():
            if (not isinstance(appid, str) or not appid.isascii() or not appid.isdigit() or str(int(appid)) != appid
                    or not 0 < int(appid) <= 0xffffffff or not isinstance(rule, dict)
                    or 'reason' not in rule or not set(rule) <= allowed
                    or not {'main_category', *MANUFACTURER_FIELDS}.intersection(rule)
                    or ('main_category' not in rule and {'sub', 'vibe', 'intensity', 'slogan'}.intersection(rule))
                    or any(not isinstance(v, str) or not v.strip() or len(v) > 2000
                           for k, v in rule.items() if k not in MANUFACTURER_FIELDS)
                    or any(manufacturer_names(rule[k]) is None or any(len(v) > 2000 for v in rule[k])
                           for k in MANUFACTURER_FIELDS if k in rule)):
                raise ValueError()
            rule = {k: manufacturer_names(v) if k in MANUFACTURER_FIELDS else v.strip() for k, v in rule.items()}
            if ('main_category' in rule and rule['main_category'] not in MAIN_TO_PRIMARY) or ('intensity' in rule and rule['intensity'] not in {'低', '中', '高'}):
                raise ValueError()
            result[appid] = rule
        return result
    except (ValueError, TypeError, KeyError):
        raise ValueError('CLASSIFICATION_OVERRIDE_INVALID：校正规则格式无效') from None


def scoped_rules(scoped, account):
    if not isinstance(scoped, dict) or not account or scoped.get('steam_id') != account:
        raise ValueError('ACCOUNT_MISMATCH：网页校正属于另一个账号')
    return validated_rules({'schema_version': 1, 'apps': scoped.get('apps')})


def load_overrides(local_path=None):
    result = read_rules(BUILTIN_RULES_FILE)
    local = Path(local_path) if local_path is not None else ROOT / 'classification_overrides.local.json'
    if local.exists():
        # A local entry replaces the entire built-in entry; no hidden field inheritance.
        result.update(read_rules(local))
    return result


def correction(game, rules):
    appid = game.get('appid')
    return rules.get(str(appid)) if type(appid) is int or isinstance(appid, str) else None


def evidence(rule):
    return {'source': 'appid_override', 'reason': rule['reason'],
            **({'reference': rule['reference']} if 'reference' in rule else {})}
