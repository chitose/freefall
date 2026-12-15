"""Text to speech for the agent's `say` lines (OpenAI /audio/speech API).

  openai:<model>[:<voice>]            e.g. openai:gpt-4o-mini-tts:alloy
  audio-compatible:<model>[:<voice>]  any OpenAI-compatible speech server (base_urls."audio-compatible")

Speech is fetched and played on a background thread, one line after another,
so it never holds up the agent. Playback: pw-play (PipeWire), else paplay, else
afplay on macOS. A failing server only logs; it never stops a task.
"""
from __future__ import annotations

import queue
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

import httpx

from ..config import Config, split_spec

DEFAULT_VOICE = "alloy"
MAX_CHARS = 600


def parse_tts(spec: str) -> tuple[str, str, str]:
    """"audio-compatible:kokoro:af_heart" -> (vendor, model, voice). Pure."""
    vendor, rest = split_spec(spec)
    model, _, voice = rest.partition(":")
    if not vendor or not model:
        raise ValueError(f"tts spec {spec!r} needs vendor:model[:voice]")
    return vendor, model, voice or DEFAULT_VOICE


def auth_headers(key: str | None) -> dict[str, str]:
    """Speech servers differ: OpenAI-style ones read Bearer, gateways in front of
    self-hosted ones (Kokoro-FastAPI behind nginx, ...) often read x-api-key. Send both."""
    return {"authorization": f"Bearer {key}", "x-api-key": key} if key else {}


def player() -> list[str] | None:
    for tool in ("pw-play", "paplay", "afplay"):
        if shutil.which(tool):
            return [tool]
    return None


class Speaker:
    def __init__(self, spec: str, config: Config, log=print):
        self.vendor, self.model, self.voice = parse_tts(spec)
        if self.vendor not in {"openai", "openai-compatible", "audio-compatible"}:
            raise ValueError(f"unknown TTS vendor {self.vendor!r}")
        self.base_url = config.base_url(self.vendor)
        self.key = config.api_key(self.vendor)
        if self.vendor == "openai" and not self.key:
            raise ValueError("tts openai:... needs OPENAI_API_KEY")
        self.play = player()
        if self.play is None:
            raise ValueError("no audio player (pw-play, paplay or afplay)")
        self.log = log
        self.q: queue.Queue[str | None] = queue.Queue()
        self.thread = threading.Thread(target=self._run, name="freefall-tts", daemon=True)
        self.thread.start()

    def request(self, text: str) -> dict:
        """The /audio/speech request body. Pure, unit tested."""
        return {"model": self.model, "voice": self.voice, "input": text[:MAX_CHARS], "response_format": "wav"}

    def say(self, text: str) -> None:
        text = (text or "").strip()
        if text:
            self.q.put(text)

    def close(self, wait_s: float = 15.0) -> None:
        """Finish what is queued (bounded), then stop."""
        self.q.put(None)
        self.thread.join(timeout=wait_s)

    def _run(self) -> None:
        headers = auth_headers(self.key)
        with httpx.Client(timeout=30.0) as http:
            while (text := self.q.get()) is not None:
                try:
                    resp = http.post(f"{self.base_url}/audio/speech", headers=headers, json=self.request(text))
                    if resp.status_code >= 400:
                        self.log(f"tts: HTTP {resp.status_code}: {resp.text[:160]}")
                        continue
                    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
                        f.write(resp.content)
                    try:
                        subprocess.run([*self.play, f.name], timeout=60,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    finally:
                        Path(f.name).unlink(missing_ok=True)
                except Exception as exc:  # speech is a nicety: never break the task
                    self.log(f"tts: {type(exc).__name__}: {str(exc)[:160]}")
