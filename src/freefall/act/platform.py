"""Pick the live input backend and user-input monitor for this desktop."""
from __future__ import annotations

from ..platform import platform_name


def live_backend():
    name = platform_name()
    if name == "darwin":
        from .quartz import QuartzBackend

        return QuartzBackend()
    if name == "hyprland":
        from .linux import LinuxBackend

        return LinuxBackend()
    raise RuntimeError(f"--live is not supported on this desktop ({name}); use macOS or Hyprland")


def input_monitor(killswitch, on_user_input=None, on_kill=None):
    if platform_name() == "darwin":
        from .interrupt import UserInputMonitor

        return UserInputMonitor(killswitch, on_user_input=on_user_input, on_kill=on_kill)
    from .interrupt_linux import LinuxInputMonitor

    return LinuxInputMonitor(killswitch, on_user_input=on_user_input, on_kill=on_kill)
