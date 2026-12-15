"""API keys in the login keyring on Linux (libsecret, via secret-tool).

The Linux counterpart of the macOS app's Keychain: keys live in the user's
unlocked login keyring (GNOME Keyring / KWallet's Secret Service), never in a
file Freefall writes. Values are passed on stdin, never on a command line.
"""
from __future__ import annotations

import functools
import shutil
import subprocess
import sys

SERVICE = "freefall"


def available() -> bool:
    return sys.platform.startswith("linux") and shutil.which("secret-tool") is not None


def _attrs(vendor: str) -> list[str]:
    return ["service", SERVICE, "vendor", vendor]


@functools.lru_cache(maxsize=32)
def keyring_get(vendor: str) -> str | None:
    if not available():
        return None
    try:
        out = subprocess.run(["secret-tool", "lookup", *_attrs(vendor)], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return None
    value = out.stdout.strip() if out.returncode == 0 else ""
    return value or None


def keyring_set(vendor: str, value: str) -> None:
    if not available():
        raise RuntimeError("secret-tool is missing (sudo pacman -S libsecret gnome-keyring)")
    out = subprocess.run(["secret-tool", "store", "--label", f"Freefall {vendor} API key", *_attrs(vendor)],
                         input=value, capture_output=True, text=True, timeout=30)
    if out.returncode != 0:
        raise RuntimeError(f"secret-tool store failed: {out.stderr.strip()[:200]}")
    keyring_get.cache_clear()


def keyring_delete(vendor: str) -> bool:
    if not available():
        return False
    out = subprocess.run(["secret-tool", "clear", *_attrs(vendor)], capture_output=True, text=True, timeout=10)
    keyring_get.cache_clear()
    return out.returncode == 0
