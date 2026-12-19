"""Fluent Design 设计令牌（深色 / 浅色）与全局样式。

说明：QFluentWidgets 采用 GPLv3（商业闭源需购买商业授权），本项目按任务要求
使用 PySide6 原生控件自行实现 Fluent 视觉风格，未复制任何受限制的组件源码。
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from PySide6.QtGui import QColor, QFont, QFontDatabase, QPalette
from PySide6.QtWidgets import QApplication

FONT_FAMILIES = ["Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI", "PingFang SC", "Noto Sans CJK SC"]
MONO_FAMILIES = ["Cascadia Mono", "Consolas", "Microsoft YaHei UI"]


@dataclass(frozen=True)
class Theme:
    name: str
    dark: bool
    bg0: str          # 窗口底色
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
    # 派生辅助
    accent_glow: str = ""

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
    bg0="#121316", bg1="#181A1E", bg2="#1D2024",
    card="#25282D", card_hover="#2C3037", card_press="#333840",
    field="#1A1D21", field_hover="#20242A",
    border="#343941", border_strong="#454C56",
    text="#F2F4F7", text_dim="#A9B1BC", text_mute="#737C89",
    accent="#2F7BFF", accent_hover="#4C8FFF", accent_press="#2463D8", accent_soft="#1E3557",
    on_accent="#FFFFFF",
    success="#36C97E", warning="#F5A524", error="#F25853", info="#56AEFF",
    view_top="#262B33", view_bottom="#101215",
    grid="#39424E", bed="#2A323D", bed_edge="#4A5666",
    shadow="#000000", overlay="#1B1E23",
    accent_glow="#2F7BFF",
)

LIGHT = Theme(
    name="light", dark=False,
    bg0="#EEF1F5", bg1="#F7F8FA", bg2="#FFFFFF",
    card="#FFFFFF", card_hover="#F2F5F9", card_press="#E8ECF2",
    field="#FFFFFF", field_hover="#F7F9FC",
    border="#D8DDE5", border_strong="#BFC7D3",
    text="#1B1E23", text_dim="#596372", text_mute="#8A94A3",
    accent="#1F6FEB", accent_hover="#3B82F6", accent_press="#1A5BD0", accent_soft="#DCE8FB",
    on_accent="#FFFFFF",
    success="#1FA463", warning="#D98A0B", error="#D93B36", info="#1F78D1",
    view_top="#E8EDF4", view_bottom="#C9D3E1",
    grid="#B2BECD", bed="#DAE1EC", bed_edge="#9FAEC2",
    shadow="#7C8798", overlay="#FFFFFF",
    accent_glow="#1F6FEB",
)

_current = DARK
_mode = "dark"


def theme() -> Theme:
    return _current


def c(key: str, alpha: float | None = None) -> QColor:
    return _current.c(key, alpha)


def theme_mode() -> str:
    return _mode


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
    return f"""
* {{ outline: none; }}
QToolTip {{
    background-color: {t.card};
    color: {t.text};
    border: 1px solid {t.border};
    border-radius: 6px;
    padding: 5px 9px;
    font-size: 12px;
}}
QScrollArea {{ background: transparent; border: none; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px 2px 2px 0; }}
QScrollBar::handle:vertical {{ background: {t.border_strong}; border-radius: 3px; min-height: 36px; margin: 0 2px; }}
QScrollBar::handle:vertical:hover {{ background: {t.text_mute}; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; background: transparent; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 0 2px 2px 2px; }}
QScrollBar::handle:horizontal {{ background: {t.border_strong}; border-radius: 3px; min-width: 36px; margin: 2px 0; }}
QScrollBar::handle:horizontal:hover {{ background: {t.text_mute}; }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; background: transparent; }}
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{ background: transparent; }}
QComboBox QAbstractItemView {{
    background-color: {t.card};
    color: {t.text};
    border: 1px solid {t.border_strong};
    border-radius: 8px;
    padding: 4px;
    selection-background-color: {t.accent_soft};
    selection-color: {t.text};
    outline: none;
    font-size: 13px;
}}
QComboBox QAbstractItemView::item {{ padding: 6px 10px; border-radius: 5px; min-height: 24px; }}
QLineEdit {{
    background: {t.field}; color: {t.text}; border: 1px solid {t.border};
    border-radius: 6px; padding: 5px 8px; selection-background-color: {t.accent};
    font-size: 13px;
}}
QLineEdit:focus {{ border: 1px solid {t.accent}; }}
QMenu {{
    background-color: {t.card}; color: {t.text}; border: 1px solid {t.border_strong};
    border-radius: 8px; padding: 5px;
}}
QMenu::item {{ padding: 6px 26px 6px 12px; border-radius: 5px; }}
QMenu::item:selected {{ background-color: {t.card_hover}; }}
QMenu::separator {{ height: 1px; background: {t.border}; margin: 4px 8px; }}
QDialog {{ background-color: {t.bg0}; color: {t.text}; }}
QSplitter::handle {{ background: transparent; }}
QSplitter::handle:horizontal:hover {{ background: {t.accent}; border-radius: 2px; }}
QMessageBox {{ background-color: {t.bg2}; color: {t.text}; }}
QMessageBox QLabel {{ color: {t.text}; }}
QMessageBox QPushButton {{
    background: {t.card}; color: {t.text}; border: 1px solid {t.border};
    border-radius: 6px; padding: 6px 16px; min-width: 64px;
}}
QMessageBox QPushButton:hover {{ background: {t.card_hover}; }}
QMessageBox QPushButton:default {{ background: {t.accent}; color: {t.on_accent}; border-color: {t.accent}; }}
QPushButton#dlgBtn {{
    background: {t.card}; color: {t.text}; border: 1px solid {t.border};
    border-radius: 6px; padding: 6px 16px; font-size: 13px;
}}
QPushButton#dlgBtn:hover {{ background: {t.card_hover}; }}
QPushButton#dlgBtnPrimary {{
    background: {t.accent}; color: {t.on_accent}; border: none;
    border-radius: 6px; padding: 7px 18px; font-size: 13px; font-weight: 600;
}}
QPushButton#dlgBtnPrimary:hover {{ background: {t.accent_hover}; }}
"""
