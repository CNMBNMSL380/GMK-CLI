"""GameMaker 2026 object event descriptor <-> deterministic semantic name mapping.

Only mappings verified against real GameMaker 2026 project files are listed.
Anything else falls back to a readable stem such as ``Other_60`` with
``known=False`` so callers never have to guess numeric event suffixes.
"""
from __future__ import annotations

import re

STEP_EVENTS = {0: "Step", 1: "StepBegin", 2: "StepEnd"}

DRAW_EVENTS = {
    0: "Draw",
    64: "DrawGUI",
    72: "DrawBegin",
    73: "DrawEnd",
    74: "DrawGUIBegin",
    75: "DrawGUIEnd",
    76: "PreDraw",
    77: "PostDraw",
}

OTHER_EVENTS = {
    0: "OutsideRoom",
    2: "GameStart",
    3: "GameEnd",
    4: "RoomStart",
    5: "RoomEnd",
    7: "AnimationEnd",
    62: "AsyncHTTP",
    76: "BroadcastMessage",
}

# The full Async 60..75 table is intentionally not guessed: only AsyncHTTP (62)
# has local evidence. Everything else falls back to Other_{N} (unknown).


def event_semantic_name(
    event_type: int, event_num: int, collision_object: str | None = None
) -> tuple[str, bool]:
    """Return ``(semantic_name, known)`` for an object event descriptor.

    ``collision_object`` is the target object name from ``collisionObjectId``;
    it is only consumed for ``event_type == 4`` (Collision).
    """
    if event_type == 4:
        # Collision files use an arbitrary grid suffix; the target object name
        # is the only stable semantic identity.
        if collision_object:
            return (f"Collision_{collision_object}", True)
        return (f"EventType4_{event_num}", False)
    if event_type == 0:
        return ("Create", True) if event_num == 0 else (f"Create_{event_num}", False)
    if event_type == 1:
        return ("Destroy", True) if event_num == 0 else (f"Destroy_{event_num}", False)
    if event_type == 12:
        return ("CleanUp", True) if event_num == 0 else (f"CleanUp_{event_num}", False)
    if event_type == 2:
        return (f"Alarm{event_num}", True) if event_num >= 0 else (f"Alarm_{event_num}", False)
    if event_type == 3:
        name = STEP_EVENTS.get(event_num)
        return (name, True) if name else (f"Step_{event_num}", False)
    if event_type == 8:
        name = DRAW_EVENTS.get(event_num)
        return (name, True) if name else (f"Draw_{event_num}", False)
    if event_type == 7:
        if 10 <= event_num <= 25:
            return (f"UserEvent{event_num - 10}", True)
        name = OTHER_EVENTS.get(event_num)
        return (name, True) if name else (f"Other_{event_num}", False)
    return (f"EventType{event_type}_{event_num}", False)


def event_file_stem(event_type: int, event_num: int) -> str:
    """Return the canonical GMS2 event GML filename stem (without ``.gml``)."""
    if event_type == 0:
        return f"Create_{event_num}"
    if event_type == 1:
        return f"Destroy_{event_num}"
    if event_type == 12:
        return f"CleanUp_{event_num}"
    if event_type == 2:
        return f"Alarm_{event_num}"
    if event_type == 3:
        return f"Step_{event_num}"
    if event_type == 8:
        return f"Draw_{event_num}"
    if event_type == 7:
        return f"Other_{event_num}"
    if event_type == 4:
        return f"Collision_{event_num}"
    return f"Event_{event_type}_{event_num}"


def normalize_event_key(name: str) -> str:
    """Lowercase and drop separators so ``Step_1`` / ``step1`` compare equal."""
    return re.sub(r"[^a-z0-9]", "", name.lower())
