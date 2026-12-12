"""Public store requests and cache observations shared by collection and enrichment."""
import json
import time
from pathlib import Path
import requests

from steam_library_toolkit.sources.descriptions import LANGUAGE, parse_descriptions, valid_descriptions
from steam_library_toolkit.sources.http import get_response, SourceCoolingDown, check_cancel
from steam_library_toolkit.sources.metadata import STORE_GATE, parse_fields
from steam_library_toolkit.sources.reconcile import app_type, atomic_json

CACHE_SCHEMA_VERSION = 7
CACHE_TTL = {"success": 7 * 86400, "not_found": 21600, "access_denied": 600,
             "rate_limited": 60, "parse_error": 60, "transient_error": 30,
             "identity_missing": 60, "identity_invalid": 60, "identity_mismatch": 600}


def get_store_result(appid: int, *, cancel_event=None):
    """
    获取商店详情（可选）：类型、分类（含多人/手柄等）。
    使用公开商店 API，有频率限制，需控制请求间隔。
    """
    url = "https://store.steampowered.com/api/appdetails"
    params = {"appids": appid, "l": LANGUAGE}
    def result(status, details=None, *, returned_appid=None, identity_state='unverified'):
        return {'status': status, 'details': details, 'requested_appid': appid,
                'returned_appid': returned_appid, 'identity_state': identity_state}

    try:
        resp = get_response(url, params=params, timeout=10, gate=STORE_GATE, cancel_event=cancel_event)
        if resp.status_code != 200:
            state = "rate_limited" if resp.status_code == 429 else "access_denied" if resp.status_code in (401, 403) else "not_found" if resp.status_code == 404 else "transient_error"
            return result(state)
        data = resp.json()
    except SourceCoolingDown:
        return result('deferred')
    except requests.RequestException:
        return result('transient_error')
    except ValueError:
        return result('parse_error')
    entry = data.get(str(appid)) if isinstance(data, dict) else None
    if not isinstance(entry, dict):
        return result('parse_error')
    if entry.get("success") is False:
        return result('not_found')
    if entry.get("success") is not True:
        return result('parse_error')
    g = entry.get("data")
    if not isinstance(g, dict):
        return result('parse_error')
    returned = g.get('steam_appid')
    if returned is None:
        return result('identity_missing', identity_state='missing')
    if type(returned) is not int or not 0 < returned <= 0xffffffff:
        return result('identity_invalid', identity_state='invalid')
    if returned != appid:
        return result('identity_mismatch', returned_appid=returned, identity_state='mismatch')
    details = {'app_type': app_type(g.get('type')), **parse_fields(g)}
    if details['app_type'] == 'game':
        details['descriptions'] = parse_descriptions(g)
    return result('success', details, returned_appid=returned, identity_state='matched')


def get_store_details(appid):
    return get_store_result(appid)["details"]


def _read_cache(path, appid):
    """Validate a cache entry. Compare observation times before applying its TTL."""
    try:
        cached = json.loads(path.read_text(encoding="utf-8"))
        status = cached['status']
        if (cached.get('schema_version') == CACHE_SCHEMA_VERSION and status in CACHE_TTL
                and type(cached.get('requested_appid')) is int and cached['requested_appid'] == appid
                and type(cached['fetched_at']) in (int, float)
                and 0 <= cached['fetched_at'] <= time.time()
                and (status != 'success' or
                     (cached.get('identity_state') == 'matched'
                      and type(cached.get('returned_appid')) is int and cached['returned_appid'] == appid
                      and valid_store_details(cached['details'])))):
            return cached
    except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError):
        pass


def cached_store_details(appid, cache_dir, refresh=False, audit_meta=None, *, cancel_event=None,
                         observation=None, require_descriptions=False, failed_at=None):
    check_cancel(cancel_event)
    ordinary = Path(cache_dir) / f"{appid}.json"
    # A failed or incomplete description backfill must not evict ordinary metadata.
    path = ordinary.parent / 'descriptions-v1' / ordinary.name if require_descriptions else ordinary
    cache = None
    if not refresh:
        cache = _read_cache(ordinary, appid)
        if require_descriptions:
            if cache and cache['status'] == 'success' and 'descriptions' not in cache['details']:
                cache = None
            dedicated = _read_cache(path, appid)
            # On a tie a failure wins. A success must be strictly newer to
            # restore suggestions, even when retrying from the same input.
            cache = max((c for c in (dedicated, cache) if c is not None),
                        key=lambda c: (c['fetched_at'], c['status'] != 'success'), default=None)
            if cache and failed_at is not None and cache['status'] == 'success' and cache['fetched_at'] <= failed_at:
                cache = None
        # An expired failure permits a retry, never fallback to an older success.
        if cache and time.time() - cache['fetched_at'] >= CACHE_TTL[cache['status']]:
            cache = None
    hit = cache is not None
    if cache is None:
        result = get_store_result(appid, cancel_event=cancel_event)
        check_cancel(cancel_event)
        cache = {"schema_version": CACHE_SCHEMA_VERSION, "fetched_at": time.time(), **result}
        if result['status'] != 'deferred':
            try:
                atomic_json(path, cache)
            except OSError:
                if audit_meta is not None:
                    audit_meta["cache_write_errors"] = audit_meta.get("cache_write_errors", 0) + 1
    if observation is not None:
        observation.update(source='store_cache' if hit else 'store_api' if cache['status'] != 'deferred' else 'none',
                           fetched_at=cache['fetched_at'] if cache['status'] != 'deferred' else None, read_at=time.time(),
                           requested_appid=cache.get('requested_appid'), returned_appid=cache.get('returned_appid'),
                           identity_state=cache.get('identity_state', 'unverified'))
    if audit_meta is not None:
        key = cache["status"]
        audit_meta[key] = audit_meta.get(key, 0) + 1
        audit_meta["cache_hits"] = audit_meta.get("cache_hits", 0) + int(hit)
        audit_meta["cache_misses"] = audit_meta.get("cache_misses", 0) + int(not hit)
    return cache.get("details") if cache["status"] == "success" else None


def valid_store_details(details):
    from steam_library_toolkit.sources.metadata import MANUFACTURER_FIELDS, manufacturer_names
    return (isinstance(details, dict)
            and ('descriptions' not in details or (details.get('app_type') == 'game'
                                                   and valid_descriptions(details['descriptions'])))
            and all(key in details and (details[key] is None or manufacturer_names(details[key]) is not None)
                    for key in MANUFACTURER_FIELDS)
            and all(isinstance(details.get(key), list)
                    and all(isinstance(x, str) for x in details[key]) for key in ("genres", "categories"))
            and all(details.get(key) is None or type(details.get(key)) is bool for key in ("is_multiplayer", "is_controller"))
            and isinstance(details.get('field_states'), dict)
            and all(details['field_states'].get(key) in ('present', 'empty', 'missing', 'invalid')
                    for key in ('genres', 'categories', *MANUFACTURER_FIELDS))
            and all(details['field_states'].get(key) in ('known', 'missing')
                    for key in ('is_multiplayer', 'is_controller')))
