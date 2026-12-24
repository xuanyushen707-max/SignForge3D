"""班级班牌（侧向贴墙）工作区：样式预设 + 3D 视口 + 参数面板。"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal, QRectF, QEvent
from PySide6.QtGui import QPainter, QPen, QColor, QFontMetrics
from PySide6.QtWidgets import QWidget, QHBoxLayout, QVBoxLayout, QSplitter, QLabel, QFrame

from .. import theme as th
from .. import icons
from .. import glass
from ..widgets import ScrollPanel
from ..param_panels_extra import ClassplateParamsPanel
from ..viewport import Viewport
from core.classplate_engine import CLASSPLATE_STYLES
from .modeling import _ModelingBase, EmptyHint


class _StyleCard(QWidget):
    clicked = Signal(str)

    def __init__(self, key: str, data: dict, parent=None):
        super().__init__(parent)
        self.key = key
        self.data = data
        self._selected = False
        self._hover = False
        self.setFixedHeight(92)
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
        # 侧挂班牌缩略图：墙板 + 连接臂 + 板面（蓝本配色）
        d = self.data
        wx, wy = 14, 20
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(d.get("wall_color", "#2B3440")))
        p.drawRoundedRect(QRectF(wx, 16, 9, 52), 2, 2)
        p.setBrush(QColor(d.get("arm_color", "#2B3440")))
        p.drawRect(QRectF(wx + 9, 38, 10, 7))
        bx = wx + 18
        p.setBrush(QColor(d.get("board_color", "#1E4E79")))
        p.setPen(QPen(QColor(d.get("border_color", "#C9A86A")), 2.2))
        p.drawRoundedRect(QRectF(bx, wy, 64, 44), 5, 5)
        p.setPen(QPen(QColor(d.get("text_color", "#FFFFFF")), 3.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(int(bx + 16), int(wy + 20), int(bx + 48), int(wy + 20))
        p.setPen(QPen(QColor(d.get("sub_color", "#C9D6E8")), 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(int(bx + 22), int(wy + 30), int(bx + 42), int(wy + 30))
        # 文本
        x = bx + 64 + 12
        p.setPen(t.c("text"))
        p.setFont(th.font(13, 600))
        p.drawText(QRectF(x, 18, w - x - 8, 22), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), d.get("name", ""))
        p.setPen(t.c("text_mute"))
        p.setFont(th.font(11))
        p.drawText(QRectF(x, 40, w - x - 8, 18), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), "侧挂贴墙班牌")
        p.setPen(t.accent if self._selected else t.c("text_dim"))
        p.setFont(th.font(11, 500))
        p.drawText(QRectF(x, 58, w - x - 8, 18), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), "已应用" if self._selected else "点击应用配色")
        p.end()


class ClassplatePage(_ModelingBase):
    def __init__(self, state, parent=None):
        super().__init__(state, parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.splitter.setHandleWidth(5)
        self.splitter.setChildrenCollapsible(False)
        # 左：样式
        self.left = glass.GlassPanel(self.splitter)
        self.left.setObjectName("cpPanel")
        self.left.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.left.setMinimumWidth(236)
        ll = QVBoxLayout(self.left)
        ll.setContentsMargins(0, 0, 0, 0); ll.setSpacing(0)
        hd = QWidget(self.left); hd.setFixedHeight(46)
        hl = QHBoxLayout(hd); hl.setContentsMargins(14, 0, 10, 0); hl.setSpacing(6)
        ic = QLabel(hd); ic.setPixmap(icons.pixmap("classplate", th.theme().accent, 16)); hl.addWidget(ic)
        tt = QLabel("班牌配色样式", hd); tt.setFont(th.font(13, 600)); tt.setObjectName("cpTitle"); hl.addWidget(tt)
        hl.addStretch(1)
        ll.addWidget(hd)
        ln = QFrame(self.left); ln.setFixedHeight(1); ln.setObjectName("cpLine"); ll.addWidget(ln)
        self.style_scroll = ScrollPanel(self.left, margins=(10, 10, 10, 10), spacing=8)
        ll.addWidget(self.style_scroll, 1)
        self._cards: dict[str, _StyleCard] = {}
        for key, data in CLASSPLATE_STYLES.items():
            card = _StyleCard(key, data)
            card.clicked.connect(self._on_style)
            self.style_scroll.vbox.addWidget(card)
            self._cards[key] = card
        note = QLabel("版式自定义项（班级名 / 学校名 / 班训 / 双面浮雕 / 贴墙板与连接臂 / 安装孔）见右侧参数面板。", self.style_scroll.content)
        note.setWordWrap(True); note.setFont(th.font(11)); note.setStyleSheet(f"color: {th.theme().text_mute}; background: transparent; padding: 4px 2px;")
        self.style_scroll.vbox.addWidget(note)
        self.style_scroll.vbox.addStretch(1)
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
        self.panel = ClassplateParamsPanel(state, self.splitter)
        self.splitter.addWidget(self.left)
        self.splitter.addWidget(self.center)
        self.splitter.addWidget(self.panel)
        self.splitter.setStretchFactor(0, 0); self.splitter.setStretchFactor(1, 1); self.splitter.setStretchFactor(2, 0)
        self.splitter.setSizes([250, 870, 360])
        lay.addWidget(self.splitter)
        self._attach_viewport(self.viewport)
        self.panel.pickModeRequested.connect(self._set_pick_mode)
        self.panel.exportRequested.connect(lambda: self.window().open_export_dialog())
        state.paramsChanged.connect(self._sync_style)
        state.documentChanged.connect(self._sync_style)
        state.themeChanged.connect(self._sync_theme)
        self._sync_theme()
        self._sync_style()

    def _sync_theme(self):
        t = th.theme()
        self.left.setStyleSheet(f"#cpPanel {{ background: transparent; border: none; }}"
                                f"#cpTitle {{ color: {t.text}; background: transparent; }} #cpLine {{ background: {th.rgba(t.border_strong, 0.55)}; }}")
        self.left.update()

    def _on_style(self, key: str):
        self.state.apply_classplate_style(key)

    def _sync_style(self, *args):
        cur = self.state.params.get("style") if self.state.kind == "classplate" else None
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
        if self.state.kind != "classplate":
            return
        if res is None or not res.parts:
            self.empty_hint.setGeometry(0, 0, self.viewport.width(), self.viewport.height())
            msg = "在左侧选择配色样式，并在右侧设置班级名称、学校名称与贴墙安装参数。"
            if res is not None and res.errors:
                msg = res.errors[0].message
            self.empty_hint.set_text("班级侧挂班牌", msg)
            self.empty_hint.show(); self.empty_hint.raise_()
        else:
            self.empty_hint.hide()
