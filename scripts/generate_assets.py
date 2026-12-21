"""Generate all official VORTEX brand assets from the canonical uploaded logo."""
from __future__ import annotations

import struct
import sys
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QGuiApplication,
    QImage,
    QLinearGradient,
    QPainter,
    QPen,
)

ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets"
SRC_LOGO = ASSETS_DIR / "vortex_logo_original.jpg"


def key_black_background(src: QImage, low: int = 12, high: int = 52) -> QImage:
    """Smoothly convert pure-black background into alpha while preserving 100% of neon colors."""
    argb = src.convertToFormat(QImage.Format.Format_ARGB32)
    w, h = argb.width(), argb.height()
    out = QImage(w, h, QImage.Format.Format_ARGB32)
    span = float(high - low)
    for y in range(h):
        for x in range(w):
            c = argb.pixelColor(x, y)
            mx = max(c.red(), c.green(), c.blue())
            if mx <= low:
                out.setPixelColor(x, y, QColor(0, 0, 0, 0))
            elif mx >= high:
                out.setPixelColor(x, y, QColor(c.red(), c.green(), c.blue(), 255))
            else:
                alpha = int(round(((mx - low) / span) * 255.0))
                out.setPixelColor(x, y, QColor(c.red(), c.green(), c.blue(), max(0, min(255, alpha))))
    return out


def render_app_icon_tile(transparent_logo: QImage, size: int) -> QImage:
    """Render exact VORTEX emblem centered inside a sleek deep-black rounded icon tile."""
    img = QImage(size, size, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

    s = float(size)
    radius = s * 0.21
    bg = QLinearGradient(0, 0, s, s)
    bg.setColorAt(0.0, QColor("#0D0917"))
    bg.setColorAt(1.0, QColor("#050408"))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(bg)
    p.drawRoundedRect(QRectF(s * 0.02, s * 0.02, s * 0.96, s * 0.96), radius, radius)

    # Subtle electric purple inner border
    border_grad = QLinearGradient(0, 0, s, s)
    border_grad.setColorAt(0.0, QColor("#C084FC"))
    border_grad.setColorAt(1.0, QColor("#6D28D9"))
    pen = QPen(border_grad, max(1.0, s * 0.026))
    p.setOpacity(0.72)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(pen)
    p.drawRoundedRect(QRectF(s * 0.045, s * 0.045, s * 0.91, s * 0.91), radius * 0.88, radius * 0.88)
    p.setOpacity(1.0)

    pad = s * 0.06
    target_dim = int(round(s - pad * 2))
    scaled = transparent_logo.scaled(
        target_dim,
        target_dim,
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )
    dx = (size - scaled.width()) // 2
    dy = (size - scaled.height()) // 2
    p.drawImage(dx, dy, scaled)
    p.end()
    return img


def image_to_png_bytes(img: QImage) -> bytes:
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(buf.data())


def write_ico(path: Path, transparent_logo: QImage, sizes: list[int]) -> None:
    blobs = [(sz, image_to_png_bytes(render_app_icon_tile(transparent_logo, sz))) for sz in sizes]
    header = struct.pack("<HHH", 0, 1, len(blobs))
    entries = bytearray()
    data = bytearray()
    offset = 6 + 16 * len(blobs)
    for sz, blob in blobs:
        dim = 0 if sz >= 256 else sz
        entries += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(blob), offset)
        data += blob
        offset += len(blob)
    path.write_bytes(header + entries + data)


def main() -> int:
    _app = QGuiApplication.instance() or QGuiApplication(sys.argv)
    if not SRC_LOGO.exists():
        print(f"ERROR: Canonical logo missing at {SRC_LOGO}", file=sys.stderr)
        return 1

    raw = QImage(str(SRC_LOGO))
    if raw.isNull():
        print(f"ERROR: Failed to decode {SRC_LOGO}", file=sys.stderr)
        return 1

    transparent = key_black_background(raw)
    t_path = ASSETS_DIR / "vortex_logo_transparent.png"
    transparent.save(str(t_path), "PNG")

    # Pre-scaled marks for UI, splash, overlays
    for name, sz in (
        ("vortex_mark_32.png", 32),
        ("vortex_mark_64.png", 64),
        ("vortex_splash_200.png", 200),
    ):
        scaled = transparent.scaled(
            sz,
            sz,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        scaled.save(str(ASSETS_DIR / name), "PNG")

    icon_png = ASSETS_DIR / "vortex_icon.png"
    render_app_icon_tile(transparent, 256).save(str(icon_png), "PNG")

    ico_path = ASSETS_DIR / "vortex.ico"
    write_ico(ico_path, transparent, [16, 24, 32, 48, 64, 128, 256])

    print("Generated official VORTEX assets:")
    for p in (t_path, icon_png, ico_path, ASSETS_DIR / "vortex_mark_32.png", ASSETS_DIR / "vortex_mark_64.png", ASSETS_DIR / "vortex_splash_200.png"):
        print(f"  {p.name}: {p.stat().st_size} bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
