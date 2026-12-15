"""Which desktop this process runs on. One place to branch on it."""
from __future__ import annotations

import os
import sys


def platform_name() -> str:
    """'darwin', 'hyprland' (Linux, Hyprland Wayland session), 'linux' or 'other'."""
    if sys.platform == "darwin":
        return "darwin"
    if sys.platform.startswith("linux"):
        if os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
            return "hyprland"
        return "linux"
    return "other"


def is_darwin() -> bool:
    return platform_name() == "darwin"
