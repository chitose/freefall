"""On-screen companion feed for Linux: where the agent is about to act.

Each input command the executor is about to run is written, already mapped to
global logical coordinates, to $XDG_RUNTIME_DIR/freefall/companion.json. The
Omarchy overlay plugin (linux/omarchy/freefall.companion) watches the file and
flies a marker there. Owner-only file, atomic replace, no network.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from .commands import Command

MAX_LABEL = 80


def label_for(cmd: Command) -> str:
    """Short text for the marker. Pure, unit tested."""
    a = cmd.args
    v = cmd.verb
    if v == "type":
        text = a.get("text", "").replace("\n", " ⏎ ")
        return f"type “{text[:MAX_LABEL]}”" + ("…" if len(text) > MAX_LABEL else "")
    if v == "press":
        names = {"control": "ctrl", "option": "alt", "cmd": "super"}
        return "press " + "+".join(names.get(k, k) for k in a.get("keys", []))
    if v == "click":
        n = a.get("count", 1)
        button = a.get("button", "left")
        return ("right click" if button == "right" else "click") + (f" ×{n}" if n > 1 else "")
    if v == "double":
        return "double click"
    if v == "say":
        text = a.get("text", "")
        return text[:MAX_LABEL] + ("…" if len(text) > MAX_LABEL else "")
    if v in ("hold", "release"):
        return f"{v} {a.get('key', '')}".strip()
    return v


class Companion:
    def __init__(self, live: bool, path: Path | None = None):
        if path is None:
            from .desktop import runtime_dir

            path = runtime_dir() / "companion.json"
        self.path = path
        self.live = live
        self.seq = 0
        self.x: float | None = None
        self.y: float | None = None

    def _write(self, state: str, verb: str = "", label: str = "") -> None:
        self.seq += 1
        data = {"seq": self.seq, "t": time.time(), "state": state, "live": self.live,
                "x": self.x, "y": self.y, "verb": verb, "label": label[: MAX_LABEL + 20]}
        tmp = self.path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(data, f)
        os.replace(tmp, self.path)

    def target(self, cmd: Command, x: float | None, y: float | None) -> None:
        if x is not None and y is not None:
            self.x, self.y = round(x, 1), round(y, 1)
        if self.x is None:
            return  # nothing to point at yet (a key press before any pointer command)
        try:
            self._write("act", cmd.verb, label_for(cmd))
        except OSError:
            pass

    def idle(self) -> None:
        try:
            self._write("idle")
        except OSError:
            pass
