"""CLI for five-dimension classification; legacy imports remain available here."""
from steam_library_toolkit.sources.reconcile import atomic_json
from steam_library_toolkit.classification.five import (
    KNOWN, normalize_name, find_known, primary_from_genres, sub_from_name_and_genres,
    vibe_from_genres, intensity_from_genres, slogan_fallback, _classify_one, classify_one,
)

INPUT_FILE = 'steam_library.json'
OUTPUT_FILE = 'steam_library_classified.json'


def main():
    import argparse
    from pathlib import Path
    from steam_library_toolkit.classification.selection import add_selection_arguments, load_selected
    parser = argparse.ArgumentParser(description="按五维规则分类，默认仅选择明确的 game 类型")
    from steam_library_toolkit.paths import ROOT
    base = ROOT
    parser.add_argument("-i", "--input", type=Path, default=base / INPUT_FILE)
    parser.add_argument("-o", "--output", type=Path, default=base / OUTPUT_FILE)
    add_selection_arguments(parser)
    args = parser.parse_args()
    try:
        from steam_library_toolkit.storage.output_paths import validate_output_paths
        validate_output_paths([args.output], sources=[args.input])
        games, selected, saved = load_selected(args, artifact='steam_library_classified.json')
    except (OSError, ValueError) as exc:
        parser.exit(1, f"分类失败：{exc}\n")
    from steam_library_toolkit.classification.overrides import load_overrides
    try:
        overrides = load_overrides() if any(g['appid'] not in saved for g in selected) else {}
    except (OSError, ValueError):
        parser.exit(1, '分类失败：请检查 AppID 校正规则文件\n')
    out = [saved[g['appid']] if g['appid'] in saved else
           {**classify_one(g, overrides), "run_id": g.get("run_id")} for g in selected]
    try:
        atomic_json(args.output, out)
    except (OSError, ValueError):
        parser.exit(1, "分类导出失败：请检查目标目录和写入权限。\n")
    print(f"采集记录 {len(games)} 条，已分类 {len(out)} 条，结果已写入 {args.output}")

if __name__ == "__main__":
    main()
