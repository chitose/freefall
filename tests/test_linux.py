"""Linux / Hyprland platform pieces: pure parsing and command building."""
from freefall.act.mapping import Mapping
from freefall.capture.backends import excluded_boxes, grim_args
from freefall.capture.displays_hyprland import parse_monitors
from freefall.types import DisplayGeometry, Frame

MONITORS = [
    {"id": 1, "name": "DP-1", "width": 3840, "height": 2160, "x": -1920, "y": 0, "scale": 2, "transform": 0,
     "focused": False, "activeWorkspace": {"id": 25}, "specialWorkspace": {"id": 0}},
    {"id": 0, "name": "eDP-1", "width": 2880, "height": 1800, "x": 0, "y": 0, "scale": 1.5, "transform": 1,
     "focused": True, "activeWorkspace": {"id": 2}, "specialWorkspace": {"id": 0}},
    {"id": 2, "name": "HDMI-A-1", "width": 1920, "height": 1080, "x": 5000, "y": 0, "scale": 1, "disabled": True},
]


def test_parse_monitors_logical_size_rotation_and_order():
    ds = parse_monitors(MONITORS)
    assert [d.display_id for d in ds] == [0, 1]  # focused first, disabled dropped
    rot, lg = ds
    assert (rot.width_pt, rot.height_pt, rot.scale, rot.is_main) == (1200.0, 1920.0, 1.5, True)
    assert (lg.x, lg.y, lg.width_pt, lg.height_pt) == (-1920.0, 0.0, 1920.0, 1080.0)


def test_grim_args_scales_to_max_edge():
    d = DisplayGeometry(1, -1920.0, 0.0, 1920.0, 1080.0, 2.0)
    args = grim_args(d, 1280, shows_cursor=True)
    assert args[:3] == ["grim", "-t", "ppm"]
    assert args[args.index("-s") + 1] == f"{1280 / 1920:.4f}"
    assert "-c" in args
    assert args[-3:] == ["-g", "-1920,0 1920x1080", "-"]
    small = grim_args(DisplayGeometry(1, 0, 0, 800, 600, 1.0), 1280, shows_cursor=False)
    assert small[small.index("-s") + 1] == "1.0000" and "-c" not in small


def test_excluded_boxes_only_visible_matching_windows():
    d = parse_monitors(MONITORS)[1]  # DP-1 at -1920
    clients = [
        {"class": "1password", "at": [-1900, 40], "size": [800, 600], "workspace": {"id": 25}},
        {"class": "1password", "at": [10, 10], "size": [100, 100], "workspace": {"id": 2}},   # other monitor
        {"class": "firefox", "at": [-1000, 40], "size": [800, 600], "workspace": {"id": 25}},
        {"class": "1password", "at": [-1900, 40], "size": [5, 5], "workspace": {"id": 25}, "hidden": True},
    ]
    assert excluded_boxes(clients, MONITORS, d, {"1password"}) == [(20, 40, 820, 640)]


def test_mapping_negative_origin_display():
    d = DisplayGeometry(1, -1920.0, 0.0, 1920.0, 1080.0, 2.0)
    m = Mapping.for_frame(Frame(jpeg=b"", width=1280, height=720, t=0.0, display=d))
    assert m.to_global(0, 0) == (-1919.2, 0.8)
    assert m.to_shot(-960.0, 540.0) == (640, 360)


def test_doctor_fixes_linux_rows():
    from freefall.cli import doctor_fixes
    from freefall.config import load_config

    cfg = load_config(None, {"provider": "fake:demo"})
    rows = [("grim", "MISSING", "capture"), ("hyprctl", "ok", ""), ("python-evdev", "MISSING", ""),
            ("Microphone", "unknown", "--voice")]
    fixes = doctor_fixes(rows, set(), {"ollama"}, cfg)
    assert any("pacman -S grim" in f for f in fixes)
    assert any("python-evdev" in f for f in fixes)
    assert not any("System Settings" in f for f in fixes)


def test_linux_prompt_swaps_mac_shortcuts():
    from freefall.brain.prompt import system_prompt

    mac = system_prompt(platform="darwin")
    lin = system_prompt(platform="hyprland")
    assert "cmd+space opens Spotlight" in mac and "macOS" in mac
    assert "Spotlight" not in lin and "macOS" not in lin and "super+space" in lin
    assert "press ctrl+l" in lin


def test_evdev_key_table_covers_every_key():
    from evdev import ecodes

    from freefall.act.keys import KEY_CODES
    from freefall.act.linux import EVDEV_KEYS

    assert set(KEY_CODES) <= set(EVDEV_KEYS)
    for name in EVDEV_KEYS.values():
        assert hasattr(ecodes, name), name


def test_movecursor_and_wheel():
    from freefall.act.events import OSEvent
    from freefall.act.linux import movecursor_command, wheel_values

    assert movecursor_command(-959.2, 540.8) == "movecursor -959 541"
    assert movecursor_command(-959.2, 540.8, lua=True) == "hl.dsp.cursor.move({x=-959,y=541})"
    assert wheel_values(OSEvent("scroll", 0, 0, dx=2, dy=-3)) == (-3, -2)


def test_evdev_classify_and_esc_twice_kills():
    from evdev import ecodes as ec

    from freefall.act.interrupt_linux import LinuxInputMonitor, classify
    from freefall.safety.killswitch import KillSwitch

    assert classify(ec.EV_KEY, ec.KEY_ESC, 1, ec)[0] == "key_down"
    assert classify(ec.EV_KEY, ec.KEY_ESC, 0, ec) is None  # release ignored
    assert classify(ec.EV_KEY, ec.BTN_LEFT, 1, ec) == ("mouse_down", None)
    assert classify(ec.EV_REL, ec.REL_WHEEL, -1, ec) == ("scroll", None)
    ks = KillSwitch()
    mon = LinuxInputMonitor(ks)
    for t in (10.0, 10.4):
        kind, code = classify(ec.EV_KEY, ec.KEY_ESC, 1, ec)
        mon._core.handle(kind, code, tagged=False, now=t)
    assert ks.stopped
