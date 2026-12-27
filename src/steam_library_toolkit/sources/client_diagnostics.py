"""Closed, non-identifying diagnostics for the private Steam client bridge."""

PICS_ERRORS = {
    "PICS_LIST_TIMEOUT": "等待 Steam 许可列表超时",
    "PICS_CACHE_TIMEOUT": "已收到许可列表，等待 PICS 缓存就绪超时",
    "PICS_PACKAGES_INCOMPLETE": "PICS 许可包信息不完整",
    "PICS_LIST_CHANGED": "读取缓存期间许可列表发生变化",
    "PICS_CACHE_INVALID": "无法读取本次 PICS 缓存",
}

PLAYTIME_ERRORS = {
    "PLAYTIME_TIMEOUT": "等待个人游玩记录超时",
    "PLAYTIME_REQUEST_FAILED": "个人游玩记录请求失败",
    "PLAYTIME_RESPONSE_INVALID": "个人游玩记录响应无效",
    "PLAYTIME_UNAVAILABLE": "个人游玩记录暂不可用",
}

# Monotonic durations in milliseconds. The parallel stages overlap.
TIMING_KEYS = ("cm_ms", "authenticated_ms", "web_session_ms", "web_sources_ms",
               "license_list_ms", "pics_ms", "pics_limit_ms", "pics_idle_cutoff_ms", "playtime_ms")


def client_timing(source):
    raw = source.get("client_timing")
    if not isinstance(raw, dict):
        return {}
    return {key: raw[key] for key in TIMING_KEYS
            if type(raw.get(key)) is int and 0 <= raw[key] <= 420_000}


def playtime_payload(native):
    """Keep a successful empty list distinct from failures, including older helpers."""
    status = native.get("playtime_status")
    records = native.get("playtimes")
    code = native.get("playtime_error_code")
    if status == "ok" and isinstance(records, list) and code is None:
        return {"state": "complete", "records": records}
    if status not in (None, "failed") or records not in (None, []):
        code = "PLAYTIME_RESPONSE_INVALID"
    elif not isinstance(code, str) or code not in PLAYTIME_ERRORS:
        code = "PLAYTIME_UNAVAILABLE"
    state = "invalid" if code == "PLAYTIME_RESPONSE_INVALID" else "unavailable"
    return {"state": state, "error_code": code}


def license_payload(native):
    status = native.get("license_status")
    if status == "ok":
        if not isinstance(native.get("licenses"), list) or native.get("license_error_code") is not None:
            return {"state": "invalid", "error_code": "HELPER_RESPONSE_INVALID"}
        payload = {"state": "complete", "records": native["licenses"]}
        missing = native.get("missing_appinfo")
        # A raw helper total cannot be attributed to unique apps after
        # duplicate records were collapsed by validate_records.
        ids = {row["appid"] for row in native["licenses"]
               if isinstance(row, dict) and type(row.get("appid")) is int and 0 < row["appid"] <= 0xffffffff}
        if type(missing) is int and len(ids) == len(native["licenses"]) and 0 <= missing <= len(ids):
            payload["completeness"] = {"missing_appinfo": missing}
        return payload
    code = native.get("license_error_code")
    if not isinstance(code, str) or code not in PICS_ERRORS:
        code = "PICS_UNAVAILABLE"
    return {"state": "partial" if status == "partial" else "unavailable", "error_code": code}


def check_pics_timeout(seconds):
    if seconds is not None and (type(seconds) is not int or not 1 <= seconds <= 110):
        raise ValueError("--pics-timeout 必须为 1 到 110 之间的整数秒")
