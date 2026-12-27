"""Validate saved classifications and expose documented display fields."""
from steam_library_toolkit.classification.manufacturers import manufacturer_fields
from steam_library_toolkit.sources.observation import first_seen_fields
from steam_library_toolkit.sources.playtime_quality import playtime_detail
from steam_library_toolkit.sources.membership import membership_fields


def field_evidence(game):
    """Expose only documented per-field evidence, including for legacy input."""
    evidence = game.get('classification_evidence')
    fields = evidence.get('fields') if isinstance(evidence, dict) else None
    result = {}
    for key in ('primary', 'sub', 'vibe', 'intensity', 'slogan'):
        field = fields.get(key) if isinstance(fields, dict) else None
        if not isinstance(field, dict):
            continue
        result[key] = {k: v for k, v in field.items()
                       if k in ('source', 'state', 'reason', 'reference')
                       and isinstance(v, str) and len(v) <= 2000}
    return {'fields': result}


def play_facets(row, fields=None):
    evidence = row.get('playtime_evidence')
    play = evidence.get('playtime_forever') if isinstance(evidence, dict) else None
    if not isinstance(play, dict):
        play = row.get('playtime') if isinstance(row.get('playtime'), dict) else {}
    state = play.get('state')
    minutes = play.get('value', play.get('minutes', row.get('playtime_minutes')))
    if row.get('playtime_available') is False or state == 'unknown' or type(minutes) is not int or minutes < 0:
        minutes, state = None, 'unknown'
    elif state not in ('known_zero', 'known_nonzero', 'historical'):
        state = 'unverified'
    result = {'playtime_minutes': minutes, 'playtime_state': state}
    if 'playtime_quality' in row or ('evidence' in play and isinstance(evidence, dict)):
        detail = playtime_detail(row)
        if detail['state'] == 'inconsistent':
            result.update(playtime_minutes=None, playtime_state='unknown', playtime_reason='inconsistent')
        else:
            result['playtime_source'] = detail['source']
            # Older collections already recorded conflicts, before quality reasons existed.
            if detail['conflict']:
                result['playtime_reason'] = 'conflict'
            elif 'reason' in detail:
                result['playtime_reason'] = detail['reason']
    for key in ('is_multiplayer', 'is_controller'):
        proof = fields.get(key) if isinstance(fields, dict) else None
        known = (isinstance(proof, dict) and proof.get('state') == 'known'
                 and proof.get('identity_state') == 'matched'
                 and proof.get('source') in ('store_api', 'store_cache')
                 and type(proof.get('requested_appid')) is int and type(proof.get('returned_appid')) is int
                 and proof['requested_appid'] == proof['returned_appid'] == row.get('appid'))
        result[key] = row.get(key) if known and type(row.get(key)) is bool else None
    return result


def normalized_games(games):
    if not isinstance(games, list):
        raise ValueError("PICKER_DATA_INVALID")
    result, ids = [], set()
    for game in games:
        if not isinstance(game, dict):
            raise ValueError("PICKER_DATA_INVALID")
        value = game.get("appid")
        if isinstance(value, bool) or not str(value).isdigit() or not 0 < int(value) <= 0xffffffff:
            raise ValueError("PICKER_DATA_INVALID")
        if int(value) in ids or not isinstance(game.get("name"), str) or not isinstance(game.get("analysis"), dict):
            raise ValueError("PICKER_DATA_INVALID")
        ids.add(int(value))
        analysis = game["analysis"]
        if any(not isinstance(analysis.get(k), str) for k in ("primary", "sub", "vibe", "intensity", "slogan")):
            raise ValueError("PICKER_DATA_INVALID")
        observation = first_seen_fields(game)
        result.append({"appid": str(value), "name": game["name"], "run_id": game.get("run_id"),
                       **manufacturer_fields(game),
                       **observation,
                       **play_facets(game),
                       **membership_fields(game),
                       'first_seen_evidence': {'state': observation['first_seen_status'],
                                               'source': observation['first_seen_source']},
                       "classification_evidence": field_evidence(game),
                       "analysis": {k: analysis[k].strip() for k in ("primary", "sub", "vibe", "intensity", "slogan")}})
    return result
