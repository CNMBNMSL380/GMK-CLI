"""Project discovery, GMS2 .yy loading and GML lexical utilities (stdlib only)."""
from __future__ import annotations

import bisect
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from gmk_events import event_file_stem, event_semantic_name

CODE_DIRS = ("scripts", "objects", "rooms", "timelines", "sequences")

_DIR_TO_TYPE = {
    "scripts": "script",
    "objects": "object",
    "sounds": "sound",
    "sprites": "sprite",
    "rooms": "room",
    "fonts": "font",
    "shaders": "shader",
    "animcurves": "animcurve",
    "sequences": "sequence",
    "extensions": "extension",
    "tilesets": "tileset",
    "paths": "path",
    "notes": "note",
    "timelines": "timeline",
    "particles": "particle",
}


class GmkError(Exception):
    """User-facing error with a clear, actionable message."""


# ---------------------------------------------------------------------------
# .yy loading (inline version of the trailing-comma tolerant reader)
# ---------------------------------------------------------------------------
def strip_trailing_commas(raw: str) -> str:
    """Remove trailing commas that sit right before ``}`` or ``]`` outside strings."""
    out: list[str] = []
    in_string = False
    escaped = False
    total = len(raw)
    i = 0
    while i < total:
        ch = raw[i]
        if in_string:
            out.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
        elif ch == '"':
            in_string = True
            out.append(ch)
        elif ch == ",":
            j = i + 1
            while j < total and raw[j] in " \t\r\n":
                j += 1
            if j < total and raw[j] in "}]":
                i += 1
                continue
            out.append(ch)
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def compact_folder(path: str | None) -> str | None:
    """Shorten a ``.yy`` folder path: drop the ``folders/`` prefix and ``.yy`` suffix."""
    if not isinstance(path, str) or not path:
        return None
    p = path
    if p.startswith("folders/"):
        p = p[len("folders/") :]
    if p.lower().endswith(".yy"):
        p = p[:-3]
    return p or None


def _mtime_ns(path: Path) -> int | None:
    try:
        return path.stat().st_mtime_ns
    except OSError:
        return None


def file_signature(path: str | Path) -> tuple[int, int] | None:
    """Cheap change detector for a project file: ``(mtime_ns, size)`` or None."""
    try:
        st = Path(path).stat()
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size)


def load_yy(path: str | Path) -> dict:
    """Read a GMS2 ``.yy`` / ``.yyp`` file (utf-8-sig, trailing commas tolerated)."""
    target = Path(path)
    try:
        raw = target.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise GmkError(f"load_yy: cannot read {target}: {exc}") from exc
    except UnicodeDecodeError as exc:
        raise GmkError(f"load_yy: {target} is not valid UTF-8: {exc}") from exc
    try:
        data = json.loads(strip_trailing_commas(raw))
    except json.JSONDecodeError as exc:
        raise GmkError(f"load_yy: invalid JSON in {target}: {exc}") from exc
    if not isinstance(data, dict):
        raise GmkError(f"load_yy: top-level JSON in {target} is not an object")
    return data


# ---------------------------------------------------------------------------
# GML lexical stripping (comments / strings blanked, line numbers preserved)
# ---------------------------------------------------------------------------
def strip_gml(text: str) -> str:
    """Blank out comments and string literals while keeping offsets and newlines.

    Handles ``//``, ``/* */``, verbatim ``@"..."`` / ``@'...'``, regular
    ``"..."`` / ``'...'``, and GML 2026 template strings ``$"...{expr}..."`` /
    ``$'...{expr}...'`` (blanking literal text and outer ``{``/``}`` delimiters
    while keeping interpolation expressions intact).
    """
    out = list(text)
    n = len(text)

    def blank(start: int, end: int) -> None:
        for k in range(start, min(end, n)):
            if out[k] not in "\r\n":
                out[k] = " "

    def scan_code(i: int, stop_on_rbrace: bool) -> int:
        brace_depth = 0
        while i < n:
            ch = text[i]
            nxt = text[i + 1] if i + 1 < n else ""
            if ch == "/" and nxt == "/":
                j = i + 2
                while j < n and text[j] not in "\r\n":
                    j += 1
                blank(i, j)
                i = j
            elif ch == "/" and nxt == "*":
                j = i + 2
                while j < n and not (
                    text[j] == "*" and j + 1 < n and text[j + 1] == "/"
                ):
                    j += 1
                end = min(n, j + 2)
                blank(i, end)
                i = end
            elif ch == "$" and nxt in ('"', "'"):
                i = scan_template(i, nxt)
            elif ch == "@" and nxt in ('"', "'"):
                quote = nxt
                j = i + 2
                while j < n:
                    if text[j] == quote:
                        if j + 1 < n and text[j + 1] == quote:
                            j += 2
                            continue
                        j += 1
                        break
                    j += 1
                blank(i, j)
                i = j
            elif ch in ('"', "'"):
                quote = ch
                j = i + 1
                while j < n:
                    c = text[j]
                    if c == "\\":
                        j += 2
                        continue
                    if c == quote:
                        j += 1
                        break
                    j += 1
                blank(i, j)
                i = j
            elif stop_on_rbrace and ch == "{":
                brace_depth += 1
                i += 1
            elif stop_on_rbrace and ch == "}":
                if brace_depth == 0:
                    blank(i, i + 1)
                    return i + 1
                brace_depth -= 1
                i += 1
            else:
                i += 1
        return i

    def scan_template(i: int, quote: str) -> int:
        # Blank opening $" or $'
        blank(i, i + 2)
        i += 2
        lit_start = i
        while i < n:
            ch = text[i]
            if ch == "\\":
                i = min(n, i + 2)
                continue
            if ch == quote:
                blank(lit_start, i + 1)
                return i + 1
            if ch == "{":
                blank(lit_start, i + 1)
                i = scan_code(i + 1, stop_on_rbrace=True)
                lit_start = i
                continue
            i += 1
        blank(lit_start, n)
        return n

    scan_code(0, stop_on_rbrace=False)
    return "".join(out)


_IDENT_RE = re.compile(r"[A-Za-z_]\w*")
_FUNCTION_KW = re.compile(r"\bfunction\b")
_CONSTRUCTOR_KW = re.compile(r"\bconstructor\b")
_STATIC_RE = re.compile(r"^static\s+(.+)$")
_STATIC_FN_RE = re.compile(r"^function\s+([A-Za-z_]\w*)\s*\(")
_STATIC_ASSIGN_RE = re.compile(r"^([A-Za-z_]\w*)\s*=(?!=)\s*(.*)$")
_INST_METHOD_RE = re.compile(r"^(self\.)?([A-Za-z_]\w*)\s*=\s*function\b")
_INST_FIELD_RE = re.compile(r"^(self\.)?([A-Za-z_]\w*)\s*=(?!=)")
_VAR_KW_RE = re.compile(r"\bvar\s+")


@dataclass
class FunctionDef:
    name: str
    params: str
    file: str  # project-relative posix path
    line: int  # 1-based
    offset: int
    is_constructor: bool = False
    parent: str | None = None
    parent_args: str | None = None
    body_start: int = -1
    body_end: int = -1

    @property
    def signature(self) -> str:
        args = self.params.strip()
        if not self.is_constructor:
            return f"function {self.name}({args})"
        if self.parent:
            pargs = (self.parent_args or "").strip()
            return f"function {self.name}({args}) : {self.parent}({pargs}) constructor"
        return f"function {self.name}({args}) constructor"


@dataclass
class Member:
    name: str
    kind: str  # instance_field | instance_method | static_field | static_method
    line: int


def _skip_ws(text: str, i: int) -> int:
    n = len(text)
    while i < n and text[i] in " \t\r\n":
        i += 1
    return i


def _read_ident(text: str, i: int) -> tuple[str | None, int]:
    m = _IDENT_RE.match(text, i)
    if not m:
        return None, i
    return m.group(0), m.end()


def _balanced(text: str, i: int, open_ch: str, close_ch: str) -> int:
    """Given ``text[i] == open_ch``, return index just past the matching close."""
    depth = 0
    n = len(text)
    while i < n:
        c = text[i]
        if c == open_ch:
            depth += 1
        elif c == close_ch:
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return -1


def scan_function_defs(
    stripped: str, file: str, line_starts: list[int]
) -> list[FunctionDef]:
    """Scan ``function name(...) [ : Parent(...) ] [constructor]`` definitions."""
    def line_of(offset: int) -> int:
        return bisect.bisect_right(line_starts, offset)

    defs: list[FunctionDef] = []
    for m in _FUNCTION_KW.finditer(stripped):
        i = _skip_ws(stripped, m.end())
        name, i2 = _read_ident(stripped, i)
        if not name:
            continue  # anonymous function expression
        i = _skip_ws(stripped, i2)
        if i >= len(stripped) or stripped[i] != "(":
            continue
        end_params = _balanced(stripped, i, "(", ")")
        if end_params < 0:
            continue
        params = stripped[i + 1 : end_params - 1]
        j = _skip_ws(stripped, end_params)
        parent = None
        parent_args = None
        after = end_params
        is_ctor = False
        if j < len(stripped) and stripped[j] == ":":
            k = _skip_ws(stripped, j + 1)
            pname, k2 = _read_ident(stripped, k)
            if not pname:
                continue
            k = _skip_ws(stripped, k2)
            if k >= len(stripped) or stripped[k] != "(":
                continue
            pend = _balanced(stripped, k, "(", ")")
            if pend < 0:
                continue
            parent = pname
            parent_args = stripped[k + 1 : pend - 1]
            k = _skip_ws(stripped, pend)
            cm = _CONSTRUCTOR_KW.match(stripped, k)
            if not cm:
                continue
            is_ctor = True
            after = cm.end()
        else:
            cm = _CONSTRUCTOR_KW.match(stripped, j)
            if cm:
                is_ctor = True
                after = cm.end()
        d = FunctionDef(
            name=name,
            params=params,
            file=file,
            line=line_of(m.start()),
            offset=m.start(),
            is_constructor=is_ctor,
            parent=parent,
            parent_args=parent_args,
        )
        if is_ctor:
            b = _skip_ws(stripped, after)
            if b < len(stripped) and stripped[b] == "{":
                close = _balanced(stripped, b, "{", "}")
                if close > 0:
                    d.body_start = b + 1
                    d.body_end = close - 1
        defs.append(d)
    return defs


def _collect_var_names(line: str) -> set[str]:
    """Collect local variable names declared by ``var ...`` on a stripped line."""
    names: set[str] = set()
    for m in _VAR_KW_RE.finditer(line):
        i = m.end()
        paren = bracket = brace = 0
        expect_ident = True
        while i < len(line):
            c = line[i]
            if c == ";" and paren == 0 and bracket == 0 and brace == 0:
                break
            if c == "(" :
                paren += 1
                expect_ident = False
            elif c == ")":
                if paren == 0:
                    break
                paren -= 1
            elif c == "[":
                bracket += 1
                expect_ident = False
            elif c == "]":
                if bracket > 0:
                    bracket -= 1
            elif c == "{":
                brace += 1
                expect_ident = False
            elif c == "}":
                if brace > 0:
                    brace -= 1
            elif c == "," and paren == 0 and bracket == 0 and brace == 0:
                expect_ident = True
            elif expect_ident and paren == 0 and bracket == 0 and brace == 0:
                if c in " \t":
                    i += 1
                    continue
                im = _IDENT_RE.match(line, i)
                if im:
                    names.add(im.group(0))
                    i = im.end()
                    expect_ident = False
                    continue
                expect_ident = False
            i += 1
    return names


def parse_ctor_members(
    stripped: str, d: FunctionDef, line_starts: list[int]
) -> list[Member]:
    """Best-effort line scan of constructor body for fields / methods / statics."""
    members: list[Member] = []
    if d.body_start < 0 or d.body_end < 0:
        return members
    body = stripped[d.body_start : d.body_end]
    base_line = bisect.bisect_right(line_starts, d.body_start)
    depth = 0  # brace depth relative to the constructor body; skip nested function bodies
    seen: set[tuple[str, str]] = set()
    local_vars: set[str] = set()
    for off, raw_line in enumerate(body.split("\n")):
        line = raw_line.strip()
        if depth == 0 and line:
            if "var" in line:
                local_vars.update(_collect_var_names(line))
            ln = base_line + off
            found: Member | None = None
            m = _STATIC_RE.match(line)
            if m:
                rest = m.group(1)
                m2 = _STATIC_FN_RE.match(rest)
                if m2:
                    found = Member(m2.group(1), "static_method", ln)
                else:
                    m2 = _STATIC_ASSIGN_RE.match(rest)
                    if m2:
                        name, rhs = m2.group(1), m2.group(2)
                        kind = "static_method" if re.match(r"function\b", rhs) else "static_field"
                        found = Member(name, kind, ln)
            else:
                m = _INST_METHOD_RE.match(line)
                if m:
                    has_self, mname = bool(m.group(1)), m.group(2)
                    if has_self or mname not in local_vars:
                        found = Member(mname, "instance_method", ln)
                else:
                    m = _INST_FIELD_RE.match(line)
                    if m:
                        has_self, fname = bool(m.group(1)), m.group(2)
                        if has_self or fname not in local_vars:
                            found = Member(fname, "instance_field", ln)
            if found is not None and (found.name, found.kind) not in seen:
                seen.add((found.name, found.kind))
                members.append(found)
        depth += line.count("{") - line.count("}")
        if depth < 0:
            depth = 0
    return members


def enclosing_call(stripped_line: str, col: int) -> str | None:
    """Return the innermost function name whose ``(`` is still open at ``col``."""
    stack: list[str | None] = []
    for i in range(min(col, len(stripped_line))):
        c = stripped_line[i]
        if c == "(":
            j = i - 1
            while j >= 0 and stripped_line[j] in " \t":
                j -= 1
            k = j
            while k >= 0 and (stripped_line[k].isalnum() or stripped_line[k] == "_"):
                k -= 1
            name = stripped_line[k + 1 : j + 1]
            stack.append(name or None)
        elif c == ")":
            if stack:
                stack.pop()
    return stack[-1] if stack else None


def _ref_name(value: Any) -> str | None:
    if isinstance(value, dict):
        n = value.get("name")
        if isinstance(n, str) and n:
            return n
    return None


def _ref_path(value: Any) -> str | None:
    if isinstance(value, dict):
        p = value.get("path")
        if isinstance(p, str) and p:
            return p
    return None


def is_excluded(rel_path: str, name: str, patterns: tuple[str, ...] | list[str]) -> bool:
    """True if ``name`` or ``rel_path`` matches any prefix / substring / regex."""
    for pat in patterns or ():
        if not pat:
            continue
        if name.startswith(pat) or rel_path.startswith(pat):
            return True
        try:
            if re.search(pat, rel_path) or re.search(pat, name):
                return True
        except re.error:
            if pat in rel_path or pat in name:
                return True
    return False


# ---------------------------------------------------------------------------
# Project index
# ---------------------------------------------------------------------------
class ProjectIndex:
    def __init__(self, root: Path, yyp_path: Path):
        self.root = root.resolve()
        self.yyp_path = yyp_path.resolve()
        self.data: dict = load_yy(self.yyp_path)
        self.resources: list[dict] = self._build_resources()
        self._gml_text: dict[str, tuple[int, str]] = {}
        self._stripped: dict[str, str] = {}
        self._line_starts: dict[str, list[int]] = {}
        self._code_files: list[Path] | None = None
        self._code_dir_mtimes: list[tuple[str, int | None]] = []
        self._defs_cache: dict[str, list[FunctionDef]] = {}
        self._objects: dict[str, dict] | None = None
        self._obj_yy_mtimes: dict[str, int | None] = {}
        self._ctors: dict[str, list[FunctionDef]] | None = None
        self._script_gml_mtimes: dict[str, int | None] = {}

    # -- discovery / resources ------------------------------------------------
    def rel(self, path: Path) -> str:
        p = Path(path)
        if not p.is_absolute():
            p = self.root / p
        try:
            return p.relative_to(self.root).as_posix()
        except ValueError:
            try:
                return p.resolve().relative_to(self.root).as_posix()
            except ValueError:
                return p.as_posix()

    def _build_resources(self) -> list[dict]:
        out: list[dict] = []
        for item in self.data.get("resources", []) or []:
            if not isinstance(item, dict):
                continue
            rid = item.get("id")
            if not isinstance(rid, dict):
                continue
            name = rid.get("name")
            relpath = rid.get("path")
            if not isinstance(name, str) or not isinstance(relpath, str):
                continue
            top = relpath.split("/", 1)[0]
            rtype = _DIR_TO_TYPE.get(top, top.rstrip("s"))
            out.append(
                {
                    "name": name,
                    "path": relpath,
                    "yy_path": self.root / relpath,
                    "type": rtype,
                }
            )
        return out

    def resources_of_type(self, rtype: str) -> list[dict]:
        return [r for r in self.resources if r["type"] == rtype]

    def find_resource(self, name: str, rtype: str | None = None) -> dict | None:
        exact = [
            r
            for r in self.resources
            if r["name"] == name and (rtype is None or r["type"] == rtype)
        ]
        if exact:
            return exact[0]
        low = name.lower()
        for r in self.resources:
            if r["name"].lower() == low and (rtype is None or r["type"] == rtype):
                return r
        return None

    def suggest(self, query: str, rtype: str | None = None) -> list[str]:
        low = query.lower()
        names = [r["name"] for r in self.resources if rtype is None or r["type"] == rtype]
        hits = [n for n in names if low in n.lower()]
        if not hits:
            hits = [n for n in names if n.lower() in low]
        return sorted(set(hits), key=lambda s: (len(s), s.lower()))[:10]

    # -- GML text access -------------------------------------------------------
    def _invalidate_path(self, path: Path) -> None:
        """Drop every cached derivative of one changed GML file."""
        key = str(path)
        self._gml_text.pop(key, None)
        self._stripped.pop(key, None)
        self._line_starts.pop(key, None)
        rel = self.rel(path)
        self._defs_cache.pop(rel, None)
        top = rel.split("/", 1)[0]
        if top == "objects":
            self._objects = None
            self._obj_yy_mtimes = {}
        if top in ("objects", "scripts"):
            self._ctors = None

    def read_gml(self, path: Path) -> str:
        key = str(path)
        mtime = _mtime_ns(path)
        cached = self._gml_text.get(key)
        if cached is not None and cached[0] == mtime and mtime is not None:
            return cached[1]
        if cached is not None:
            self._invalidate_path(path)
        try:
            text = path.read_text(encoding="utf-8-sig")
        except OSError as exc:
            raise GmkError(f"read_gml: cannot read {self.rel(path)}: {exc}") from exc
        except UnicodeDecodeError as exc:
            raise GmkError(f"read_gml: {self.rel(path)} is not valid UTF-8: {exc}") from exc
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        self._gml_text[key] = (mtime if mtime is not None else -1, text)
        return text

    def stripped_gml(self, path: Path) -> str:
        text = self.read_gml(path)  # validates mtime and invalidates stale caches
        key = str(path)
        cached = self._stripped.get(key)
        if cached is None:
            cached = strip_gml(text)
            self._stripped[key] = cached
        return cached

    def line_starts(self, path: Path) -> list[int]:
        text = self.read_gml(path)
        key = str(path)
        starts = self._line_starts.get(key)
        if starts is None:
            starts = [0]
            idx = text.find("\n")
            while idx != -1:
                starts.append(idx + 1)
                idx = text.find("\n", idx + 1)
            self._line_starts[key] = starts
        return starts

    def code_files(self) -> list[Path]:
        # Directory mtimes decide when to rescan, so added/removed .gml files
        # are picked up without rglob-ing the whole tree on every query.
        if self._code_files is not None and all(
            _mtime_ns(Path(d)) == m for d, m in self._code_dir_mtimes
        ):
            return self._code_files
        files: list[Path] = []
        dir_mtimes: list[tuple[str, int | None]] = []
        for d in CODE_DIRS:
            base = self.root / d
            if not base.is_dir():
                continue
            for dirpath, _dirnames, filenames in os.walk(base):
                dir_mtimes.append((dirpath, _mtime_ns(Path(dirpath))))
                for fn in filenames:
                    if fn.endswith(".gml"):
                        files.append(Path(dirpath) / fn)
        files.sort(key=self.rel)
        self._code_files = files
        self._code_dir_mtimes = dir_mtimes
        return files

    # -- GML definitions -------------------------------------------------------
    def script_defs(self, gml_path: Path) -> list[FunctionDef]:
        self.read_gml(gml_path)  # refreshes stale per-file caches on mtime change
        rel = self.rel(gml_path)
        cached = self._defs_cache.get(rel)
        if cached is None:
            cached = scan_function_defs(
                self.stripped_gml(gml_path), rel, self.line_starts(gml_path)
            )
            self._defs_cache[rel] = cached
        return cached

    def _ctors_stale(self) -> bool:
        for raw_path, mtime in self._script_gml_mtimes.items():
            if _mtime_ns(Path(raw_path)) != mtime:
                return True
        return False

    def all_ctors(self) -> dict[str, list[FunctionDef]]:
        if self._ctors is not None and self._ctors_stale():
            self._ctors = None
        if self._ctors is None:
            ctors: dict[str, list[FunctionDef]] = {}
            mtimes: dict[str, int | None] = {}
            for res in self.resources_of_type("script"):
                gml = res["yy_path"].with_suffix(".gml")
                if not gml.exists():
                    continue
                mtimes[str(gml)] = _mtime_ns(gml)
                for d in self.script_defs(gml):
                    if d.is_constructor:
                        ctors.setdefault(d.name, []).append(d)
            self._script_gml_mtimes = mtimes
            self._ctors = ctors
        return self._ctors

    def lookup_ctor(self, name: str) -> list[FunctionDef] | None:
        ctors = self.all_ctors()
        if name in ctors:
            return ctors[name]
        low = name.lower()
        for k, v in ctors.items():
            if k.lower() == low:
                return v
        return None

    def script_kind(self, res: dict) -> str:
        """Return ``ctor`` if the script defines a matching constructor or only constructors."""
        if res.get("type") != "script":
            return res.get("type", "")
        gml = res["yy_path"].with_suffix(".gml")
        if not gml.exists():
            return "script"
        defs = self.script_defs(gml)
        if not defs:
            return "script"
        if any(d.is_constructor and d.name == res["name"] for d in defs):
            return "ctor"
        if all(d.is_constructor for d in defs):
            return "ctor"
        return "script"

    # -- Objects ---------------------------------------------------------------
    def _parse_object_yy(self, res: dict) -> dict:
        yy_path = res["yy_path"]
        obj_dir = yy_path.parent
        yy = load_yy(yy_path)
        properties: list[dict] = []
        for p in yy.get("properties") or []:
            if isinstance(p, dict):
                properties.append(
                    {
                        "name": p.get("name") or p.get("%Name"),
                        "type": p.get("varType"),
                        "value": p.get("value"),
                    }
                )
        events: list[dict] = []
        assigned: set[str] = set()
        raw_events = yy.get("eventList") or []
        for e in raw_events:
            if not isinstance(e, dict):
                continue
            etype = int(e.get("eventType", 0) or 0)
            enum = int(e.get("eventNum", 0) or 0)
            collision_obj = _ref_name(e.get("collisionObjectId"))
            sem, known = event_semantic_name(etype, enum, collision_obj)
            stem = event_file_stem(etype, enum)
            fpath = None
            if etype == 4:
                # Collision lookup order: Collision_<obj>.gml -> Collision_<num>.gml -> sorted fallback
                if collision_obj:
                    cand = obj_dir / f"Collision_{collision_obj}.gml"
                    if cand.exists() and cand.name not in assigned:
                        fpath = cand
                if fpath is None:
                    cand = obj_dir / f"{stem}.gml"
                    if cand.exists() and cand.name not in assigned:
                        fpath = cand
                if fpath is None:
                    for cand in sorted(obj_dir.glob("Collision_*.gml")):
                        if cand.name not in assigned:
                            fpath = cand
                            break
            else:
                cand = obj_dir / f"{stem}.gml"
                if cand.exists():
                    fpath = cand
            if fpath is not None:
                assigned.add(fpath.name)
            events.append(
                {
                    "name": sem,
                    "known": known,
                    "event_type": etype,
                    "event_num": enum,
                    "stem": fpath.stem if fpath else stem,
                    "file": self.rel(fpath) if fpath else None,
                    "exists": fpath is not None,
                    "collision_object": collision_obj,
                }
            )
        yy_parent = yy.get("parent")
        folder_path = _ref_path(yy_parent)
        if folder_path and folder_path.lower().endswith(".yyp"):
            folder_path = None  # root-level asset: parent points at the .yyp itself
        return {
            "name": res["name"],
            "path": self.rel(yy_path),
            "dir": obj_dir,
            "folder": compact_folder(folder_path),
            "folder_name": _ref_name(yy_parent) if folder_path else None,
            "parent": _ref_name(yy.get("parentObjectId")),
            "sprite": _ref_name(yy.get("spriteId")),
            "sprite_mask": _ref_name(yy.get("spriteMaskId")),
            "visible": bool(yy.get("visible", True)),
            "persistent": bool(yy.get("persistent", False)),
            "solid": bool(yy.get("solid", False)),
            "properties": properties,
            "events": events,
        }

    def _load_all_objects(self) -> dict[str, dict]:
        out: dict[str, dict] = {}
        yy_mtimes: dict[str, int | None] = {}
        for res in self.resources_of_type("object"):
            yy_path = res["yy_path"]
            yy_mtimes[str(yy_path)] = _mtime_ns(yy_path)
            out[res["name"]] = self._parse_object_yy(res)
        self._obj_yy_mtimes = yy_mtimes
        return out

    def _objects_stale(self) -> bool:
        for raw_path, mtime in self._obj_yy_mtimes.items():
            if _mtime_ns(Path(raw_path)) != mtime:
                return True
        return False

    def object_meta_fast(self, name: str) -> dict:
        """Load metadata for a single object without parsing every object .yy."""
        res = self.find_resource(name, "object")
        if res is None:
            hits = self.suggest(name, "object")
            hint = f" (did you mean: {', '.join(hits)})" if hits else ""
            raise GmkError(f"object '{name}' not found{hint}")
        yy_path = res["yy_path"]
        if self._objects is not None:
            cached = self._objects.get(res["name"])
            if cached is not None and self._obj_yy_mtimes.get(str(yy_path)) == _mtime_ns(yy_path):
                return cached
        return self._parse_object_yy(res)

    def object_meta(self, name: str) -> dict:
        self.all_objects()
        meta = self._objects.get(name)
        if meta is None:
            low = name.lower()
            for k, v in self._objects.items():
                if k.lower() == low:
                    meta = v
                    break
        if meta is None:
            hits = self.suggest(name, "object")
            hint = f" (did you mean: {', '.join(hits)})" if hits else ""
            raise GmkError(f"object '{name}' not found{hint}")
        return meta

    def all_objects(self) -> dict[str, dict]:
        if self._objects is not None and self._objects_stale():
            self._objects = None
        if self._objects is None:
            self._objects = self._load_all_objects()
        return self._objects

    # -- Identifier reference scanning ----------------------------------------
    def find_references(
        self,
        name: str,
        *,
        skip_files: set[str] | None = None,
        exclude: tuple[str, ...] | list[str] = (),
        classify: Callable[[str, str, int], str] | None = None,
    ) -> list[dict]:
        """Find identifier ``name`` in stripped GML across project code dirs.

        ``classify(orig_line, stripped_line, col)`` may return a kind label.
        """
        pattern = re.compile(r"\b" + re.escape(name) + r"\b")
        skip_files = skip_files or set()
        refs: list[dict] = []
        for path in self.code_files():
            rel = self.rel(path)
            if rel in skip_files:
                continue
            top = rel.split("/", 1)[0]
            scanned_name = path.parent.name if top in ("scripts", "objects") else path.stem
            if is_excluded(rel, scanned_name, exclude):
                continue
            stripped = self.stripped_gml(path)
            if name not in stripped:
                continue
            text = self.read_gml(path)
            starts = self.line_starts(path)
            for m in pattern.finditer(stripped):
                offset = m.start()
                lineno = bisect.bisect_right(starts, offset)
                line_start = starts[lineno - 1]
                line_end = starts[lineno] - 1 if lineno < len(starts) else len(text)
                orig_line = text[line_start:line_end].strip()
                stripped_line = stripped[line_start:line_end]
                col = offset - line_start
                kind = classify(orig_line, stripped_line, col) if classify else ""
                refs.append(
                    {
                        "file": rel,
                        "line": lineno,
                        "kind": kind or "ref",
                        "code": orig_line[:200],
                    }
                )
        return refs


def locate_project(
    project_dir: str | os.PathLike | None = None,
) -> tuple[Path, Path]:
    """Return ``(project_root, yyp_path)`` from ``--project`` or the cwd upward."""
    if project_dir:
        root = Path(project_dir).expanduser().resolve()
        if not root.is_dir():
            raise GmkError(f"--project: directory not found: {root}")
        yyps = sorted(root.glob("*.yyp"))
        if not yyps:
            raise GmkError(f"--project: no *.yyp file found in {root}")
        if len(yyps) > 1:
            names = ", ".join(p.name for p in yyps)
            raise GmkError(
                f"--project: multiple *.yyp files in {root}: {names}; "
                "point --project at a single-project folder"
            )
        return root, yyps[0]

    start = Path(os.getcwd()).resolve()
    for directory in (start, *start.parents):
        yyps = sorted(directory.glob("*.yyp"))
        if len(yyps) == 1:
            return directory, yyps[0]
        if len(yyps) > 1:
            names = ", ".join(p.name for p in yyps)
            raise GmkError(
                f"discover: multiple *.yyp files in {directory}: {names}; "
                "use --project <dir> to choose one"
            )
    raise GmkError(
        f"discover: no *.yyp file found in {start} or any parent directory; "
        "run inside a GameMaker project or pass --project <dir>"
    )


def discover_project(project_dir: str | os.PathLike | None = None) -> ProjectIndex:
    """Locate the project's ``*.yyp`` from ``--project`` or the current directory."""
    root, yyp = locate_project(project_dir)
    return ProjectIndex(root, yyp)
