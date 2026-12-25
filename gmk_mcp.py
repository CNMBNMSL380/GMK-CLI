#!/usr/bin/env python3
"""gmk-mcp — read-only MCP (stdio, JSON-RPC per line) server for GMS2 resources.

Mirrors the protocol skeleton of tools/seq_mcp/seq_mcp.py. Exposes the same
queries as gmk_cli.py: script / ctor / object / sound / sprite / search.
"""
from __future__ import annotations

import json
import sys
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import gmk_query  # noqa: E402
from gmk_index import GmkError, ProjectIndex, file_signature, locate_project  # noqa: E402

SERVER_NAME = "gmk-mcp"
SERVER_VERSION = "1.1.0"
DEFAULT_PROTOCOL = "2024-11-05"

# Per-process ProjectIndex cache keyed by resolved project root. The .yyp
# signature is re-checked on every call; per-file mtimes are checked inside
# ProjectIndex so edited .gml / .yy files refresh lazily.
_INDEX_CACHE: dict[str, tuple[tuple[int, int] | None, ProjectIndex]] = {}


def _get_index(project_dir: str | None) -> ProjectIndex:
    root, yyp = locate_project(project_dir)
    key = str(root)
    sig = file_signature(yyp)
    cached = _INDEX_CACHE.get(key)
    if cached is not None and sig is not None and cached[0] == sig:
        return cached[1]
    index = ProjectIndex(root, yyp)
    _INDEX_CACHE[key] = (sig, index)
    return index


class ToolError(Exception):
    """Error surfaced to the MCP client as isError text."""


def _log(text: str) -> None:
    sys.stderr.write(text.rstrip() + "\n")
    sys.stderr.flush()


_COMMON_PROPS = {
    "project_dir": {
        "type": "string",
        "description": "GameMaker project folder containing *.yyp; omit to auto-discover from cwd upward",
    },
    "exclude": {
        "type": "array",
        "items": {"type": "string"},
        "description": "Prefix/substring/regex patterns of resources or paths to skip in reference scans",
    },
    "limit": {"type": "integer", "description": "Max items listed (search default 100, others 30)"},
    "refs": {
        "type": "boolean",
        "description": "List reference line numbers folded per file (default false: count summary only)",
    },
    "detail": {
        "type": "boolean",
        "description": "Print full reference code lines (implies refs; capped by limit)",
    },
    "format": {
        "type": "string",
        "enum": ["text", "json"],
        "description": "Output format (default text)",
    },
}


def _schema(props: dict, required: list[str]) -> dict:
    merged = dict(_COMMON_PROPS)
    merged.update(props)
    return {"type": "object", "properties": merged, "required": required}


TOOLS = [
    {
        "name": "gmk_search",
        "description": "Fast keyword search over GameMaker project resources by name/path; optional type filter (script/ctor/object/sound/sprite).",
        "inputSchema": _schema(
            {
                "keyword": {"type": "string", "description": "Case-insensitive substring"},
                "type": {
                    "type": "string",
                    "enum": ["script", "ctor", "object", "sound", "sprite"],
                    "description": "Restrict results to one resource kind",
                },
            },
            ["keyword"],
        ),
    },
    {
        "name": "gmk_script_info",
        "description": "Inspect a GML script asset: functions, signatures, leading comments, folder and references (summary by default; refs=true lists line numbers per file; detail=true prints code lines).",
        "inputSchema": _schema(
            {"name": {"type": "string", "description": "Script asset name"}}, ["name"]
        ),
    },
    {
        "name": "gmk_ctor_info",
        "description": "Inspect a GML constructor: signature, inheritance chain, subclasses, members, shadow warnings, new/is_instanceof reference counts (refs=true folds line numbers per kind/file; detail=true prints code lines).",
        "inputSchema": _schema(
            {"name": {"type": "string", "description": "Constructor name"}}, ["name"]
        ),
    },
    {
        "name": "gmk_object_info",
        "description": "Inspect an object: parent chain, subclasses, sprite, properties, events (.gml status), inherited events, reference counts (refs=true folds line numbers per file; detail=true prints code lines); optional event source by semantic name.",
        "inputSchema": _schema(
            {
                "name": {"type": "string", "description": "Object name"},
                "event": {
                    "type": "string",
                    "description": "Event semantic name (e.g. Create, StepBegin, UserEvent0) to print its source",
                },
            },
            ["name"],
        ),
    },
    {
        "name": "gmk_sound_info",
        "description": "Inspect a sound asset: file, duration, format, compression, reference counts (refs=true folds line numbers per file; detail=true prints code lines).",
        "inputSchema": _schema(
            {"name": {"type": "string", "description": "Sound asset name"}}, ["name"]
        ),
    },
    {
        "name": "gmk_sprite_info",
        "description": "Inspect a sprite asset: size, frames, origin, playback speed, collision/bbox, objects using it, reference counts (refs=true folds line numbers per file; detail=true prints code lines).",
        "inputSchema": _schema(
            {"name": {"type": "string", "description": "Sprite asset name"}}, ["name"]
        ),
    },
]

TOOL_NAMES = {t["name"] for t in TOOLS}


def _require_str(args: dict, key: str, tool: str) -> str:
    value = args.get(key)
    if not isinstance(value, str) or value.strip() == "":
        raise ToolError(f"{tool}: '{key}' must be a non-empty string")
    return value


def _common(
    args: dict, default_limit: int
) -> tuple[str | None, tuple[str, ...], int, str, bool, bool]:
    project = args.get("project_dir")
    if project is not None and not isinstance(project, str):
        raise ToolError("project_dir must be a string")
    excl = args.get("exclude")
    if excl is None:
        exclude: tuple[str, ...] = ()
    elif isinstance(excl, list) and all(isinstance(x, str) for x in excl):
        exclude = tuple(excl)
    else:
        raise ToolError("exclude must be an array of strings")
    limit = args.get("limit", default_limit)
    if limit is None:
        limit = default_limit
    if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
        raise ToolError("limit must be a positive integer")
    fmt = args.get("format", "text")
    if fmt not in ("text", "json"):
        raise ToolError("format must be 'text' or 'json'")
    want_refs = args.get("refs", False)
    if not isinstance(want_refs, bool):
        raise ToolError("refs must be a boolean")
    detail = args.get("detail", False)
    if not isinstance(detail, bool):
        raise ToolError("detail must be a boolean")
    if detail:
        want_refs = True
    return project, exclude, limit, fmt, want_refs, detail


def _emit(res: dict, text: str, fmt: str) -> str:
    if fmt == "json":
        return json.dumps(res, ensure_ascii=False, indent=2)
    return text


def tool_search(args: dict) -> str:
    project, exclude, limit, fmt, _, _ = _common(args, 100)
    keyword = _require_str(args, "keyword", "gmk_search")
    tf = args.get("type")
    if tf is not None and tf not in ("script", "ctor", "object", "sound", "sprite"):
        raise ToolError("gmk_search: 'type' must be one of script, ctor, object, sound, sprite")
    res = gmk_query.search_assets(
        keyword, tf, project, exclude, limit, index=_get_index(project)
    )
    return _emit(res, gmk_query.render_search(res, limit), fmt)


def tool_script_info(args: dict) -> str:
    project, exclude, limit, fmt, want_refs, detail = _common(args, 30)
    name = _require_str(args, "name", "gmk_script_info")
    res = gmk_query.query_script(
        name, project, exclude, limit, refs=want_refs, detail=detail, index=_get_index(project)
    )
    return _emit(res, gmk_query.render_script(res, limit, want_refs, detail), fmt)


def tool_ctor_info(args: dict) -> str:
    project, exclude, limit, fmt, want_refs, detail = _common(args, 30)
    name = _require_str(args, "name", "gmk_ctor_info")
    res = gmk_query.query_ctor(
        name, project, exclude, limit, refs=want_refs, detail=detail, index=_get_index(project)
    )
    return _emit(res, gmk_query.render_ctor(res, limit, want_refs, detail), fmt)


def tool_object_info(args: dict) -> str:
    project, exclude, limit, fmt, want_refs, detail = _common(args, 30)
    name = _require_str(args, "name", "gmk_object_info")
    event = args.get("event")
    if event is not None and not isinstance(event, str):
        raise ToolError("gmk_object_info: 'event' must be a string")
    res = gmk_query.query_object(
        name,
        project,
        exclude,
        limit,
        event,
        refs=want_refs,
        detail=detail,
        index=_get_index(project),
    )
    return _emit(res, gmk_query.render_object(res, limit, want_refs, detail), fmt)


def tool_sound_info(args: dict) -> str:
    project, exclude, limit, fmt, want_refs, detail = _common(args, 30)
    name = _require_str(args, "name", "gmk_sound_info")
    res = gmk_query.query_sound(
        name, project, exclude, limit, refs=want_refs, detail=detail, index=_get_index(project)
    )
    return _emit(res, gmk_query.render_sound(res, limit, want_refs, detail), fmt)


def tool_sprite_info(args: dict) -> str:
    project, exclude, limit, fmt, want_refs, detail = _common(args, 30)
    name = _require_str(args, "name", "gmk_sprite_info")
    res = gmk_query.query_sprite(
        name, project, exclude, limit, refs=want_refs, detail=detail, index=_get_index(project)
    )
    return _emit(res, gmk_query.render_sprite(res, limit, want_refs, detail), fmt)


TOOL_FUNCS = {
    "gmk_search": tool_search,
    "gmk_script_info": tool_script_info,
    "gmk_ctor_info": tool_ctor_info,
    "gmk_object_info": tool_object_info,
    "gmk_sound_info": tool_sound_info,
    "gmk_sprite_info": tool_sprite_info,
}


# ---------------------------------------------------------------------------
# JSON-RPC plumbing
# ---------------------------------------------------------------------------
def _write_message(message: dict) -> None:
    line = json.dumps(message, ensure_ascii=False, separators=(",", ":")) + "\n"
    sys.stdout.buffer.write(line.encode("utf-8"))
    sys.stdout.buffer.flush()


def _result(mid: object, result: dict) -> dict:
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def _error(mid: object, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}}


def _text_result(text: str, is_error: bool = False) -> dict:
    result = {"content": [{"type": "text", "text": text}]}
    if is_error:
        result["isError"] = True
    return result


def handle_message(msg: object) -> dict | None:
    if not isinstance(msg, dict):
        return _error(None, -32600, "Invalid Request: message must be a JSON object")
    has_id = "id" in msg
    mid = msg.get("id")
    method = msg.get("method")
    if not isinstance(method, str):
        return _error(mid, -32600, "Invalid Request: missing method") if has_id else None

    raw_params = msg.get("params")
    if raw_params is None:
        params: dict = {}
    elif isinstance(raw_params, dict):
        params = raw_params
    else:
        return _error(mid, -32602, f"Invalid params: {method} params must be an object") if has_id else None

    if method == "initialize":
        proto = params.get("protocolVersion")
        if not isinstance(proto, str) or proto == "":
            proto = DEFAULT_PROTOCOL
        if not has_id:
            return None
        return _result(
            mid,
            {
                "protocolVersion": proto,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            },
        )

    if method in ("notifications/initialized", "initialized"):
        return None
    if not has_id:
        return None

    if method == "ping":
        return _result(mid, {})

    if method == "tools/list":
        return _result(mid, {"tools": TOOLS})

    if method == "tools/call":
        name = params.get("name")
        arguments = params.get("arguments")
        if arguments is None:
            arguments = {}
        if not isinstance(name, str) or name == "":
            return _error(mid, -32602, "Invalid params: tools/call missing name")
        if not isinstance(arguments, dict):
            return _error(mid, -32602, "Invalid params: tools/call arguments must be an object")
        fn = TOOL_FUNCS.get(name)
        if fn is None:
            return _result(
                mid,
                _text_result(
                    f"Unknown tool: {name}; available: {', '.join(TOOL_FUNCS)}",
                    is_error=True,
                ),
            )
        try:
            return _result(mid, _text_result(fn(arguments)))
        except (ToolError, GmkError) as exc:
            return _result(mid, _text_result(str(exc), is_error=True))
        except Exception as exc:  # noqa: BLE001 - tool errors become readable isError text
            _log(f"[gmk-mcp] tool {name} internal error:\n{traceback.format_exc()}")
            return _result(
                mid,
                _text_result(
                    f"gmk_mcp internal error ({name}): {type(exc).__name__}: {exc}",
                    is_error=True,
                ),
            )

    return _error(mid, -32601, f"Method not found: {method}")


def main() -> int:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    for raw in sys.stdin.buffer:
        line = raw.decode("utf-8", errors="replace").strip()
        if line == "":
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as exc:
            _write_message(_error(None, -32700, f"Parse error: {exc}"))
            continue
        if isinstance(msg, list):
            _write_message(_error(None, -32600, "Invalid Request: batch requests are not supported"))
            continue
        try:
            response = handle_message(msg)
        except Exception as exc:  # noqa: BLE001 - main loop must not die on one message
            _log(f"[gmk-mcp] unhandled message error:\n{traceback.format_exc()}")
            mid = msg.get("id") if isinstance(msg, dict) else None
            response = _error(mid, -32603, f"Internal error: {type(exc).__name__}: {exc}")
        if response is not None:
            _write_message(response)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
