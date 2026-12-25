# gmk_cli — Generic GMS2 Resource Query Tool

[English](README.md) | [简体中文](README.zh-CN.md)

A read-only, zero-dependency (pure Python 3.10+ stdlib) GameMaker Studio 2 / GameMaker 2026 project resource query tool. It provides both a CLI (`gmk_cli.py`) and an MCP stdio server (`gmk_mcp.py`). It never writes to any project files and contains no project-specific hardcoding — drop it into any GMS2 project and use it directly.

## Files

| File | Responsibility |
|---|---|
| `gmk_events.py` | GMS2 event descriptors (`eventType` / `eventNum`) → semantic names and event GML filename stems |
| `gmk_index.py` | Project discovery (searches upward for a unique `*.yyp`), `.yy` loading, GML comment/string stripping (including GML 2026 template strings `$"..."` / `$'...'`), function/constructor scanning, reference lookup |
| `gmk_query.py` | Queries for 5 resource kinds + keyword search, with text and JSON renderers |
| `gmk_cli.py` | CLI entry point, with `compile` / `run` / `manual` pass-through to native `gm-cli` |
| `gmk_mcp.py` | MCP server (JSON-RPC 2.0, line-delimited stdio) |
| `LICENSE` | Apache-2.0 |

## CLI Usage

Run from a project directory (or any subdirectory) to automatically locate the unique `*.yyp` upward, or pass `--project <dir>` explicitly.

If you copied this folder into a project subdirectory such as `tools/gmk_cli/`, replace `gmk_cli.py` below with `tools/gmk_cli/gmk_cli.py`.

```bash
# Script: function signatures, leading comments, reference counts across scripts / objects
python gmk_cli.py script MyScript

# Constructor: definition, signature, inheritance chain, subclasses, members, new / is_instanceof / inherits reference counts
python gmk_cli.py ctor MyBase

# Object: parent chain, subclasses, sprite, properties, events (semantic name / line count / event_inherited / parent same event), inherited events, reference counts
python gmk_cli.py object obj_example

# Fold reference line numbers per file; add --detail to expand full source lines
python gmk_cli.py object obj_example --refs
python gmk_cli.py object obj_example --refs --detail --limit 10

# Print an event's .gml source (accepts semantic name or filename stem)
python gmk_cli.py object obj_example --event Create
python gmk_cli.py object obj_example --event UserEvent0

# Sound / Sprite
python gmk_cli.py sound BGM_Example
python gmk_cli.py sprite spr_example

# Keyword search (millisecond-level, capped at 100 results by default)
python gmk_cli.py search player --type object
python gmk_cli.py search turn
```

### Three-Tier Reference Output

| Mode | Output |
|---|---|
| Default | Summary counts only: `references: 53 hits in 5 files (use --refs to list)`; `ctor` appends `[new=.., is_instanceof=.., inherits=.., other=..]` |
| `--refs` | Line numbers folded per file (deduplicated, ascending), e.g. `scripts/Foo/Foo.gml: 12, 40, 88`; `ctor` groups by kind first |
| `--refs --detail` | Full matching code lines, bounded by `--limit` (`--detail` implies `--refs`) |

With `--json`: default output contains only `reference_total` / `reference_file_total` (`ctor` also includes `reference_counts`); when `--refs` is set, `references` contains folded entries (`file` / `count` / `lines`, plus `kind` for `ctor`); when `--detail` is set, `references` contains full hit entries including `code`.

### Common Options

| Option | Description |
|---|---|
| `--project <dir>` | Specify the project directory (default: search upward from cwd for a unique `*.yyp`) |
| `--exclude <pat>` | Skip matching paths/resource names in reference scans (repeatable; accepts substring, prefix, or regex) |
| `--limit <n>` | Max items shown (default 100 for `search`, 30 for others); reports how many items were omitted |
| `--refs` | List reference line numbers folded per file (default: summary counts only) |
| `--detail` | Expand full reference code lines (implies `--refs`, capped by `--limit`) |
| `--json` | Emit structured JSON output |

`search --type` accepts `script` / `ctor` / `object` / `sound` / `sprite` (omit to search all, including constructors whose name differs from their script asset name).
When a script asset name differs from its sole internal constructor name, both `ctor <assetName>` and `ctor <ctorName>` resolve, and the output includes `asset: <assetName> (differs from constructor name)`.
On query errors (missing asset, asset is a constructor instead of a script, etc.), `error: ...` is printed to `stderr` with exit code `1`, and close matches include a `did you mean` hint.

### `gm-cli` Pass-Through

`compile` / `run` / `manual` are forwarded directly to the local `gm-cli` (checks `PATH` first, then falls back to `%APPDATA%\npm\gm-cli.cmd` / `.ps1` / `.bat` / `.exe` on Windows), passing arguments and exit code through unchanged:

```bash
python gmk_cli.py compile
python gmk_cli.py manual read surface_reset_target
```

## Event Naming Conventions

- `Step` (3): `0` → `Step`, `1` → `StepBegin`, `2` → `StepEnd`; files `Step_0.gml` / `Step_1.gml` / `Step_2.gml`
- `Create` (0) → `Create_0.gml`, `Destroy` (1) → `Destroy_0.gml`, `CleanUp` (12) → `CleanUp_0.gml`
- `Alarm` (2) → `Alarm0`, `Alarm1`, …; files `Alarm_0.gml`, …
- `Draw` (8): `0` → `Draw`, `64` → `DrawGUI`, `72` → `DrawBegin`, `73` → `DrawEnd`, `74` → `DrawGUIBegin`, `75` → `DrawGUIEnd`, `76` → `PreDraw`, `77` → `PostDraw`
- `Other` (7): `0` → `OutsideRoom`, `2` → `GameStart`, `3` → `GameEnd`, `4` → `RoomStart`, `5` → `RoomEnd`, `7` → `AnimationEnd`, `10..25` → `UserEvent0..15`, `62` → `AsyncHTTP`, `76` → `BroadcastMessage`
- `Collision` (4): uses `collisionObjectId` from `.yy` to emit `Collision_<targetObjectName>` (file resolution order: `Collision_<obj>.gml` → `Collision_<num>.gml` → sorted unassigned `Collision_*.gml`); falls back to `EventType4_{N} (unknown)` when no target name is available
- Unmapped event numbers fall back by category without guessing semantics: `Create_{N}`, `Destroy_{N}`, `CleanUp_{N}`, `Alarm_{N}`, `Step_{N}`, `Draw_{N}`, `Other_{N}`, or `EventType{eventType}_{N}`, displayed with ` (unknown)`

`object` output also includes an `inherited events` line listing deterministic event names defined on ancestor objects that are not overridden by the current object, along with their nearest source ancestor (e.g. `Step(obj_enemy), Draw(obj_enemy)`). The `folder` field strips the `folders/` prefix and `.yy` suffix. `sound` text output omits empty/default optional fields (`exportDir`, `preload=False`, empty `audioGroup`) while showing key fields such as `file`, `duration`, `sampleRate`, `bitDepth`, `channelFormat`, `compression`, `quality`, `conversionMode`, and `volume`.

## MCP Integration

Add to `.mcp.json` (project root or user-level), adjusting the path to `gmk_mcp.py` as needed:

```json
{
  "mcpServers": {
    "gmk-mcp": {
      "command": "python",
      "args": ["tools/gmk_cli/gmk_mcp.py"],
      "env": { "PYTHONUTF8": "1" }
    }
  }
}
```

Exposes 6 read-only tools: `gmk_search`, `gmk_script_info`, `gmk_ctor_info`, `gmk_object_info` (optional `event`), `gmk_sound_info`, and `gmk_sprite_info`. Common parameters: `project_dir`, `exclude` (string array), `limit`, `refs` (boolean, folded line numbers), `detail` (boolean, full code lines), `format` (`text` / `json`). Tool errors are returned as text with `isError: true`.

The server caches `ProjectIndex` per project root: every call checks the `.yyp` file's `(mtime_ns, size)` signature and rebuilds on change; individual `.gml` / `.yy` edits invalidate lazily by `st_mtime_ns`, and newly added or removed `.gml` files are re-enumerated on each reference scan. Repeat queries against the same project run in milliseconds.

## License

Apache-2.0 — see [LICENSE](LICENSE).
