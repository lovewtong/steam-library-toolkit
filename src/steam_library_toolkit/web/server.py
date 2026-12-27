"""Loopback-only picker with explicit routes and generation-consistent reads."""
import json
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock
from urllib.parse import parse_qs, urlsplit

from steam_library_toolkit.classification.five import classify_one
from steam_library_toolkit.classification.review_queue import review_queue, validate_review_inputs
from steam_library_toolkit.storage.runs import manifest_path, read_snapshot, load_library
from steam_library_toolkit.sources.reconcile import select_for_classification
from steam_library_toolkit.sources.membership import trusted_current_membership
from steam_library_toolkit.web.view_model import field_evidence, normalized_games, play_facets
from steam_library_toolkit.web.review import ClassificationEditor, ReviewConflict, reviewable
from steam_library_toolkit.classification.overrides import MAIN_TO_PRIMARY, unique_object, validated_rules

from steam_library_toolkit.paths import ROOT, RESOURCES


def _attach_suggestions(run, games, rows, audit, table, rules, appinfo=None):
    """Add only validated preview fields from the same saved run as the picker."""
    from steam_library_toolkit.classification.description_preview import observation
    metadata = audit.get('metadata')
    records = metadata.get('description_evidence') if isinstance(metadata, dict) else None
    by_id = {}
    if appinfo is None and (not isinstance(records, dict) or not records):
        validate_review_inputs(rows, audit, table, games, rules, run['run_id'])
    else:
        queue = review_queue(rows, audit, table, games, rules, run['run_id'], descriptions='full', appinfo=appinfo)
        run['description_preview'] = queue['description_preview']
        if appinfo is not None:
            run['tag_preview'] = queue['tag_preview']
        by_id = {item['appid']: item for item in queue['items']}
    tabs = {t['appid']: t for t in table}
    for game in games:
        aid = int(game['appid'])
        item = by_id.get(aid)
        game['category_explanation'] = _explain(tabs[aid], observation(metadata, aid), rules.get(str(aid)))
        if item is not None:
            game['description_preview'] = {
                **item['description_preview'], 'main_category': item['table']['main_category']}
            if 'tag_preview' in item:
                game['tag_preview'] = {k: v for k, v in item['tag_preview'].items() if k != 'tag_ids'}


def _explain(tab, record, rule=None):
    """Keep saved decisions separate from pending suggestions. Never expose raw text."""
    from steam_library_toolkit.classification.description_preview import available
    from steam_library_toolkit.classification.descriptions import perspective
    from steam_library_toolkit.classification.review_queue import primary_evidence
    from steam_library_toolkit.classification.rules import GENRE_RULES

    proof = primary_evidence(tab, 'main_category')
    source, state = proof.get('source'), proof.get('state')
    if source not in ('description_rules', 'genre_rules', 'appid_override'):
        source = 'unknown'
    if state not in ('inferred', 'reviewed'):
        state = 'unknown'
    result = {'category': tab['main_category'], 'source': source, 'state': state,
              'matched_genres': [], 'perspective': '未知', 'hits': [], 'confidence': 'none', 'support': []}
    if available(tab['appid'], record):
        result['perspective'] = perspective(record['hits'])
        if source == 'description_rules' and proof.get('hits') == record['hits']:
            allowed_support = ('short_description', 'about_the_game', 'genre', 'action_genre',
                               'title', 'tag:卡牌', 'tag:回合制', 'tag:即时战略')
            support = proof.get('support')
            result.update(rule_version=record['rule_version'], hits=record['hits'],
                          confidence='high' if proof.get('confidence') == 'high' else 'none',
                          support=[s for s in support if s in allowed_support] if isinstance(support, list) else [])
    if source in ('genre_rules', 'description_rules'):
        allowed = {a.casefold() for cat, aliases in GENRE_RULES if cat == tab['main_category'] for a in aliases}
        if source == 'description_rules' and tab['main_category'] == '射击':
            allowed.update(('动作', 'action'))
        genres = proof.get('matched_genres')
        if isinstance(genres, list):
            result['matched_genres'] = [g for g in genres if isinstance(g, str) and g in allowed]
    if source == 'genre_rules':
        result['reason'] = '按已保存的商店类型及主类优先级推断，可在校正模式中修改。'
    elif source == 'appid_override' and rule and rule.get('main_category') == tab['main_category']:
        result['reason'] = rule['reason']
    elif source == 'description_rules' and result['hits'] and proof.get('previous_category') in tuple(MAIN_TO_PRIMARY):
        result['reason'] = (f"简介和长说明都指向{tab['main_category']}，已核对的商店类型提供旁证。"
                            f"原主类为{proof['previous_category']}，仍可人工校正。")
    else:
        result['reason'] = '缺少可识别的主类依据，等待人工核对。'
    return result


class PickerLibrary:
    def __init__(self, source=None, allow_candidates=False, *, edit=False, appinfo=None):
        self.source = Path(source) if source else ROOT / "steam_library.json"
        self.legacy = source is None
        self.allow_candidates = allow_candidates
        self.appinfo = appinfo
        self.editor = ClassificationEditor(self.source, appinfo=appinfo) if edit else None

    def read(self, *, summary_only=False, include_activity=False):
        """Validate on every read. Startup and library choices need no display previews."""
        pointer = self.source if self.source.name.endswith(".current.json") else manifest_path(self.source)
        if pointer.exists() or pointer.is_symlink():
            directory, payloads, before = read_snapshot(
                self.source, 'steam_library_classified.json', require_local=True,
                optional=('classified.json', 'classification_overrides.json'))
            audit = payloads['steam_library.audit.json']
            if not trusted_current_membership(audit) and not self.allow_candidates:
                raise ValueError("CANDIDATE_LIBRARY")
            games = normalized_games(payloads['steam_library_classified.json'])
            rows = payloads['steam_library.json']
            if ({int(g["appid"]) for g in games} != {r["appid"] for r in select_for_classification(rows)}
                    or any(g["run_id"] != audit.get("run_id") for g in games)):
                raise ValueError("GENERATION_MISMATCH")
            account = audit.get("steam_id")
            run = {"run_id": audit["run_id"], "generated_at": audit.get("generated_at"),
                   "status": audit.get("status"), "membership": audit.get("membership"),
                   "account": "***" + account[-4:] if isinstance(account, str) else None,
                   "count": len(games)}
            can_review = (reviewable(audit) and 'classified.json' in payloads
                          and 'classification_overrides.json' in payloads)
            if self.appinfo is not None and not can_review:
                raise ValueError('TAG_PREVIEW_REQUIRES_VERIFIED_RUN')
            if can_review:
                rules = validated_rules(payloads['classification_overrides.json'])
                if summary_only:
                    validate_review_inputs(rows, audit, payloads['classified.json'], games, rules, run['run_id'])
            if summary_only:
                return {"run": run}
            from steam_library_toolkit.sources.metadata import inherit_field_evidence
            effective = inherit_field_evidence(rows, audit.get("metadata"))
            indexed = {str(row["appid"]): row for row in rows}
            for game in games:
                game.update(play_facets(indexed[game["appid"]], effective.get(game["appid"])))
            if can_review:
                _attach_suggestions(run, games, rows, audit, payloads['classified.json'], rules, self.appinfo)
            if self.editor and can_review:
                for game in games:
                    game["review_rule"] = rules.get(game["appid"])
                run["editor"] = {"revision": self.editor.revision(audit), "categories": list(MAIN_TO_PRIMARY),
                                 "undo_appid": (audit.get("browser_correction") or {}).get("appid")
                                 if audit.get("operation") == "browser_classification_edit" else None}
            if include_activity:
                from steam_library_toolkit.web.activity import library_activity
                return {"games": games, "run": run,
                        "activity": library_activity(self.source, directory, payloads, before)}
        elif self.appinfo is not None:
            raise ValueError('TAG_PREVIEW_REQUIRES_VERIFIED_RUN')
        elif self.legacy and (ROOT / "steam_library_classified.json").exists():
            games = normalized_games(json.loads((ROOT / "steam_library_classified.json").read_text(encoding="utf-8")))
            run = {"run_id": None, "status": "legacy_unverified", "count": len(games)}
        else:
            rows = load_library(self.source)
            from steam_library_toolkit.classification.selection import validate_classification_input
            validate_classification_input(rows)
            if not self.allow_candidates and any(r.get("membership", {}).get("state") == "candidate" for r in rows):
                raise ValueError("CANDIDATE_LIBRARY")
            from steam_library_toolkit.classification.overrides import load_overrides
            overrides = load_overrides()
            games = normalized_games([{**classify_one(r, overrides), "run_id": r.get("run_id")} for r in select_for_classification(rows)])
            indexed = {str(row["appid"]): row for row in rows}
            for game in games:
                game.update(play_facets(indexed[game["appid"]]))
            run = {"run_id": None, "status": "legacy_unverified", "count": len(games)}
        return {"run": run} if summary_only else {"games": games, "run": run}


def create_server(library, port=8765, *, extra_libraries=()):
    libraries = {str(i): item for i, item in enumerate((library, *extra_libraries))}
    scripts = {"/picker.js": RESOURCES / "web/picker.js", "/health.js": RESOURCES / "web/health.js"}
    health_scan = Lock()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass  # Paths/headers from requests do not belong in credential-safe logs.

        def respond(self, status, body, content_type="application/json; charset=utf-8"):
            payload = body.encode("utf-8") if isinstance(body, str) else body
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'self'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'")
            try:
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(payload)
            except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
                # Navigating to another library can cancel an in-flight response.
                self.close_connection = True

        def allowed_origin(self, write=False):
            host = self.headers.get("Host", "")
            if host not in (f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"):
                self.respond(403, '{"error":"HOST_REJECTED"}')
                return False
            origin = self.headers.get("Origin")
            if (write or origin) and origin != "http://" + host:
                self.respond(403, '{"error":"ORIGIN_REJECTED"}')
                return False
            return True

        def do_GET(self):
            if not self.allowed_origin():
                return
            route = urlsplit(self.path).path
            if route in ("/", "/index.html"):
                return self.respond(200, (RESOURCES / "web/steam_picker.html").read_bytes(), "text/html; charset=utf-8")
            if route in scripts:
                try:
                    content = scripts[route].read_bytes()
                except OSError:
                    return self.respond(503, '{"error":"RESOURCE_UNAVAILABLE"}')
                return self.respond(200, content, "text/javascript; charset=utf-8")
            if route == "/api/health":
                from steam_library_toolkit.web.health import health_response
                if not health_scan.acquire(blocking=False):
                    return self.respond(429, '{"error":"HEALTH_BUSY"}')
                try:
                    status, report = health_response(self.path, libraries)
                finally:
                    health_scan.release()
                return self.respond(status, json.dumps(report))
            if route == "/api/libraries":
                choices = []
                if len(libraries) > 1:
                    # The page obtains the active run and its games together via /api/library.
                    active = parse_qs(urlsplit(self.path).query).get("active")
                    for index, item in libraries.items():
                        if active == [index]:
                            choices.append({"id": index, "name": item.source.name})
                            continue
                        try:
                            run = item.read(summary_only=True)["run"]
                            choices.append({"id": index, "name": item.source.name, "account": run.get("account"),
                                            "run_id": run.get("run_id"), "status": run["status"]})
                        except (OSError, ValueError, KeyError, TypeError):
                            choices.append({"id": index, "name": item.source.name, "status": "unavailable"})
                return self.respond(200, json.dumps(choices, ensure_ascii=False))
            if route not in ("/api/library", "/api/run"):
                return self.respond(404, '{"error":"NOT_FOUND"}')
            try:
                selected = self.selected_library()
                if selected is None:
                    return self.respond(404, '{"error":"NOT_FOUND"}')
                data = selected.read(include_activity=route == "/api/library")
            except (OSError, ValueError, KeyError, TypeError):
                return self.respond(503, '{"error":"LIBRARY_UNAVAILABLE","message":"库缺失、候选未授权或运行校验失败；请检查采集结果和 --input。"}')
            return self.respond(200, json.dumps(data if route == "/api/library" else data["run"], ensure_ascii=False))

        def selected_library(self):
            values = parse_qs(urlsplit(self.path).query, keep_blank_values=True).get("library", ["0"])
            return libraries.get(values[0]) if len(values) == 1 else None

        def do_POST(self):
            if not self.allowed_origin(write=True):
                return
            selected = self.selected_library()
            route = urlsplit(self.path).path
            if not selected or not selected.editor or route not in ("/api/review/preview", "/api/review/apply"):
                return self.respond(404, '{"error":"NOT_FOUND"}')
            if self.headers.get_content_type() != "application/json" or self.headers.get("Transfer-Encoding"):
                return self.respond(415, '{"error":"JSON_REQUIRED"}')
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 65536:
                    return self.respond(413, '{"error":"INVALID_SIZE"}')
                self.connection.settimeout(10)
                request = json.loads(self.rfile.read(length), object_pairs_hook=unique_object)
                if not isinstance(request, dict):
                    raise ValueError()
            except (ValueError, RecursionError, TimeoutError):
                return self.respond(400, '{"error":"INVALID_REQUEST"}')
            try:
                result = selected.editor.change(request, apply=route.endswith("/apply"))
            except ReviewConflict as exc:
                return self.respond(409, json.dumps({"message": str(exc)}, ensure_ascii=False))
            except (OSError, ValueError, TypeError, KeyError, RuntimeError):
                return self.respond(409, '{"message":"无法保存或预览。请检查规则、运行完整性和文件占用，再刷新页面。"}')
            return self.respond(200, json.dumps(result, ensure_ascii=False))

        do_HEAD = do_GET

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)
