"""Display enumeration and cursor position via hyprctl (Hyprland, Wayland).

Hyprland's global layout space matches what the rest of Freefall expects:
origin at the top-left of the layout, Y down, units are logical pixels
(the "points" of DisplayGeometry). Monitor x/y are logical, width/height
are physical pixels, so logical size = pixels / scale (swapped when rotated).
"""
from __future__ import annotations

import json
import subprocess

from ..types import DisplayGeometry


def hyprctl_json(*args: str, timeout: float = 2.0):
    out = subprocess.run(["hyprctl", "-j", *args], capture_output=True, text=True, timeout=timeout, check=True)
    return json.loads(out.stdout)


def parse_monitors(monitors: list[dict]) -> list[DisplayGeometry]:
    """hyprctl monitors -j -> DisplayGeometry list, focused monitor first. Pure, unit tested."""
    out = []
    for m in monitors:
        if m.get("disabled"):
            continue
        scale = float(m.get("scale") or 1.0)
        w, h = float(m["width"]), float(m["height"])
        if int(m.get("transform", 0)) % 2 == 1:  # 90 / 270 degrees, flipped or not
            w, h = h, w
        out.append(
            DisplayGeometry(
                display_id=int(m["id"]),
                x=float(m["x"]),
                y=float(m["y"]),
                width_pt=round(w / scale, 3),
                height_pt=round(h / scale, 3),
                scale=scale,
                is_main=bool(m.get("focused")),
            )
        )
    out.sort(key=lambda d: (not d.is_main, d.x, d.y))
    return out


def list_displays() -> list[DisplayGeometry]:
    return parse_monitors(hyprctl_json("monitors"))


def cursor_position() -> tuple[float, float]:
    p = hyprctl_json("cursorpos")
    return float(p["x"]), float(p["y"])
