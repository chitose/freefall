"""Push to talk through Hex, Omarchy's local dictation engine (stt = "hex").

Hex records and transcribes on this machine (no server, no key). Freefall
only drives its CLI: `hex dictation start`, then `hex dictation stop --print`,
which prints the transcript instead of pasting it. Exit codes follow Omarchy's
own adapter (omarchy-dictation-hex): 3 = Hex not running, 4 = no speech heard.
"""
from __future__ import annotations

import asyncio
import shutil

NOT_RUNNING = 3
NO_SPEECH = 4


class HexError(RuntimeError):
    pass


def available() -> bool:
    return shutil.which("hex") is not None


async def _hex(*args: str, timeout: float = 60.0) -> tuple[int, str, str]:
    proc = await asyncio.create_subprocess_exec(
        "hex", *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        stdin=asyncio.subprocess.DEVNULL,
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        raise HexError(f"hex {' '.join(args)} timed out") from None
    return proc.returncode or 0, out.decode(errors="replace"), err.decode(errors="replace")


async def start() -> None:
    if not available():
        raise HexError("Hex is not installed (Omarchy: Setup > Defaults > Dictation > Hex)")
    code, _, err = await _hex("dictation", "start")
    if code == NOT_RUNNING:  # start the Hex service, then try once more
        await _hex("start", timeout=30)
        code, _, err = await _hex("dictation", "start")
    if code != 0:
        raise HexError(f"hex dictation start failed ({code}): {err.strip()[:200]}")


async def stop() -> str:
    """The transcript, or "" when nothing was heard."""
    code, out, err = await _hex("dictation", "stop", "--print")
    if code in (NOT_RUNNING, NO_SPEECH):
        return ""
    if code != 0:
        raise HexError(f"hex dictation stop failed ({code}): {err.strip()[:200]}")
    return out.strip()
