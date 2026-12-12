"""Loopback-only picker with explicit routes and generation-consistent reads."""
import json
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from steam_library_toolkit.classification.five import classify_one
from steam_library_toolkit.classification.review_queue import review_queue, validate_review_inputs
from steam_library_toolkit.storage.runs import manifest_path, read_generation, load_library
from steam_library_toolkit.sources.reconcile import select_for_classification
from steam_library_toolkit.sources.membership import trusted_current_membership
from steam_library_toolkit.web.view_model import field_evidence, normalized_games, play_facets
from steam_library_toolkit.web.review import ClassificationEditor, ReviewConflict, reviewable
from steam_library_toolkit.classification.overrides import MAIN_TO_PRIMARY, unique_object, validated_rules

from steam_library_toolkit.paths import ROOT, RESOURCES


def _attach_suggestions(run, games, rows, audit, table, rules):
    """Add only validated preview fields from the same saved run as the picker."""
    metadata = audit.get('metadata')
    records = metadata.get('description_evidence') if isinstance(metadata, dict) else None
    if not isinstance(records, dict) or not records:
        validate_review_inputs(rows, audit, table, games, rules, run['run_id'])
        return
    queue = review_queue(rows, audit, table, games, rules, run['run_id'], descriptions='full')
    run['description_preview'] = queue['description_preview']
    by_id = {item['appid']: item for item in queue['items']}
    for game in games:
        item = by_id.get(int(game['appid']))
        if item is not None:
            game['description_preview'] = {
                **item['description_preview'], 'main_category': item['table']['main_category']}


class PickerLibrary:
    def __init__(self, source=None, allow_candidates=False, *, edit=False):
        self.source = Path(source) if source else ROOT / "steam_library.json"
        self.legacy = source is None
        self.allow_candidates = allow_candidates
        self.editor = ClassificationEditor(self.source) if edit else None

    def read(self):
        pointer = self.source if self.source.name.endswith(".current.json") else manifest_path(self.source)
        if pointer.exists():
            _, payloads = read_generation(pointer, 'steam_library_classified.json',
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
            from steam_library_toolkit.sources.metadata import inherit_field_evidence
            effective = inherit_field_evidence(rows, audit.get("metadata"))
            indexed = {str(row["appid"]): row for row in rows}
            for game in games:
                game.update(play_facets(indexed[game["appid"]], effective.get(game["appid"])))
            run = {"run_id": audit["run_id"], "generated_at": audit.get("generated_at"),
                   "status": audit.get("status"), "membership": audit.get("membership"),
                   "account": "***" + account[-4:] if isinstance(account, str) else None,
                   "count": len(games)}
            can_review = (reviewable(audit) and 'classified.json' in payloads
                          and 'classification_overrides.json' in payloads)
            if can_review:
                rules = validated_rules(payloads['classification_overrides.json'])
                _attach_suggestions(run, games, rows, audit, payloads['classified.json'], rules)
            if self.editor and can_review:
                for game in games:
                    game["review_rule"] = rules.get(game["appid"])
                run["editor"] = {"revision": self.editor.revision(audit), "categories": list(MAIN_TO_PRIMARY),
                                 "undo_appid": (audit.get("browser_correction") or {}).get("appid")
                                 if audit.get("operation") == "browser_classification_edit" else None}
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
        return {"games": games, "run": run}


def create_server(library, port=8765, *, extra_libraries=()):
    libraries = {str(i): item for i, item in enumerate((library, *extra_libraries))}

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
            self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'")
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
            if route == "/api/libraries":
                choices = []
                if len(libraries) > 1:
                    for index, item in libraries.items():
                        try:
                            run = item.read()["run"]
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
                data = selected.read()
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
