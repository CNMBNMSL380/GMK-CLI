#!/usr/bin/env python3
"""gmk-cli — generic read-only GameMaker (GMS2 / 2026) resource query CLI.

Commands: script / ctor / object / sound / sprite / search are answered from the
local *.yyp project index. compile / run / manual are forwarded to the native
gm-cli on PATH (or %APPDATA%\\npm\\gm-cli.cmd on Windows).
Never writes to project files.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import gmk_query  # noqa: E402
from gmk_index import GmkError  # noqa: E402

PASSTHROUGH = ("compile", "run", "manual")
DEFAULT_LIMIT = 30


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def _add_common(parser: argparse.ArgumentParser, suppress: bool) -> None:
    kw: dict = {"default": argparse.SUPPRESS} if suppress else {}
    parser.add_argument(
        "--project",
        metavar="DIR",
        help="GameMaker project folder (default: nearest folder with one *.yyp)",
        **kw,
    )
    parser.add_argument(
        "--exclude",
        metavar="PAT",
        action="append",
        help="skip resources/paths matching PAT (prefix, substring or regex); repeatable",
        **kw,
    )
    parser.add_argument(
        "--limit",
        metavar="N",
        type=int,
        help=f"max references shown (default {DEFAULT_LIMIT}; search default 100)",
        **kw,
    )
    parser.add_argument(
        "--refs",
        action="store_true",
        help="list reference line numbers folded per file (default: summary only)",
        **kw,
    )
    parser.add_argument(
        "--detail",
        action="store_true",
        help="print full reference code lines (implies --refs; capped by --limit)",
        **kw,
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="emit structured JSON instead of text",
        **kw,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="gmk-cli",
        description="Generic read-only GameMaker (GMS2) resource query tool.",
    )
    _add_common(parser, suppress=False)
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")

    p = sub.add_parser("script", help="inspect a script asset (plain functions)")
    _add_common(p, suppress=True)
    p.add_argument("name")

    p = sub.add_parser("ctor", help="inspect a constructor (class definition)")
    _add_common(p, suppress=True)
    p.add_argument("name")

    p = sub.add_parser("object", help="inspect an object (events, inheritance, refs)")
    _add_common(p, suppress=True)
    p.add_argument("name")
    p.add_argument(
        "--event",
        metavar="EVENT",
        help="print the source of one event by semantic name (e.g. StepBegin, UserEvent0)",
    )

    p = sub.add_parser("sound", help="inspect a sound asset")
    _add_common(p, suppress=True)
    p.add_argument("name")

    p = sub.add_parser("sprite", help="inspect a sprite asset")
    _add_common(p, suppress=True)
    p.add_argument("name")

    p = sub.add_parser("search", help="fast keyword search over project resources")
    _add_common(p, suppress=True)
    p.add_argument("keyword")
    p.add_argument(
        "--type",
        dest="type_filter",
        choices=["script", "ctor", "object", "sound", "sprite"],
        help="restrict results to one resource kind",
    )

    for name in PASSTHROUGH:
        p = sub.add_parser(name, help=f"forward '{name}' to the native gm-cli")
        p.add_argument("args", nargs=argparse.REMAINDER)
    return parser


def find_gm_cli() -> str | None:
    exe = shutil.which("gm-cli")
    if exe:
        return exe
    appdata = os.environ.get("APPDATA")
    if appdata:
        for fn in ("gm-cli.cmd", "gm-cli.ps1", "gm-cli.bat", "gm-cli.exe"):
            cand = Path(appdata) / "npm" / fn
            if cand.exists():
                return str(cand)
    return None


def run_passthrough(cmd: str, args: list[str], project_dir: str | None = None) -> int:
    target = find_gm_cli()
    if not target:
        sys.stderr.write(
            "error: native gm-cli not found on PATH or in %APPDATA%\\npm "
            "(install it with: npm i -g @gamemaker/gm-cli)\n"
        )
        return 127
    argv = [cmd, *args]
    low = target.lower()
    if low.endswith(".cmd") or low.endswith(".bat"):
        argv = ["cmd", "/c", target, *argv]
    elif low.endswith(".ps1"):
        shell = (shutil.which("pwsh") or "powershell") if os.name == "nt" else "pwsh"
        argv = [shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", target, *argv]
    cwd = None
    if project_dir:
        cwd = str(Path(project_dir).expanduser().resolve())
    try:
        proc = subprocess.run(argv, cwd=cwd)
    except OSError as exc:
        sys.stderr.write(f"error: failed to launch native gm-cli ({target}): {exc}\n")
        return 126
    return proc.returncode


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    parser = build_parser()
    raw = list(sys.argv[1:] if argv is None else argv)
    if not raw:
        parser.print_help(sys.stderr)
        return 2
    ns = parser.parse_args(raw)
    if not getattr(ns, "command", None):
        parser.print_help(sys.stderr)
        return 2
    if ns.command in PASSTHROUGH:
        return run_passthrough(ns.command, list(ns.args or []), getattr(ns, "project", None))

    project = getattr(ns, "project", None)
    exclude = tuple(getattr(ns, "exclude", None) or ())
    limit = getattr(ns, "limit", None)
    json_out = bool(getattr(ns, "json", False))
    ref_limit = limit if limit is not None else DEFAULT_LIMIT
    detail = bool(getattr(ns, "detail", False))
    want_refs = bool(getattr(ns, "refs", False)) or detail

    try:
        if ns.command == "script":
            res = gmk_query.query_script(
                ns.name, project, exclude, ref_limit, refs=want_refs, detail=detail
            )
            text = gmk_query.render_script(res, ref_limit, want_refs, detail)
        elif ns.command == "ctor":
            res = gmk_query.query_ctor(
                ns.name, project, exclude, ref_limit, refs=want_refs, detail=detail
            )
            text = gmk_query.render_ctor(res, ref_limit, want_refs, detail)
        elif ns.command == "object":
            res = gmk_query.query_object(
                ns.name,
                project,
                exclude,
                ref_limit,
                getattr(ns, "event", None),
                refs=want_refs,
                detail=detail,
            )
            text = gmk_query.render_object(res, ref_limit, want_refs, detail)
        elif ns.command == "sound":
            res = gmk_query.query_sound(
                ns.name, project, exclude, ref_limit, refs=want_refs, detail=detail
            )
            text = gmk_query.render_sound(res, ref_limit, want_refs, detail)
        elif ns.command == "sprite":
            res = gmk_query.query_sprite(
                ns.name, project, exclude, ref_limit, refs=want_refs, detail=detail
            )
            text = gmk_query.render_sprite(res, ref_limit, want_refs, detail)
        elif ns.command == "search":
            res = gmk_query.search_assets(
                ns.keyword, getattr(ns, "type_filter", None), project, exclude, limit
            )
            text = gmk_query.render_search(res, limit)
        else:
            parser.print_help(sys.stderr)
            return 2
    except GmkError as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 1
    except KeyboardInterrupt:
        return 130

    if json_out:
        sys.stdout.write(json.dumps(res, ensure_ascii=False, indent=2) + "\n")
    else:
        sys.stdout.write(text + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
