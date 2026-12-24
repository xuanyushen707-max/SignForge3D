"""Liquid Glass（液态玻璃）设计令牌（深色 / 浅色）与全局样式。

说明：QFluentWidgets 采用 GPLv3（商业闭源需购买商业授权），本项目使用 PySide6 原生控件
自行实现现代桌面视觉（Apple Liquid Glass 风格：半透明玻璃、高光描边、环境光斑），
未复制任何受限制的组件源码。
"""
from __future__ import annotations

from dataclasses import dataclass
from PySide6.QtGui import QColor, QFont, QFontDatabase, QPalette
from PySide6.QtWidgets import QApplication

FONT_FAMILIES = ["Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI", "PingFang SC", "Noto Sans CJK SC"]
MONO_FAMILIES = ["Cascadia Mono", "Consolas", "Microsoft YaHei UI"]


@dataclass(frozen=True)
class Theme:
    name: str
    dark: bool
    bg0: str          # 窗口底色（兜底）
    bg1: str          # 导航栏 / 顶栏
    bg2: str          # 面板
    card: str
    card_hover: str
    card_press: str
    field: str
    field_hover: str
    border: str
    border_strong: str
    text: str
    text_dim: str
    text_mute: str
    accent: str
    accent_hover: str
    accent_press: str
    accent_soft: str
    on_accent: str
    success: str
    warning: str
    error: str
    info: str
    view_top: str
    view_bottom: str
    grid: str
    bed: str
    bed_edge: str
    shadow: str
    overlay: str
    # ---- Liquid Glass 扩展令牌
    accent_glow: str = "#2F7BFF"
    orb1: str = "#2F7BFF"
    orb2: str = "#7C5CFF"
    orb3: str = "#22C7E8"
    orb4: str = "#FFB36B"
    ambient_top: str = "#050912"
    ambient_mid: str = "#0B1426"
    ambient_bot: str = "#04060C"

    def c(self, key: str, alpha: float | None = None) -> QColor:
        col = QColor(getattr(self, key))
        if alpha is not None:
            col.setAlphaF(max(0.0, min(1.0, alpha)))
        return col

    def mix(self, key_a: str, key_b: str, t: float) -> QColor:
        a, b = QColor(getattr(self, key_a)), QColor(getattr(self, key_b))
        r = a.red() + (b.red() - a.red()) * t
        g = a.green() + (b.green() - a.green()) * t
        bl = a.blue() + (b.blue() - a.blue()) * t
        al = a.alpha() + (b.alpha() - a.alpha()) * t
        return QColor(int(r), int(g), int(bl), int(al))


DARK = Theme(
    name="dark", dark=True,
    bg0="#070B14", bg1="#0A111F", bg2="#0F1829",
    card="#131C2E", card_hover="#1A2740", card_press="#213154",
    field="#0B1322", field_hover="#111C30",
    border="#26365A", border_strong="#3B527E",
    text="#F3F7FE", text_dim="#A9BAD6", text_mute="#6E84A6",
    accent="#2F7BFF", accent_hover="#4C93FF", accent_press="#1F63DB", accent_soft="#1B3A6E",
    on_accent="#FFFFFF",
    success="#3DD68C", warning="#FFB020", error="#FF5A5F", info="#5AB8FF",
    view_top="#161F32", view_bottom="#070B13",
    grid="#2E3E5A", bed="#1D2940", bed_edge="#3B5076",
    shadow="#000000", overlay="#0E1626",
    accent_glow="#2F7BFF",
    orb1="#2F7BFF", orb2="#7C5CFF", orb3="#22C7E8", orb4="#FFAE60",
    ambient_top="#050912", ambient_mid="#0B1426", ambient_bot="#04060C",
)

LIGHT = Theme(
    name="light", dark=False,
    bg0="#E9F0FA", bg1="#F2F6FD", bg2="#F7FAFF",
    card="#FFFFFF", card_hover="#EEF4FD", card_press="#E2EBF8",
    field="#FFFFFF", field_hover="#F2F7FE",
    border="#D2DEEE", border_strong="#ADC0D8",
    text="#132038", text_dim="#4B5D7A", text_mute="#7F90A8",
    accent="#0A84FF", accent_hover="#339CFF", accent_press="#0067D6", accent_soft="#D7EBFF",
    on_accent="#FFFFFF",
    success="#1FAE64", warning="#E8930C", error="#E5484D", info="#1A84E8",
    view_top="#DCE7F5", view_bottom="#B4C6DE",
    grid="#A9BCD4", bed="#D3DFEE", bed_edge="#96ACC8",
    shadow="#5A708F", overlay="#FFFFFF",
    accent_glow="#0A84FF",
    orb1="#6EA8FF", orb2="#B49BFF", orb3="#6FD8F0", orb4="#FFC08F",
    ambient_top="#F2F7FF", ambient_mid="#E6EEFB", ambient_bot="#DCE8F8",
)

_current = DARK
_mode = "dark"


def theme() -> Theme:
    return _current


def c(key: str, alpha: float | None = None) -> QColor:
    return _current.c(key, alpha)


def theme_mode() -> str:
    return _mode


def rgba(hex_or_color, alpha: float) -> str:
    """把颜色令牌转成 QSS 可用的 rgba(...) 字符串。"""
    col = QColor(hex_or_color) if isinstance(hex_or_color, str) else QColor(hex_or_color)
    return f"rgba({col.red()}, {col.green()}, {col.blue()}, {max(0.0, min(1.0, float(alpha))):.3f})"


def build_palette(t: Theme) -> QPalette:
    pal = QPalette()
    pal.setColor(QPalette.ColorRole.Window, QColor(t.bg0))
    pal.setColor(QPalette.ColorRole.WindowText, QColor(t.text))
    pal.setColor(QPalette.ColorRole.Base, QColor(t.field))
    pal.setColor(QPalette.ColorRole.AlternateBase, QColor(t.card))
    pal.setColor(QPalette.ColorRole.Text, QColor(t.text))
    pal.setColor(QPalette.ColorRole.Button, QColor(t.card))
    pal.setColor(QPalette.ColorRole.ButtonText, QColor(t.text))
    pal.setColor(QPalette.ColorRole.Highlight, QColor(t.accent))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor(t.on_accent))
    pal.setColor(QPalette.ColorRole.ToolTipBase, QColor(t.card))
    pal.setColor(QPalette.ColorRole.ToolTipText, QColor(t.text))
    pal.setColor(QPalette.ColorRole.PlaceholderText, QColor(t.text_mute))
    pal.setColor(QPalette.ColorRole.Link, QColor(t.accent))
    return pal


def set_theme_mode(mode: str) -> Theme:
    global _current, _mode
    _mode = mode if mode in ("dark", "light") else "dark"
    _current = LIGHT if _mode == "light" else DARK
    app = QApplication.instance()
    if app is not None:
        app.setStyleSheet(build_qss(_current))
        app.setPalette(build_palette(_current))
    return _current


def toggle_theme() -> Theme:
    return set_theme_mode("light" if _mode == "dark" else "dark")


def qcolor(hex_or_color, alpha: float | None = None) -> QColor:
    col = QColor(hex_or_color) if isinstance(hex_or_color, str) else QColor(hex_or_color)
    if alpha is not None:
        col.setAlphaF(max(0.0, min(1.0, alpha)))
    return col


def font(size: int = 13, weight: int = 400, mono: bool = False) -> QFont:
    f = QFont(MONO_FAMILIES if mono else FONT_FAMILIES)
    f.setPixelSize(size)
    try:
        f.setWeight(QFont.Weight(weight))
    except Exception:
        pass
    f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    f.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    return f


def is_valid_hex(s) -> bool:
    if not isinstance(s, str) or len(s) != 7 or not s.startswith("#"):
        return False
    try:
        int(s[1:], 16)
        return True
    except ValueError:
        return False


def normalize_hex(s: str, fallback: str = "#2F7BFF") -> str:
    if is_valid_hex(s):
        return s.upper()
    return fallback


def build_qss(t: Theme) -> str:
    dark = t.dark
    field_bg = rgba("#FFFFFF", 0.065) if dark else rgba("#FFFFFF", 0.78)
    field_bd = rgba("#FFFFFF", 0.15) if dark else rgba("#7E97B8", 0.30)
    field_bg_f = rgba("#FFFFFF", 0.10) if dark else rgba("#FFFFFF", 0.94)
    menu_bg = t.card
    hover_bg = rgba("#FFFFFF", 0.09) if dark else rgba("#0A84FF", 0.09)
    scroll_h = rgba("#CBDDFA", 0.26) if dark else rgba("#5D7798", 0.30)
    scroll_hh = rgba("#DCE9FC", 0.44) if dark else rgba("#405A7E", 0.50)
    dlg_bg = t.bg1
    return f"""
* {{ outline: none; }}
QToolTip {{
    background-color: {t.card};
    color: {t.text};
    border: 1px solid {rgba(t.border_strong, 0.9)};
    border-radius: 10px;
    padding: 6px 10px;
    font-size: 12px;
}}
QScrollArea {{ background: transparent; border: none; }}
QScrollBar:vertical {{ background: transparent; width: 9px; margin: 2px 2px 2px 0; }}
QScrollBar::handle:vertical {{ background: {scroll_h}; border-radius: 4px; min-height: 36px; margin: 0 2px; }}
QScrollBar::handle:vertical:hover {{ background: {scroll_hh}; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; background: transparent; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
QScrollBar:horizontal {{ background: transparent; height: 9px; margin: 0 2px 2px 2px; }}
QScrollBar::handle:horizontal {{ background: {scroll_h}; border-radius: 4px; min-width: 36px; margin: 2px 0; }}
QScrollBar::handle:horizontal:hover {{ background: {scroll_hh}; }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; background: transparent; }}
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{ background: transparent; }}
QComboBox QAbstractItemView {{
    background-color: {t.card};
    color: {t.text};
    border: 1px solid {t.border_strong};
    border-radius: 12px;
    padding: 6px;
    selection-background-color: {rgba(t.accent, 0.30)};
    selection-color: {t.text};
    outline: none;
    font-size: 13px;
}}
QComboBox QAbstractItemView::item {{ padding: 7px 10px; border-radius: 7px; min-height: 24px; }}
QLineEdit {{
    background: {field_bg}; color: {t.text}; border: 1px solid {field_bd};
    border-radius: 10px; padding: 6px 10px; selection-background-color: {t.accent};
    font-size: 13px;
}}
QLineEdit:focus {{ border: 1px solid {rgba(t.accent, 0.9)}; background: {field_bg_f}; }}
QMenu {{
    background-color: {t.card}; color: {t.text}; border: 1px solid {t.border_strong};
    border-radius: 12px; padding: 6px;
}}
QMenu::item {{ padding: 7px 26px 7px 12px; border-radius: 7px; }}
QMenu::item:selected {{ background-color: {rgba(t.accent, 0.22)}; }}
QMenu::separator {{ height: 1px; background: {rgba(t.border, 0.8)}; margin: 5px 8px; }}
QDialog {{ background-color: {dlg_bg}; color: {t.text}; }}
QSplitter::handle {{ background: transparent; }}
QSplitter::handle:horizontal:hover {{ background: {rgba(t.accent, 0.35)}; border-radius: 3px; }}
QMessageBox {{ background-color: {t.bg1}; color: {t.text}; }}
QMessageBox QLabel {{ color: {t.text}; }}
QMessageBox QPushButton {{
    background: {rgba(t.card, 0.92)}; color: {t.text}; border: 1px solid {t.border_strong};
    border-radius: 10px; padding: 7px 16px; min-width: 64px;
}}
QMessageBox QPushButton:hover {{ background: {t.card_hover}; }}
QMessageBox QPushButton:default {{ background: {t.accent}; color: {t.on_accent}; border-color: {t.accent}; }}
QPushButton#dlgBtn {{
    background: {rgba(t.card, 0.92)}; color: {t.text}; border: 1px solid {t.border_strong};
    border-radius: 10px; padding: 7px 16px; font-size: 13px;
}}
QPushButton#dlgBtn:hover {{ background: {t.card_hover}; }}
QPushButton#dlgBtnPrimary {{
    background: {t.accent}; color: {t.on_accent}; border: none;
    border-radius: 10px; padding: 8px 18px; font-size: 13px; font-weight: 600;
}}
QPushButton#dlgBtnPrimary:hover {{ background: {t.accent_hover}; }}
"""
