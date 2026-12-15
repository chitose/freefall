"""Screen grab backends. Each returns a PIL image already at the target size.

- ScreenCaptureKit (macOS 14+): SCScreenshotManager with an SCContentFilter
  that can exclude apps by bundle id. The GPU scales to the target size, so a
  5K display costs about the same as a 1280 px one.
- grim (Hyprland / wlroots Wayland): grim -g on the display's logical box,
  PPM to stdout. Excluded apps (by Hyprland window class) are blacked out.
- mss: portable fallback (CGWindowListCreateImage on macOS, X11 on Linux).
  Scales on CPU. Does not work on Wayland.
"""
from __future__ import annotations

import shutil
import subprocess
import threading
import time
from io import BytesIO

from PIL import Image

from ..types import DisplayGeometry
from .gate import downscale, fit_size


class CaptureError(RuntimeError):
    pass


def _cgimage_to_pil(cgimage) -> Image.Image:
    import Quartz as Q

    w = Q.CGImageGetWidth(cgimage)
    h = Q.CGImageGetHeight(cgimage)
    bpr = Q.CGImageGetBytesPerRow(cgimage)
    data = Q.CGDataProviderCopyData(Q.CGImageGetDataProvider(cgimage))
    img = Image.frombuffer("RGBA", (w, h), bytes(data), "raw", "BGRA", bpr, 1)
    return img.convert("RGB")


def _wait(fn, timeout: float = 5.0):
    """Call an ObjC API that takes a completion handler; block for its result."""
    done = threading.Event()
    box: dict = {}

    def handler(*args):
        box["args"] = args
        done.set()

    fn(handler)
    if not done.wait(timeout):
        raise CaptureError("ScreenCaptureKit timed out")
    return box["args"]


class SCKBackend:
    name = "screencapturekit"

    def __init__(self, exclude_bundle_ids: list[str] | None = None, shows_cursor: bool = True):
        import ScreenCaptureKit  # noqa: F401  (import check)

        self.exclude = set(exclude_bundle_ids or [])
        self.shows_cursor = shows_cursor
        self._filter = None
        self._filter_display: int | None = None
        self._filter_at = 0.0

    def _content(self):
        import ScreenCaptureKit as SCK

        content, error = _wait(
            lambda h: SCK.SCShareableContent.getShareableContentExcludingDesktopWindows_onScreenWindowsOnly_completionHandler_(
                False, True, h
            )
        )
        if content is None:
            raise CaptureError(f"no shareable content (Screen Recording permission?): {error}")
        return content

    def _get_filter(self, display: DisplayGeometry):
        import ScreenCaptureKit as SCK

        now = time.monotonic()
        if self._filter is not None and self._filter_display == display.display_id and now - self._filter_at < 5.0:
            return self._filter
        content = self._content()
        sc_display = next((d for d in content.displays() if int(d.displayID()) == display.display_id), None)
        if sc_display is None:
            raise CaptureError(f"display {display.display_id} not shareable")
        apps = [a for a in content.applications() if a.bundleIdentifier() in self.exclude]
        self._filter = SCK.SCContentFilter.alloc().initWithDisplay_excludingApplications_exceptingWindows_(
            sc_display, apps, []
        )
        self._filter_display = display.display_id
        self._filter_at = now
        return self._filter

    def grab(self, display: DisplayGeometry, max_edge: int) -> Image.Image:
        import ScreenCaptureKit as SCK

        filt = self._get_filter(display)
        w, h = fit_size(int(display.width_pt * display.scale), int(display.height_pt * display.scale), max_edge)
        cfg = SCK.SCStreamConfiguration.alloc().init()
        cfg.setWidth_(w)
        cfg.setHeight_(h)
        cfg.setShowsCursor_(self.shows_cursor)
        cfg.setScalesToFit_(True)
        image, error = _wait(
            lambda hnd: SCK.SCScreenshotManager.captureImageWithFilter_configuration_completionHandler_(filt, cfg, hnd)
        )
        if image is None:
            raise CaptureError(f"capture failed: {error}")
        return _cgimage_to_pil(image)


class MSSBackend:
    name = "mss"

    def __init__(self) -> None:
        import mss

        self._mss = mss.mss()

    def grab(self, display: DisplayGeometry, max_edge: int) -> Image.Image:
        region = {
            "left": int(display.x),
            "top": int(display.y),
            "width": int(display.width_pt),
            "height": int(display.height_pt),
        }
        shot = self._mss.grab(region)
        img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
        return downscale(img, max_edge)


def grim_args(display: DisplayGeometry, max_edge: int, shows_cursor: bool) -> list[str]:
    """grim command for one display, scaled so the long edge is about max_edge. Pure, unit tested."""
    long_pt = max(display.width_pt, display.height_pt) or 1.0
    scale = min(display.scale, max_edge / long_pt)
    args = ["grim", "-t", "ppm", "-s", f"{scale:.4f}"]
    if shows_cursor:
        args.append("-c")
    geom = f"{display.x:g},{display.y:g} {display.width_pt:g}x{display.height_pt:g}"
    return [*args, "-g", geom, "-"]


def excluded_boxes(clients: list[dict], monitors: list[dict], display: DisplayGeometry,
                   exclude: set[str]) -> list[tuple[float, float, float, float]]:
    """Display-local logical boxes (x0, y0, x1, y1) of visible windows whose class is excluded. Pure."""
    mon = next((m for m in monitors if int(m.get("id", -1)) == display.display_id), None)
    if mon is None:
        return []
    visible = {(mon.get("activeWorkspace") or {}).get("id"), (mon.get("specialWorkspace") or {}).get("id")}
    visible.discard(None)
    visible.discard(0)
    boxes = []
    for c in clients:
        if c.get("hidden") or not c.get("mapped", True):
            continue
        if c.get("class") not in exclude and c.get("initialClass") not in exclude:
            continue
        if (c.get("workspace") or {}).get("id") not in visible:
            continue
        (x, y), (w, h) = c["at"], c["size"]
        boxes.append((x - display.x, y - display.y, x - display.x + w, y - display.y + h))
    return boxes


class GrimBackend:
    name = "grim"

    def __init__(self, exclude_classes: list[str] | None = None, shows_cursor: bool = True):
        if not shutil.which("grim"):
            raise CaptureError("grim is not installed (pacman -S grim)")
        self.exclude = set(exclude_classes or [])
        self.shows_cursor = shows_cursor

    def _mask(self, img: Image.Image, display: DisplayGeometry) -> Image.Image:
        from PIL import ImageDraw

        from .displays_hyprland import hyprctl_json

        boxes = excluded_boxes(hyprctl_json("clients"), hyprctl_json("monitors"), display, self.exclude)
        if not boxes:
            return img
        fx, fy = img.width / display.width_pt, img.height / display.height_pt
        draw = ImageDraw.Draw(img)
        for x0, y0, x1, y1 in boxes:
            draw.rectangle((x0 * fx, y0 * fy, x1 * fx, y1 * fy), fill=(0, 0, 0))
        return img

    def grab(self, display: DisplayGeometry, max_edge: int) -> Image.Image:
        try:
            out = subprocess.run(grim_args(display, max_edge, self.shows_cursor), capture_output=True, timeout=5)
        except subprocess.TimeoutExpired as exc:
            raise CaptureError("grim timed out") from exc
        if out.returncode != 0:
            raise CaptureError(f"grim failed: {out.stderr.decode(errors='replace').strip()[:200]}")
        img = Image.open(BytesIO(out.stdout)).convert("RGB")
        if self.exclude:
            img = self._mask(img, display)
        return downscale(img, max_edge)


def make_backend(prefer: str = "auto", exclude_bundle_ids: list[str] | None = None):
    """exclude_bundle_ids: macOS bundle ids, or Hyprland window classes on Linux."""
    from ..platform import platform_name

    errors = []
    plat = platform_name()
    if prefer == "grim" or (prefer == "auto" and plat == "hyprland"):
        try:
            return GrimBackend(exclude_bundle_ids)
        except Exception as exc:
            errors.append(f"grim: {exc}")
        if prefer == "grim":
            raise CaptureError("; ".join(errors))
    if prefer in ("sck", "screencapturekit") or (prefer == "auto" and plat == "darwin"):
        try:
            return SCKBackend(exclude_bundle_ids)
        except Exception as exc:  # pyobjc missing or macOS < 14
            errors.append(f"sck: {exc}")
    if prefer == "mss" or (prefer == "auto" and plat not in ("hyprland",)):
        try:
            return MSSBackend()
        except Exception as exc:
            errors.append(f"mss: {exc}")
    raise CaptureError("; ".join(errors) or f"unknown capture backend {prefer}")
