"""Desktop daemon for Linux: one owner-only socket the bar, hotkeys and scripts drive.

    freefall desktop [--provider ...]     start it (Hyprland exec-once, or by hand)
    freefall ctl run "open a new tab" [--live]
    freefall ctl ptt-start | ptt-stop [--live]
    freefall ctl stop | status

Each task runs as its own `freefall run` child, so the agent loop, safety gate,
Esc-twice stop and telemetry are exactly the terminal ones. Push to talk records
with pw-record while held, then hands the WAV to `freefall run --voice-file`.
State goes to $XDG_RUNTIME_DIR/freefall/status.json for the bar to watch.
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import signal
import sys
import tempfile
import time
from collections import deque
from pathlib import Path

MAX_LINES = 12
MAX_TEXT = 2000


def runtime_dir() -> Path:
    base = os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir()
    d = Path(base) / "freefall"
    d.mkdir(mode=0o700, parents=True, exist_ok=True)
    return d


def socket_path() -> Path:
    return runtime_dir() / "desktop.sock"


def status_path() -> Path:
    return runtime_dir() / "status.json"


def run_argv(text: str | None, live: bool, extra: list[str], voice_file: str | None = None) -> list[str]:
    """The `freefall run` child for one task. Pure, unit tested."""
    argv = [sys.executable, "-m", "freefall.cli", "run", "--quiet", *extra]
    if voice_file:
        argv += ["--voice-file", voice_file]
    else:
        argv += ["--text", text or ""]
    if live:
        argv += ["--live", "--yes-live"]
    return argv


def summarize(line: str) -> str | None:
    """A child output line worth showing in the bar, trimmed, or None. Pure."""
    s = line.strip()
    if not s:
        return None
    if s.startswith("[") and "]" in s:
        s = s.split("]", 1)[1].strip()
    if s.startswith(("gate:", "would post:", "step_done", "#", "-----", "Per-action clocks", "log:")) or s[:1].isdigit():
        return None
    return s[:200]


class Desktop:
    def __init__(self, extra: list[str], stt: str = ""):
        self.extra = extra
        self.stt = stt  # "hex": push to talk through Omarchy's Hex; else record and pass a WAV to freefall run
        self.hex_recording = False
        self.state = "idle"  # idle | listening | working | done | error
        self.live = False
        self.task = ""
        self.lines: deque[str] = deque(maxlen=MAX_LINES)
        self.proc: asyncio.subprocess.Process | None = None
        self.rec: asyncio.subprocess.Process | None = None
        self.wav: str | None = None
        self.result = ""
        self.started = 0.0

    # ------------------------------------------------------------- status
    def snapshot(self) -> dict:
        return {"state": self.state, "live": self.live, "task": self.task, "lines": list(self.lines),
                "result": self.result, "started": self.started, "pid": os.getpid()}

    def publish(self) -> None:
        p = status_path()
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.snapshot()))
        os.replace(tmp, p)

    def note(self, line: str) -> None:
        self.lines.append(line)
        self.publish()

    @property
    def busy(self) -> bool:
        return self.proc is not None and self.proc.returncode is None

    # -------------------------------------------------------------- tasks
    async def run(self, text: str | None, live: bool, voice_file: str | None = None) -> dict:
        if self.busy:
            return {"error": "a task is already running; stop it first"}
        text = (text or "").strip()[:MAX_TEXT]
        if not text and not voice_file:
            return {"error": "empty task"}
        self.live, self.task = live, text or "(voice)"
        self.lines.clear()
        self.result, self.state, self.started = "", "working", time.time()
        self.publish()
        self.proc = await asyncio.create_subprocess_exec(
            *run_argv(text, live, self.extra, voice_file),
            stdin=asyncio.subprocess.DEVNULL,  # risky-step confirmations read stdin: no tty means "no"
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
            start_new_session=True,
        )
        asyncio.create_task(self._pump(self.proc, voice_file))
        return {"ok": True}

    async def _pump(self, proc, voice_file) -> None:
        assert proc.stdout is not None
        async for raw in proc.stdout:
            line = raw.decode(errors="replace")
            if "task:" in line and self.task == "(voice)":
                self.task = line.split("task:", 1)[1].strip()[:MAX_TEXT]
            if "result:" in line:
                self.result = line.split("result:", 1)[1].strip()[:300]
            s = summarize(line)
            if s:
                self.note(s)
        code = await proc.wait()
        if voice_file:
            Path(voice_file).unlink(missing_ok=True)
        if self.proc is proc:
            self.state = "done" if code == 0 else ("idle" if code in (-signal.SIGINT, 130) else "error")
            self.publish()
            notify("Freefall", self.result or (f"stopped ({code})" if code else "done"))

    async def stop(self) -> dict:
        stopped = False
        for proc in (self.proc, self.rec):
            if proc is not None and proc.returncode is None:
                proc.send_signal(signal.SIGINT)  # releases held keys and buttons on the way out
                try:
                    await asyncio.wait_for(proc.wait(), 3)
                except asyncio.TimeoutError:
                    proc.kill()
                stopped = True
        self.rec = None
        if self.hex_recording:
            from .audio import hex as hexstt

            self.hex_recording = False
            try:
                await hexstt.stop()  # discard the transcript
            except Exception:
                pass
            stopped = True
        self.state = "idle"
        self.publish()
        return {"ok": True, "stopped": stopped}

    # ------------------------------------------------------- push to talk
    async def ptt_start(self) -> dict:
        if self.busy:
            return {"error": "a task is already running; stop it first"}
        if self.stt == "hex":
            from .audio import hex as hexstt

            if not self.hex_recording:
                await hexstt.start()
                self.hex_recording = True
                self.state, self.task = "listening", ""
                self.lines.clear()
                self.publish()
            return {"ok": True}
        if self.rec is not None:
            return {"ok": True}
        if not shutil.which("pw-record"):
            return {"error": "pw-record is missing (pacman -S pipewire)"}
        fd, self.wav = tempfile.mkstemp(prefix="ptt-", suffix=".wav", dir=runtime_dir())
        os.close(fd)
        self.rec = await asyncio.create_subprocess_exec(
            "pw-record", "--rate", "16000", "--channels", "1", "--format", "s16", self.wav,
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
        )
        self.state, self.task = "listening", ""
        self.lines.clear()
        self.publish()
        return {"ok": True}

    async def ptt_stop(self, live: bool) -> dict:
        if self.stt == "hex":
            from .audio import hex as hexstt

            if not self.hex_recording:
                return {"error": "not recording"}
            self.hex_recording = False
            text = await hexstt.stop()
            if not text:
                self.state = "idle"
                self.publish()
                return {"ok": True, "ignored": "no speech"}
            return await self.run(text, live)
        rec, wav, self.rec = self.rec, self.wav, None
        if rec is None or wav is None:
            return {"error": "not recording"}
        rec.send_signal(signal.SIGINT)
        await rec.wait()
        if Path(wav).stat().st_size < 16000:  # under ~0.5 s of audio: a stray tap
            Path(wav).unlink(missing_ok=True)
            self.state = "idle"
            self.publish()
            return {"ok": True, "ignored": "too short"}
        return await self.run(None, live, voice_file=wav)

    # ------------------------------------------------------------- socket
    async def handle(self, reader, writer) -> None:
        try:
            raw = await asyncio.wait_for(reader.readline(), 5)
            req = json.loads(raw or b"{}")
            op = req.get("op")
            live = req.get("live") is True
            if op == "status":
                out = self.snapshot()
            elif op == "run":
                out = await self.run(req.get("text"), live)
            elif op == "stop":
                out = await self.stop()
            elif op == "ptt-start":
                out = await self.ptt_start()
            elif op == "ptt-stop":
                out = await self.ptt_stop(live)
            elif op == "ptt-toggle":
                recording = self.rec is not None or self.hex_recording
                out = await (self.ptt_stop(live) if recording else self.ptt_start())
            else:
                out = {"error": f"unknown op {op!r}"}
        except Exception as exc:
            out = {"error": f"{type(exc).__name__}: {exc}"}
        writer.write(json.dumps(out).encode() + b"\n")
        await writer.drain()
        writer.close()

    async def serve(self) -> None:
        path = socket_path()
        path.unlink(missing_ok=True)
        old = os.umask(0o177)  # owner-only socket
        try:
            server = await asyncio.start_unix_server(self.handle, path=str(path))
        finally:
            os.umask(old)
        self.publish()
        print(f"freefall desktop listening on {path}", flush=True)
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, stop.set)
        async with server:
            await stop.wait()
        await self.stop()
        path.unlink(missing_ok=True)
        status_path().unlink(missing_ok=True)


def notify(title: str, body: str) -> None:
    tool = shutil.which("omarchy-notification-send") or shutil.which("notify-send")
    if tool:
        import subprocess

        subprocess.Popen([tool, title, body[:200]], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def call(op: str, **args) -> dict:
    import socket

    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(10)
        s.connect(str(socket_path()))
        s.sendall(json.dumps({"op": op, **args}).encode() + b"\n")
        buf = b""
        while not buf.endswith(b"\n"):
            chunk = s.recv(65536)
            if not chunk:
                break
            buf += chunk
    return json.loads(buf or b"{}")
