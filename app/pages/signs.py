"""警示牌制作工作区：模板库 + 3D 视口 + 参数面板。"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal, QRectF, QSize, QEvent
from PySide6.QtGui import QPainter, QPen, QColor, QFontMetrics, QPainterPath
from PySide6.QtWidgets import QWidget, QHBoxLayout, QVBoxLayout, QSplitter, QLabel, QFrame, QScrollArea

from .. import theme as th
from .. import icons
from .. import glass
from ..widgets import show_toast, ScrollPanel
from ..param_panels import SignParamsPanel
from ..viewport import Viewport
from core.signs_engine import SIGN_TEMPLATES
from .modeling import _ModelingBase, EmptyHint


class _TemplateCard(QWidget):
    clicked = Signal(str)

    def __init__(self, key: str, data: dict, parent=None):
        super().__init__(parent)
        self.key = key
        self.data = data
        self._selected = False
        self._hover = False
        self.setFixedHeight(94)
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
        p.setPen(QPen(th.qcolor(t.accent) if self._selected else t.c("border"), 1.6 if self._selected else 1.0))
        p.drawRoundedRect(r, 10, 10)
        # 左侧缩略图
        d = self.data
        tx, ty, tw, th_ = 12, 14, 76, 52
        shape = d.get("shape", "rounded_rect")
        path = QPainterPath()
        if shape == "circle":
            path.addEllipse(QRectF(tx, ty, tw, th_))
        elif shape == "triangle":
            path.moveTo(tx + tw / 2, ty); path.lineTo(tx + tw, ty + th_); path.lineTo(tx, ty + th_); path.closeSubpath()
        else:
            path.addRoundedRect(QRectF(tx, ty, tw, th_), 8 if shape == "rounded_rect" else 2, 8 if shape == "rounded_rect" else 2)
        p.setBrush(QColor(d.get("plate_color", "#2B3440")))
        p.setPen(QPen(QColor(d.get("border_color", "#2F7BFF")), 2.4))
        p.drawPath(path)
        # 缩略文字条
        p.setPen(QPen(QColor(d.get("text_color", "#FFFFFF")), 3.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        if shape == "triangle":
            p.drawLine(int(tx + tw * 0.34), int(ty + th_ * 0.72), int(tx + tw * 0.66), int(ty + th_ * 0.72))
        else:
            p.drawLine(int(tx + tw * 0.42), int(ty + th_ * 0.5), int(tx + tw * 0.58), int(ty + th_ * 0.5))
            p.drawLine(int(tx + tw * 0.3), int(ty + th_ * 0.68), int(tx + tw * 0.7), int(ty + th_ * 0.68))
        # 文本
        x = tx + tw + 12
        p.setPen(t.c("text"))
        p.setFont(th.font(13, 600))
        nm_txt = QFontMetrics(th.font(13, 600)).elidedText(d.get("name", ""), Qt.TextElideMode.ElideRight, max(20, int(w - x - 10)))
        p.drawText(QRectF(x, 16, w - x - 10, 22), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), nm_txt)
        p.setPen(t.c("text_mute"))
        p.setFont(th.font(11))
        shape_name = {"rounded_rect": "圆角矩形", "rect": "矩形", "circle": "圆形", "triangle": "三角形"}.get(shape, "")
        p.drawText(QRectF(x, 38, w - x - 10, 18), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), f"{shape_name} · {d.get('width', 0):.0f}×{d.get('height', 0):.0f}")
        p.setPen(t.c("text_dim") if not self._selected else th.qcolor(t.accent))
        p.setFont(th.font(11, 500))
        p.drawText(QRectF(x, 58, w - x - 10, 18), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), "已应用" if self._selected else "点击应用模板")


class SignPage(_ModelingBase):
    def __init__(self, state, parent=None):
        super().__init__(state, parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.splitter.setHandleWidth(5)
        self.splitter.setChildrenCollapsible(False)
        # 左：模板库
        self.left = glass.GlassPanel(self.splitter)
        self.left.setObjectName("tplPanel")
        self.left.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.left.setMinimumWidth(230)
        ll = QVBoxLayout(self.left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(0)
        hd = QWidget(self.left); hd.setFixedHeight(46)
        hl = QHBoxLayout(hd); hl.setContentsMargins(14, 0, 10, 0); hl.setSpacing(6)
        ic = QLabel(hd); ic.setPixmap(icons.pixmap("sign", th.theme().accent, 16)); hl.addWidget(ic)
        tt = QLabel("标牌与钥匙牌模板", hd); tt.setFont(th.font(13, 600)); tt.setObjectName("tplTitle"); hl.addWidget(tt)
        hl.addStretch(1)
        ll.addWidget(hd)
        ln = QFrame(self.left); ln.setFixedHeight(1); ln.setObjectName("tplLine"); ll.addWidget(ln)
        self.tpl_scroll = ScrollPanel(self.left, margins=(10, 10, 10, 10), spacing=8)
        ll.addWidget(self.tpl_scroll, 1)
        self._cards: dict[str, _TemplateCard] = {}
        for key, data in SIGN_TEMPLATES.items():
            card = _TemplateCard(key, data)
            card.clicked.connect(self._on_template_card)
            self.tpl_scroll.vbox.addWidget(card)
            self._cards[key] = card
        note = QLabel("模板仅为设计起点，未经标准核验不得声称符合任何强制安全标识标准。钥匙牌 / 钥匙扣模板已带默认挂环孔，可自由修改文字、尺寸与颜色；车牌尺寸请核对当地法规。", self.tpl_scroll.content)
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
        self.sign_panel = SignParamsPanel(state, self.splitter)
        self.splitter.addWidget(self.left)
        self.splitter.addWidget(self.center)
        self.splitter.addWidget(self.sign_panel)
        self.splitter.setStretchFactor(0, 0); self.splitter.setStretchFactor(1, 1); self.splitter.setStretchFactor(2, 0)
        self.splitter.setSizes([250, 870, 360])
        lay.addWidget(self.splitter)
        self._attach_viewport(self.viewport)
        self.sign_panel.templateRequested.connect(self._on_template_card)
        self.sign_panel.imageImportRequested.connect(self._on_image_import)
        self.sign_panel.pickModeRequested.connect(self._set_pick_mode)
        self.sign_panel.exportRequested.connect(lambda: self.window().open_export_dialog())
        state.paramsChanged.connect(self._sync_template_selection)
        state.documentChanged.connect(self._sync_template_selection)
        state.themeChanged.connect(self._sync_theme)
        self._sync_theme()
        self._sync_template_selection()

    def _on_image_import(self):
        from PySide6.QtWidgets import QFileDialog
        from ..image_import import ImageSignDialog
        from ..widgets import show_toast
        path, _ = QFileDialog.getOpenFileName(self, "选择警示牌图片", "", "图片文件 (*.png *.jpg *.jpeg *.bmp *.webp)")
        if not path:
            return
        try:
            dlg = ImageSignDialog(self.state, path, self.window())
        except Exception as exc:
            show_toast(self.window(), f"图片识别失败：{exc}", "error")
            return
        if dlg.exec() == 1:
            vals = dlg.values()
            st = self.state
            if st.kind != "sign":
                return
            st.apply_sign_overrides(vals, "从图片识别生成警示牌")
            show_toast(self.window(), f"已按图片识别结果生成：{vals['relief_mode']} · {vals['icon']} · {vals['plate_color']}", "success", 3200)

    def _sync_theme(self):
        t = th.theme()
        self.left.setStyleSheet(f"#tplPanel {{ background: transparent; border: none; }}"
                                f"#tplTitle {{ color: {t.text}; background: transparent; }} #tplLine {{ background: {th.rgba(t.border_strong, 0.55)}; }}")
        self.left.update()

    def _on_template_card(self, key: str):
        if self.state.kind != "sign":
            self.state.new_document("sign", template=key)
            return
        self.state.apply_sign_template(key)

    def _sync_template_selection(self, *args):
        cur = self.state.params.get("template") if self.state.kind == "sign" else None
        for k, card in self._cards.items():
            card.set_selected(k == cur)

    def eventFilter(self, obj, ev):
        if obj is self.viewport and ev.type() == QEvent.Type.Resize:
            self.empty_hint.setGeometry(0, 0, self.viewport.width(), self.viewport.height())
        return super().eventFilter(obj, ev)

    def _refresh_empty(self):
        res = self.state.result
        if self.state.kind != "sign":
            return
        if res is None or not res.parts:
            self.empty_hint.setGeometry(0, 0, self.viewport.width(), self.viewport.height())
            msg = "在左侧选择模板，或在右侧输入文字与尺寸参数。"
            if res is not None and res.errors:
                msg = res.errors[0].message
            self.empty_hint.set_text("创建警示牌 / 标识牌", msg)
            self.empty_hint.show(); self.empty_hint.raise_()
        else:
            self.empty_hint.hide()

    def _on_surface_picked(self, pid: str, x: float, y: float, z: float, nx: float, ny: float, nz: float):
        st = self.state
        if self._pick_mode != "mount":
            return
        # 立牌灯箱时：将落点沿装配姿态反变换回标牌平面坐标（世界 (X, Y, Z) ← 局部 (x, -z, y + sh + H/2)）
        stand = st.params.get("stand") or {}
        if stand.get("enabled"):
            sh = float(stand.get("height", 18.0))
            H = float(st.params.get("height", 140.0))
            lx = x
            ly = z - sh - H / 2.0
            # 仅接受标牌正面/背面（世界 Y 方向的面）
            if abs(nz) > 0.5:
                show_toast(self.window(), "立牌灯箱请在标牌正面/背面点击放置孔位。", "warning")
                return
            if abs(ny) < 0.5:
                show_toast(self.window(), "请在标牌板面上点击放置孔位。", "warning")
                return
            x, y = lx, ly
            li = self._find_letter_at(x, y) if self._plate_contains(x, y) else 0
        else:
            if abs(nz) <= 0.5:
                show_toast(self.window(), "请在标牌底板正面/背面点击放置孔位。", "warning")
                return
            li = self._find_letter_at(x, y)
            if li is None:
                show_toast(self.window(), "请在标牌底板范围内点击放置孔位。", "warning")
                return
        mid = st.add_mount(0, x, y)
        self._set_pick_mode(None)
        if mid:
            show_toast(self.window(), f"已在标牌添加孔位（{x:.1f}, {y:.1f}）", "success")

    def _plate_contains(self, x: float, y: float) -> bool:
        res = self.state.result
        if res is None:
            return False
        W, H = float(self.state.params.get("width", 260)), float(self.state.params.get("height", 140))
        return abs(x) <= W / 2.0 + 0.01 and abs(y) <= H / 2.0 + 0.01

    def _on_point_picked(self, x: float, y: float, z: float):
        st = self.state
        if self._pick_mode != "mount":
            return
        if (st.params.get("stand") or {}).get("enabled"):
            show_toast(self.window(), "立牌灯箱请在标牌正面/背面点击放置孔位。", "warning")
            return
        li = self._find_letter_at(x, y)
        if li is None:
            show_toast(self.window(), "请在标牌底板范围内点击放置孔位。", "warning")
            return
        mid = st.add_mount(0, x, y)
        self._set_pick_mode(None)
        if mid:
            show_toast(self.window(), f"已在标牌添加孔位（{x:.1f}, {y:.1f}）", "success")
