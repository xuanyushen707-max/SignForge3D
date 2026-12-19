"""从图片识别警示牌：分析结果对话框（颜色 / 形状 / 图案 / 文字 / 浮雕方式）。"""
from __future__ import annotations

from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QPixmap, QPainter, QColor, QPen, QBrush
from PySide6.QtWidgets import QDialog, QVBoxLayout, QHBoxLayout, QLabel, QFrame, QWidget, QLineEdit, QSizePolicy

from . import theme as th
from .widgets import FluentButton, FluentComboBox, NumberBox, SegmentControl, make_field_row
from core.signs_engine import SHAPES, ICONS
from core.image_sign import analyze_sign_image


class _SwatchRow(QWidget):
    def __init__(self, palette, parent=None):
        super().__init__(parent)
        self._palette = palette
        self.setFixedHeight(34)
        self.setMinimumWidth(410)

    def sizeHint(self):
        return QSize(420, 34)

    def paintEvent(self, e):
        t = th.theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        x = 0.0
        for hexv, share in self._palette[:4]:
            r = 24
            p.setPen(QPen(t.c("border_strong"), 1.0))
            p.setBrush(QColor(hexv))
            p.drawRoundedRect(int(x), 3, r, r, 6, 6)
            p.setPen(t.c("text_dim"))
            p.setFont(th.font(10, 500, mono=True))
            p.drawText(int(x + r + 5), 12, hexv)
            p.setFont(th.font(9))
            p.setPen(t.c("text_mute"))
            p.drawText(int(x + r + 5), 26, f"{int(round(share * 100))}%")
            x += r + 78
        p.end()


class ImageSignDialog(QDialog):
    """显示图片识别结果并可调整后应用到警示牌。"""

    def __init__(self, state, image_path: str, parent=None):
        super().__init__(parent)
        self.state = state
        self.image_path = image_path
        self.analysis = analyze_sign_image(image_path)
        self.setWindowTitle("从图片识别警示牌颜色与图案")
        self.setModal(True)
        self.setMinimumWidth(720)
        t = th.theme()
        self.setStyleSheet(
            f"QDialog {{ background: {t.bg2}; }} QLabel {{ color: {t.text}; background: transparent; }} "
            f"#dlgTitle {{ color: {t.text}; font-size: 17px; font-weight: 600; background: transparent; }} "
            f"#dlgSub {{ color: {t.text_dim}; font-size: 12px; background: transparent; }} "
            f"#dlgCard {{ background: {t.card}; border: 1px solid {t.border}; border-radius: 10px; }} "
            f"#dlgMuted {{ color: {t.text_mute}; font-size: 11px; background: transparent; }} "
            f"QLineEdit {{ background: {t.field}; color: {t.text}; border: 1px solid {t.border}; border-radius: 6px; padding: 6px 9px; font-size: 13px; }} "
            f"QLineEdit:focus {{ border: 1px solid {t.accent}; }}")
        a = self.analysis
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 20, 22, 18)
        root.setSpacing(12)
        tl = QLabel("从图片识别警示牌颜色与图案", self); tl.setObjectName("dlgTitle"); root.addWidget(tl)
        sub = QLabel(f"图片：{image_path.split(chr(92))[-1].split('/')[-1]} · {a['image_size'][0]}×{a['image_size'][1]} px · "
                     f"识别形状：{SHAPES.get(a['shape'], a['shape'])}（填充率 {a['fill']:.2f}）· {a['note']}", self)
        sub.setObjectName("dlgSub"); sub.setWordWrap(True); root.addWidget(sub)
        body = QHBoxLayout(); body.setSpacing(14); root.addLayout(body, 1)
        # 左：图片预览
        left = QFrame(self); left.setObjectName("dlgCard"); left.setFixedWidth(300)
        ll = QVBoxLayout(left); ll.setContentsMargins(10, 10, 10, 10)
        pm = QPixmap(image_path)
        if not pm.isNull():
            pm = pm.scaled(280, 260, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            img_lbl = QLabel(left); img_lbl.setPixmap(pm); img_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            ll.addWidget(img_lbl)
        src = QLabel("原图", left); src.setObjectName("dlgMuted"); src.setAlignment(Qt.AlignmentFlag.AlignCenter); ll.addWidget(src)
        body.addWidget(left)
        # 右：识别结果与选项
        right = QFrame(self); right.setObjectName("dlgCard")
        rl = QVBoxLayout(right); rl.setContentsMargins(16, 14, 16, 14); rl.setSpacing(9)
        pal = _SwatchRow(a["palette"], right); rl.addWidget(make_field_row("识别主色", pal, "按占比排序的主色板（K-means 聚类）", parent=right))
        self.cb_shape = FluentComboBox([v for v in SHAPES.values()], right)
        self._shape_keys = list(SHAPES.keys())
        self.cb_shape.setCurrentIndex(max(0, self._shape_keys.index(a["shape"]) if a["shape"] in self._shape_keys else 0))
        rl.addWidget(make_field_row("标牌形状", self.cb_shape, parent=right))
        self.cb_icon = FluentComboBox([v for v in ICONS.values()], right)
        self._icon_keys = list(ICONS.keys())
        self.cb_icon.setCurrentIndex(max(0, self._icon_keys.index(a["icon"]) if a["icon"] in self._icon_keys else 0))
        rl.addWidget(make_field_row("识别图案", self.cb_icon, "根据主色/强调色推测的矢量图案，可手动更改", parent=right))
        self.ed_text = QLineEdit(str(state.params.get("text", "注意安全") or "注意安全"), right)
        rl.addWidget(make_field_row("标牌文字", self.ed_text, "图片识别不做 OCR，请确认或输入文字（多行用换行）", parent=right))
        sz_row = QWidget(right); sh = QHBoxLayout(sz_row); sh.setContentsMargins(0, 0, 0, 0); sh.setSpacing(6)
        self.nb_w = NumberBox(float(a["suggest_width"]), 60, 600, 5, 0, "mm", sz_row, 86)
        self.nb_h = NumberBox(float(a["suggest_height"]), 60, 400, 5, 0, "mm", sz_row, 86)
        self._aspect = float(a["aspect"] or 1.0)
        self._lock_aspect = True
        self.nb_w.valueEdited.connect(self._on_w)
        sh.addWidget(self.nb_w); sh.addWidget(QLabel("×", sz_row)); sh.addWidget(self.nb_h); sh.addStretch(1)
        rl.addWidget(make_field_row("标牌尺寸", sz_row, "已按图片比例给出建议值，可修改", parent=right))
        self.seg_relief = SegmentControl([("raised", "凸出浮雕"), ("inlay", "镶嵌平齐"), ("engraved", "凹刻内嵌")], "raised", right)
        self.seg_relief.setMinimumWidth(300)
        rl.addWidget(make_field_row("彩色浮雕方式", self.seg_relief, "凸出：彩色图形高出板面；镶嵌：嵌入与板面平齐；凹刻：嵌入并低于板面", parent=right))
        cols = QLabel(f"主色 → 底板 {a['plate_color']} · 强调色 → 边框/图标 {a['border_color']} · 文字 {a['text_color']}", right)
        cols.setObjectName("dlgMuted"); cols.setWordWrap(True); rl.addWidget(cols)
        rl.addStretch(1)
        body.addWidget(right, 1)
        btns = QHBoxLayout(); btns.setSpacing(8); btns.addStretch(1)
        b_cancel = FluentButton("取消", "secondary", None, self, height=34); b_cancel.clicked.connect(self.reject)
        b_ok = FluentButton("应用到警示牌", "primary", "export", self, height=34); b_ok.clicked.connect(self.accept)
        btns.addWidget(b_cancel); btns.addWidget(b_ok)
        root.addLayout(btns)

    def _on_w(self, v: float):
        if self._lock_aspect and self._aspect > 0:
            self._lock_aspect = False
            self.nb_h.setValue(float(v) / self._aspect)
            self._lock_aspect = True

    def values(self) -> dict:
        a = self.analysis
        return {
            "shape": self._shape_keys[self.cb_shape.currentIndex()],
            "icon": self._icon_keys[self.cb_icon.currentIndex()],
            "icon2": "none",
            "text": self.ed_text.text(),
            "width": float(self.nb_w.value()),
            "height": float(self.nb_h.value()),
            "plate_color": a["plate_color"],
            "border_color": a["border_color"],
            "text_color": a["text_color"],
            "icon_color": a["icon_color"],
            "relief_mode": self.seg_relief.current(),
            "plate_mode": False,
            "border_enabled": True,
            "font_id": "msyhbd.ttc#0",
            "source_image": self.image_path,
        }
