import asyncio
import json
import sys

from freefall import desktop
from freefall.desktop import Desktop, run_argv, summarize


def test_run_argv():
    a = run_argv("open a tab", False, ["--provider", "fake:demo"])
    assert a[:4] == [sys.executable, "-m", "freefall.cli", "run"]
    assert a[-2:] == ["--text", "open a tab"] and "--live" not in a
    b = run_argv(None, True, [], voice_file="/r/x.wav")
    assert ["--voice-file", "/r/x.wav"] == b[b.index("--voice-file"):b.index("--voice-file") + 2]
    assert "--live" in b and "--yes-live" in b


def test_summarize_drops_noise():
    assert summarize("[  0.317]   gate: allow | obs=1") is None
    assert summarize("[  0.317]   would post: mouse_move(1,2)") is None
    assert summarize("1.1    say ...") is None
    assert summarize("[  0.3] cmd 1.2  click 640 360") == "cmd 1.2  click 640 360"


def test_daemon_runs_a_demo_task(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setattr(desktop, "notify", lambda *a: None)

    async def go():
        d = Desktop(["--provider", "fake:demo", "--decider", "local", "--capture-backend", "mss"])
        assert (await d.run("", False))["error"] == "empty task"
        # point the child at a fake run so the test needs no screen
        monkeypatch.setattr(desktop, "run_argv", lambda t, l, e, v=None: [
            sys.executable, "-c", "print('[ 0.1] cmd 1.1  click 1 2'); print('[ 0.2] result: done after 1 turn(s)')"])
        assert (await d.run("hi", False))["ok"]
        assert (await d.run("again", False))["error"].startswith("a task is already running")
        await d.proc.wait()
        for _ in range(50):
            if d.state != "working":
                break
            await asyncio.sleep(0.02)
        return json.loads(desktop.status_path().read_text())

    st = asyncio.run(go())
    assert st["state"] == "done" and st["task"] == "hi"
    assert st["result"] == "done after 1 turn(s)"
    assert "cmd 1.1  click 1 2" in st["lines"]
