"""Live input on Linux (Hyprland, Wayland). Only used with --live.

- Pointer position: Hyprland's `movecursor` dispatcher over its IPC socket,
  in the same global logical space the capture uses, so no scaling guesswork.
- Buttons, keys, wheel: one virtual uinput device ("freefall-virtual-input").
  The user-input monitor ignores that device, which is how agent input is told
  apart from the user's (the Linux counterpart of OUR_TAG on macOS).
- Text: wtype (Wayland virtual keyboard), so any Unicode types correctly
  whatever the keyboard layout.

Key names map to evdev codes on a US layout. On Linux `cmd` is the super key.
"""
from __future__ import annotations

import os
import shutil
import socket
import subprocess
import time

from .events import OSEvent

VIRTUAL_DEVICE_NAME = "freefall-virtual-input"

# Freefall key name -> evdev KEY_* name.
EVDEV_KEYS: dict[str, str] = {
    **{c: f"KEY_{c.upper()}" for c in "abcdefghijklmnopqrstuvwxyz0123456789"},
    "=": "KEY_EQUAL", "-": "KEY_MINUS", "]": "KEY_RIGHTBRACE", "[": "KEY_LEFTBRACE", "'": "KEY_APOSTROPHE",
    ";": "KEY_SEMICOLON", "\\": "KEY_BACKSLASH", ",": "KEY_COMMA", "/": "KEY_SLASH", ".": "KEY_DOT",
    "`": "KEY_GRAVE",
    "return": "KEY_ENTER", "tab": "KEY_TAB", "space": "KEY_SPACE", "delete": "KEY_BACKSPACE",
    "escape": "KEY_ESC", "forwarddelete": "KEY_DELETE", "home": "KEY_HOME", "end": "KEY_END",
    "pageup": "KEY_PAGEUP", "pagedown": "KEY_PAGEDOWN", "left": "KEY_LEFT", "right": "KEY_RIGHT",
    "down": "KEY_DOWN", "up": "KEY_UP", "help": "KEY_HELP", "capslock": "KEY_CAPSLOCK",
    **{f"f{i}": f"KEY_F{i}" for i in range(1, 13)},
    "volumeup": "KEY_VOLUMEUP", "volumedown": "KEY_VOLUMEDOWN", "mute": "KEY_MUTE",
    "cmd": "KEY_LEFTMETA", "shift": "KEY_LEFTSHIFT", "option": "KEY_LEFTALT", "control": "KEY_LEFTCTRL",
    "fn": "KEY_FN", "rightcmd": "KEY_RIGHTMETA", "rightshift": "KEY_RIGHTSHIFT", "rightoption": "KEY_RIGHTALT",
    "rightcontrol": "KEY_RIGHTCTRL",
}
BUTTONS = {"left": "BTN_LEFT", "right": "BTN_RIGHT", "middle": "BTN_MIDDLE"}


def hypr_socket_path() -> str | None:
    sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
    if not sig:
        return None
    for base in (os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}") + "/hypr", "/tmp/hypr"):
        path = f"{base}/{sig}/.socket.sock"
        if os.path.exists(path):
            return path
    return None


def hypr_dispatch(command: str, sock_path: str | None = None) -> str:
    """Send one 'dispatch ...' to Hyprland. Socket first, hyprctl as fallback."""
    path = sock_path or hypr_socket_path()
    if path:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(1.0)
            s.connect(path)
            s.sendall(f"dispatch {command}".encode())
            return s.recv(256).decode(errors="replace")
    out = subprocess.run(["hyprctl", "dispatch", *command.split(" ")], capture_output=True, text=True, timeout=2)
    return out.stdout


def movecursor_command(x: float, y: float, lua: bool = False) -> str:
    """Hyprland 0.55+ with a Lua config takes hl.dsp.cursor.move; older ones the classic dispatcher."""
    if lua:
        return f"hl.dsp.cursor.move({{x={round(x)},y={round(y)}}})"
    return f"movecursor {round(x)} {round(y)}"


def wheel_values(e: OSEvent) -> tuple[int, int]:
    """(REL_WHEEL, REL_HWHEEL) for a scroll event. Pure.

    OSEvent uses CGEvent line units: dy < 0 scrolls down, dx < 0 scrolls right.
    evdev: REL_WHEEL < 0 scrolls down (same sign), REL_HWHEEL > 0 scrolls right (opposite).
    """
    return e.dy, -e.dx


class LinuxBackend:
    name = "uinput"

    def __init__(self) -> None:
        from evdev import UInput, ecodes

        missing = [t for t in ("wtype",) if not shutil.which(t)]
        if missing:
            raise RuntimeError(f"missing {', '.join(missing)} (sudo pacman -S {' '.join(missing)})")
        self.e = ecodes
        keys = {getattr(ecodes, n) for n in EVDEV_KEYS.values()} | {getattr(ecodes, n) for n in BUTTONS.values()}
        caps = {
            ecodes.EV_KEY: sorted(keys),
            ecodes.EV_REL: [ecodes.REL_X, ecodes.REL_Y, ecodes.REL_WHEEL, ecodes.REL_HWHEEL],
        }
        try:
            self.ui = UInput(caps, name=VIRTUAL_DEVICE_NAME)
        except Exception as exc:
            raise RuntimeError(f"cannot create a uinput device ({exc}); is /dev/uinput writable? "
                               "sudo usermod -aG input $USER, then log in again") from exc
        self.sock = hypr_socket_path()
        self.lua: bool | None = None  # dispatcher syntax, found on first move
        time.sleep(0.2)  # let the compositor pick up the new device

    def close(self) -> None:
        try:
            self.ui.close()
        except Exception:
            pass

    def _key(self, name: str, down: bool) -> None:
        code = getattr(self.e, EVDEV_KEYS[name])
        self.ui.write(self.e.EV_KEY, code, 1 if down else 0)
        self.ui.syn()

    def _move(self, x: float | None, y: float | None) -> None:
        if x is None or y is None:
            return
        if self.lua is not None:
            hypr_dispatch(movecursor_command(x, y, self.lua), self.sock)
            return
        for lua in (True, False):
            reply = hypr_dispatch(movecursor_command(x, y, lua), self.sock).strip()
            if reply == "ok":
                self.lua = lua
                return
        raise RuntimeError(f"Hyprland refused to move the cursor: {reply[:200]}")

    def post(self, e: OSEvent) -> None:
        E = self.e
        if e.kind == "sleep":
            time.sleep(e.ms / 1000.0)
            return
        if e.kind in {"mouse_move", "mouse_drag"}:
            self._move(e.x, e.y)
            return
        if e.kind in {"mouse_down", "mouse_up"}:
            self._move(e.x, e.y)
            self.ui.write(E.EV_KEY, getattr(E, BUTTONS[e.button]), 1 if e.kind == "mouse_down" else 0)
            self.ui.syn()
            return
        if e.kind in {"key_down", "key_up"}:
            self._key(e.key, e.kind == "key_down")
            return
        if e.kind == "unicode":
            out = subprocess.run(["wtype", "--", e.text or ""], capture_output=True, text=True, timeout=10)
            if out.returncode != 0:
                raise RuntimeError(f"wtype failed: {out.stderr.strip()[:200]}")
            return
        if e.kind == "scroll":
            self._move(e.x, e.y)
            wheel, hwheel = wheel_values(e)
            if wheel:
                self.ui.write(E.EV_REL, E.REL_WHEEL, wheel)
            if hwheel:
                self.ui.write(E.EV_REL, E.REL_HWHEEL, hwheel)
            self.ui.syn()
            return
        raise ValueError(f"unknown event kind {e.kind}")
