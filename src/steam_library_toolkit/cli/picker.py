# -*- coding: utf-8 -*-
"""
用分类数据在本地「应用」：按核心玩法/细分/氛围/强度筛选游戏，并用 Steam 打开。
Steam 本身不支持写入自定义分类，这里通过「筛选 + 启动」在本地使用你的分类。
"""
import json
import argparse
import webbrowser
import subprocess
import sys
import os
from pathlib import Path
from steam_library_toolkit.paths import ROOT, OUTPUT_FILE

CLASSIFIED_FILE = "steam_library_classified.json"
STEAM_URL_PREFIX = "steam://rungameid/"

def load_classified(source=None, allow_candidates=False):
    from steam_library_toolkit.web.server import PickerLibrary
    return PickerLibrary(source, allow_candidates).read()["games"]

def filter_games(games, primary=None, sub=None, vibe=None, intensity=None, name_contains=None,
                 first_seen_year=None, first_seen_month=None):
    """按维度筛选，空表示不限制。"""
    out = []
    from steam_library_toolkit.sources.observation import matches_first_seen
    for g in games:
        if not matches_first_seen(g, first_seen_year, first_seen_month):
            continue
        a = g.get("analysis") or {}
        if primary and primary not in a.get("primary", ""):
            continue
        if sub and sub not in a.get("sub", ""):
            continue
        if vibe and vibe not in a.get("vibe", ""):
            continue
        if intensity and intensity not in a.get("intensity", ""):
            continue
        if name_contains and name_contains.lower() not in (g.get("name") or "").lower():
            continue
        out.append(g)
    return out

def main():
    parser = argparse.ArgumentParser(
        description="按分类筛选游戏，或在浏览器中打开选游戏页面，或用 Steam 启动游戏。"
    )
    parser.add_argument("--primary", "-p", type=str, help="核心玩法关键词，如：射击、策略、角色扮演")
    parser.add_argument("--sub", "-s", type=str, help="细分流派关键词，如：肉鸽、类魂、塔防")
    parser.add_argument("--vibe", "-v", type=str, help="氛围关键词，如：解压、黑暗、赛博朋克")
    parser.add_argument("--intensity", "-i", type=str, choices=["低", "中", "高", "未知"], help="游玩强度")
    parser.add_argument("--name", "-n", type=str, help="游戏名称包含")
    from steam_library_toolkit.sources.observation import year_option
    parser.add_argument('--first-seen-year', type=year_option, help='首次观察年份（UTC），或 unknown')
    parser.add_argument('--first-seen-month', choices=[f'{m:02d}' for m in range(1, 13)], help='首次观察月份 01..12（UTC）')
    parser.add_argument("--open", "-o", type=int, metavar="INDEX", help="用 Steam 启动筛选结果中的第 N 个（从 0 开始）")
    parser.add_argument("--serve", action="store_true", help="启动本地选游戏页面（浏览器 + 简单 HTTP 服务）")
    parser.add_argument("--input", help="采集库或 .current.json 指针；默认 steam_library.json")
    parser.add_argument("--also-input", action="append", default=[], metavar="LIBRARY",
                        help="网页可切换的另一个库或运行指针，可多次指定")
    parser.add_argument("--allow-candidates", action="store_true", help="显式允许查看候选库")
    parser.add_argument("--port", type=int, default=8765, help="仅监听 127.0.0.1")
    parser.add_argument("--edit-classification", action="store_true", help="允许网页预览、应用和撤回所选运行的分类校正")
    parser.add_argument("--appinfo", metavar="FILE", help="网页只读 Steam 的 appcache/appinfo.vdf，结合描述预览玩法标签")
    parser.add_argument("--no-browser", action="store_true", help="启动服务时不自动打开浏览器")
    parser.add_argument("--list", "-l", action="store_true", help="只列出筛选结果，不交互")
    parser.add_argument("--export-collections", action="store_true", help="导出「收藏清单」MD，便于在 Steam 里建同名收藏并对照添加")
    parser.add_argument("--guide-output", type=Path, metavar="FILE",
                        help="指定 --export-collections 的 Markdown 输出文件，默认 steam_collections_guide.md")
    args = parser.parse_args()

    if args.guide_output is not None and not args.export_collections:
        parser.error("--guide-output 需要 --export-collections")
    if args.appinfo is not None and args.export_collections:
        parser.error("--appinfo 仅用于网页复核，不能与 --export-collections 合用")
    if args.appinfo is not None and (not args.serve or not args.input or args.allow_candidates):
        parser.error("--appinfo 需要 --serve 和已核验的 --input")
    if args.edit_classification and (not args.serve or not args.input or args.allow_candidates):
        parser.error("--edit-classification 需要 --serve 和已核验的 --input")
    if args.also_input and not args.serve:
        parser.error("--also-input 需要 --serve")
    if not 0 <= args.port <= 65535:
        parser.error("--port 必须在 0..65535 范围内")
    serve = args.serve and not args.export_collections
    try:
        from steam_library_toolkit.web.server import PickerLibrary
        library = PickerLibrary(args.input, args.allow_candidates, edit=serve and args.edit_classification,
                                appinfo=args.appinfo)
        if serve:
            library.read(summary_only=True)
            extras = [PickerLibrary(path, args.allow_candidates, edit=args.edit_classification, appinfo=args.appinfo)
                      for path in args.also_input]
        else:
            data = library.read()
    except (OSError, ValueError, KeyError, TypeError) as exc:
        if str(exc) == 'INPUT_OUTPUT_CONFLICT':
            parser.error("--appinfo 不能与可编辑库、运行指针、审计副本或锁文件重合")
        if str(exc) == 'TAG_PREVIEW_REQUIRES_VERIFIED_RUN':
            parser.error("--appinfo 需要用 --input 指定已核验且有完整分类的运行")
        if isinstance(exc, ValueError) and str(exc).startswith('CLASSIFICATION_INPUT_INVALID：'):
            parser.exit(1, f'无法读取游戏库：{exc}\n')
        parser.exit(1, "无法读取游戏库：请检查采集结果、运行校验和 --input；候选库需 --allow-candidates。\n")

    if serve:
        from steam_library_toolkit.web.server import create_server
        if args.appinfo is not None and not Path(args.appinfo).is_file():
            print("找不到 --appinfo 缓存文件，网页将显示标签不可用。请检查路径。", file=sys.stderr)
        try:
            with create_server(library, args.port, extra_libraries=extras) as server:
                url = f"http://127.0.0.1:{server.server_port}/"
                if not args.no_browser:
                    webbrowser.open(url)
                print("选游戏页面地址:", url, flush=True)
                print("刷新页面会读取所选采集目标的最新运行；Ctrl+C 可停止服务。", flush=True)
                server.serve_forever()
        except KeyboardInterrupt:
            pass
        except OSError:
            parser.exit(1, "网页服务启动失败：端口可能被占用，请使用 --port 指定其他端口。\n")
        return

    filtered = filter_games(
        data["games"],
        primary=args.primary,
        sub=args.sub,
        vibe=args.vibe,
        intensity=args.intensity,
        name_contains=args.name,
        first_seen_year=args.first_seen_year,
        first_seen_month=args.first_seen_month,
    )

    if args.export_collections:
        from steam_library_toolkit.classification.text import markdown_text
        # 按 强度 / 核心玩法 / 细分 / 氛围 分组，生成 MD 清单
        out_path = args.guide_output or ROOT / "steam_collections_guide.md"
        filters = {key: value for key, value in {
            'primary': args.primary, 'sub': args.sub, 'vibe': args.vibe,
            'intensity': args.intensity, 'name': args.name,
            'first_seen_year': args.first_seen_year, 'first_seen_month': args.first_seen_month,
        }.items() if value is not None}
        run = data['run']
        lines = [
            "# Steam 收藏清单（按分类对照添加）",
            "",
            "在 Steam 客户端：**视图 → 收藏 → 创建新收藏**，按下面分组建同名收藏，再根据下列游戏名在库中搜索并「添加到收藏」。",
            "",
            f"本次筛选共 {len(filtered)} 款游戏。以下来源和筛选条件对应同一次读取：",
            "",
            "```json",
            json.dumps({'run_id': run.get('run_id'), 'status': run.get('status'),
                        'membership': run.get('membership'), 'observed_at': run.get('generated_at'),
                        'filters': filters, 'selected_appids': sorted(int(g['appid']) for g in filtered)},
                       ensure_ascii=False, indent=2),
            "```",
            "",
            "---",
            "",
        ]
        from collections import defaultdict
        by_intensity = defaultdict(list)
        by_primary = defaultdict(list)
        by_sub = defaultdict(list)
        by_vibe = defaultdict(list)
        for g in filtered:
            a = g.get("analysis") or {}
            name = markdown_text(g.get("name") or "")
            name = f"{name}（AppID: {g['appid']}）"
            by_intensity[a.get("intensity") or "未分类"].append(name)
            by_primary[a.get("primary") or "未分类"].append(name)
            by_sub[a.get("sub") or "未分类"].append(name)
            by_vibe[a.get("vibe") or "未分类"].append(name)
        def section(title, d):
            nonlocal lines
            lines.append(f"## {title}")
            lines.append("")
            for key in sorted(d.keys(), key=lambda x: (-len(d[x]), x)):
                lines.append(f"### 收藏名：{markdown_text(key)}")
                lines.append("")
                for n in sorted(d[key]):
                    lines.append(f"- {n}")
                lines.append("")
        if filtered:
            section("按强度", by_intensity)
            section("按核心玩法", by_primary)
            section("按细分流派", by_sub)
            section("按氛围", by_vibe)
        else:
            lines.append("没有匹配的游戏；本清单没有待添加条目。")
        try:
            from steam_library_toolkit.storage.output_paths import validate_output_paths
            sources = [args.input or OUTPUT_FILE, *args.also_input]
            if args.input is None:
                sources.append(ROOT / CLASSIFIED_FILE)  # The legacy fallback is also an input.
            validate_output_paths([out_path], sources=sources)
            from steam_library_toolkit.sources.reconcile import atomic_text
            with atomic_text(out_path) as stream:
                stream.write("\n".join(lines) + '\n')
        except (OSError, ValueError):
            parser.exit(1, "收藏清单导出失败：请检查输出路径和写入权限，勿覆盖源运行。\n")
        print(f"已导出收藏清单：{out_path}")
        return

    if args.open is not None:
        if not filtered:
            print("没有匹配的游戏。")
            sys.exit(1)
        idx = args.open
        if idx < 0 or idx >= len(filtered):
            print(f"索引需在 0 到 {len(filtered)-1} 之间。")
            sys.exit(1)
        appid = filtered[idx].get("appid")
        url = STEAM_URL_PREFIX + str(appid)
        print("正在用 Steam 启动:", filtered[idx].get("name"), "(", url, ")")
        try:
            if sys.platform == "win32":
                os.startfile(url)
            else:
                if not webbrowser.open(url):
                    raise OSError('没有可用的 Steam 链接处理程序')
        except Exception as e:
            parser.exit(1, f"打开失败: {e}；可手动在浏览器或 Steam 中打开: {url}\n")
        return

    # 列出结果
    if not args.list and not filtered:
        print("提示：未加筛选条件时将显示全部游戏。可用 -p / -s / -v / -i / -n 筛选。")
    print(f"共 {len(filtered)} 款")
    for i, g in enumerate(filtered[:50]):
        a = g.get("analysis") or {}
        print(f"  [{i}] {g.get('name')} | {a.get('primary')} | {a.get('sub')} | {a.get('vibe')} | {a.get('intensity')} | {a.get('slogan')}")
    if len(filtered) > 50:
        print(f"  ... 仅显示前 50 款，共 {len(filtered)} 款。")
    print("\n用 Steam 启动： steam-library picker <筛选条件> --open <序号>（源码也可用 python steam_picker.py）")

if __name__ == "__main__":
    main()
