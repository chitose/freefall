import asyncio
import json

from freefall.act.executor import Executor
from freefall.act.quartz import DryRunBackend
from freefall.clock import SessionClock
from freefall.commands import parse_line
from freefall.companion import Companion, label_for
from freefall.types import DisplayGeometry, Frame


def test_labels():
    assert label_for(parse_line('type "hello"')) == "type “hello”"
    assert label_for(parse_line("press ctrl+l")) == "press control+l"
    assert label_for(parse_line("click 1 2 right")) == "right click"
    assert label_for(parse_line("double 1 2")) == "double click"
    assert label_for(parse_line('say "on it"')) == "on it"


def test_executor_feeds_global_points(tmp_path):
    path = tmp_path / "companion.json"
    comp = Companion(live=False, path=path)
    ex = Executor(DryRunBackend(), SessionClock())
    ex.on_target = comp.target
    d = DisplayGeometry(1, -1920.0, 0.0, 1920.0, 1080.0, 2.0)
    frame = Frame(jpeg=b"", width=1280, height=720, t=0.0, display=d)

    async def go():
        await ex.execute(parse_line('type "x"'), frame)  # no point yet: nothing written
        assert not path.exists()
        await ex.execute(parse_line("click 640 360"), frame)
        first = json.loads(path.read_text())
        await ex.execute(parse_line('type "hi"'), frame)
        return first, json.loads(path.read_text())

    first, second = asyncio.run(go())
    assert (first["x"], first["y"], first["verb"], first["state"]) == (-959.2, 540.8, "click", "act")
    assert (second["x"], second["label"]) == (-959.2, "type “hi”")  # stays at the last point
    comp.idle()
    assert json.loads(path.read_text())["state"] == "idle"
    assert oct(path.stat().st_mode & 0o777) == "0o600"
