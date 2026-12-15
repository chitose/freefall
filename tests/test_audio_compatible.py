import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from freefall.audio import tts as tts_mod
from freefall.audio.stt import make_stt
from freefall.audio.tts import Speaker, parse_tts
from freefall.config import load_config


def test_parse_tts():
    assert parse_tts("audio-compatible:kokoro:af_heart") == ("audio-compatible", "kokoro", "af_heart")
    assert parse_tts("openai:gpt-4o-mini-tts") == ("openai", "gpt-4o-mini-tts", "alloy")
    with pytest.raises(ValueError):
        parse_tts("audio-compatible")


class _Server:
    """Tiny OpenAI-audio-API stand-in: records requests, answers speech and transcriptions."""

    def __init__(self):
        self.requests = []
        outer = self

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers["content-length"]))
                outer.requests.append((self.path, dict(self.headers), body))
                if self.path.endswith("/audio/speech"):
                    data, ctype = b"RIFF....WAVE", "audio/wav"
                else:
                    data, ctype = json.dumps({"text": "open a new tab"}).encode(), "application/json"
                self.send_response(200)
                self.send_header("content-type", ctype)
                self.send_header("content-length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass

        self.httpd = HTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.httpd.server_port}/v1"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()


@pytest.fixture
def server(monkeypatch):
    s = _Server()
    monkeypatch.setenv("FREEFALL_AUDIO_COMPATIBLE_BASE_URL", s.url)
    monkeypatch.delenv("AUDIO_COMPATIBLE_API_KEY", raising=False)
    yield s
    s.httpd.shutdown()


def test_speaker_posts_and_plays_without_a_key(server, monkeypatch):
    played = []
    monkeypatch.setattr(tts_mod, "player", lambda: ["true"])
    real_run = tts_mod.subprocess.run
    monkeypatch.setattr(tts_mod.subprocess, "run", lambda argv, **kw: played.append(argv) or real_run(argv, **kw))
    sp = Speaker("audio-compatible:kokoro:af_heart", load_config(None, {}), log=lambda m: played.append(m))
    sp.say("Opening a new tab")
    sp.close()
    path, headers, body = server.requests[0]
    assert path == "/v1/audio/speech"
    assert "authorization" not in {k.lower() for k in headers}
    assert json.loads(body) == {"model": "kokoro", "voice": "af_heart", "input": "Opening a new tab",
                                "response_format": "wav"}
    assert played and played[0][0] == "true"


def test_stt_audio_compatible_keyless(server):
    stt = make_stt("audio-compatible:whisper-large-v3", load_config(None, {}))
    text = asyncio.run(stt.transcribe(b"\x00\x00" * 1600, 16000))
    assert text == "open a new tab"
    assert server.requests[0][0] == "/v1/audio/transcriptions"


def test_auth_headers_send_bearer_and_x_api_key():
    from freefall.audio.tts import auth_headers

    assert auth_headers("k") == {"authorization": "Bearer k", "x-api-key": "k"}
    assert auth_headers(None) == {}
