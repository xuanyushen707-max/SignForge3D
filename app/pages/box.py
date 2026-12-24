"""名片座制作工作区：模板库 + 3D 视口 + 参数面板（单格 / 两格 / 三格斜插式名片架，前面板可加字）。"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal, QRectF, QEvent
from PySide6.QtGui import QPainter, QPen, QColor, QPainterPath, QFontMetrics
from PySide6.QtWidgets import QWidget, QHBoxLayout, QVBoxLayout, QSplitter, QLabel, QFrame

from .. import theme as th
from .. import icons
from .. import glass
from ..widgets import ScrollPanel
from ..param_panels_extra import BoxParamsPanel
from ..viewport import Viewport
from core.box_engine import CARDBOX_TEMPLATES
from .modeling import _ModelingBase, EmptyHint


class _HolderCard(QWidget):
    clicked = Signal(str)

    def __init__(self, key: str, data: dict, parent=None):
        super().__init__(parent)
        self.key = key
        self.data = data
        self._selected = False
        self._hover = False
        self.setFixedHeight(90)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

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
            self.clicked.emit(self.key)

    def paintEvent(self, e):
        t = th.theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = self.width(), self.height()
        r = QRectF(0.5, 0.5, w - 1, h - 1)
        p.setBrush(t.c("card_hover") if (self._hover or self._selected) else t.c("card"))
        p.setPen(QPen(t.c("accent") if self._selected else t.c("border"), 1.6 if self._selected else 1.0))
        p.drawRoundedRect(r, 10, 10)
        # 缩略图：斜口名片座（前低后高梯形 + 阶梯隔格 + 前面板文字条 + 底板）
        d = self.data
        x0, y0, bw, bh = 12, 14, 62, 54
        slots = int(d.get("slots", 1))
        body_c = QColor(d.get("body_color", "#22324A"))
        acc = QColor(d.get("border_color", "#2F7BFF"))
        txt_c = QColor(d.get("text_color", "#F2F4F7"))
        path = QPainterPath()
        path.moveTo(x0 + 4, y0 + bh - 10)
        path.lineTo(x0 + 4, y0 + bh - 28)
        path.lineTo(x0 + bw - 4, y0 + 6)
        path.lineTo(x0 + bw - 4, y0 + bh - 10)
        path.closeSubpath()
        p.setBrush(body_c.darker(112)); p.setPen(QPen(acc, 1.5))
        p.drawPath(path)
        for k in range(1, slots):
            xk = x0 + 4 + (bw - 8) * (0.28 + 0.44 * k / slots)
            y_top = y0 + bh - 28 - (y0 + bh - 28 - (y0 + 6)) * ((xk - x0 - 4) / (bw - 8))
            p.setPen(QPen(acc, 1.3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(int(xk), int(y_top + 3), int(xk), int(y0 + bh - 12))
        p.setPen(Qt.PenStyle.NoPen); p.setBrush(body_c)
        p.drawRoundedRect(QRectF(x0, y0 + bh - 10, bw, 9), 2.5, 2.5)
        p.setPen(QPen(txt_c, 2.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(int(x0 + 11), int(y0 + bh - 19), int(x0 + 33), int(y0 + bh - 19))
        # 文本
        x = x0 + bw + 12
        p.setPen(t.c("text"))
        p.setFont(th.font(13, 600))
        nm = QFontMetrics(th.font(13, 600)).elidedText(d.get("name", ""), Qt.TextElideMode.ElideRight, max(20, int(w - x - 10)))
        p.drawText(QRectF(x, 14, w - x - 10, 22), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), nm)
        p.setPen(t.c("text_mute"))
        p.setFont(th.font(11))
        nn = f"{['单格', '两格', '三格'][slots - 1]} · {d.get('width', 0):.0f}×{d.get('row_depth', 0) * slots:.0f}×{d.get('back_height', 0):.0f} mm"
        p.drawText(QRectF(x, 36, w - x - 10, 18), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), nn)
        p.setPen(t.accent if self._selected else t.c("text_dim"))
        p.setFont(th.font(11, 500))
        p.drawText(QRectF(x, 54, w - x - 10, 18), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
                   "已应用" if self._selected else "点击应用模板")
        p.end()


class BoxPage(_ModelingBase):
    def __init__(self, state, parent=None):
        super().__init__(state, parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.splitter.setHandleWidth(5)
        self.splitter.setChildrenCollapsible(False)
        # 左：模板
        self.left = glass.GlassPanel(self.splitter)
        self.left.setObjectName("bxPanel")
        self.left.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.left.setMinimumWidth(252)
        ll = QVBoxLayout(self.left)
        ll.setContentsMargins(0, 0, 0, 0); ll.setSpacing(0)
        hd = QWidget(self.left); hd.setFixedHeight(46)
        hl = QHBoxLayout(hd); hl.setContentsMargins(14, 0, 10, 0); hl.setSpacing(6)
        ic = QLabel(hd); ic.setPixmap(icons.pixmap("box", th.theme().accent, 16)); hl.addWidget(ic)
        tt = QLabel("名片座模板", hd); tt.setFont(th.font(13, 600)); tt.setObjectName("bxTitle"); hl.addWidget(tt)
        hl.addStretch(1)
        ll.addWidget(hd)
        ln = QFrame(self.left); ln.setFixedHeight(1); ln.setObjectName("bxLine"); ll.addWidget(ln)
        self.tpl_scroll = ScrollPanel(self.left, margins=(10, 10, 10, 10), spacing=8)
        ll.addWidget(self.tpl_scroll, 1)
        self._cards: dict[str, _HolderCard] = {}
        for key, data in CARDBOX_TEMPLATES.items():
            card = _HolderCard(key, data)
            card.clicked.connect(self._on_tpl)
            self.tpl_scroll.vbox.addWidget(card)
            self._cards[key] = card
        note = QLabel("名片座（斜插式名片架）：单格 / 两格 / 三格阶梯式斜靠位，名片向后斜靠、前挡边防滑；前面板可加字（凸出、镶嵌平色或凹刻）。宽度、每格深度、前面板 / 背板高度、台阶升高、斜靠角度、壁厚、底板与圆角均可调。", self.tpl_scroll.content)
        note.setWordWrap(True); note.setFont(th.font(11)); note.setStyleSheet(f"color: {th.theme().text_mute}; background: transparent; padding: 4px 2px;")
        self.tpl_scroll.vbox.addWidget(note)
        self.tpl_scroll.vbox.addStretch(1)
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
        # 右：参数
        self.panel = BoxParamsPanel(state, self.splitter)
        self.splitter.addWidget(self.left)
        self.splitter.addWidget(self.center)
        self.splitter.addWidget(self.panel)
        self.splitter.setStretchFactor(0, 0); self.splitter.setStretchFactor(1, 1); self.splitter.setStretchFactor(2, 0)
        self.splitter.setSizes([278, 842, 360])
        lay.addWidget(self.splitter)
        self._attach_viewport(self.viewport)
        self.panel.exportRequested.connect(lambda: self.window().open_export_dialog())
        state.paramsChanged.connect(self._sync_tpl)
        state.documentChanged.connect(self._sync_tpl)
        state.themeChanged.connect(self._sync_theme)
        self._sync_theme()
        self._sync_tpl()

    def _sync_theme(self):
        t = th.theme()
        self.left.setStyleSheet(f"#bxPanel {{ background: transparent; border: none; }}"
                                f"#bxTitle {{ color: {t.text}; background: transparent; }} #bxLine {{ background: {th.rgba(t.border_strong, 0.55)}; }}")
        self.left.update()

    def _on_tpl(self, key: str):
        if self.state.kind != "box":
            self.state.new_document("box", template=key)
            return
        self.state.apply_box_template(key)

    def _sync_tpl(self, *args):
        cur = self.state.params.get("template") if self.state.kind == "box" else None
        for k, c in self._cards.items():
            c.set_selected(k == cur)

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
        if self.state.kind != "box":
            return
        if res is None or not res.parts:
            self.empty_hint.setGeometry(0, 0, self.viewport.width(), self.viewport.height())
            msg = "在左侧选择名片座模板（单格 / 两格 / 三格），或在右侧输入前面文字与尺寸。"
            if res is not None and res.errors:
                msg = res.errors[0].message
            self.empty_hint.set_text("名片座制作", msg)
            self.empty_hint.show(); self.empty_hint.raise_()
        else:
            self.empty_hint.hide()
