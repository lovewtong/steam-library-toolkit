"""Advisory Steam tag evidence for a verified queue. No classifier reads this module."""
from collections import Counter
from pathlib import Path
import time

from steam_library_toolkit.classification.overrides import MAIN_TO_PRIMARY
from steam_library_toolkit.sources.appinfo_tags import read_appinfo_tags


LEGACY_VERSION = 'tag-preview-v1'
RULE_VERSION = 'tag-preview-v2'
MAX_AGE = 90 * 86400
TOP = 5

# Curated from store.steampowered.com/tagdata/populartags/english. Use the
# numeric IDs across languages. Ignore themes, camera, popularity and Indie.
GAMEPLAY = {
    # 射击
    1774: ('Shooter', '射击'),
    1663: ('FPS', '射击'),
    4255: ("Shoot 'Em Up", '射击'),
    4637: ('Top-Down Shooter', '射击'),
    3814: ('Third-Person Shooter', '射击'),
    5547: ('Arena Shooter', '射击'),
    4758: ('Twin Stick Shooter', '射击'),
    353880: ('Looter Shooter', '射击'),
    620519: ('Hero Shooter', '射击'),
    1023537: ('Boomer Shooter', '射击'),
    56690: ('On-Rails Shooter', '射击'),
    1199779: ('Extraction Shooter', '射击'),
    # 休闲/益智
    1664: ('Puzzle', '休闲/益智'),
    6129: ('Logic', '休闲/益智'),
    1738: ('Hidden Object', '休闲/益智'),
    5537: ('Puzzle Platformer', '休闲/益智'),
    1665: ('Match 3', '休闲/益智'),
    1730: ('Sokoban', '休闲/益智'),
    # 独立/其他
    3799: ('Visual Novel', '独立/其他'),
    11014: ('Interactive Fiction', '独立/其他'),
    5900: ('Walking Simulator', '独立/其他'),
    # 模拟经营
    12472: ('Management', '模拟经营'),
    9551: ('Dating Sim', '模拟经营'),
    10235: ('Life Sim', '模拟经营'),
    4328: ('City Builder', '模拟经营'),
    35079: ('Job Simulator', '模拟经营'),
    87918: ('Farming Sim', '模拟经营'),
    220585: ('Colony Sim', '模拟经营'),
    26921: ('Political Sim', '模拟经营'),
    16598: ('Space Sim', '模拟经营'),
    # RPG
    4231: ('Action RPG', 'RPG'),
    4434: ('JRPG', 'RPG'),
    10695: ('Party-Based RPG', 'RPG'),
    17305: ('Strategy RPG', 'RPG'),
    21725: ('Tactical RPG', 'RPG'),
    4474: ('CRPG', 'RPG'),
    1754: ('MMORPG', 'RPG'),
    # 策略
    1741: ('Turn-Based Strategy', '策略'),
    14139: ('Turn-Based Tactics', '策略'),
    1645: ('Tower Defense', '策略'),
    3813: ('Real Time Tactics', '策略'),
    791774: ('Card Battler', '策略'),
    1676: ('RTS', '策略'),
    1084988: ('Auto Battler', '策略'),
    1091588: ('Roguelike Deckbuilder', '策略'),
    4364: ('Grand Strategy', '策略'),
    1723: ('Action RTS', '策略'),
    1670: ('4X', '策略'),
    1666: ('Card Game', '策略'),
    4684: ('Wargame', '策略'),
    # 体育/竞速
    701: ('Sports', '体育/竞速'),
    699: ('Racing', '体育/竞速'),
    4102: ('Combat Racing', '体育/竞速'),
    1254546: ('Football (Soccer)', '体育/竞速'),
    1746: ('Basketball', '体育/竞速'),
    12190: ('Boxing', '体育/竞速'),
    7038: ('Golf', '体育/竞速'),
    5727: ('Baseball', '体育/竞速'),
    19568: ('Cycling', '体育/竞速'),
    5914: ('Tennis', '体育/竞速'),
    324176: ('Hockey', '体育/竞速'),
    # 动作/冒险
    1625: ('Platformer', '动作/冒险'),
    5379: ('2D Platformer', '动作/冒险'),
    5395: ('3D Platformer', '动作/冒险'),
    1646: ('Hack and Slash', '动作/冒险'),
    3877: ('Precision Platformer', '动作/冒险'),
    1628: ('Metroidvania', '动作/冒险'),
    4158: ("Beat 'em up", '动作/冒险'),
    1743: ('Fighting', '动作/冒险'),
    3955: ('Character Action Game', '动作/冒险'),
    4736: ('2D Fighter', '动作/冒险'),
    6506: ('3D Fighter', '动作/冒险'),
}


def match_tags(ids):
    """Only positions in the original prefix count, including unrecognized IDs."""
    return [{'rank': rank, 'tag_id': tag, 'name': GAMEPLAY[tag][0], 'category': GAMEPLAY[tag][1]}
            for rank, tag in enumerate(ids[:TOP], 1) if tag in GAMEPLAY]


def _evidence(record, read_at, *, version=RULE_VERSION):
    state, ids, updated = record['state'], record['tag_ids'], record['updated_at']
    if (state not in ('present', 'missing', 'invalid', 'identity_mismatch', 'empty', 'not_game')
            or not isinstance(ids, list) or len(ids) > 20 or bool(ids) != (state == 'present')
            or any(type(i) is not int or not 0 < i <= 0xffffffff for i in ids)
            or len(set(ids)) != len(ids)
            or (updated is not None and (type(updated) is not int or not 0 < updated <= read_at))
            or (state in ('present', 'empty', 'not_game') and updated is None)):
        raise ValueError('INVALID_TAG_OBSERVATION')
    if state == 'present' and read_at - updated > MAX_AGE:
        state = 'historical'
    return {'source': 'steam_appinfo', 'rule_version': version, 'state': state,
            'updated_at': updated, 'tag_ids': ids, 'matches': match_tags(ids)}


def _compatible_reason(desc, matches):
    """Retain an existing, specific suggestion only for a known compound genre.

    A matching tag must corroborate the short description. Every recognized
    tag on the other side must describe a compatible part of that genre.
    Repetition, rank and an AppID cannot break a tie.
    """
    if desc['decision'] != 'suggest' or desc['confidence'] not in ('medium', 'high'):
        return None
    target = desc['candidate']
    if {hit['category'] for hit in desc['hits']} != {target}:
        return None
    terms = {hit['field']: hit['term'].replace('-', ' ') for hit in desc['hits']}
    short = terms.get('short_description')
    support = {m['tag_id'] for m in matches if m['category'] == target}
    other = {m['tag_id'] for m in matches if m['category'] != target}
    if (target == '休闲/益智' and short in ('puzzle platformer', '平台解谜')
            and 5537 in support and other <= {1625, 5379, 5395, 3877, 1628}):
        return '简介和标签都提到平台解谜。平台探索可以和解谜并存，请核对解谜是否为核心玩法。'
    if (target == '独立/其他' and short in ('visual novel', '视觉小说', '視覺小說')
            and support & {3799, 11014} and other == {9551}):
        return '简介明确为视觉小说，标签也支持互动叙事。另有恋爱模拟标签，请核对叙事和经营的主次。'
    # RPG progression may itself be the main attraction. Require matching
    # terms in both fields plus genre evidence, never just a title match.
    if desc['confidence'] != 'high':
        return None
    long_term = terms.get('about_the_game')
    sources = desc.get('support', ())
    turn_based = {'turn based strategy', 'turn based tactics', '回合制战术', '回合制策略'}
    if (target == '策略' and short in turn_based and long_term in turn_based and 'genre' in sources
            and support & {1741, 14139} and other <= {17305, 21725}):
        return '简介、长说明和标签都指向回合制策略，商店类型也有策略。另有战术或策略 RPG 标签，请核对主次。'
    shooters = {'first person shooter', 'third person shooter', 'looter shooter',
                '第一人称射击', '第三人称射击', '第一人稱射擊', '第三人稱射擊'}
    if (target == '射击' and short in shooters and long_term in shooters and 'action_genre' in sources
            and 353880 in support and other <= {4231, 1754}):
        return '简介和长说明都明确提到射击，动作类型和刷宝射击标签也支持。另有 RPG 标签，请核对射击和养成的主次。'
    return None


def _check_version(version):
    if version not in (LEGACY_VERSION, RULE_VERSION):
        raise ValueError('INVALID_TAG_RULE_VERSION')


def combine(item, evidence, *, version=RULE_VERSION):
    """Use distinct categories, never votes. Only a suggestion can prefill the editor."""
    _check_version(version)
    desc = item['description_preview']
    decision = desc['decision']
    current = item['table']['main_category']
    table = item['table']['primary_evidence']
    picker = item['picker']['evidence']['fields'].get('primary', {})
    result = {'candidate': None, 'picker_primary': None, 'confidence': 'none', 'basis': 'none'}
    if ('main_category' in (item['applied_override'] or {}) or decision == 'reviewed'
            or any(p.get('state') == 'reviewed' for p in (table, picker))):
        return dict(result, decision='reviewed', reason='已有主类校正，保留人工结果。')
    if decision in ('invalid', 'version_mismatch'):
        return dict(result, decision='guarded', reason='先核对描述的身份和版本，再合并依据。')

    tags = {m['category'] for m in evidence['matches']} if evidence['state'] == 'present' else set()
    if not tags:
        if decision in ('historical', 'unavailable', 'no_signal'):
            decision = ('historical' if 'historical' in (evidence['state'], decision)
                        else 'no_signal' if evidence['state'] == 'present' or decision == 'no_signal'
                        else 'unavailable')
            return dict(result, decision=decision, reason='未取得可用的玩法标签或描述线索。')
        return dict(result, decision=decision, candidate=desc['candidate'], basis='description',
                    picker_primary=desc.get('picker_primary'), confidence=desc['confidence'],
                    reason='没有可用的玩法标签，沿用描述判断。')

    text = {h['category'] for h in desc['hits']}
    protected = (picker.get('source') == 'known_name'
                 or any(p.get('source') == 'description_rules' for p in (table, picker)))
    if len(tags | text) > 1 or decision == 'conflict':
        if version == RULE_VERSION and len(tags) == 2 and not protected and table.get('source') != 'known_name':
            reason = _compatible_reason(desc, evidence['matches'])
            if reason:
                target = desc['candidate']
                return dict(result, decision='suggest', candidate=target, picker_primary=MAIN_TO_PRIMARY[target],
                            basis='tags_and_description', confidence='medium', reason=reason)
        return dict(result, decision='conflict', basis='tags_and_description' if text else 'tags',
                    reason='前五位玩法标签或描述指向多个主类，请核对主要玩法。')
    target = next(iter(tags))
    result['basis'] = 'tags_and_description' if text else 'tags'
    if target == current:
        return dict(result, decision='unchanged', reason='前五位玩法标签支持已保存的表格主类。')
    if protected:
        return dict(result, decision='guarded', reason='已有名称或已采用的描述推断，请先核对原依据。')
    # A rank is not a calibrated probability. Multiple synonyms from the same
    # source never raise confidence. No tag-based change qualifies for inference.
    return dict(result, decision='suggest', candidate=target, picker_primary=MAIN_TO_PRIMARY[target],
                confidence='medium' if text else 'low',
                reason=('前五位玩法标签与描述指向同一主类，请核对。' if text else
                        '仅依据前五位中的玩法标签，请核对它是否代表核心玩法。'))


def attach_tags(report, observations, *, read_at, version=RULE_VERSION):
    _check_version(version)
    if type(read_at) is not int or read_at <= 0:
        raise ValueError('INVALID_TAG_READ_TIME')
    states, decisions = Counter(), Counter()
    for item in report['items']:
        evidence = _evidence(observations[item['appid']], read_at, version=version)
        result = {'requested_appid': item['appid'], **evidence, **combine(item, evidence, version=version)}
        item['tag_preview'] = result
        states[result['state']] += 1
        decisions[result['decision']] += 1
    report['tag_preview'] = {'source': 'steam_appinfo', 'rule_version': version,
                             'read_at': read_at, 'scope': len(report['items']), 'advisory_only': True,
                             'states': dict(states), 'decisions': dict(decisions)}


def attach_appinfo(report, path):
    now = int(time.time())
    ids = {item['appid'] for item in report['items']}
    attach_tags(report, read_appinfo_tags(Path(path), ids, now=now), read_at=now)


def validate_tag_report(report):
    """Replay the saved observations, including age at read time, without reopening Steam."""
    summary = report['tag_preview']
    version = summary.get('rule_version')
    _check_version(version)
    if (type(summary['scope']) is not int or summary['advisory_only'] is not True
            or any(not isinstance(summary[k], dict) or any(type(n) is not int for n in summary[k].values())
                   for k in ('states', 'decisions'))):
        raise ValueError('TAG_PREVIEW_MISMATCH')
    items, observations = [], {}
    for item in report['items']:
        saved = item['tag_preview']
        if type(saved['requested_appid']) is not int or saved['requested_appid'] != item['appid']:
            raise ValueError('TAG_IDENTITY_MISMATCH')
        if (saved['rule_version'] != version or not isinstance(saved['matches'], list)
                or any(not isinstance(m, dict) or type(m.get('rank')) is not int
                       or type(m.get('tag_id')) is not int for m in saved['matches'])):
            raise ValueError('TAG_PREVIEW_MISMATCH')
        state = 'present' if saved['state'] == 'historical' else saved['state']
        observations[item['appid']] = {'state': state, 'tag_ids': saved['tag_ids'],
                                       'updated_at': saved['updated_at']}
        items.append(item.copy())
    replay = {'items': items}
    attach_tags(replay, observations, read_at=summary['read_at'], version=version)
    if (len(items) != len(observations) or replay['tag_preview'] != report['tag_preview']
            or items != report['items']):
        raise ValueError('TAG_PREVIEW_MISMATCH')
