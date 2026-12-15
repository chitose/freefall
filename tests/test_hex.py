import asyncio
import json
import os
import stat

from freefall import desktop
from freefall.desktop import Desktop


def fake_hex(tmp_path, transcript="open a new tab", stop_code=0):
    """A stand-in hex CLI that logs its calls."""
    log = tmp_path / "hex.log"
    script = tmp_path / "bin" / "hex"
    script.parent.mkdir()
    script.write_text(f"""#!/bin/sh
echo "$*" >> {log}
case "$*" in
  "dictation stop --print") printf '%s\\n' '{transcript}'; exit {stop_code} ;;
esac
exit 0
""")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return script.parent, log


def test_ptt_through_hex_runs_the_transcript(tmp_path, monkeypatch):
    bindir, log = fake_hex(tmp_path)
    monkeypatch.setenv("PATH", f"{bindir}:{os.environ['PATH']}")
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setattr(desktop, "notify", lambda *a: None)
    ran = {}

    async def go():
        d = Desktop([], stt="hex")

        async def fake_run(text, live, voice_file=None):
            ran.update(text=text, live=live)
            return {"ok": True}

        d.run = fake_run
        assert (await d.ptt_start())["ok"]
        assert json.loads(desktop.status_path().read_text())["state"] == "listening"
        return await d.ptt_stop(live=False)

    assert asyncio.run(go()) == {"ok": True}
    assert ran == {"text": "open a new tab", "live": False}
    assert log.read_text().splitlines() == ["dictation start", "dictation stop --print"]


def test_hex_no_speech_is_ignored(tmp_path, monkeypatch):
    bindir, _ = fake_hex(tmp_path, transcript="", stop_code=4)
    monkeypatch.setenv("PATH", f"{bindir}:{os.environ['PATH']}")
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))

    async def go():
        d = Desktop([], stt="hex")
        await d.ptt_start()
        return await d.ptt_stop(live=False), d.state

    out, state = asyncio.run(go())
    assert out["ignored"] == "no speech" and state == "idle"
