---
name: gmk-cli
description: Use when inspecting a GameMaker (GMS2 / GameMaker 2026) project — searching assets, reading script/constructor signatures, inheritance chains, subclasses, object semantic events (Create/StepBegin/Step/StepEnd/DrawGUI/UserEvent0), inherited events, event_inherited() checks, sounds, sprites, or references — via gmk-mcp or tools/gmk_cli/gmk_cli.py instead of reading raw .yy / .yyp files.
---

# gmk-cli / gmk-mcp (GameMaker Read-Only Asset Query)

**Golden rule:** Never read full `.yyp` or `.yy` JSON files just to inspect structure, inheritance, or references. Query with `gmk-mcp` (preferred, cached `< 0.15s`) or `python tools/gmk_cli/gmk_cli.py` first.

## When to Use

- Finding an asset by keyword or type (`script` / `ctor` / `object` / `sound` / `sprite`)
- Inspecting a **script** (plain functions) vs a **constructor** (`ctor`: inheritance chain, subclasses, instance vs `static` members, shadow warnings)
- Inspecting an **object** (parent chain, descendants, sprite, properties, deterministic event names, `event_inherited()`, `parent_same_event`, `inherited events`)
- Reading one object event's source by semantic name (no guessing `Step_1` / `Other_10`)
- Inspecting **sound** or **sprite** metadata (duration, sample rate, size, frames, origin, bbox, default sprite owners)
- Tracing who calls, instantiates, or references an asset

## MCP Tools (preferred)

| Tool | Purpose | Key args |
|---|---|---|
| `gmk_search` | Keyword search over `.yyp` resources | `keyword`, `type?` |
| `gmk_script_info` | Plain function script metadata & refs | `name`, `refs?`, `detail?`, `limit?` |
| `gmk_ctor_info` | Constructor chain, subclasses, members, refs | `name`, `refs?`, `detail?`, `limit?` |
| `gmk_object_info` | Object hierarchy, events, inherited events, refs, or event source | `name`, `event?`, `refs?`, `detail?`, `limit?` |
| `gmk_sound_info` | Sound duration, format, compression, refs | `name`, `refs?`, `detail?`, `limit?` |
| `gmk_sprite_info` | Sprite size, frames, speed, origin, bbox, owners, refs | `name`, `refs?`, `detail?`, `limit?` |

Common optional args: `project_dir`, `exclude` (array of patterns), `limit`, `refs` (`false` default), `detail` (`false` default), `format` (`"text"` | `"json"`).

## CLI Equivalent

```bash
python tools/gmk_cli/gmk_cli.py search <keyword> [--type script|ctor|object|sound|sprite]
python tools/gmk_cli/gmk_cli.py script <name> [--refs] [--detail] [--limit N]
python tools/gmk_cli/gmk_cli.py ctor <name> [--refs] [--detail] [--limit N]
python tools/gmk_cli/gmk_cli.py object <name> [--event <SemanticName>] [--refs] [--detail] [--limit N]
python tools/gmk_cli/gmk_cli.py sound <name> [--refs] [--detail]
python tools/gmk_cli/gmk_cli.py sprite <name> [--refs] [--detail]

# Pass-through to local gm-cli
python tools/gmk_cli/gmk_cli.py compile
python tools/gmk_cli/gmk_cli.py run
python tools/gmk_cli/gmk_cli.py manual read <query>
```

## Token-Saving Workflow (3-tier References)

1. **Default (no `--refs` / `refs=false`)**: summary + counts only (cheapest, always start here).
2. **`--refs` / `refs=true`**: line numbers folded per file (`scripts/Foo/Foo.gml: 12, 40, 88`); `ctor` groups by `new` / `is_instanceof` / `inherits` / `other`.
3. **`--refs --detail` / `detail=true`**: full source lines (bounded by `--limit`).

## Deterministic Object Event Names

Use semantic names instead of numeric suffixes:
- `Create`, `Destroy`, `CleanUp`, `Alarm0..N`
- `Step` (0), `StepBegin` (1), `StepEnd` (2)
- `Draw` (0), `DrawGUI` (64), `DrawBegin` (72), `DrawEnd` (73), `DrawGUIBegin` (74), `DrawGUIEnd` (75), `PreDraw` (76), `PostDraw` (77)
- `OutsideRoom` (0), `GameStart` (2), `GameEnd` (3), `RoomStart` (4), `RoomEnd` (5), `AnimationEnd` (7), `UserEvent0..15` (10..25), `AsyncHTTP` (62), `BroadcastMessage` (76)
- `Collision_<objName>` (type 4, when `collisionObjectId` is set)
- Anything unverified appears as `Other_{N} (unknown)` — never guess it.

## Guardrails

- This tool is **read-only**. Do not expect it to create, rename, or delete assets.
- `script` and `ctor` are strictly separated: if `script` says "this asset is a constructor", switch to `ctor` (and vice versa).
- Always check `inherited events`, `event_inherited=yes/no`, and `parent_same_event` before editing an object event.
