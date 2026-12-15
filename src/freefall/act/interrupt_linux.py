"""Real user input interrupts the agent, Esc x2 kills: evdev version (Linux).

Reads the physical keyboards and pointers under /dev/input (needs the input
group) without grabbing them, so nothing is blocked or changed. Freefall's own
uinput device is skipped by name, so agent input never counts as the user's.
"""
from __future__ import annotations

import selectors
import threading
import time
from typing import Callable

from ..safety.killswitch import KillSwitch
from .interrupt import ESC_KEYCODE
from .linux import VIRTUAL_DEVICE_NAME

MOVE_THROTTLE_S = 0.05


def classify(etype: int, code: int, value: int, ec) -> tuple[str, int | None] | None:
    """One evdev event -> (kind, mac-style keycode for Esc) or None. Pure, unit tested."""
    if etype == ec.EV_KEY and value == 1:
        if code in (ec.BTN_LEFT, ec.BTN_RIGHT, ec.BTN_MIDDLE):
            return "mouse_down", None
        return "key_down", ESC_KEYCODE if code == ec.KEY_ESC else code + 0x1000
    if etype == ec.EV_REL:
        if code in (ec.REL_WHEEL, ec.REL_HWHEEL):
            return "scroll", None
        if code in (ec.REL_X, ec.REL_Y):
            return "mouse_move", None
    if etype == ec.EV_ABS and code in (ec.ABS_X, ec.ABS_Y):
        return "mouse_move", None
    return None


class LinuxInputMonitor:
    def __init__(
        self,
        killswitch: KillSwitch,
        on_user_input: Callable[[str], None] | None = None,
        on_kill: Callable[[], None] | None = None,
    ):
        from .interrupt import UserInputMonitor

        # Reuse the platform-neutral bookkeeping (Esc x2, idle time, callbacks).
        self._core = UserInputMonitor(killswitch, on_user_input, on_kill)
        self.error: str | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_move = 0.0
        self.devices: list = []

    @property
    def user_events(self) -> int:
        return self._core.user_events

    def idle_for(self) -> float:
        return self._core.idle_for()

    def _open(self):
        import evdev

        ec = evdev.ecodes
        out = []
        for path in evdev.list_devices():
            try:
                dev = evdev.InputDevice(path)
            except OSError:
                continue
            if dev.name == VIRTUAL_DEVICE_NAME:
                dev.close()
                continue
            caps = dev.capabilities()
            keys = set(caps.get(ec.EV_KEY, []))
            if ec.KEY_ESC in keys or ec.BTN_LEFT in keys or ec.REL_X in caps.get(ec.EV_REL, []):
                out.append(dev)
            else:
                dev.close()
        return out

    def _run(self) -> None:
        import evdev

        ec = evdev.ecodes
        sel = selectors.DefaultSelector()
        for dev in self.devices:
            sel.register(dev, selectors.EVENT_READ)
        while not self._stop.is_set():
            for key, _ in sel.select(timeout=0.2):
                dev = key.fileobj
                try:
                    events = list(dev.read())
                except OSError:  # unplugged
                    sel.unregister(dev)
                    continue
                for ev in events:
                    hit = classify(ev.type, ev.code, ev.value, ec)
                    if hit is None:
                        continue
                    kind, keycode = hit
                    now = time.monotonic()
                    if kind == "mouse_move":
                        if now - self._last_move < MOVE_THROTTLE_S:
                            continue
                        self._last_move = now
                    try:
                        self._core.handle(kind, keycode, tagged=False, now=now)
                    except Exception:
                        pass
        for dev in self.devices:
            try:
                dev.close()
            except Exception:
                pass

    def start(self) -> "LinuxInputMonitor":
        try:
            self.devices = self._open()
        except Exception as exc:
            self.error = f"evdev unavailable: {exc}"
            return self
        if not self.devices:
            self.error = "no readable keyboard or mouse in /dev/input (sudo usermod -aG input $USER, log in again)"
            return self
        self._thread = threading.Thread(target=self._run, name="freefall-evdev", daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=1.0)
            self._thread = None
