"""Preview one AppID correction and publish it against the same verified generation."""
import hashlib
import hmac
import json
import secrets

from steam_library_toolkit.classification.five import classify_one
from steam_library_toolkit.classification.overrides import validated_rules
from steam_library_toolkit.classification.tables import classify_library
from steam_library_toolkit.paths import library_target
from steam_library_toolkit.sources.membership import trusted_current_membership, verified_membership_row
from steam_library_toolkit.sources.reconcile import select_for_classification
from steam_library_toolkit.storage.lock import collection_lock
from steam_library_toolkit.storage.runs import manifest_path, new_run_metadata, publish_run, read_generation


class ReviewConflict(ValueError):
    """A user-visible failure with a fixed message."""


def reviewable(audit):
    return (audit.get("status") in ("ok", "degraded") and bool(audit.get("steam_id"))
            and trusted_current_membership(audit))


class ClassificationEditor:
    def __init__(self, source):
        self.target = library_target(source)
        self.key = secrets.token_bytes(32)

    def signature(self, *parts):
        data = json.dumps(parts, sort_keys=True, separators=(",", ":")).encode()
        return hmac.new(self.key, data, hashlib.sha256).hexdigest()

    def revision(self, audit):
        return self.signature("generation", audit["steam_id"], audit["run_id"])

    def change(self, request, apply=False):
        # Use the same OS locks as collect/enrich. A second browser tab or a
        # new collection can invalidate a preview but cannot overwrite its run.
        with collection_lock(self.target):
            pointer = json.loads(manifest_path(self.target).read_bytes())
            names = ["classified.json", "steam_library_classified.json", "classification_overrides.json"]
            if "client.snapshot.json" in pointer["files"]:
                names.append("client.snapshot.json")
            _, data = read_generation(self.target, *names)
            rows, audit = data["steam_library.json"], data["steam_library.audit.json"]
            if (not reviewable(audit) or not all(verified_membership_row(row, audit) for row in rows)
                    or self.revision(audit) != request.get("revision")):
                raise ReviewConflict("运行已更换或成员未核验，请刷新后重试。")
            appid = request.get("appid")
            selected = select_for_classification(rows)
            row = next((r for r in selected if str(r["appid"]) == appid), None)
            if row is None:
                raise ReviewConflict("此运行没有这款可校正的游戏。")
            rules = validated_rules(data["classification_overrides.json"])
            # Changing an old run with different classifier semantics could
            # silently alter unrelated games. Require an explicit rebuild first.
            run_id = audit["run_id"]
            before_table = classify_library(selected, rules)
            before_five = [{**classify_one(r, rules), "run_id": run_id} for r in selected]
            if (before_table != data["classified.json"] or before_five != data["steam_library_classified.json"]):
                raise ReviewConflict("当前分类程序与保存的结果不同，请先用 reclassify 生成新库。")
            previous = rules.get(appid)
            action = request.get("action")
            if action == "undo":
                change = audit.get("browser_correction") or {}
                if (audit.get("operation") != "browser_classification_edit" or change.get("appid") != appid
                        or change.get("after") != previous or "before" not in change):
                    raise ReviewConflict("此运行没有可撤回的最近校正。")
                proposed = change["before"]
            elif action == "edit":
                proposed = request.get("rule")
                if not isinstance(proposed, dict) or "main_category" not in proposed:
                    raise ReviewConflict("请选择主类并填写校正依据。")
            else:
                raise ReviewConflict("未知的校正操作。")
            if proposed is not None:
                proposed = validated_rules({"schema_version": 1, "apps": {appid: proposed}})[appid]
            if proposed == previous:
                raise ReviewConflict("校正规则没有变化。")
            if proposed is None:
                rules.pop(appid)
            else:
                rules[appid] = proposed
            token = self.signature("preview", self.revision(audit), pointer, action, appid, previous, proposed)
            if not apply:
                old_table = next(item for item in before_table if str(item["appid"]) == appid)
                old_five = next(item for item in before_five if item["appid"] == appid)
                new_table = classify_library([row], rules)[0]
                new_five = classify_one(row, rules)
                return {"preview": token, "before": self.display(old_table, old_five),
                        "after": self.display(new_table, new_five), "rule": proposed}
            if token != request.get("preview"):
                raise ReviewConflict("请先预览当前校正。")

            parent = {"run_id": run_id, "producer": audit.get("producer"), "generated_at": audit.get("generated_at")}
            scoped = dict((audit.get("browser_rules") or {}).get("apps", {}))
            prior_scoped = scoped.get(appid)
            next_scoped = proposed if action == "edit" else change.get("before_scoped")
            if next_scoped is None:
                scoped.pop(appid, None)
            else:
                scoped[appid] = next_scoped
            audit.update(new_run_metadata(), parent_run=parent, operation="browser_classification_" + action)
            audit.pop("previous_run", None)
            audit["browser_rules"] = {"steam_id": audit["steam_id"], "apps": scoped}
            audit["browser_correction"] = {"appid": appid, "before": previous, "after": proposed,
                                           "before_scoped": prior_scoped}
            snapshot = data.get("client.snapshot.json")
            if snapshot is not None:
                if snapshot.get("run_id") != run_id or snapshot.get("steam_id") != audit["steam_id"]:
                    raise ReviewConflict("快照与所选运行不一致。")
                snapshot.update(run_id=audit["run_id"], producer=audit["producer"])
                audit["snapshot"] = snapshot
            for item in rows:
                item["run_id"] = audit["run_id"]
            _, _, warnings = publish_run(self.target, rows, audit, overrides=rules)
            return {"run_id": audit["run_id"], "warnings": warnings}

    @staticmethod
    def display(table, five):
        return {"main_category": table["main_category"], **five["analysis"],
                "developers": table["developers"], "publishers": table["publishers"]}
