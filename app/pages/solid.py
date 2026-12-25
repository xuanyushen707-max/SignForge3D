"""立体字建模工作区：艺术字字体库 + 3D 视口 + 参数面板。"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal, QRectF, QEvent
from PySide6.QtGui import QPainter, QPen, QColor, QFont, QFontDatabase, QFontMetrics
from PySide6.QtWidgets import QWidget, QHBoxLayout, QVBoxLayout, QSplitter, QLabel, QFrame, QDialog

from .. import theme as th
from .. import icons
from .. import glass
from ..widgets import ScrollPanel, FluentButton, show_toast
from ..param_panels_extra import SolidParamsPanel
from ..viewport import Viewport
from core.fonts import list_fonts, font_by_id
from .modeling import _ModelingBase, EmptyHint

_family_cache: dict[str, str] = {}


def preview_family(font: dict) -> str:
    path = font.get("path", "")
    key = f"{path}#{font.get('index', 0)}"
    if key in _family_cache:
        return _family_cache[key]
    fam = ""
    try:
        fid = QFontDatabase.addApplicationFont(path)
        if fid >= 0:
            fams = QFontDatabase.applicationFontFamilies(fid)
            if fams:
                fam = fams[0]
    except Exception:
        fam = ""
    _family_cache[key] = fam
    return fam


class _FontCard(QWidget):
    clicked = Signal(str)

    def __init__(self, font: dict, parent=None):
        super().__init__(parent)
        self.font_info = font
        self._selected = False
        self._hover = False
        self.setFixedHeight(70)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._family = preview_family(font)
        self._sample = "班级文化" if font.get("cjk") and "英文" not in str(font.get("category", "")) else "Dream Beauty"
        if "中文" in str(font.get("category", "")) and font.get("cjk"):
            self._sample = "班级文化"

    def set_selected(self, v: bool):
        if self._selected != v:
            self._selected = v
            self.update()

    def enterEvent(self, e):
        self._hover = True; self.update()

    def leaveEvent(self, e):
        self._hover = False; self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.font_info["id"])

    def paintEvent(self, e):
        t = th.theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = self.width(), self.height()
        r = QRectF(0.5, 0.5, w - 1, h - 1)
        p.setBrush(t.c("card_hover") if (self._hover or self._selected) else t.c("card"))
        p.setPen(QPen(t.c("accent") if self._selected else t.c("border"), 1.6 if self._selected else 1.0))
        p.drawRoundedRect(r, 9, 9)
        # 预览文字（使用真实字体）
        f = QFont(self._family) if self._family else th.font(18, 500)
        f.setPixelSize(24)
        p.setFont(f)
        p.setPen(t.c("text"))
        p.drawText(QRectF(12, 6, w - 24, 36), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
                   QFontMetrics(f).elidedText(self._sample, Qt.TextElideMode.ElideRight, w - 24))
        # 字体名 + 分类
        p.setFont(th.font(12, 600))
        p.setPen(t.accent if self._selected else t.c("text_dim"))
        p.drawText(QRectF(12, 42, w - 24, 18), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
                   QFontMetrics(th.font(12, 600)).elidedText(self.font_info["name"], Qt.TextElideMode.ElideRight, w - 24))
        cat = str(self.font_info.get("category", ""))
        if cat:
            p.setFont(th.font(10))
            p.setPen(t.c("text_mute"))
            p.drawText(QRectF(w - 92, 44, 82, 16), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight),
                       QFontMetrics(th.font(10)).elidedText(cat.replace("艺术·", ""), Qt.TextElideMode.ElideRight, 80))
        p.end()


class SolidPage(_ModelingBase):
    def __init__(self, state, parent=None):
        super().__init__(state, parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.splitter.setHandleWidth(5)
        self.splitter.setChildrenCollapsible(False)
        # 左：艺术字体库
        self.left = glass.GlassPanel(self.splitter)
        self.left.setObjectName("fontPanel")
        self.left.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.left.setMinimumWidth(236)
        ll = QVBoxLayout(self.left)
        ll.setContentsMargins(0, 0, 0, 0); ll.setSpacing(0)
        hd = QWidget(self.left); hd.setFixedHeight(46)
        hl = QHBoxLayout(hd); hl.setContentsMargins(14, 0, 10, 0); hl.setSpacing(6)
        ic = QLabel(hd); ic.setPixmap(icons.pixmap("letters", th.theme().accent, 16)); hl.addWidget(ic)
        tt = QLabel("艺术字字体库", hd); tt.setFont(th.font(13, 600)); tt.setObjectName("fontTitle"); hl.addWidget(tt)
        hl.addStretch(1)
        ll.addWidget(hd)
        ln = QFrame(self.left); ln.setFixedHeight(1); ln.setObjectName("fontLine"); ll.addWidget(ln)
        row_lib = QWidget(self.left)
        rl_lib = QVBoxLayout(row_lib); rl_lib.setContentsMargins(10, 8, 10, 0); rl_lib.setSpacing(0)
        self.btn_local_fonts = FluentButton("本地字库（系统字体）…", "secondary", "search", row_lib, height=30)
        self.btn_local_fonts.setToolTip("浏览本机已安装的 Windows 字库：搜索、实时预览、中英数字符检测，一键应用为立体字字体")
        self.btn_local_fonts.clicked.connect(self._open_local_fonts)
        rl_lib.addWidget(self.btn_local_fonts)
        ll.addWidget(row_lib)
        self.font_scroll = ScrollPanel(self.left, margins=(10, 10, 10, 10), spacing=7)
        ll.addWidget(self.font_scroll, 1)
        self._cards: dict[str, _FontCard] = {}
        fonts = list_fonts()
        order = {"艺术·英文花体": 0, "艺术·英文装饰": 1, "艺术·中文": 2, "中文": 3, "英文": 4, "导入字体": 5}
        fonts_sorted = sorted(fonts, key=lambda f: (order.get(f.get("category", ""), 6), f.get("name", "")))
        for f in fonts_sorted:
            card = _FontCard(f)
            card.clicked.connect(self._on_font_card)
            self.font_scroll.vbox.addWidget(card)
            self._cards[f["id"]] = card
        self.font_scroll.vbox.addStretch(1)
        # 中：视口
        self.center = QWidget(self.splitter)
        cl = QVBoxLayout(self.center); cl.setContentsMargins(0, 0, 0, 0)
        self.vp_frame = glass.GlassFrame(self.center)
        fl = QVBoxLayout(self.vp_frame)
        fl.setContentsMargins(12, 12, 12, 12)
        fl.setSpacing(0)
        self.viewport = Viewport(self.vp_frame, show_controls=True)
        fl.addWidget(self.viewport)
        self.vp_frame.set_clip_target(self.viewport)
        cl.addWidget(self.vp_frame)
        self.empty_hint = EmptyHint(self.viewport)
        self.viewport.installEventFilter(self)
        # 右：参数面板
        self.panel = SolidParamsPanel(state, self.splitter)
        self.splitter.addWidget(self.left)
        self.splitter.addWidget(self.center)
        self.splitter.addWidget(self.panel)
        self.splitter.setStretchFactor(0, 0); self.splitter.setStretchFactor(1, 1); self.splitter.setStretchFactor(2, 0)
        self.splitter.setSizes([252, 880, 360])
        lay.addWidget(self.splitter)
        self._attach_viewport(self.viewport)
        self.panel.pickModeRequested.connect(self._set_pick_mode)
        self.panel.exportRequested.connect(lambda: self.window().open_export_dialog())
        state.paramsChanged.connect(self._sync_selection)
        state.documentChanged.connect(self._sync_selection)
        state.themeChanged.connect(self._sync_theme)
        self._sync_theme()
        self._sync_selection()

    def _sync_theme(self):
        t = th.theme()
        self.left.setStyleSheet(f"#fontPanel {{ background: transparent; border: none; }}"
                                f"#fontTitle {{ color: {t.text}; background: transparent; }} #fontLine {{ background: {th.rgba(t.border_strong, 0.55)}; }}")
        self.left.update()

    def _on_font_card(self, fid: str):
        self.state.set_param("font_id", fid, "切换艺术字体", debounce=30)

    def _open_local_fonts(self):
        from ..font_dialog import LocalFontDialog
        dlg = LocalFontDialog(current_id=self.state.params.get("font_id", ""), parent=self.window())
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.selected_font():
            f = dlg.selected_font()
            self.state.set_param("font_id", f["id"], f"切换字体：{f['name']}", debounce=40)
            self._sync_selection()
            show_toast(self.window(), f"已应用字体：{f['name']}", "success", 2200)

    def _sync_selection(self, *args):
        cur = self.state.params.get("font_id") if self.state.kind == "solid" else None
        for k, c in self._cards.items():
            c.set_selected(k == cur)
        if hasattr(self, "btn_local_fonts") and self.state.kind == "solid":
            cf = font_by_id(cur or "")
            if cf:
                self.btn_local_fonts.setToolTip(f"当前字体：{cf['name']}（点击浏览本地字库）")

    def eventFilter(self, obj, ev):
        if obj is self.viewport and ev.type() == QEvent.Type.Resize:
            self.empty_hint.setGeometry(0, 0, self.viewport.width(), self.viewport.height())
        return super().eventFilter(obj, ev)

    def _on_point_picked(self, x: float, y: float, z: float):
        pass

    def _on_surface_picked(self, pid, x, y, z, nx, ny, nz):
        pass

    def _refresh_empty(self):
        res = self.state.result
        if self.state.kind != "solid":
            return
        if res is None or not res.parts:
            self.empty_hint.setGeometry(0, 0, self.viewport.width(), self.viewport.height())
            msg = "在左侧选择艺术字体（英文连笔花体 / 中文艺术字），并在右侧输入文字。"
            if res is not None and res.errors:
                msg = res.errors[0].message
            self.empty_hint.set_text("立体艺术字建模", msg)
            self.empty_hint.show(); self.empty_hint.raise_()
        else:
            self.empty_hint.hide()
