"""Read-only query core for scripts, constructors, objects, sounds and sprites."""
from __future__ import annotations

import re

from gmk_events import normalize_event_key
from gmk_index import (
    FunctionDef,
    GmkError,
    ProjectIndex,
    compact_folder,
    discover_project,
    enclosing_call,
    is_excluded,
    load_yy,
    parse_ctor_members,
)

COMPRESSION_LABELS = {0: "Uncompressed", 3: "Compressed"}
PLAYBACK_TYPE_LABELS = {0: "frames per second", 1: "frames per game frame"}
OBJECT_CALL_KINDS = {
    "instance_create_layer",
    "instance_create_depth",
    "instance_find",
    "instance_exists",
    "instance_number",
    "instance_nearest",
    "instance_place",
    "instance_position",
    "instance_copy",
    "with",
}
_CTOR_KIND_ORDER = ("new", "is_instanceof", "inherits", "other")
_EVENT_INHERITED_RE = re.compile(r"\b(?:event_inherited|__event_inherited)\s*\(")


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def _ref_group(rel_path: str) -> str:
    top = rel_path.split("/", 1)[0]
    if top == "scripts":
        return "scripts"
    if top == "objects":
        return "objects"
    return "other"


def _leading_comments(text: str, line: int, max_lines: int = 3) -> list[str]:
    """Up to ``max_lines`` contiguous ``//`` comment lines right above ``line``."""
    lines = text.split("\n")
    out: list[str] = []
    idx = line - 2
    while idx >= 0 and len(out) < max_lines:
        s = lines[idx].strip()
        if s.startswith("///"):
            out.append(s[3:].strip())
        elif s.startswith("//"):
            out.append(s[2:].strip())
        else:
            break
        idx -= 1
    out.reverse()
    return [c for c in out if c]


def _folder(yy: dict) -> str | None:
    parent = yy.get("parent")
    if isinstance(parent, dict):
        p = parent.get("path")
        if isinstance(p, str) and not p.lower().endswith(".yyp"):
            return compact_folder(p)
    return None


def _folder_name(yy_or_ref: dict | None) -> str | None:
    if isinstance(yy_or_ref, dict):
        n = yy_or_ref.get("name")
        if isinstance(n, str):
            return n
    return None


def _ctor_members(idx: ProjectIndex, d: FunctionDef) -> list:
    path = idx.root / d.file
    return parse_ctor_members(idx.stripped_gml(path), d, idx.line_starts(path))


def _line_count(idx: ProjectIndex, rel_path: str) -> int:
    text = idx.read_gml(idx.root / rel_path)
    return len(text.rstrip("\n").split("\n")) if text else 0


def _fold_refs(refs: list[dict]) -> list[dict]:
    """Group line numbers per file: deduped, ascending, no source lines."""
    groups: dict[str, set[int]] = {}
    for r in refs:
        groups.setdefault(r["file"], set()).add(r["line"])
    return [
        {"file": f, "count": len(lines), "lines": sorted(lines)}
        for f, lines in sorted(groups.items())
    ]


def _fold_ctor_refs(refs: list[dict]) -> list[dict]:
    """Same as ``_fold_refs`` but grouped by reference kind first."""
    order = {k: i for i, k in enumerate(_CTOR_KIND_ORDER)}
    buckets: dict[tuple[str, str], set[int]] = {}
    for r in refs:
        buckets.setdefault((r["kind"], r["file"]), set()).add(r["line"])
    out: list[dict] = []
    for kind, f, lines in sorted(
        ((k, f, ls) for (k, f), ls in buckets.items()),
        key=lambda t: (order.get(t[0], len(order)), t[1]),
    ):
        out.append({"kind": kind, "file": f, "count": len(lines), "lines": sorted(lines)})
    return out


def _ref_payload(
    refs: list[dict], want_refs: bool, detail: bool, ctor: bool = False
) -> list[dict] | None:
    """Return the ``references`` field value, or None to omit the detail entirely."""
    if detail:
        return refs
    if want_refs:
        return _fold_ctor_refs(refs) if ctor else _fold_refs(refs)
    return None


def _set_refs(
    result: dict,
    refs: list[dict],
    want_refs: bool,
    detail: bool,
    ctor: bool = False,
) -> None:
    result["reference_total"] = len(refs)
    result["reference_file_total"] = len({r["file"] for r in refs})
    payload = _ref_payload(refs, want_refs, detail, ctor)
    if payload is not None:
        result["references"] = payload


# ---------------------------------------------------------------------------
# script
# ---------------------------------------------------------------------------
def query_script(
    name: str,
    project_dir=None,
    exclude=(),
    limit: int = 30,
    *,
    refs: bool = False,
    detail: bool = False,
    index: ProjectIndex | None = None,
) -> dict:
    idx = index if index is not None else discover_project(project_dir)
    res = idx.find_resource(name, "script")
    if res is None:
        hit = next((k for k in idx.all_ctors() if k.lower() == name.lower()), None)
        if hit:
            raise GmkError(
                f"script '{name}': this asset is a constructor — use: ctor {hit}"
            )
        hits = idx.suggest(name, "script")
        hint = f" (did you mean: {', '.join(hits)})" if hits else ""
        raise GmkError(f"script '{name}' not found{hint}")

    yy = load_yy(res["yy_path"])
    gml = res["yy_path"].with_suffix(".gml")
    if not gml.exists():
        raise GmkError(f"script '{res['name']}': missing GML file {idx.rel(gml)}")
    defs = idx.script_defs(gml)
    plain = [d for d in defs if not d.is_constructor]
    ctor_defs = [d for d in defs if d.is_constructor]
    same_name_ctor = any(d.name == res["name"] for d in ctor_defs)
    main_is_ctor = same_name_ctor or (bool(ctor_defs) and not plain)
    text = idx.read_gml(gml)

    ctor_hint = None
    if main_is_ctor:
        if same_name_ctor:
            ctor_hint = f"this asset is a constructor — use: ctor {res['name']}"
        elif len(ctor_defs) == 1:
            ctor_hint = f"this asset is a constructor — use: ctor {ctor_defs[0].name}"
        else:
            cands = " | ".join(d.name for d in ctor_defs)
            ctor_hint = f"this asset only defines constructors — use: ctor {cands}"

    functions = [
        {
            "name": d.name,
            "signature": d.signature,
            "line": d.line,
            "comments": _leading_comments(text, d.line),
        }
        for d in plain
    ]
    constructors = [
        {"name": d.name, "signature": d.signature, "line": d.line}
        for d in ctor_defs
    ]

    symbols = [res["name"]] + [d.name for d in plain if d.name != res["name"]]
    ref_list: list[dict] = []
    seen: set[tuple[str, int, str]] = set()
    for sym in symbols:
        for r in idx.find_references(
            sym, skip_files={idx.rel(gml)}, exclude=exclude
        ):
            key = (r["file"], r["line"], r["code"])
            if key in seen:
                continue
            seen.add(key)
            r["symbol"] = sym
            ref_list.append(r)
    ref_list.sort(key=lambda r: (r["file"], r["line"]))

    result = {
        "kind": "script",
        "name": res["name"],
        "path": idx.rel(res["yy_path"]),
        "gml": idx.rel(gml),
        "folder": _folder(yy),
        "is_constructor": main_is_ctor,
        "hint": ctor_hint,
        "functions": functions,
        "constructors": constructors,
    }
    _set_refs(result, ref_list, refs, detail)
    return result


# ---------------------------------------------------------------------------
# constructor
# ---------------------------------------------------------------------------
def query_ctor(
    name: str,
    project_dir=None,
    exclude=(),
    limit: int = 30,
    *,
    refs: bool = False,
    detail: bool = False,
    index: ProjectIndex | None = None,
) -> dict:
    idx = index if index is not None else discover_project(project_dir)
    defs = idx.lookup_ctor(name)
    if not defs:
        res = idx.find_resource(name, "script")
        if res is not None:
            gml = res["yy_path"].with_suffix(".gml")
            if gml.exists():
                sdefs = idx.script_defs(gml)
                plain = [x for x in sdefs if not x.is_constructor]
                ctors_in_file = [x for x in sdefs if x.is_constructor]
                if ctors_in_file and not plain:
                    if len(ctors_in_file) == 1:
                        defs = [ctors_in_file[0]]
                    else:
                        cands = " | ".join(x.name for x in ctors_in_file)
                        raise GmkError(
                            f"ctor '{name}': script asset '{res['name']}' defines multiple "
                            f"constructors — use: ctor {cands}"
                        )
            if not defs:
                raise GmkError(
                    f"ctor '{name}': no constructor definition; '{res['name']}' exists "
                    f"as a script — use: script {res['name']}"
                )
        else:
            hits = idx.suggest(name, "script")
            hint = f" (did you mean: {', '.join(hits)})" if hits else ""
            raise GmkError(f"ctor '{name}' not found{hint}")

    d = defs[0]
    parts = d.file.split("/")
    asset_name = parts[1] if len(parts) >= 3 and parts[0] == "scripts" else None
    ctors = idx.all_ctors()

    # lineage (self -> parent -> ...)
    lineage = [d]
    cur = d
    unresolved = None
    while cur.parent:
        pdefs = idx.lookup_ctor(cur.parent)
        if not pdefs:
            unresolved = cur.parent
            break
        nxt = pdefs[0]
        if any(x.name.lower() == nxt.name.lower() for x in lineage):
            break
        lineage.append(nxt)
        cur = nxt

    # children graph across whole project
    children_map: dict[str, set[str]] = {}
    for variants in ctors.values():
        cd = variants[0]
        if cd.parent:
            children_map.setdefault(cd.parent.lower(), set()).add(cd.name)

    def children_of(cname: str) -> list[str]:
        return sorted(children_map.get(cname.lower(), set()), key=str.lower)

    direct_children = children_of(d.name)
    descendants: list[str] = []
    queue = list(direct_children)
    visited = {d.name.lower()}
    while queue:
        cname = queue.pop(0)
        if cname.lower() in visited:
            continue
        visited.add(cname.lower())
        descendants.append(cname)
        for pdef in ctors.get(cname, []):
            queue.extend(children_of(pdef.name))
    descendants.sort(key=str.lower)

    # members
    self_members = _ctor_members(idx, d)
    member_groups: dict[str, list[dict]] = {
        "instance_field": [],
        "instance_method": [],
        "static_field": [],
        "static_method": [],
    }
    for m in self_members:
        member_groups.setdefault(m.kind, []).append({"name": m.name, "line": m.line})

    ancestor_members: dict[str, list] = {}
    for anc in lineage[1:]:
        ancestor_members[anc.name] = _ctor_members(idx, anc)

    warnings: list[str] = []
    for m in self_members:
        if not m.kind.startswith("static_"):
            continue
        for anc in lineage[1:]:
            for am in ancestor_members.get(anc.name, []):
                if am.name == m.name and am.kind.startswith("instance_"):
                    which = "field" if am.kind == "instance_field" else "method"
                    warnings.append(
                        f"potential shadow: static '{m.name}' in {d.name} "
                        f"({d.file}:{m.line}) is shadowed by instance {which} "
                        f"'{am.name}' in ancestor {anc.name} ({anc.file}:{am.line})"
                    )

    # references
    def classify(orig_line: str, stripped_line: str, col: int) -> str:
        prefix = stripped_line[:col]
        if re.search(r"\bnew\s+$", prefix):
            return "new"
        if re.search(r"\bfunction\s+$", prefix) and re.search(
            r"\bconstructor\b", stripped_line
        ):
            return "definition"
        if re.search(r":\s*$", prefix) and re.search(
            r"\bconstructor\b", stripped_line
        ):
            return "inherits"
        if enclosing_call(stripped_line, col) == "is_instanceof":
            return "is_instanceof"
        return "other"

    all_refs = idx.find_references(d.name, exclude=exclude, classify=classify)
    ref_list = [r for r in all_refs if r["kind"] != "definition"]
    ref_list.sort(key=lambda r: (r["file"], r["line"]))
    by_kind: dict[str, int] = {k: 0 for k in _CTOR_KIND_ORDER}
    for r in ref_list:
        by_kind[r["kind"]] = by_kind.get(r["kind"], 0) + 1

    result = {
        "kind": "ctor",
        "name": d.name,
        "defined": f"{d.file}:{d.line}",
        "file": d.file,
        "line": d.line,
        "signature": d.signature,
        "chain": [x.name for x in lineage],
        "unresolved_parent": unresolved,
        "direct_subclasses": direct_children,
        "all_descendants": descendants,
        "members": member_groups,
        "warnings": warnings,
        "reference_counts": by_kind,
    }
    if asset_name and asset_name != d.name:
        result["asset_name"] = asset_name
    _set_refs(result, ref_list, refs, detail, ctor=True)
    return result


# ---------------------------------------------------------------------------
# object
# ---------------------------------------------------------------------------
def query_object(
    name: str,
    project_dir=None,
    exclude=(),
    limit: int = 30,
    event: str | None = None,
    *,
    refs: bool = False,
    detail: bool = False,
    index: ProjectIndex | None = None,
) -> dict:
    idx = index if index is not None else discover_project(project_dir)
    if event is not None:
        meta = idx.object_meta_fast(name)
        wkey = normalize_event_key(event)
        match = None
        for e in meta["events"]:
            if normalize_event_key(e["name"]) == wkey or normalize_event_key(e["stem"]) == wkey:
                match = e
                break
        if match is None:
            avail = ", ".join(
                e["name"] if e["known"] else f"{e['name']} (unknown)"
                for e in meta["events"]
            ) or "(none)"
            raise GmkError(
                f"object '{meta['name']}': no event '{event}'; available: {avail}"
            )
        if not match["exists"]:
            raise GmkError(
                f"object '{meta['name']}': event {match['name']} is listed in .yy but "
                f"{match['stem']}.gml is missing"
            )
        return {
            "kind": "object",
            "name": meta["name"],
            "path": meta["path"],
            "event_detail": {
                "name": match["name"],
                "known": match["known"],
                "file": match["file"],
                "source": idx.read_gml(idx.root / match["file"]),
            },
        }

    meta = idx.object_meta(name)
    objs = idx.all_objects()

    def get_obj(obj_name: str | None) -> dict | None:
        if not obj_name:
            return None
        m = objs.get(obj_name)
        if m is not None:
            return m
        low = obj_name.lower()
        for k, v in objs.items():
            if k.lower() == low:
                return v
        return None

    # lineage
    chain = [meta["name"]]
    unresolved = None
    cur = meta
    seen = {meta["name"].lower()}
    while cur["parent"]:
        pm = get_obj(cur["parent"])
        if pm is None:
            unresolved = cur["parent"]
            break
        if pm["name"].lower() in seen:
            break
        seen.add(pm["name"].lower())
        chain.append(pm["name"])
        cur = pm

    def event_key(ev: dict) -> tuple:
        # Collision events share eventType 4; the target object distinguishes them.
        if ev["event_type"] == 4:
            cobj = ev.get("collision_object")
            if cobj:
                return ("collision", cobj.lower())
            return (4, ev["event_num"])
        return (ev["event_type"], ev["event_num"])

    ancestor_events: list[tuple[str, dict[tuple, dict]]] = []
    for aname in chain[1:]:
        am = get_obj(aname)
        if am is not None:
            ancestor_events.append(
                (am["name"], {event_key(e): e for e in am["events"]})
            )

    own_keys = {event_key(e) for e in meta["events"]}
    events_out: list[dict] = []
    for e in meta["events"]:
        item = dict(e)
        key = event_key(e)
        if e["exists"]:
            src = idx.read_gml(idx.root / e["file"])
            item["lines"] = len(src.rstrip("\n").split("\n")) if src else 0
            item["calls_event_inherited"] = bool(
                _EVENT_INHERITED_RE.search(idx.stripped_gml(idx.root / e["file"]))
            )
        else:
            item["lines"] = 0
            item["calls_event_inherited"] = False
        inherited_from = None
        for aname, aset in ancestor_events:
            if key in aset:
                inherited_from = aname
                break
        item["parent_has_same_event"] = inherited_from is not None
        item["inherited_from"] = inherited_from
        item["_key"] = key
        events_out.append(item)

    inherited_events: list[dict] = []
    seen_inherited: set[tuple] = set()
    for aname, aset in ancestor_events:
        for akey, aev in aset.items():
            if akey in own_keys or akey in seen_inherited or not aev.get("known"):
                continue
            seen_inherited.add(akey)
            inherited_events.append({"name": aev["name"], "source": aname})

    # subclasses
    children_map: dict[str, set[str]] = {}
    for v in objs.values():
        if v["parent"]:
            children_map.setdefault(v["parent"].lower(), set()).add(v["name"])
    direct = sorted(children_map.get(meta["name"].lower(), set()), key=str.lower)
    descendants: list[str] = []
    queue = list(direct)
    visited = {meta["name"].lower()}
    while queue:
        cname = queue.pop(0)
        if cname.lower() in visited:
            continue
        visited.add(cname.lower())
        descendants.append(cname)
        queue.extend(children_map.get(cname.lower(), set()))
    descendants.sort(key=str.lower)

    def classify(orig_line: str, stripped_line: str, col: int) -> str:
        prefix = stripped_line[:col]
        if re.search(r"\bwith\s+$", prefix):
            return "with"
        call = enclosing_call(stripped_line, col)
        if call in OBJECT_CALL_KINDS:
            return call
        return "other"

    ref_list = idx.find_references(meta["name"], exclude=exclude, classify=classify)
    ref_list.sort(key=lambda r: (r["file"], r["line"]))

    result = {
        "kind": "object",
        "name": meta["name"],
        "path": meta["path"],
        "folder": meta["folder"],
        "parent": meta["parent"],
        "chain": chain,
        "unresolved_parent": unresolved,
        "sprite": meta["sprite"],
        "sprite_mask": meta["sprite_mask"],
        "visible": meta["visible"],
        "persistent": meta["persistent"],
        "solid": meta["solid"],
        "properties": meta["properties"],
        "events": events_out,
        "inherited_events": inherited_events,
        "direct_subclasses": direct,
        "all_descendants": descendants,
    }
    _set_refs(result, ref_list, refs, detail)

    for e in events_out:
        e.pop("_key", None)
    return result


# ---------------------------------------------------------------------------
# sound
# ---------------------------------------------------------------------------
def query_sound(
    name: str,
    project_dir=None,
    exclude=(),
    limit: int = 30,
    *,
    refs: bool = False,
    detail: bool = False,
    index: ProjectIndex | None = None,
) -> dict:
    idx = index if index is not None else discover_project(project_dir)
    res = idx.find_resource(name, "sound")
    if res is None:
        hits = idx.suggest(name, "sound")
        hint = f" (did you mean: {', '.join(hits)})" if hits else ""
        raise GmkError(f"sound '{name}' not found{hint}")
    yy = load_yy(res["yy_path"])
    comp = yy.get("compression")

    def classify(orig_line: str, stripped_line: str, col: int) -> str:
        call = enclosing_call(stripped_line, col)
        return call or "other"

    ref_list = idx.find_references(res["name"], exclude=exclude, classify=classify)
    ref_list.sort(key=lambda r: (r["file"], r["line"]))
    result = {
        "kind": "sound",
        "name": res["name"],
        "path": idx.rel(res["yy_path"]),
        "folder": _folder(yy),
        "sound_file": yy.get("soundFile"),
        "duration": yy.get("duration"),
        "sample_rate": yy.get("sampleRate"),
        "bit_depth": yy.get("bitDepth"),
        "channel_format": yy.get("channelFormat"),
        "compression": comp,
        "compression_label": COMPRESSION_LABELS.get(comp) if isinstance(comp, int) else None,
        "compression_quality": yy.get("compressionQuality"),
        "conversion_mode": yy.get("conversionMode"),
        "volume": yy.get("volume"),
        "preload": yy.get("preload"),
        "audio_group": _folder_name(yy.get("audioGroupId")),
        "export_dir": yy.get("exportDir"),
    }
    _set_refs(result, ref_list, refs, detail)
    return result


# ---------------------------------------------------------------------------
# sprite
# ---------------------------------------------------------------------------
def query_sprite(
    name: str,
    project_dir=None,
    exclude=(),
    limit: int = 30,
    *,
    refs: bool = False,
    detail: bool = False,
    index: ProjectIndex | None = None,
) -> dict:
    idx = index if index is not None else discover_project(project_dir)
    res = idx.find_resource(name, "sprite")
    if res is None:
        hits = idx.suggest(name, "sprite")
        hint = f" (did you mean: {', '.join(hits)})" if hits else ""
        raise GmkError(f"sprite '{name}' not found{hint}")
    yy = load_yy(res["yy_path"])
    seq = yy.get("sequence") if isinstance(yy.get("sequence"), dict) else {}
    frames = yy.get("frames") if isinstance(yy.get("frames"), list) else []
    ptype = seq.get("playbackSpeedType")
    ns = yy.get("nineSlice")
    nine = None
    if isinstance(ns, dict) and ns:
        nine = {
            "enabled": bool(ns.get("enabled", False)),
            "left": ns.get("left"),
            "top": ns.get("top"),
            "right": ns.get("right"),
            "bottom": ns.get("bottom"),
        }

    def classify(orig_line: str, stripped_line: str, col: int) -> str:
        prefix = stripped_line[:col]
        if re.search(r"\bsprite_index\s*=\s*$", prefix):
            return "sprite_index"
        call = enclosing_call(stripped_line, col)
        return call or "other"

    ref_list = idx.find_references(res["name"], exclude=exclude, classify=classify)
    ref_list.sort(key=lambda r: (r["file"], r["line"]))
    default_for = sorted(
        {
            v["name"]
            for v in idx.all_objects().values()
            if v["sprite"] and v["sprite"].lower() == res["name"].lower()
        },
        key=str.lower,
    )
    result = {
        "kind": "sprite",
        "name": res["name"],
        "path": idx.rel(res["yy_path"]),
        "folder": _folder(yy),
        "width": yy.get("width"),
        "height": yy.get("height"),
        "frames": len(frames),
        "playback_speed": seq.get("playbackSpeed"),
        "playback_speed_type": ptype,
        "playback_unit": PLAYBACK_TYPE_LABELS.get(ptype) if isinstance(ptype, int) else None,
        "xorigin": seq.get("xorigin"),
        "yorigin": seq.get("yorigin"),
        "origin": yy.get("origin"),
        "bbox_mode": yy.get("bboxMode"),
        "bbox_left": yy.get("bbox_left"),
        "bbox_top": yy.get("bbox_top"),
        "bbox_right": yy.get("bbox_right"),
        "bbox_bottom": yy.get("bbox_bottom"),
        "collision_kind": yy.get("collisionKind"),
        "collision_tolerance": yy.get("collisionTolerance"),
        "texture_group": _folder_name(yy.get("textureGroupId")),
        "nine_slice": nine,
        "default_sprite_of": default_for,
    }
    _set_refs(result, ref_list, refs, detail)
    return result


# ---------------------------------------------------------------------------
# search
# ---------------------------------------------------------------------------
def search_assets(
    keyword: str,
    type_filter: str | None = None,
    project_dir=None,
    exclude=(),
    limit: int | None = None,
    *,
    index: ProjectIndex | None = None,
) -> dict:
    idx = index if index is not None else discover_project(project_dir)
    q = keyword.lower()
    cap = limit if limit is not None else 100
    results: list[dict] = []
    seen: set[tuple[str, str]] = set()

    def add(rname: str, rtype: str, path: str, line: int | None = None) -> None:
        if is_excluded(path, rname, exclude):
            return
        key = (rtype, rname)
        if key in seen:
            return
        seen.add(key)
        results.append({"name": rname, "type": rtype, "path": path, "line": line})

    for res in idx.resources:
        if q not in res["name"].lower() and q not in res["path"].lower():
            continue
        rtype = res["type"]
        if rtype == "script":
            kind = idx.script_kind(res)
            if type_filter is None or type_filter == kind:
                add(res["name"], kind, res["path"])
            continue
        if type_filter is None or type_filter == rtype:
            add(res["name"], rtype, res["path"])

    if type_filter in (None, "ctor"):
        # constructors nested in scripts whose name differs from the script asset
        for cname, defs in idx.all_ctors().items():
            if q not in cname.lower():
                continue
            d = defs[0]
            if is_excluded(d.file, cname, exclude):
                continue
            key = ("ctor", cname)
            if key in seen:
                for r in results:
                    if r["type"] == "ctor" and r["name"] == cname and r["line"] is None:
                        r["line"] = d.line
                continue
            seen.add(key)
            results.append({"name": cname, "type": "ctor", "path": d.file, "line": d.line})

    results.sort(key=lambda r: (r["type"], r["name"].lower()))
    total = len(results)
    return {
        "kind": "search",
        "keyword": keyword,
        "type": type_filter,
        "total": total,
        "results": results[:cap],
    }


# ---------------------------------------------------------------------------
# text renderers
# ---------------------------------------------------------------------------
def _render_refs(lines: list[str], refs: list[dict], limit: int, indent: str = "    ") -> None:
    shown = refs[:limit] if limit and limit > 0 else refs
    for r in shown:
        tag = f"[{_ref_group(r['file'])}]"
        extra = f" ({r['symbol']})" if r.get("symbol") else ""
        lines.append(f"{indent}{tag} {r['file']}:{r['line']}{extra}  {r['code']}")
    if len(refs) > len(shown):
        lines.append(f"{indent}... +{len(refs) - len(shown)} more (use --limit N)")


def _render_folded_refs(
    lines: list[str],
    entries: list[dict],
    limit: int,
    indent: str = "    ",
    kinds: bool = False,
) -> None:
    remaining = limit if limit and limit > 0 else None
    truncated = 0
    last_kind = None
    for entry in entries:
        line_indent = indent
        if kinds:
            if entry["kind"] != last_kind:
                last_kind = entry["kind"]
                lines.append(f"{indent}{last_kind}:")
            line_indent = indent + "  "
        nums = entry["lines"]
        if remaining is None:
            shown = nums
        else:
            shown = nums[:remaining]
            remaining -= len(shown)
        if shown:
            lines.append(
                f"{line_indent}{entry['file']}: " + ", ".join(str(n) for n in shown)
            )
        truncated += len(nums) - len(shown)
    if truncated:
        lines.append(f"{indent}... +{truncated} more line(s) (use --limit N)")


def _render_reference_block(
    lines: list[str],
    res: dict,
    limit: int,
    refs: bool,
    detail: bool,
    *,
    kinds: bool = False,
) -> None:
    """Render references as summary (default), per-file folded (--refs) or full (--detail)."""
    total = res["reference_total"]
    files = res["reference_file_total"]
    summary = (
        f"{total} {'hit' if total == 1 else 'hits'} in "
        f"{files} {'file' if files == 1 else 'files'}"
    )
    if kinds:
        counts = res.get("reference_counts", {})
        count_txt = ", ".join(f"{k}={counts.get(k, 0)}" for k in _CTOR_KIND_ORDER)
        summary += f" [{count_txt}]"
    if total == 0:
        lines.append(f"  references: {summary}" if kinds else "  references: (none)")
        return
    if not refs and not detail:
        lines.append(f"  references: {summary} (use --refs to list)")
        return
    lines.append(f"  references ({summary}):")
    payload = res.get("references") or []
    if not detail:
        _render_folded_refs(lines, payload, limit, kinds=kinds)
        return
    if not kinds:
        _render_refs(lines, payload, limit)
        return
    shown_total = 0
    for kind in _CTOR_KIND_ORDER:
        group = [r for r in payload if r["kind"] == kind]
        if not group:
            continue
        room = limit - shown_total if limit and limit > 0 else len(group)
        if room <= 0:
            lines.append(f"    ... +{len(group)} {kind} not shown (use --limit N)")
            continue
        lines.append(f"    {kind} ({len(group)}):")
        for r in group[:room]:
            lines.append(f"      [{_ref_group(r['file'])}] {r['file']}:{r['line']}  {r['code']}")
        if len(group) > room:
            lines.append(f"      ... +{len(group) - room} more (use --limit N)")
        shown_total += min(len(group), room)


def render_script(res: dict, limit: int = 30, refs: bool = False, detail: bool = False) -> str:
    lines = [f"script {res['name']}"]
    if res.get("hint"):
        lines.append(f"  [hint] {res['hint']}")
    lines.append(f"  gml:    {res['gml']}")
    lines.append(f"  asset:  {res['path']}")
    lines.append(f"  folder: {res['folder'] or '(root)'}")
    if res["constructors"]:
        lines.append(f"  constructors ({len(res['constructors'])}):")
        for c in res["constructors"]:
            lines.append(f"    - {c['signature']}   @ {res['gml']}:{c['line']}")
    if res["functions"]:
        lines.append(f"  functions ({len(res['functions'])}):")
        for fn in res["functions"]:
            lines.append(f"    - {fn['signature']}   @ {res['gml']}:{fn['line']}")
            for c in fn["comments"]:
                lines.append(f"        // {c}")
    else:
        lines.append("  functions: (none)")
    _render_reference_block(lines, res, limit, refs, detail)
    return "\n".join(lines)


def render_ctor(res: dict, limit: int = 30, refs: bool = False, detail: bool = False) -> str:
    lines = [f"ctor {res['name']}"]
    if res.get("asset_name"):
        lines.append(f"  asset:     {res['asset_name']} (differs from constructor name)")
    lines.append(f"  defined:   {res['defined']}")
    lines.append(f"  signature: {res['signature']}")
    chain = " -> ".join(res["chain"])
    if res.get("unresolved_parent"):
        chain += f" -> {res['unresolved_parent']} (not found as constructor)"
    lines.append(f"  chain:     {chain}")
    direct = res["direct_subclasses"]
    lines.append(f"  direct subclasses ({len(direct)}): {', '.join(direct) if direct else '(none)'}")
    all_desc = res["all_descendants"]
    if all_desc:
        lines.append(f"  all descendants ({len(all_desc)}): {', '.join(all_desc)}")
    mem = res["members"]
    lines.append("  members:")
    labels = (
        ("instance_field", "instance fields"),
        ("instance_method", "instance methods"),
        ("static_method", "static methods"),
        ("static_field", "static fields"),
    )
    for key, label in labels:
        names = [m["name"] for m in mem.get(key, [])]
        lines.append(f"    {label} ({len(names)}): {', '.join(names) if names else '(none)'}")
    if res["warnings"]:
        lines.append("  warnings:")
        for w in res["warnings"]:
            lines.append(f"    [WARN] {w}")
    _render_reference_block(lines, res, limit, refs, detail, kinds=True)
    return "\n".join(lines)


def render_object(res: dict, limit: int = 30, refs: bool = False, detail: bool = False) -> str:
    if res.get("event_detail"):
        ed = res["event_detail"]
        source_lines = ed["source"].split("\n")
        if source_lines and source_lines[-1] == "":
            source_lines.pop()
        lines = [
            f"object {res['name']} :: {ed['name']} ({ed['file'].split('/')[-1]})",
            f"  file:  {ed['file']}",
            f"  lines: {len(source_lines)}",
            "  " + "-" * 60,
        ]
        for i, src_line in enumerate(source_lines, 1):
            lines.append(f"  {i:4d} | {src_line}")
        return "\n".join(lines)

    lines = [f"object {res['name']}"]
    lines.append(f"  path:      {res['path']}")
    lines.append(f"  folder:    {res['folder'] or '(root)'}")
    chain = " -> ".join(res["chain"])
    if res.get("unresolved_parent"):
        chain += f" -> {res['unresolved_parent']} (not found)"
    lines.append(f"  parent:    {res['parent'] or '(none)'}   chain: {chain}")
    direct = res["direct_subclasses"]
    lines.append(f"  direct subclasses ({len(direct)}): {', '.join(direct) if direct else '(none)'}")
    all_desc = res["all_descendants"]
    if all_desc:
        lines.append(f"  all descendants ({len(all_desc)}): {', '.join(all_desc)}")
    lines.append(f"  sprite:    {res['sprite'] or '(none)'}")
    lines.append(
        f"  flags:     visible={res['visible']} persistent={res['persistent']} solid={res['solid']}"
    )
    props = res["properties"]
    if props:
        lines.append(f"  properties ({len(props)}):")
        for p in props:
            lines.append(f"    - {p['name']} = {p['value']!r}  (varType={p['type']})")
    else:
        lines.append("  properties: (none)")
    evs = res["events"]
    if evs:
        lines.append(f"  events ({len(evs)}):")
        for e in evs:
            status = "" if e["exists"] else "  [missing .gml]"
            inh = "yes" if e["calls_event_inherited"] else "no"
            same = f"yes ({e['inherited_from']})" if e["parent_has_same_event"] else "no"
            disp = e["name"] if e["known"] else f"{e['name']} (unknown)"
            lines.append(
                f"    {disp:<26} [{e['stem']}.gml]  {e['lines']:>4} lines  "
                f"event_inherited={inh}  parent_same_event={same}{status}"
            )
    else:
        lines.append("  events: (none)")
    inherited = res.get("inherited_events") or []
    if inherited:
        inh_txt = ", ".join(f"{e['name']}({e['source']})" for e in inherited)
        lines.append(f"  inherited events: {inh_txt}")
    else:
        lines.append("  inherited events: (none)")
    _render_reference_block(lines, res, limit, refs, detail)
    return "\n".join(lines)


def render_sound(res: dict, limit: int = 30, refs: bool = False, detail: bool = False) -> str:
    lines = [f"sound {res['name']}"]
    lines.append(f"  path:   {res['path']}")
    lines.append(f"  folder: {res['folder'] or '(root)'}")
    dur = res.get("duration")
    dur_txt = f"{dur:.3f} s" if isinstance(dur, (int, float)) else "(not set)"
    lines.append(f"  file:   {res['sound_file']}  duration={dur_txt}")
    lines.append(
        f"  format: sampleRate={res['sample_rate']} bitDepth={res['bit_depth']} "
        f"channelFormat={res['channel_format']}"
    )
    comp = res.get("compression")
    comp_txt = f"{comp} ({res['compression_label']})" if res.get("compression_label") else f"{comp}"
    lines.append(
        f"  encoding: compression={comp_txt} quality={res['compression_quality']} "
        f"conversionMode={res['conversion_mode']}"
    )
    playback = f"volume={res['volume']}"
    if res.get("preload"):
        playback += f" preload={res['preload']}"
    if res.get("audio_group"):
        playback += f" audioGroup={res['audio_group']}"
    if res.get("export_dir"):
        playback += f" exportDir={res['export_dir']!r}"
    lines.append(f"  playback: {playback}")
    _render_reference_block(lines, res, limit, refs, detail)
    return "\n".join(lines)


def render_sprite(res: dict, limit: int = 30, refs: bool = False, detail: bool = False) -> str:
    lines = [f"sprite {res['name']}"]
    lines.append(f"  path:      {res['path']}")
    lines.append(f"  folder:    {res['folder'] or '(root)'}")
    lines.append(f"  size:      {res['width']} x {res['height']}")
    lines.append(f"  frames:    {res['frames']}")
    unit = res.get("playback_unit")
    speed_type = res.get("playback_speed_type")
    unit_txt = f" {unit}" if unit else ""
    lines.append(
        f"  playback:  speed={res['playback_speed']}{unit_txt}  (speedType={speed_type})"
    )
    lines.append(
        f"  origin:    x={res['xorigin']}, y={res['yorigin']}  (origin enum={res['origin']})"
    )
    lines.append(
        f"  bbox:      mode={res['bbox_mode']}  left={res['bbox_left']} top={res['bbox_top']} "
        f"right={res['bbox_right']} bottom={res['bbox_bottom']}"
    )
    lines.append(
        f"  collision: kind={res['collision_kind']} tolerance={res['collision_tolerance']}"
    )
    lines.append(f"  textureGroup: {res['texture_group']}")
    nine = res.get("nine_slice")
    if nine:
        lines.append(
            f"  nineSlice: enabled={nine['enabled']} left={nine['left']} top={nine['top']} "
            f"right={nine['right']} bottom={nine['bottom']}"
        )
    else:
        lines.append("  nineSlice: (none)")
    dso = res["default_sprite_of"]
    lines.append(f"  default sprite of ({len(dso)}): {', '.join(dso) if dso else '(none)'}")
    _render_reference_block(lines, res, limit, refs, detail)
    return "\n".join(lines)


def render_search(res: dict, limit: int | None = None) -> str:
    tf = res.get("type") or "any"
    lines = [f"search '{res['keyword']}' [type={tf}]: {res['total']} match(es)"]
    for r in res["results"]:
        loc = r["path"]
        if r.get("line") is not None:
            loc = f"{loc}:{r['line']}"
        lines.append(f"  {r['type']:<7} {r['name']}  ({loc})")
    if res["total"] > len(res["results"]):
        lines.append(f"  ... +{res['total'] - len(res['results'])} more (use --limit N)")
    return "\n".join(lines)
