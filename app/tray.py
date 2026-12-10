"""시스템 트레이 아이콘 (Windows)."""

from __future__ import annotations

import webbrowser

from .paths import resource
from .util import LOG


def _icon_image():
    from PIL import Image, ImageDraw

    path = resource("assets", "wony.ico")
    try:
        return Image.open(path)
    except Exception:  # noqa: BLE001
        pass
    size = 64
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle([2, 2, size - 2, size - 2], radius=14, fill=(37, 99, 235, 255))
    draw.line([(14, 20), (24, 46), (32, 28), (40, 46), (50, 20)], fill=(255, 255, 255, 255), width=5, joint="curve")
    return image


def run_tray(engine, url: str, on_quit, holder: dict | None = None) -> bool:
    """트레이를 띄우고 블로킹한다. 실패하면 False."""
    try:
        import pystray
    except Exception as exc:  # noqa: BLE001
        LOG.warning("pystray unavailable: %s", exc)
        return False

    def open_dashboard(icon=None, item=None):
        webbrowser.open(url)

    def quit_app(icon, item):
        try:
            icon.stop()
        finally:
            on_quit()

    try:
        menu = pystray.Menu(
            pystray.MenuItem("대시보드 열기", open_dashboard, default=True),
            pystray.MenuItem("프로그램 종료", quit_app),
        )
        icon = pystray.Icon("WonyAutoRunner", _icon_image(), "WonyAutoRunner · 웹 자동화", menu)
        if holder is not None:
            holder["icon"] = icon
        icon.run()
        return True
    except Exception as exc:  # noqa: BLE001
        LOG.warning("tray failed: %s", exc)
        return False
