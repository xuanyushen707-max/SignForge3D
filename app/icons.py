"""统一风格的自绘线性 SVG 图标库（24x24 网格，1.7 描边，圆角端点）。"""
from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QByteArray, QRectF, Qt, QSize
from PySide6.QtGui import QIcon, QPainter, QPixmap, QColor
from PySide6.QtSvg import QSvgRenderer

from . import theme as th

# 每个图标为 SVG 内部元素字符串（24x24 viewBox，stroke="currentColor" 会被替换）
_ICONS: dict[str, str] = {
    # 品牌
    "logo": '<path d="M4 7.5 12 3l8 4.5v9L12 21l-8-4.5z" fill="none"/><path d="M12 12 4 7.5M12 12l8-4.5M12 12v9"/><path d="M15.8 5.9 9 9.6" stroke-width="2.4"/>',
    # 导航
    "letters": '<path d="M5 19 10.5 5h3L19 19"/><path d="M7.2 14h9.6"/><path d="M3 21h18" opacity=".55"/>',
    "classplate": '<path d="M4 4.5v15" stroke-width="2.2"/><path d="M4 12h4"/><rect x="8" y="6" width="12" height="12" rx="1.8"/><path d="M11 12h6M12.5 9.5h3"/>',
    "sign": '<path d="M12 4.2 21 19.2H3z"/><path d="M12 10v4.2"/><circle cx="12" cy="16.8" r=".6" fill="currentColor"/>',
    "projects": '<path d="M3.5 7.5a2 2 0 0 1 2-2h4l2 2.2h7a2 2 0 0 1 2 2v8.8a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2z"/>',
    "printer": '<path d="M7 8V4.5h10V8"/><rect x="4" y="8" width="16" height="9" rx="2"/><path d="M7 14h10v5.5H7z"/><circle cx="17" cy="11.2" r=".7" fill="currentColor"/>',
    "materials": '<path d="M12 3.5 20 8v8l-8 4.5L4 16V8z"/><path d="M4 8l8 4.5L20 8"/><path d="M12 12.5v8"/>',
    "settings": '<circle cx="12" cy="12" r="3"/><path d="M12 2.8v2.6M12 18.6v2.6M2.8 12h2.6M18.6 12h2.6M5.5 5.5l1.8 1.8M16.7 16.7l1.8 1.8M18.5 5.5l-1.8 1.8M7.3 16.7l-1.8 1.8"/>',
    # 顶栏操作
    "new": '<path d="M6 3.5h8l4 4V20a.5.5 0 0 1-.5.5h-11A.5.5 0 0 1 6 20z"/><path d="M14 3.5v4h4"/><path d="M12 11v6M9 14h6"/>',
    "open": '<path d="M3.5 7a2 2 0 0 1 2-2h4l2 2h6.5a2 2 0 0 1 2 2v1.5"/><path d="M4 10.5h16.8a1 1 0 0 1 1 1.2l-1.4 6.6a2 2 0 0 1-2 1.6H6a2 2 0 0 1-2-2z"/>',
    "save": '<path d="M5 3.8h11l3.2 3.2V19a1.2 1.2 0 0 1-1.2 1.2H5A1.2 1.2 0 0 1 3.8 19V5A1.2 1.2 0 0 1 5 3.8z"/><path d="M7.5 3.8v5h7v-5"/><rect x="7.5" y="13" width="9" height="7.2" rx=".8"/>',
    "undo": '<path d="M8.5 5 4.5 9l4 4"/><path d="M4.5 9h9.5a5 5 0 0 1 0 10H11"/>',
    "redo": '<path d="m15.5 5 4 4-4 4"/><path d="M19.5 9H10a5 5 0 0 0 0 10h3"/>',
    "generate": '<path d="M12 3.5 13.6 9l5.4 1.6-5.4 1.7L12 17.8l-1.6-5.5L5 10.6 10.4 9z"/><path d="M18.5 16.5v3M17 18h3" stroke-width="1.5"/>',
    "export": '<path d="M12 15V4"/><path d="m8 7.5 4-3.5 4 3.5"/><path d="M4.5 14v4.5a1.5 1.5 0 0 0 1.5 1.5h12a1.5 1.5 0 0 0 1.5-1.5V14"/>',
    "theme_dark": '<path d="M20 14.5A8.2 8.2 0 0 1 9.5 4 8.3 8.3 0 1 0 20 14.5z"/>',
    "theme_light": '<circle cx="12" cy="12" r="4"/><path d="M12 2.8v2.4M12 18.8v2.4M2.8 12h2.4M18.8 12h2.4M5.5 5.5l1.7 1.7M16.8 16.8l1.7 1.7M18.5 5.5l-1.7 1.7M7.2 16.8l-1.7 1.7"/>',
    # 通用
    "chevron-down": '<path d="m6 9 6 6 6-6"/>',
    "chevron-right": '<path d="m9 6 6 6-6 6"/>',
    "chevron-left": '<path d="m15 6-6 6 6 6"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "minus": '<path d="M5 12h14"/>',
    "close": '<path d="M6 6l12 12M18 6 6 18"/>',
    "check": '<path d="m5 12.5 4.5 4.5L19 7.5"/>',
    "trash": '<path d="M4.5 6.5h15"/><path d="M9.5 6.5V4.8h5v1.7"/><path d="M6.5 6.5 7.4 19a1.3 1.3 0 0 0 1.3 1.2h6.6a1.3 1.3 0 0 0 1.3-1.2l.9-12.5"/><path d="M10 10.5v6M14 10.5v6"/>',
    "copy": '<rect x="8.5" y="8.5" width="11.5" height="11.5" rx="2"/><path d="M15.5 8.5V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v7.5a2 2 0 0 0 2 2h2.5"/>',
    "eye": '<path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z"/><circle cx="12" cy="12" r="2.8"/>',
    "eye-off": '<path d="M4 4l16 16"/><path d="M9.6 5.9A9.6 9.6 0 0 1 12 5.5c6 0 9.5 6.5 9.5 6.5a17 17 0 0 1-3 3.8M6.4 7.6A16.5 16.5 0 0 0 2.5 12S6 18.5 12 18.5a9 9 0 0 0 3.6-.8"/><path d="M10 10.2a2.8 2.8 0 0 0 3.9 3.9"/>',
    "lock": '<rect x="5" y="10.5" width="14" height="9.5" rx="2"/><path d="M8 10.5V7.8a4 4 0 0 1 8 0v2.7"/>',
    "unlock": '<rect x="5" y="10.5" width="14" height="9.5" rx="2"/><path d="M8 10.5V7.8a4 4 0 0 1 7.6-1.7"/>',
    "info": '<circle cx="12" cy="12" r="8.8"/><path d="M12 11v5"/><circle cx="12" cy="7.8" r=".7" fill="currentColor"/>',
    "warning": '<path d="M12 4.2 21 19.2H3z"/><path d="M12 10v4.2"/><circle cx="12" cy="16.8" r=".6" fill="currentColor"/>',
    "error": '<circle cx="12" cy="12" r="8.8"/><path d="m9 9 6 6M15 9l-6 6"/>',
    "search": '<circle cx="10.8" cy="10.8" r="6.3"/><path d="m15.5 15.5 4.5 4.5"/>',
    "fit": '<path d="M4 9V5.5A1.5 1.5 0 0 1 5.5 4H9M15 4h3.5A1.5 1.5 0 0 1 20 5.5V9M20 15v3.5a1.5 1.5 0 0 1-1.5 1.5H15M9 20H5.5A1.5 1.5 0 0 1 4 18.5V15"/>',
    "cube": '<path d="M12 3.2 20 7.6v8.8L12 20.8 4 16.4V7.6z"/><path d="M4 7.6l8 4.4 8-4.4M12 12v8.8"/>',
    "grid": '<path d="M4 4h16v16H4zM4 9.3h16M4 14.7h16M9.3 4v16M14.7 4v16"/>',
    "explode": '<path d="M12 3v4M12 17v4M4.2 8l3.4 2M16.4 14l3.4 2M19.8 8l-3.4 2M7.6 14l-3.4 2"/><path d="M8.5 10.5 12 8.5l3.5 2v3l-3.5 2-3.5-2z"/>',
    "section": '<path d="M4 6h9v12H4z" stroke-dasharray="2.4 2"/><path d="M13 6h7v12h-7z"/><path d="M13 3v18" stroke-width="2.2"/>',
    "bed": '<path d="M3.5 8.5h17v8h-17z"/><path d="M3.5 19.5h17"/><path d="M7 8.5v8M12 8.5v8M17 8.5v8" opacity=".6"/>',
    "isolate": '<rect x="7.5" y="7.5" width="9" height="9" rx="1.5"/><path d="M4 9V5.5A1.5 1.5 0 0 1 5.5 4H9M15 4h3.5A1.5 1.5 0 0 1 20 5.5V9M20 15v3.5a1.5 1.5 0 0 1-1.5 1.5H15M9 20H5.5A1.5 1.5 0 0 1 4 18.5V15"/>',
    "iso": '<path d="M12 3.2 20 7.6v8.8L12 20.8 4 16.4V7.6z"/><path d="M4 7.6l8 4.4 8-4.4M12 12v8.8"/><path d="M8 5.4 16 14" opacity=".0"/>',
    "front": '<rect x="5" y="5" width="14" height="14" rx="2"/><path d="M5 9.5h14"/>',
    "top": '<path d="M4 12 12 5l8 7-8 7z"/><path d="M8 12h8" opacity=".7"/>',
    "right": '<path d="M12 4 19 8v8l-7 4-7-4V8z" opacity=".0"/><rect x="7" y="5" width="10" height="14" rx="2"/><path d="M11 5v14"/>',
    "perspective": '<path d="M4 6.5 12 4l8 2.5-3 13.5H7z"/><path d="M4 6.5 12 9l8-2.5M12 9v11"/>',
    "ortho": '<rect x="4.5" y="4.5" width="15" height="15" rx="1.5"/><path d="M4.5 9.5h15M9.5 4.5v15" opacity=".6"/>',
    "refresh": '<path d="M19.5 12a7.5 7.5 0 1 1-2.2-5.3"/><path d="M19.8 4.5v4.2h-4.2"/>',
    "import": '<path d="M12 4v10"/><path d="m8 10.5 4 4 4-4"/><path d="M4.5 15v3.5A1.5 1.5 0 0 0 6 20h12a1.5 1.5 0 0 0 1.5-1.5V15"/>',
    "edit": '<path d="M4 20h4L19 9l-4-4L4 16z"/><path d="m13.5 6.5 4 4"/>',
    "spark": '<path d="M12 3.5 13.6 9l5.4 1.6-5.4 1.7L12 17.8l-1.6-5.5L5 10.6 10.4 9z"/>',
    "led": '<circle cx="12" cy="12" r="4.2"/><path d="M12 2.8v2.4M12 18.8v2.4M2.8 12h2.4M18.8 12h2.4M5.5 5.5l1.7 1.7M16.8 16.8l1.7 1.7M18.5 5.5l-1.7 1.7M7.2 16.8l-1.7 1.7"/>',
    "hole": '<circle cx="12" cy="12" r="7.5"/><circle cx="12" cy="12" r="2.6"/><path d="M12 2.5v3M12 18.5v3M2.5 12h3M18.5 12h3"/>',
    "face": '<path d="M4 15.5 12 4l8 11.5H4z"/><path d="M4 19.5h16" opacity=".55"/>',
    "box": '<path d="M4 8.5 12 4l8 4.5v7L12 20l-8-4.5z"/><path d="M4 8.5 12 13l8-4.5M12 13v7"/>',
    "sun_dim": '<circle cx="12" cy="12" r="4" opacity=".6"/>',
    "move": '<path d="M12 3v18M3 12h18"/><path d="m9 6 3-3 3 3M9 18l3 3 3-3M6 9l-3 3 3 3M18 9l3 3-3 3"/>',
    "palette": '<path d="M12 3.2a8.8 8.8 0 1 0 0 17.6c1.3 0 2-.8 2-1.8 0-.6-.3-1.1-.3-1.7 0-1 .8-1.7 1.8-1.7h2.1a3.6 3.6 0 0 0 3.6-3.6c0-4.4-4.1-8.8-9.2-8.8z"/><circle cx="7.8" cy="11" r="1.1" fill="currentColor"/><circle cx="10.5" cy="7.5" r="1.1" fill="currentColor"/><circle cx="14.5" cy="7.5" r="1.1" fill="currentColor"/><circle cx="17" cy="11" r="1.1" fill="currentColor"/>',
    "target": '<circle cx="12" cy="12" r="7"/><circle cx="12" cy="12" r="1.6" fill="currentColor"/><path d="M12 2.5v3.5M12 18v3.5M2.5 12H6M18 12h3.5"/>',
}


def svg_source(name: str, color: str, stroke_width: float = 1.7) -> str:
    body = _ICONS.get(name, _ICONS["cube"])
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
        f'stroke="{color}" stroke-width="{stroke_width}" stroke-linecap="round" stroke-linejoin="round" '
        f'color="{color}">{body}</svg>'
    )


@lru_cache(maxsize=512)
def _render_cached(name: str, color: str, size: int, dpr: float, sw: float) -> QPixmap:
    svg = svg_source(name, color, sw)
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    px = int(round(size * dpr))
    pm = QPixmap(px, px)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    renderer.render(p, QRectF(0, 0, px, px))
    p.end()
    pm.setDevicePixelRatio(dpr)
    return pm


def pixmap(name: str, color: str | None = None, size: int = 18, dpr: float | None = None, sw: float = 1.7) -> QPixmap:
    if color is None:
        color = th.theme().text
    if dpr is None:
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance()
        dpr = float(app.devicePixelRatio()) if app else 1.0
    return _render_cached(name, color, int(size), round(float(dpr), 2), float(sw))


def icon(name: str, color: str | None = None, size: int = 18, active_color: str | None = None) -> QIcon:
    ic = QIcon()
    ic.addPixmap(pixmap(name, color, size), QIcon.Mode.Normal, QIcon.State.Off)
    if active_color:
        ic.addPixmap(pixmap(name, active_color, size), QIcon.Mode.Normal, QIcon.State.On)
        ic.addPixmap(pixmap(name, active_color, size), QIcon.Mode.Active, QIcon.State.On)
    return ic


def clear_cache():
    _render_cached.cache_clear()
