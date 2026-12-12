"""Shared input, type selection and run identity for both classification schemes."""
from steam_library_toolkit.storage.runs import load_library
from steam_library_toolkit.sources.reconcile import APP_TYPES, app_type, select_for_classification


def validate_classification_input(rows):
    """Validate fields consumed by legacy classifiers without inventing evidence."""
    from datetime import datetime, timezone

    def invalid(field):
        # Field names are fixed by this validator; do not echo arbitrary input data.
        raise ValueError(f'CLASSIFICATION_INPUT_INVALID：字段 {field} 格式无效')

    if not isinstance(rows, list):
        invalid('library')
    seen = set()
    for row in rows:
        if not isinstance(row, dict):
            invalid('record')
        appid = row.get('appid')
        if type(appid) is not int or not 0 < appid <= 0xffffffff or appid in seen:
            invalid('appid')
        seen.add(appid)
        if not isinstance(row.get('name', ''), str):
            invalid('name')
        for key in ('genres', 'categories'):
            value = row.get(key)
            if value is not None and (not isinstance(value, list) or any(not isinstance(x, str) for x in value)):
                invalid(key)
        for key in ('membership', 'playtime', 'playtime_evidence', 'family_evidence'):
            if key in row and not isinstance(row[key], dict):
                invalid(key)
        for key in ('playtime_minutes', 'last_played_at'):
            value = row.get(key)
            if value is not None and (type(value) is not int or value < 0):
                invalid(key)
        for key in ('is_multiplayer', 'is_controller', 'playtime_available'):
            if row.get(key) is not None and type(row[key]) is not bool:
                invalid(key)
        for key in ('last_played_iso', 'run_id'):
            if row.get(key) is not None and not isinstance(row[key], str):
                invalid(key)
        evidence = row.get('playtime_evidence', {}).get('rtime_last_played')
        if evidence is not None:
            if not isinstance(evidence, dict):
                invalid('playtime_evidence.rtime_last_played')
            value = evidence.get('value')
            if value is not None:
                if type(value) is not int or value < 0:
                    invalid('playtime_evidence.rtime_last_played.value')
                try:
                    datetime.fromtimestamp(value, timezone.utc)
                except (OverflowError, OSError, ValueError):
                    invalid('playtime_evidence.rtime_last_played.value')
    return rows


def add_selection_arguments(parser):
    parser.add_argument("--include-type", help="逗号分隔的精确类型，例如 game,demo；all 包含未知类型")
    parser.add_argument("--include-demo", action="store_true")
    parser.add_argument("--include-non-game", action="store_true")
    parser.add_argument("--include-unknown", "--include-unknown-type", action="store_true")
    parser.add_argument("--allow-candidates", action="store_true", help="显式允许分类未经实时确认的候选库")


def load_selected(args, *, artifact=None):
    from pathlib import Path
    from steam_library_toolkit.storage.runs import manifest_path, read_generation
    path = Path(args.input)
    pointer = path if path.name.endswith('.current.json') else manifest_path(path)
    saved = {}
    if artifact and pointer.is_file():
        _, data = read_generation(pointer, optional=(artifact,))
        rows, audit = data['steam_library.json'], data['steam_library.audit.json']
        # An explicit inference run has two frozen outputs. Never silently undo
        # its predictions or later browser edits when exporting with old CLIs.
        if audit.get('description_policy'):
            block = data.get(artifact)
            if (not isinstance(block, list) or any(not isinstance(r, dict)
                    or r.get('run_id') != audit['run_id'] or not str(r.get('appid')).isascii()
                    or not str(r.get('appid')).isdigit() for r in block)):
                raise ValueError('CLASSIFICATION_GENERATION_INVALID')
            saved = {int(r['appid']): r for r in block}
            if len(saved) != len(block) or saved.keys() != {r['appid'] for r in select_for_classification(rows)}:
                raise ValueError('CLASSIFICATION_GENERATION_INVALID')
    else:
        rows = load_library(args.input)
    validate_classification_input(rows)
    if not args.allow_candidates and any(r.get("membership", {}).get("state") == "candidate" for r in rows):
        raise ValueError("CANDIDATE_LIBRARY：输入仅是候选集合，使用 --allow-candidates 明确选择")
    if args.include_type:
        wanted = {value.strip() for value in args.include_type.lower().split(",")}
        if wanted != {"all"} and not wanted <= APP_TYPES:
            raise ValueError("TYPE_FILTER_INVALID：类型无效")
        selected = [r for r in rows if wanted == {"all"} or app_type(r.get("app_type")) in wanted]
    else:
        selected = select_for_classification(rows, args.include_demo, args.include_non_game, args.include_unknown)
    return (rows, selected, saved) if artifact else (rows, selected)
