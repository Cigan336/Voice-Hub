from __future__ import annotations

import os
from pathlib import Path
import sys
from xml.sax.saxutils import escape

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "desktop"))

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontDatabase,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import QApplication

from app.ui.overlay import OverlayPill


BADGES = [
    ("windows.svg", "Desktop", "Windows", "#1E293B", "#0284C7", "#FFFFFF", "Desktop: Windows"),
    ("docker.svg", "Server", "Linux / Docker", "#1E293B", "#059669", "#FFFFFF", "Server: Linux / Docker"),
    ("stt.svg", "STT", "GigaAM-Dev + tinyasr", "#1E293B", "#6D28D9", "#FFFFFF", "STT: GigaAM-Dev + tinyasr"),
    ("license.svg", "License", "MIT", "#1E293B", "#D97706", "#FFFFFF", "License: MIT"),
]


def _render_badge_svg(
    label: str,
    value: str,
    left_bg: str,
    right_bg: str,
    right_fg: str,
    aria_label: str,
) -> str:
    left_w = max(52, int(round(len(label) * 7.0 + 20)))
    right_w = max(48, int(round(len(value) * 6.8 + 22)))
    total_w = left_w + right_w
    height = 28

    lx = left_w / 2.0
    rx = left_w + right_w / 2.0
    esc_label = escape(label)
    esc_value = escape(value)
    esc_aria = escape(aria_label)

    return "\n".join(
        [
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{total_w}" height="{height}" '
            f'viewBox="0 0 {total_w} {height}" role="img" aria-label="{esc_aria}">',
            f'  <title>{esc_aria}</title>',
            '  <defs>',
            f'    <clipPath id="r"><rect width="{total_w}" height="{height}" rx="7"/></clipPath>',
            '  </defs>',
            '  <g clip-path="url(#r)">',
            f'    <rect width="{left_w}" height="{height}" fill="{left_bg}"/>',
            f'    <rect x="{left_w}" width="{right_w}" height="{height}" fill="{right_bg}"/>',
            '  </g>',
            f'  <rect x="0.5" y="0.5" width="{total_w - 1}" height="{height - 1}" rx="6.5" '
            'fill="none" stroke="rgba(255,255,255,0.14)"/>',
            f'  <text x="{lx:.1f}" y="18.0" text-anchor="middle" fill="#E2E8F0" '
            'font-family="Segoe UI,DejaVu Sans,sans-serif" font-size="11.5" font-weight="600">'
            f'{esc_label}</text>',
            f'  <text x="{rx:.1f}" y="18.0" text-anchor="middle" fill="{right_fg}" '
            'font-family="Segoe UI,DejaVu Sans,sans-serif" font-size="11.5" font-weight="700">'
            f'{esc_value}</text>',
            '</svg>',
            "",
        ]
    )


def generate_badges(out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    for filename, label, value, left_bg, right_bg, right_fg, aria in BADGES:
        (out_dir / filename).write_text(
            _render_badge_svg(label, value, left_bg, right_bg, right_fg, aria),
            encoding="utf-8",
        )


def _load_windows_fonts() -> tuple[str, str]:
    """Load TTF fonts explicitly so Qt offscreen renders crisp Latin + Cyrillic text."""
    ui_family = "Segoe UI"
    mono_family = "Consolas"
    win_fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"

    for fname in ("segoeui.ttf", "segoeuib.ttf", "arial.ttf"):
        p = win_fonts / fname
        if p.exists():
            fid = QFontDatabase.addApplicationFont(str(p))
            fams = QFontDatabase.applicationFontFamilies(fid)
            if fams:
                ui_family = fams[0]
                if fname.startswith("segoeui"):
                    break

    for fname in ("consola.ttf", "consolab.ttf", "cour.ttf"):
        p = win_fonts / fname
        if p.exists():
            fid = QFontDatabase.addApplicationFont(str(p))
            fams = QFontDatabase.applicationFontFamilies(fid)
            if fams:
                mono_family = fams[0]
                break

    return ui_family, mono_family


def _make_pill_pixmap(mode: str, text: str, width: int, ui_family: str) -> QPixmap:
    pill = OverlayPill()
    pill_font = QFont(ui_family, 10)
    pill_font.setWeight(QFont.Medium)
    pill._label.setFont(pill_font)
    pill.setWindowOpacity(1.0)
    if mode == "recording":
        pill.show_recording()
        pill.set_level(0.78)
        for _ in range(18):
            pill._waves.tick()
    elif mode == "finalizing":
        pill.show_recording()
        pill.show_finalizing()
        for _ in range(12):
            pill._waves.tick()
    pill.set_partial(text)
    pill._anim_timer.stop()
    pill._fade_anim.stop()
    pill.resize(width, 54)
    pix = pill.grab()
    pill.close()
    pill.deleteLater()
    return pix


def generate_preview(out_path: Path) -> None:
    app = QApplication.instance() or QApplication([])
    ui_family, mono_family = _load_windows_fonts()
    app.setFont(QFont(ui_family, 10))
    out_path.parent.mkdir(parents=True, exist_ok=True)

    w, h = 920, 340
    canvas = QPixmap(w, h)
    canvas.fill(Qt.transparent)

    p = QPainter(canvas)
    p.setRenderHint(QPainter.Antialiasing)

    # Outer rounded card
    card = QRectF(8, 8, w - 16, h - 16)
    card_path = QPainterPath()
    card_path.addRoundedRect(card, 18, 18)

    bg_grad = QLinearGradient(0, 0, w, h)
    bg_grad.setColorAt(0.0, QColor("#0B1120"))
    bg_grad.setColorAt(1.0, QColor("#111827"))
    p.fillPath(card_path, bg_grad)
    p.setPen(QPen(QColor(148, 163, 184, 64), 1.5))
    p.drawPath(card_path)

    # Header bar
    title_font = QFont(ui_family, 20, QFont.Bold)
    p.setFont(title_font)
    p.setPen(QColor("#F8FAFC"))
    p.drawText(38, 54, "Voice Hub")

    sub_font = QFont(ui_family, 11)
    p.setFont(sub_font)
    p.setPen(QColor("#94A3B8"))
    p.drawText(38, 80, "Локальная диктовка без облаков и подписок  ·  GigaAM-Dev (243 МБ) + tinyasr")

    # Mock active editor window box
    editor_rect = QRectF(38, 104, w - 76, 198)
    editor_path = QPainterPath()
    editor_path.addRoundedRect(editor_rect, 12, 12)
    p.fillPath(editor_path, QColor("#0F172A"))
    p.setPen(QPen(QColor(56, 189, 248, 55), 1.0))
    p.drawPath(editor_path)

    # Window dots
    for idx, col in enumerate(["#EF4444", "#F59E0B", "#10B981"]):
        p.setBrush(QColor(col))
        p.setPen(Qt.NoPen)
        p.drawEllipse(56 + idx * 18, 120, 10, 10)

    mono = QFont(mono_family, 11)
    p.setFont(mono)
    p.setPen(QColor("#64748B"))
    p.drawText(120, 130, "Terminal / IDE  ·  Ctrl+Shift+Space")

    p.setPen(QColor("#E2E8F0"))
    p.drawText(58, 166, "$ Почини Docker healthcheck и закоммить в GitHub Actions")
    p.setPen(QColor("#34D399"))
    p.drawText(58, 194, "-> SendInput (без буфера обмена)  |  0 МБ VRAM  |  ~0.66 c на CPU")

    # Render real OverlayPill inside the bottom of the preview
    pill_rec = _make_pill_pixmap(
        "recording",
        "запусти docker compose up и проверь FastAPI",
        540,
        ui_family,
    )
    pill_x = int((w - pill_rec.width()) / 2)
    p.drawPixmap(pill_x, 224, pill_rec)

    p.end()
    canvas.save(str(out_path), "PNG")
    app.processEvents()


def main() -> int:
    generate_badges(ROOT_DIR / "assets" / "badges")
    generate_preview(ROOT_DIR / "assets" / "preview.png")
    print("Assets generated in assets/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
