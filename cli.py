"""Direct CLI / JSON runner for Proteus MCP Unified.
Allows Gemini in Chat, PowerShell scripts, or any terminal agent to invoke every Proteus tool
directly with clean JSON output — no MCP transport boilerplate required."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

_ROOT = Path(__file__).resolve().parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import server


TOOLS = {
    name: getattr(server, name)
    for name in dir(server)
    if name.startswith("proteus_") and callable(getattr(server, name))
}


def _emit(data) -> None:
    print(json.dumps(data, indent=2, ensure_ascii=False))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="proteus-cli",
        description="Unified Proteus 8.x CLI (same engine as MCP server.py)",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("info", help="Show Proteus, library index, and Arduino CLI info")

    p_search = sub.add_parser("search", help="Search Proteus .LIB component libraries")
    p_search.add_argument("query", nargs="?", default="", help="Search keyword (e.g. ARDUINO, LM35, RES)")
    p_search.add_argument("--library", default="", help="Optional .LIB filter")
    p_search.add_argument("--limit", type=int, default=25)

    p_dev = sub.add_parser("device", help="Inspect exact pins, sides, bbox, and properties of a device")
    p_dev.add_argument("device", help="Device name or alias (e.g. 'ARDUINO UNO', 'LM016L')")
    p_dev.add_argument("--library", default="")

    p_build = sub.add_parser("build", help="Build a .pdsprj schematic from a JSON spec file")
    p_build.add_argument("spec_json", help="Path to JSON spec file (matching proteus_build_schematic args)")
    p_build.add_argument("--preview", action="store_true", help="Also render an offline PNG preview")
    p_build.add_argument("--strict", action="store_true", help="Enable strict net/border verification")
    p_build.add_argument("--overwrite", action="store_true", help="Overwrite existing .pdsprj")

    p_insp = sub.add_parser("inspect", help="Inspect components, pins, nets, and checks of a .pdsprj")
    p_insp.add_argument("project")

    p_prev = sub.add_parser("preview", help="Render instant offline PNG preview of a .pdsprj")
    p_prev.add_argument("project")
    p_prev.add_argument("--out", default="")
    p_prev.add_argument("--no-grid", action="store_true")
    p_prev.add_argument("--scale", type=int, default=18)

    p_ver = sub.add_parser("verify", help="Verify Proteus 8.6 integrity & roundtrip of a .pdsprj")
    p_ver.add_argument("project")
    p_ver.add_argument("--strict", action="store_true")

    p_rep = sub.add_parser("repair", help="Repair an existing .pdsprj for Proteus 8.6 compatibility")
    p_rep.add_argument("source")
    p_rep.add_argument("dest")
    p_rep.add_argument("--overwrite", action="store_true")
    p_rep.add_argument("--strict", action="store_true")

    p_comp = sub.add_parser("compile", help="Compile an Arduino .ino sketch to .hex")
    p_comp.add_argument("sketch_path")
    p_comp.add_argument("--out", default="")
    p_comp.add_argument("--fqbn", default="arduino:avr:uno")

    p_asm = sub.add_parser("assemble", help="Assemble AVR .asm to .hex (zero dependencies)")
    p_asm.add_argument("source_path")
    p_asm.add_argument("--out", default="")

    p_launch = sub.add_parser("launch", help="Open a .pdsprj in live Proteus 8")
    p_launch.add_argument("project", nargs="?", default="")
    p_launch.add_argument("--no-wait", action="store_true")

    p_call = sub.add_parser("call", help="Invoke any proteus_* MCP tool directly with JSON args")
    p_call.add_argument("tool", help="Tool name (with or without 'proteus_' prefix)")
    p_call.add_argument("--json", dest="json_args", default="{}", help="JSON object of keyword args")
    p_call.add_argument("--json-file", default="", help="Path to JSON file of keyword args")

    sub.add_parser("tools", help="List all available tool names")

    args = parser.parse_args(argv)

    try:
        if args.cmd == "info":
            _emit(server.proteus_info())
        elif args.cmd == "tools":
            _emit(sorted(TOOLS.keys()))
        elif args.cmd == "search":
            _emit(server.proteus_search_library(query=args.query, library=args.library, limit=args.limit))
        elif args.cmd == "device":
            _emit(server.proteus_device_info(device=args.device, library=args.library))
        elif args.cmd == "build":
            spec = json.loads(Path(args.spec_json).read_text(encoding="utf-8-sig"))
            if args.overwrite:
                spec["overwrite"] = True
            if args.strict:
                spec["strict"] = True
            if args.preview:
                _emit(server.proteus_build_and_preview(**spec))
            else:
                _emit(server.proteus_build_schematic(**spec))
        elif args.cmd == "inspect":
            _emit(server.proteus_inspect_project(args.project))
        elif args.cmd == "preview":
            _emit(server.proteus_render_preview(
                args.project, out_path=args.out, show_grid=not args.no_grid, scale=args.scale
            ))
        elif args.cmd == "verify":
            _emit(server.proteus_verify_project(args.project, strict=args.strict))
        elif args.cmd == "repair":
            _emit(server.proteus_repair86(args.source, args.dest, overwrite=args.overwrite, strict=args.strict))
        elif args.cmd == "compile":
            _emit(server.proteus_compile_arduino(sketch_path=args.sketch_path, out_dir=args.out, fqbn=args.fqbn))
        elif args.cmd == "assemble":
            _emit(server.proteus_assemble_avr(source_path=args.source_path, out_path=args.out))
        elif args.cmd == "launch":
            _emit(server.proteus_launch(project=args.project, wait_ready=not args.no_wait))
        elif args.cmd == "call":
            tname = args.tool if args.tool.startswith("proteus_") else f"proteus_{args.tool}"
            if tname not in TOOLS:
                raise SystemExit(f"Unknown tool: {tname}. Available: {', '.join(sorted(TOOLS))}")
            kwargs = (
                json.loads(Path(args.json_file).read_text(encoding="utf-8-sig"))
                if args.json_file
                else json.loads(args.json_args)
            )
            _emit(TOOLS[tname](**kwargs))
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, indent=2, ensure_ascii=False), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
