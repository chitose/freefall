"""Display enumeration and cursor position, per platform.

macOS uses Quartz (displays_darwin); Hyprland uses hyprctl (displays_hyprland).
Both report the same space: top-left origin, Y down, logical points.
"""
from __future__ import annotations

from ..platform import platform_name
from ..types import DisplayGeometry


def _impl():
    name = platform_name()
    if name == "darwin":
        from . import displays_darwin as impl
    elif name == "hyprland":
        from . import displays_hyprland as impl
    else:
        raise RuntimeError(
            f"no display backend for this desktop ({name}); Freefall supports macOS and Hyprland on Linux"
        )
    return impl


def list_displays() -> list[DisplayGeometry]:
    return _impl().list_displays()


def cursor_position() -> tuple[float, float]:
    return _impl().cursor_position()


def display_at(x: float, y: float, displays: list[DisplayGeometry] | None = None) -> DisplayGeometry | None:
    for d in displays or list_displays():
        if d.x <= x < d.x + d.width_pt and d.y <= y < d.y + d.height_pt:
            return d
    return None


def pick_display(index: int = 0) -> DisplayGeometry:
    """index 0 = display under the cursor; 1..N = sorted list (main first)."""
    displays = list_displays()
    if not displays:
        raise RuntimeError("no active display: the screen is asleep or locked, wake it and retry")
    if index > 0:
        return displays[min(index, len(displays)) - 1]
    x, y = cursor_position()
    return display_at(x, y, displays) or displays[0]
