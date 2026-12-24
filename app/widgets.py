"""自研 Fluent Design 控件库（PySide6 原生自绘，未使用/复制 GPL 组件源码）。"""
from __future__ import annotations

from typing import Callable, Iterable

from PySide6.QtCore import (Qt, QSize, QRectF, QPointF, QEasingCurve, QVariantAnimation, QTimer,
                            Signal, QEvent, QPropertyAnimation)
from PySide6.QtGui import (QPainter, QColor, QPen, QBrush, QFontMetrics, QPainterPath, QLinearGradient,
                           QFont, QGuiApplication, QCursor, QKeyEvent)
from PySide6.QtWidgets import (QWidget, QPushButton, QAbstractButton, QLabel, QFrame, QVBoxLayout,
                               QHBoxLayout, QSizePolicy, QComboBox, QListView, QLineEdit, QScrollArea,
                               QColorDialog, QGraphicsOpacityEffect, QApplication, QSpinBox, QDoubleSpinBox)

from . import theme as th
from . import icons
from . import glass


def _round_rect_path(x: float, y: float, w: float, h: float, r: float) -> QPainterPath:
    p = QPainterPath()
    p.addRoundedRect(QRectF(x, y, w, h), r, r)
    return p


# ================================================================ 按钮

class FluentButton(QPushButton):
    """Fluent 风格按钮：primary / accent / secondary / subtle / ghost / danger。"""

    def __init__(self, text: str = "", variant: str = "secondary", icon_name: str | None = None,
                 parent: QWidget | None = None, height: int = 34, icon_size: int = 17, min_width: int | None = None):
        super().__init__(text, parent)
        self.variant = variant
        self.icon_name = icon_name
        self.icon_size = icon_size
        self._h = height
        self._hover = 0.0
        self._pressed = False
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(140)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_anim)
        self.setFixedHeight(height)
        self.setFont(th.font(13, 500 if variant in ("primary", "accent") else 400))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        if min_width:
            self.setMinimumWidth(min_width)
        self._update_width()

    def _update_width(self):
        fm = QFontMetrics(self.font())
        w = fm.horizontalAdvance(self.text())
        if self.icon_name and self.text():
            w += self.icon_size + 7
        w += 30
        if self.minimumWidth() < w or self.maximumWidth() == 16777215:
            self.setFixedWidth(max(w, self.minimumWidth()))
            self.updateGeometry()

    def setText(self, text: str):
        super().setText(text)
        self._update_width()

    def set_icon_name(self, name: str | None):
        self.icon_name = name
        self._update_width()
        self.update()

    def _on_anim(self, v):
        self._hover = float(v)
        self.update()

    def enterEvent(self, e):
        self._anim.stop(); self._anim.setStartValue(self._hover); self._anim.setEndValue(1.0); self._anim.start()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._anim.stop(); self._anim.setStartValue(self._hover); self._anim.setEndValue(0.0); self._anim.start()
        super().leaveEvent(e)

    def mousePressEvent(self, e):
        self._pressed = True
        self.update()
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        self._pressed = False
        self.update()
        super().mouseReleaseEvent(e)

    def _colors(self):
        t = th.theme()
        v = self.variant
        if v in ("primary", "accent"):
            base = t.c("accent"); hov = t.c("accent_hover"); prs = t.c("accent_press")
            fg = t.c("on_accent"); border = QColor(0, 0, 0, 0)
        elif v == "subtle":
            base = QColor(0, 0, 0, 0); hov = t.c("card_hover"); prs = t.c("card_press")
            fg = t.c("text"); border = QColor(0, 0, 0, 0)
        elif v == "ghost":
            base = QColor(0, 0, 0, 0); hov = t.c("accent", 0.12); prs = t.c("accent", 0.20)
            fg = t.c("accent"); border = QColor(0, 0, 0, 0)
        elif v == "danger":
            base = t.c("error"); hov = t.c("error").lighter(112); prs = t.c("error").darker(112)
            fg = QColor("#FFFFFF"); border = QColor(0, 0, 0, 0)
        elif v == "outline":
            base = QColor(0, 0, 0, 0); hov = t.c("accent", 0.10); prs = t.c("accent", 0.18)
            fg = t.c("text"); border = t.c("border_strong")
        else:  # secondary
            base = t.c("card"); hov = t.c("card_hover"); prs = t.c("card_press")
            fg = t.c("text"); border = t.c("border")
        if self._pressed and self.isEnabled():
            return prs, fg, border
        col = base
        if self._hover > 0:
            col = QColor(
                int(base.red() + (hov.red() - base.red()) * self._hover),
                int(base.green() + (hov.green() - base.green()) * self._hover),
                int(base.blue() + (hov.blue() - base.blue()) * self._hover),
                int(base.alpha() + (hov.alpha() - base.alpha()) * self._hover),
            )
        return col, fg, border

    def paintEvent(self, e):
        t = th.theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        v = self.variant
        radius = min(self.height() / 2.0, 13.0)
        if not self.isEnabled():
            p.setOpacity(0.42)
        pressed = self._pressed and self.isEnabled()
        hov = 1.0 if pressed else float(self._hover)
        if v in ("primary", "accent"):
            glass.paint_glass(p, r, radius, t, tone="accent", hover=hov, shadow=True)
            fg = QColor("#FFFFFF")
        elif v == "danger":
            glass.paint_glass(p, r, radius, t, tone="danger", hover=hov, shadow=True)
            fg = QColor("#FFFFFF")
        elif v == "secondary":
            glass.paint_glass(p, r, radius, t, tone="pill", hover=hov, shadow=False)
            fg = t.c("text")
        elif v == "outline":
            glass.paint_glass(p, r, radius, t, tone="field", hover=hov, shadow=False)
            fg = t.c("text")
        elif v == "subtle":
            if hov > 0.01:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(t.c("text", (0.085 if t.dark else 0.065) * hov))
                p.drawRoundedRect(r, radius, radius)
            fg = t.c("text")
        elif v == "ghost":
            if hov > 0.01:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(t.c("accent", 0.15 * hov))
                p.drawRoundedRect(r, radius, radius)
            fg = t.c("accent")
        else:
            glass.paint_glass(p, r, radius, t, tone="pill", hover=hov, shadow=False)
            fg = t.c("text")
        if pressed:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, 32 if t.dark else 20))
            p.drawRoundedRect(r, radius, radius)
        if self.hasFocus() and v in ("primary", "accent", "danger", "secondary", "outline"):
            p.setPen(QPen(t.c("accent", 0.75), 1.6))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(r.adjusted(-0.5, -0.5, 0.5, 0.5), radius + 1, radius + 1)
        # icon + text
        fm = QFontMetrics(self.font())
        text = self.text()
        tw = fm.horizontalAdvance(text)
        isz = self.icon_size
        total = tw + (isz + 7 if self.icon_name and text else (isz if self.icon_name else 0))
        x = (self.width() - total) / 2.0
        cy = self.height() / 2.0
        if self.icon_name:
            pm = icons.pixmap(self.icon_name, fg.name(), isz)
            p.drawPixmap(int(round(x)), int(round(cy - isz / 2.0)), pm)
            x += isz + (7 if text else 0)
        if text:
            p.setPen(fg)
            p.setFont(self.font())
            p.drawText(QRectF(x, 0, tw + 4, self.height()), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), text)
        p.end()

    def sizeHint(self):
        fm = QFontMetrics(self.font())
        w = fm.horizontalAdvance(self.text()) + (self.icon_size + 7 if self.icon_name and self.text() else (self.icon_size if self.icon_name else 0)) + 30
        return QSize(w, self._h)


class IconButton(QPushButton):
    """方形/圆形图标按钮，可切换选中态。"""

    def __init__(self, icon_name: str, tooltip: str = "", size: int = 32, icon_size: int = 17,
                 checkable: bool = False, parent: QWidget | None = None, radius: int = 7):
        super().__init__(parent)
        self.icon_name = icon_name
        self.icon_size = icon_size
        self._hover = 0.0
        self._radius = radius
        self._bg_on = False
        self.setFixedSize(size, size)
        self.setCheckable(checkable)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(tooltip)
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(130)
        self._anim.valueChanged.connect(lambda v: (setattr(self, "_hover", float(v)), self.update()))

    def set_icon_name(self, name: str):
        self.icon_name = name
        self.update()

    def enterEvent(self, e):
        self._anim.stop(); self._anim.setStartValue(self._hover); self._anim.setEndValue(1.0); self._anim.start()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._anim.stop(); self._anim.setStartValue(self._hover); self._anim.setEndValue(0.0); self._anim.start()
        super().leaveEvent(e)

    def paintEvent(self, e):
        t = th.theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        rad = float(self._radius) + 2.0
        checked = self.isChecked()
        hover = 1.0 if self.isDown() else float(self._hover)
        if checked:
            glass.paint_glass(p, r, rad, t, tone="accent", hover=hover, shadow=False)
            fg = QColor("#FFFFFF")
        elif hover > 0.01 and self.isEnabled():
            glass.paint_glass(p, r, rad, t, tone="pill", hover=hover, shadow=False)
            fg = t.c("accent") if self.isDown() else t.c("text")
        else:
            fg = t.c("accent") if self.isDown() else t.c("text_dim")
        if not self.isEnabled():
            p.setOpacity(0.4)
        pm = icons.pixmap(self.icon_name, fg.name(), self.icon_size)
        p.drawPixmap((self.width() - self.icon_size) // 2, (self.height() - self.icon_size) // 2, pm)
        p.end()


# ================================================================ 开关

class ToggleSwitch(QAbstractButton):
    def __init__(self, parent: QWidget | None = None, checked: bool = False):
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setFixedSize(40, 22)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._pos = 1.0 if checked else 0.0
        self._hover = 0.0
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(170)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(lambda v: (setattr(self, "_pos", float(v)), self.update()))
        self._hanim = QVariantAnimation(self)
        self._hanim.setDuration(120)
        self._hanim.valueChanged.connect(lambda v: (setattr(self, "_hover", float(v)), self.update()))
        self.toggled.connect(self._animate)

    def _animate(self, checked: bool):
        self._anim.stop()
        self._anim.setStartValue(self._pos)
        self._anim.setEndValue(1.0 if checked else 0.0)
        self._anim.start()

    def enterEvent(self, e):
        self._hanim.stop(); self._hanim.setStartValue(self._hover); self._hanim.setEndValue(1.0); self._hanim.start()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hanim.stop(); self._hanim.setStartValue(self._hover); self._hanim.setEndValue(0.0); self._hanim.start()
        super().leaveEvent(e)

    def paintEvent(self, e):
        t = th.theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = self.width(), self.height()
        r = QRectF(0.5, 0.5, w - 1, h - 1)
        rad = (h - 1) / 2.0
        pos = self._pos
        if pos < 0.02:
            og = QLinearGradient(0, 0, 0, h)
            if t.dark:
                og.setColorAt(0.0, QColor(255, 255, 255, 46 + int(16 * self._hover)))
                og.setColorAt(1.0, QColor(255, 255, 255, 26 + int(10 * self._hover)))
                ob = QColor(255, 255, 255, 72)
            else:
                og.setColorAt(0.0, QColor(92, 118, 152, 62 + int(14 * self._hover)))
                og.setColorAt(1.0, QColor(92, 118, 152, 42 + int(10 * self._hover)))
                ob = QColor(255, 255, 255, 165)
            p.setPen(QPen(ob, 1.0))
            p.setBrush(QBrush(og))
            p.drawRoundedRect(r, rad, rad)
        else:
            off = t.c("border_strong") if not t.dark else QColor("#33415F")
            on = t.c("accent")
            mix_c = QColor(int(off.red() + (on.red() - off.red()) * pos),
                           int(off.green() + (on.green() - off.green()) * pos),
                           int(off.blue() + (on.blue() - off.blue()) * pos))
            glass.paint_glass(p, r, rad, t, tone="accent", accent=mix_c, hover=self._hover, shadow=False)
        knob_d = h - 6.0
        if self._hover > 0.01 and self.isEnabled():
            knob_d += 2.0 * self._hover
        kx = 3.0 + (w - 6.0 - (h - 6.0)) * pos - (knob_d - (h - 6.0)) / 2.0
        ky = (h - knob_d) / 2.0
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 4, 12, 78 if t.dark else 46))
        p.drawEllipse(QRectF(kx + 0.5, ky + 1.6, knob_d, knob_d))
        kg = QLinearGradient(kx, ky, kx, ky + knob_d)
        kg.setColorAt(0.0, QColor("#FFFFFF"))
        kg.setColorAt(0.55, QColor("#F4F8FE") if t.dark else QColor("#FFFFFF"))
        kg.setColorAt(1.0, QColor("#D8E4F6") if t.dark else QColor("#E7EFFA"))
        p.setBrush(QBrush(kg))
        p.setPen(QPen(QColor(255, 255, 255, 190), 1.0))
        p.drawEllipse(QRectF(kx, ky, knob_d, knob_d))
        p.end()


# ================================================================ 滑块

class FluentSlider(QWidget):
    valueChanged = Signal(float)
    editingFinished = Signal(float)

    def __init__(self, minimum: float = 0.0, maximum: float = 100.0, value: float = 0.0, step: float = 1.0,
                 decimals: int = 0, parent: QWidget | None = None):
        super().__init__(parent)
        self._min, self._max, self._step, self._dec = float(minimum), float(maximum), float(step), int(decimals)
        self._value = self._clamp(float(value))
        self._hover = 0.0
        self._drag = False
        self.setFixedHeight(26)
        self.setMinimumWidth(80)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._hanim = QVariantAnimation(self)
        self._hanim.setDuration(120)
        self._hanim.valueChanged.connect(lambda v: (setattr(self, "_hover", float(v)), self.update()))

    def value(self) -> float:
        return self._value

    def _clamp(self, v: float) -> float:
        v = max(self._min, min(self._max, v))
        if self._step > 0:
            v = self._min + round((v - self._min) / self._step) * self._step
        return round(v, self._dec + 4)

    def setValue(self, v: float, emit: bool = True):
        v = self._clamp(float(v))
        if abs(v - self._value) < 1e-9:
            return
        self._value = v
        self.update()
        if emit:
            self.valueChanged.emit(v)

    def setRange(self, mn: float, mx: float):
        self._min, self._max = float(mn), float(mx)
        self._value = self._clamp(self._value)
        self.update()

    def _pos_to_val(self, x: float) -> float:
        pad = 9.0
        w = max(1.0, self.width() - 2 * pad)
        t = max(0.0, min(1.0, (x - pad) / w))
        return self._min + t * (self._max - self._min)

    def _val_to_x(self) -> float:
        pad = 9.0
        w = max(1.0, self.width() - 2 * pad)
        t = 0.0 if self._max <= self._min else (self._value - self._min) / (self._max - self._min)
        return pad + t * w

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._drag = True
            self.setValue(self._pos_to_val(e.position().x()))
            self.update()
            e.accept()

    def mouseMoveEvent(self, e):
        if self._drag:
            self.setValue(self._pos_to_val(e.position().x()))
            e.accept()

    def mouseReleaseEvent(self, e):
        if self._drag:
            self._drag = False
            self.setValue(self._pos_to_val(e.position().x()))
            self.editingFinished.emit(self._value)
            self.update()
            e.accept()

    def wheelEvent(self, e):
        e.ignore()

    def keyPressEvent(self, e: QKeyEvent):
        if e.key() in (Qt.Key.Key_Left, Qt.Key.Key_Down):
            self.setValue(self._value - self._step); self.editingFinished.emit(self._value)
        elif e.key() in (Qt.Key.Key_Right, Qt.Key.Key_Up):
            self.setValue(self._value + self._step); self.editingFinished.emit(self._value)
        else:
            super().keyPressEvent(e)

    def enterEvent(self, e):
        self._hanim.stop(); self._hanim.setStartValue(self._hover); self._hanim.setEndValue(1.0); self._hanim.start()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hanim.stop(); self._hanim.setStartValue(self._hover); self._hanim.setEndValue(0.0); self._hanim.start()
        super().leaveEvent(e)

    def paintEvent(self, e):
        t = th.theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        cy = self.height() / 2.0
        pad = 10.0
        x0, x1 = pad, self.width() - pad
        tr = QRectF(x0, cy - 3.0, x1 - x0, 6.0)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(t.c("text", 0.10 if t.dark else 0.12))
        p.drawRoundedRect(tr, 3.0, 3.0)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(t.c("text", 0.08 if t.dark else 0.10), 1.0))
        p.drawRoundedRect(tr, 3.0, 3.0)
        xv = self._val_to_x()
        if xv > x0 + 1:
            grad = QLinearGradient(x0, 0, xv, 0)
            grad.setColorAt(0.0, t.c("accent").lighter(112))
            grad.setColorAt(1.0, t.c("accent_hover"))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(grad))
            p.drawRoundedRect(QRectF(x0, cy - 3.0, xv - x0, 6.0), 3.0, 3.0)
            p.setBrush(QColor(255, 255, 255, 72))
            p.drawRoundedRect(QRectF(x0 + 2.0, cy - 2.4, max(0.0, xv - x0 - 4.0), 1.7), 0.85, 0.85)
        r = 7.2 + 1.1 * self._hover + (0.9 if self._drag else 0.0)
        if self._hover > 0.01 or self._drag:
            hov = 1.0 if self._drag else self._hover
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(t.c("accent", 0.20 * hov))
            p.drawEllipse(QPointF(xv, cy), r + 6, r + 6)
            p.setBrush(t.c("accent", 0.14 * hov))
            p.drawEllipse(QPointF(xv, cy), r + 3, r + 3)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 4, 12, 82 if t.dark else 46))
        p.drawEllipse(QPointF(xv + 0.4, cy + 1.5), r, r)
        kg = QLinearGradient(xv, cy - r, xv, cy + r)
        kg.setColorAt(0.0, QColor("#FFFFFF"))
        kg.setColorAt(1.0, QColor("#D9E5F8") if t.dark else QColor("#EEF4FC"))
        p.setBrush(QBrush(kg))
        p.setPen(QPen(t.c("accent", 0.9), 2.0))
        p.drawEllipse(QPointF(xv, cy), r, r)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(t.c("accent"))
        p.drawEllipse(QPointF(xv, cy), r - 4.0, r - 4.0)
        p.end()


# ================================================================ 数值输入框

class NumberBox(QWidget):
    valueEdited = Signal(float)

    def __init__(self, value: float = 0.0, minimum: float = -1e9, maximum: float = 1e9, step: float = 1.0,
                 decimals: int = 1, unit: str = "", parent: QWidget | None = None, width: int = 92):
        super().__init__(parent)
        self._min, self._max, self._step, self._dec, self._unit = float(minimum), float(maximum), float(step), int(decimals), unit
        self._value = float(value)
        self._focused = False
        self._error = False
        self.setFixedSize(width, 30)
        self.setFocusProxy(self)
        self._edit = QLineEdit(self)
        self._edit.setFrame(False)
        self._edit.setStyleSheet("QLineEdit { background: transparent; border: none; padding: 0; color: %s; font-size: 13px; }" % th.theme().text)
        self._edit.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
        self._edit.editingFinished.connect(self._commit)
        self._edit.installEventFilter(self)
        self._apply_text()

    def value(self) -> float:
        return self._value

    def setValue(self, v: float, emit: bool = False):
        v = max(self._min, min(self._max, float(v)))
        changed = abs(v - self._value) > 1e-12
        self._value = v
        self._error = False
        self._apply_text()
        if changed and emit:
            self.valueEdited.emit(v)

    def setRange(self, mn: float, mx: float):
        self._min, self._max = float(mn), float(mx)

    def setSuffix(self, unit: str):
        self._unit = unit
        self.update()

    def _fmt(self, v: float) -> str:
        if self._dec <= 0:
            return f"{v:.0f}"
        s = f"{v:.{self._dec}f}"
        return s

    def _apply_text(self):
        self._edit.setText(self._fmt(self._value))
        self._layout_children()

    def _layout_children(self):
        fm_unit = QFontMetrics(th.font(11))
        uw = (fm_unit.horizontalAdvance(self._unit) + 8) if self._unit else 4
        self._edit.setGeometry(9, 5, self.width() - 9 - uw - 4, self.height() - 10)
        self.update()

    def _commit(self):
        txt = self._edit.text().strip().replace("，", ".").replace(",", "")
        try:
            v = float(txt)
            self._error = False
        except ValueError:
            v = self._value
            self._error = True
        v = max(self._min, min(self._max, v))
        changed = abs(v - self._value) > 1e-12
        self._value = v
        self._apply_text()
        if changed:
            self.valueEdited.emit(v)

    def eventFilter(self, obj, ev):
        if obj is self._edit:
            if ev.type() == QEvent.Type.FocusIn:
                self._focused = True
                QTimer.singleShot(0, self._edit.selectAll)
                self.update()
            elif ev.type() == QEvent.Type.FocusOut:
                self._focused = False
                self.update()
            elif ev.type() == QEvent.Type.KeyPress:
                k = ev.key()
                if k in (Qt.Key.Key_Up, Qt.Key.Key_Down):
                    d = self._step if k == Qt.Key.Key_Up else -self._step
                    self.setValue(self._value + d, emit=True)
                    self._edit.selectAll()
                    return True
                if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                    self._commit()
                    self._edit.selectAll()
                    return True
        return super().eventFilter(obj, ev)

    def wheelEvent(self, e):
        if self._edit.hasFocus():
            d = self._step if e.angleDelta().y() > 0 else -self._step
            self.setValue(self._value + d, emit=True)
            e.accept()
        else:
            e.ignore()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._edit.setFocus()
            self._edit.selectAll()
            e.accept()

    def paintEvent(self, e):
        t = th.theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        glass.paint_glass(p, r, 10.0, t, tone="field", hover=1.0 if self._focused else 0.0, shadow=False,
                          tint=(t.error if self._error else t.accent))
        if self._error or self._focused:
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(t.c("error") if self._error else t.c("accent"), 1.5))
            p.drawRoundedRect(r, 10.0, 10.0)
        self._edit.setStyleSheet("QLineEdit { background: transparent; border: none; padding: 0; color: %s; font-size: 13px; }" % t.text)
        if self._unit:
            p.setPen(t.c("text_mute"))
            p.setFont(th.font(11))
            fm = QFontMetrics(th.font(11))
            uw = fm.horizontalAdvance(self._unit)
            p.drawText(QRectF(self.width() - uw - 9, 0, uw + 2, self.height()), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), self._unit)
        p.end()


# ================================================================ 下拉选择

class FluentComboBox(QComboBox):
    def __init__(self, items: Iterable[str] | None = None, parent: QWidget | None = None, height: int = 32):
        super().__init__(parent)
        self._h = height
        self.setView(QListView())
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(height)
        self.setFont(th.font(13))
        self.view().setFont(th.font(13))
        self.view().window().setWindowFlags(Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint)
        self.view().window().setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.view().setMouseTracking(True)
        self.setMaxVisibleItems(12)
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(4)
        if items:
            self.addItems(list(items))
        self._hover = 0.0
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(120)
        self._anim.valueChanged.connect(lambda v: (setattr(self, "_hover", float(v)), self.update()))

    def sizeHint(self):
        fm = QFontMetrics(self.font())
        return QSize(max(110, int(fm.horizontalAdvance(self.currentText())) + 46), self._h)

    def minimumSizeHint(self):
        return QSize(92, self._h)

    def enterEvent(self, e):
        self._anim.stop(); self._anim.setStartValue(self._hover); self._anim.setEndValue(1.0); self._anim.start()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._anim.stop(); self._anim.setStartValue(self._hover); self._anim.setEndValue(0.0); self._anim.start()
        super().leaveEvent(e)

    def _popup_qss(self) -> str:
        # 弹出列表是独立的顶层 Popup 窗口，受父级局部样式表影响时应用级 QSS 不会生效，
        # 这里显式设置不透明圆角背景，避免列表项文字透出下方界面导致看不清。
        t = th.theme()
        return (f"QAbstractItemView {{ background-color: {t.card}; color: {t.text}; border: 1px solid {t.border_strong}; border-radius: 12px; "
                f"padding: 6px; selection-background-color: {th.rgba(t.accent, 0.30)}; selection-color: {t.text}; outline: none; font-size: 13px; }} "
                f"QAbstractItemView::item {{ padding: 7px 10px; border-radius: 7px; min-height: 24px; }} "
                f"QAbstractItemView::item:hover {{ background-color: {th.rgba(t.accent, 0.16)}; }} "
                f"QAbstractItemView::item:selected {{ background-color: {th.rgba(t.accent, 0.30)}; color: {t.text}; }}")

    def showPopup(self):
        w = self.view().window()
        w.setStyleSheet(self._popup_qss())
        w.setFont(th.font(13))
        super().showPopup()

    def paintEvent(self, e):
        t = th.theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        rad = min(self.height() / 2.0, 12.0)
        glass.paint_glass(p, r, rad, t, tone="field", hover=self._hover, shadow=False)
        if self.hasFocus() or self._hover > 0.5:
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(t.c("accent", 0.88 if self.hasFocus() else 0.38), 1.4 if self.hasFocus() else 1.0))
            p.drawRoundedRect(r, rad, rad)
        p.setPen(t.c("text"))
        p.setFont(self.font())
        fm = QFontMetrics(self.font())
        text = fm.elidedText(self.currentText(), Qt.TextElideMode.ElideRight, self.width() - 38)
        p.drawText(QRectF(11, 0, self.width() - 36, self.height()), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), text)
        pm = icons.pixmap("chevron-down", t.text_dim, 13)
        p.drawPixmap(self.width() - 24, (self.height() - 13) // 2, pm)
        p.end()


# ================================================================ 分段控件

class SegmentControl(QWidget):
    changed = Signal(str)

    def __init__(self, options: list[tuple[str, str]], current: str | None = None, parent: QWidget | None = None, height: int = 32):
        super().__init__(parent)
        self._options = list(options)
        self._current = current if current is not None else (options[0][0] if options else "")
        self._hover_idx = -1
        self._indicator = float(self._index_of(self._current))
        self.setFixedHeight(height)
        self.setMinimumWidth(120)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(180)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(lambda v: (setattr(self, "_indicator", float(v)), self.update()))
        self.setMouseTracking(True)

    def _index_of(self, key: str) -> int:
        for i, (k, _) in enumerate(self._options):
            if k == key:
                return i
        return 0

    def current(self) -> str:
        return self._current

    def setCurrent(self, key: str, emit: bool = False):
        if key == self._current and abs(self._indicator - self._index_of(key)) < 1e-6:
            return
        self._current = key
        idx = self._index_of(key)
        self._anim.stop()
        self._anim.setStartValue(self._indicator)
        self._anim.setEndValue(float(idx))
        self._anim.start()
        if emit:
            self.changed.emit(key)

    def _idx_at(self, x: float) -> int:
        if not self._options:
            return -1
        return max(0, min(len(self._options) - 1, int(x / (self.width() / len(self._options)))))

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self._options:
            idx = self._idx_at(e.position().x())
            key = self._options[idx][0]
            if key != self._current:
                self.setCurrent(key, emit=True)
            e.accept()

    def mouseMoveEvent(self, e):
        idx = self._idx_at(e.position().x())
        if idx != self._hover_idx:
            self._hover_idx = idx
            self.update()

    def leaveEvent(self, e):
        self._hover_idx = -1
        self.update()

    def paintEvent(self, e):
        t = th.theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        n = max(1, len(self._options))
        r = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        rad = (self.height() - 1) / 2.0
        glass.paint_glass(p, r, rad, t, tone="field", shadow=False)
        seg_w = (self.width() - 6) / n
        ind_x = 3 + self._indicator * seg_w
        ind = QRectF(ind_x, 3, seg_w, self.height() - 6)
        glass.paint_glass(p, ind, (self.height() - 7) / 2.0, t, tone="accent", shadow=True, rim=0.9)
        p.setFont(th.font(12, 600))
        for i, (k, label) in enumerate(self._options):
            rect = QRectF(3 + i * seg_w, 0, seg_w, self.height())
            selected_t = max(0.0, 1.0 - abs(self._indicator - i))
            col = th.qcolor(t.text_dim)
            if self._hover_idx == i and i != self._index_of(self._current):
                col = th.qcolor(t.text)
            if selected_t > 0:
                wc = th.qcolor(t.on_accent)
                col = QColor(int(col.red() + (wc.red() - col.red()) * selected_t), int(col.green() + (wc.green() - col.green()) * selected_t), int(col.blue() + (wc.blue() - col.blue()) * selected_t))
            p.setPen(col)
            p.drawText(rect, int(Qt.AlignmentFlag.AlignCenter), label)
        p.end()


# ================================================================ 折叠卡片

class CollapsibleCard(QFrame):
    toggled = Signal(bool)

    def __init__(self, title: str, icon_name: str | None = None, expanded: bool = True,
                 parent: QWidget | None = None, summary: str = ""):
        super().__init__(parent)
        self._title = title
        self._icon = icon_name
        self._summary = summary
        self._expanded = expanded
        self._hover_header = False
        self._flash = 0.0
        self.setObjectName("card")
        self._root = QVBoxLayout(self)
        self._root.setContentsMargins(0, 0, 0, 0)
        self._root.setSpacing(0)
        self._header = _CardHeader(self)
        self._header.clicked.connect(self.toggle)
        self._header.installEventFilter(self)
        self._root.addWidget(self._header)
        self._body = QWidget(self)
        self._body_layout = QVBoxLayout(self._body)
        self._body_layout.setContentsMargins(14, 2, 14, 14)
        self._body_layout.setSpacing(10)
        self._root.addWidget(self._body)
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(200)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_anim)
        self._flash_anim = QVariantAnimation(self)
        self._flash_anim.setDuration(650)
        self._flash_anim.valueChanged.connect(lambda v: (setattr(self, "_flash", float(v)), self.update()))
        self._body.setVisible(expanded)
        self._header.set_expanded(expanded)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)

    @property
    def body_layout(self) -> QVBoxLayout:
        return self._body_layout

    def add_widget(self, w: QWidget):
        self._body_layout.addWidget(w)

    def add_layout(self, l):
        self._body_layout.addLayout(l)

    def is_expanded(self) -> bool:
        return self._expanded

    def set_summary(self, text: str):
        self._summary = text
        self._header._summary = text
        self._header.update()

    def set_title(self, text: str):
        self._title = text
        self._header._title = text
        self._header.update()

    def toggle(self):
        self.set_expanded(not self._expanded, animate=True)
        self.toggled.emit(self._expanded)

    def set_expanded(self, expanded: bool, animate: bool = True):
        if expanded == self._expanded and self._body.isVisible() == expanded:
            return
        self._expanded = expanded
        self._header.set_expanded(expanded)
        self._anim.stop()
        if not animate:
            self._body.setVisible(expanded)
            self._body.setMaximumHeight(16777215 if expanded else 0)
            self.updateGeometry()
            return
        if expanded:
            self._body.setVisible(True)
            start = 0
            end = self._body.sizeHint().height()
        else:
            start = self._body.height()
            end = 0
        self._anim.setStartValue(float(start))
        self._anim.setEndValue(float(end))
        self._anim.start()

    def _on_anim(self, v):
        h = int(float(v))
        if self._expanded:
            self._body.setMaximumHeight(max(0, h) if h < self._body.sizeHint().height() else 16777215)
        else:
            self._body.setMaximumHeight(max(0, h))
            if h <= 0:
                self._body.setVisible(False)

    def flash(self):
        self._flash_anim.stop()
        self._flash_anim.setStartValue(0.0)
        self._flash_anim.setKeyValueAt(0.25, 1.0)
        self._flash_anim.setEndValue(0.0)
        self._flash_anim.start()

    def eventFilter(self, obj, ev):
        if obj is self._header:
            if ev.type() == QEvent.Type.Enter:
                self._hover_header = True; self._header.update()
            elif ev.type() == QEvent.Type.Leave:
                self._hover_header = False; self._header.update()
        return super().eventFilter(obj, ev)

    def resizeEvent(self, e):
        super().resizeEvent(e)

    def paintEvent(self, e):
        t = th.theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(3.0, 2.0, self.width() - 6.0, self.height() - 8.0)
        glass.paint_glass(p, r, 16.0, t, tone="card", hover=(0.55 if self._hover_header else 0.0), shadow=True)
        if self._flash > 0:
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(t.c("accent", 0.85 * self._flash), 1.6))
            p.drawRoundedRect(r, 16.0, 16.0)
        p.end()


class _CardHeader(QWidget):
    clicked = Signal()

    def __init__(self, card: CollapsibleCard):
        super().__init__(card)
        self._card = card
        self._title = card._title
        self._summary = card._summary
        self._expanded = True
        self._hover = 0.0
        self.setFixedHeight(42)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_expanded(self, v: bool):
        self._expanded = v
        self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(e)

    def enterEvent(self, e):
        self._hover = 1.0; self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover = 0.0; self.update()
        super().leaveEvent(e)

    def paintEvent(self, e):
        t = th.theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        card = self._card
        # 顶部圆角高亮
        if self._hover > 0:
            path = QPainterPath()
            path.addRoundedRect(QRectF(4.0, 2.5, self.width() - 8, self.height() - 3), 14, 14)
            p.setClipPath(path)
            p.fillRect(self.rect(), t.c("text", 0.035))
        x = 14
        if card._icon:
            pm = icons.pixmap(card._icon, t.accent if card._expanded else t.text_dim, 16)
            p.drawPixmap(x, (self.height() - 16) // 2, pm)
            x += 23
        p.setPen(t.c("text"))
        p.setFont(th.font(13, 600))
        fm = QFontMetrics(th.font(13, 600))
        p.drawText(QRectF(x, 0, self.width() - x - 60, self.height()), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), self._title)
        tw = fm.horizontalAdvance(self._title)
        if self._summary:
            p.setPen(t.c("text_mute"))
            p.setFont(th.font(11))
            sx = x + tw + 10
            sfm = QFontMetrics(th.font(11))
            p.drawText(QRectF(sx, 0, self.width() - sx - 42, self.height()), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
                       sfm.elidedText(self._summary, Qt.TextElideMode.ElideRight, max(10, int(self.width() - sx - 42))))
        # chevron
        pm = icons.pixmap("chevron-down" if self._expanded else "chevron-right", t.text_mute, 15)
        p.drawPixmap(self.width() - 28, (self.height() - 15) // 2, pm)
        p.end()


# ================================================================ 颜色选择

PRESET_COLORS = [
    "#2C8EC4", "#1F6FEB", "#2F7BFF", "#4C8FFF", "#7C5CFF", "#B05CE6",
    "#E05297", "#D64545", "#F25853", "#F2994A", "#F5A524", "#F2C94C",
    "#3FA66A", "#36C97E", "#14B8A6", "#22B8CF", "#1E4E79", "#22324A",
    "#2B3440", "#5A6472", "#9AA3AD", "#D7F3FF", "#E8F4FF", "#F2F4F7",
    "#FFFFFF", "#C9A86A", "#8D6E63", "#6D4C41", "#1F2328", "#000000",
]


class ColorPickerButton(QWidget):
    colorChanged = Signal(str)

    def __init__(self, color: str = "#2F7BFF", parent: QWidget | None = None, allow_alpha: bool = False):
        super().__init__(parent)
        self._color = th.normalize_hex(color)
        self._hover = False
        self._popup: _ColorPopup | None = None
        self.setFixedHeight(30)
        self.setMinimumWidth(112)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("点击选择颜色（实时更新模型预览）")

    def color(self) -> str:
        return self._color

    def set_color(self, color: str, emit: bool = False):
        color = th.normalize_hex(color)
        if color == self._color:
            return
        self._color = color
        self.update()
        if emit:
            self.colorChanged.emit(color)

    def enterEvent(self, e):
        self._hover = True; self.update()

    def leaveEvent(self, e):
        self._hover = False; self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._open_popup()

    def _open_popup(self):
        if self._popup is not None:
            self._popup.close()
            return
        pop = _ColorPopup(self._color, self.window())
        pop.colorPicked.connect(self._on_picked)
        pop.closed.connect(self._on_popup_closed)
        from PySide6.QtCore import QPoint
        pos = self.mapToGlobal(QPoint(0, self.height() + 4))
        screen = QGuiApplication.screenAt(pos) or QGuiApplication.primaryScreen()
        geo = screen.availableGeometry()
        if pos.x() + pop.width() > geo.right():
            pos.setX(max(geo.left(), geo.right() - pop.width()))
        if pos.y() + pop.height() > geo.bottom():
            pos.setY(self.mapToGlobal(QPoint(0, 0)).y() - pop.height() - 4)
        pop.move(pos)
        pop.show()
        pop.raise_()
        self._popup = pop

    def _on_picked(self, color: str):
        self.set_color(color, emit=True)

    def _on_popup_closed(self):
        self._popup = None

    def paintEvent(self, e):
        t = th.theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        rad = min(self.height() / 2.0, 11.0)
        glass.paint_glass(p, r, rad, t, tone="field", hover=1.0 if self._hover else 0.0, shadow=False)
        if self._hover:
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(t.c("accent", 0.48), 1.2))
            p.drawRoundedRect(r, rad, rad)
        # 色块
        sw = QRectF(8, (self.height() - 16) / 2.0, 16, 16)
        p.setPen(QPen(QColor(255, 255, 255, 160), 1.4))
        p.setBrush(QColor(self._color))
        p.drawRoundedRect(sw, 5, 5)
        p.setPen(t.c("text"))
        p.setFont(th.font(12, 600, mono=True))
        p.drawText(QRectF(32, 0, self.width() - 50, self.height()), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), self._color.upper())
        pm = icons.pixmap("chevron-down", t.text_mute, 12)
        p.drawPixmap(self.width() - 21, (self.height() - 12) // 2, pm)
        p.end()


class _ColorPopup(QWidget):
    colorPicked = Signal(str)
    closed = Signal()

    def __init__(self, current: str, parent=None):
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._current = current
        t = th.theme()
        self.setFixedSize(268, 246)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(8)
        grid = QWidget(self)
        grid.setStyleSheet("background: transparent;")
        gl = QVBoxLayout(grid)
        gl.setContentsMargins(0, 0, 0, 0)
        gl.setSpacing(5)
        self._btns = []
        for row in range(5):
            hl = QHBoxLayout(); hl.setSpacing(5); hl.setContentsMargins(0, 0, 0, 0)
            for col in range(6):
                idx = row * 6 + col
                if idx < len(PRESET_COLORS):
                    b = _Swatch(PRESET_COLORS[idx], PRESET_COLORS[idx] == current.upper())
                    b.clicked.connect(self._pick)
                    hl.addWidget(b)
            gl.addLayout(hl)
        lay.addWidget(grid)
        self._edit = QLineEdit(current.upper(), self)
        self._edit.setFixedHeight(30)
        self._edit.setFont(th.font(12, 500, mono=True))
        self._edit.setPlaceholderText("#RRGGBB")
        self._edit.returnPressed.connect(self._apply_edit)
        lay.addWidget(self._edit)
        more = FluentButton("更多颜色…", "subtle", "palette", self, height=30)
        more.clicked.connect(self._more)
        lay.addWidget(more)

    def _pick(self, color: str):
        self._current = color
        self._edit.setText(color.upper())
        self.colorPicked.emit(color)

    def _apply_edit(self):
        txt = self._edit.text().strip()
        if not txt.startswith("#"):
            txt = "#" + txt
        if th.is_valid_hex(txt):
            self._pick(txt.upper())

    def _more(self):
        from PySide6.QtWidgets import QColorDialog
        col = QColorDialog.getColor(QColor(self._current), self, "选择自定义颜色")
        if col.isValid():
            self._pick(col.name().upper())
        self.close()

    def closeEvent(self, e):
        self.closed.emit()
        super().closeEvent(e)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            self.close()
        else:
            super().keyPressEvent(e)

    def paintEvent(self, e):
        t = th.theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        p.setBrush(t.c("card", 0.985))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(r, 16, 16)
        glass.paint_glass(p, r, 16.0, t, tone="menu", shadow=False)
        p.end()


class _Swatch(QWidget):
    clicked = Signal(str)

    def __init__(self, color: str, selected: bool = False):
        super().__init__()
        self._color = color
        self._selected = selected
        self._hover = False
        self.setFixedSize(35, 26)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(color)

    def enterEvent(self, e):
        self._hover = True; self.update()

    def leaveEvent(self, e):
        self._hover = False; self.update()

    def mouseReleaseEvent(self, e):
        self.clicked.emit(self._color)

    def paintEvent(self, e):
        t = th.theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(1, 1, self.width() - 2, self.height() - 2)
        if self._hover or self._selected:
            p.setPen(QPen(t.c("accent"), 2.0))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(r, 6, 6)
            r = r.adjusted(3, 3, -3, -3)
        p.setPen(QPen(QColor(0, 0, 0, 46), 1.0))
        p.setBrush(QColor(self._color))
        p.drawRoundedRect(r, 4, 4)
        p.end()


# ================================================================ 组合参数控件

class ParamSlider(QWidget):
    """标签 + 数值框 + 滑块的组合参数控件。"""
    valueChanged = Signal(float)

    def __init__(self, label: str, minimum: float, maximum: float, value: float, step: float = 1.0,
                 decimals: int = 1, unit: str = "mm", hint: str = "", parent: QWidget | None = None, value_width: int = 92):
        super().__init__(parent)
        self._key = ""
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(6)
        self._label = QLabel(label, self)
        self._label.setFont(th.font(12))
        if hint:
            self._label.setToolTip(hint)
            self.setToolTip(hint)
        top.addWidget(self._label)
        top.addStretch(1)
        self.box = NumberBox(value, minimum, maximum, step, decimals, unit, self, width=value_width)
        top.addWidget(self.box)
        lay.addLayout(top)
        self.slider = FluentSlider(minimum, maximum, value, step, decimals, self)
        lay.addWidget(self.slider)
        self.slider.valueChanged.connect(self._on_slider)
        self.box.valueEdited.connect(self._on_box)
        self._sync_theme()

    def _sync_theme(self):
        self._label.setStyleSheet(f"color: {th.theme().text_dim}; background: transparent;")

    def _on_slider(self, v: float):
        self.box.setValue(v)
        self.valueChanged.emit(v)

    def _on_box(self, v: float):
        self.slider.setValue(v, emit=False)
        self.valueChanged.emit(v)

    def value(self) -> float:
        return self.box.value()

    def setValue(self, v: float, emit: bool = False):
        self.box.setValue(v)
        self.slider.setValue(v, emit=False)
        if emit:
            self.valueChanged.emit(v)

    def setRange(self, mn: float, mx: float):
        self.box.setRange(mn, mx)
        self.slider.setRange(mn, mx)


def make_field_row(label: str, widget: QWidget, hint: str = "", label_width: int = 92, parent: QWidget | None = None) -> QWidget:
    w = QWidget(parent)
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(8)
    lbl = QLabel(label, w)
    lbl.setFont(th.font(12))
    lbl.setStyleSheet(f"color: {th.theme().text_dim}; background: transparent;")
    if hint:
        lbl.setToolTip(hint)
    lay.addWidget(lbl)
    lay.addStretch(1)
    lay.addWidget(widget)
    return w


def make_toggle_row(label: str, toggle: ToggleSwitch, hint: str = "", parent: QWidget | None = None) -> QWidget:
    w = QWidget(parent)
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(8)
    col = QVBoxLayout(); col.setContentsMargins(0, 0, 0, 0); col.setSpacing(0)
    lbl = QLabel(label, w)
    lbl.setFont(th.font(12))
    lbl.setStyleSheet(f"color: {th.theme().text_dim}; background: transparent;")
    col.addWidget(lbl)
    if hint:
        hl = QLabel(hint, w)
        hl.setFont(th.font(11))
        hl.setStyleSheet(f"color: {th.theme().text_mute}; background: transparent;")
        hl.setWordWrap(True)
        col.addWidget(hl)
    lay.addLayout(col)
    lay.addStretch(1)
    lay.addWidget(toggle, 0, Qt.AlignmentFlag.AlignVCenter)
    return w


# ================================================================ 其他辅助

class Divider(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(1)
        self.setStyleSheet(f"background: {th.theme().border};")

    def paintEvent(self, e):
        t = th.theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        g = QLinearGradient(0, 0, self.width(), 0)
        g.setColorAt(0.0, t.c("border", 0.0))
        g.setColorAt(0.2, t.c("border", 0.75))
        g.setColorAt(0.8, t.c("border", 0.75))
        g.setColorAt(1.0, t.c("border", 0.0))
        p.fillRect(self.rect(), QBrush(g))
        p.end()


class ScrollPanel(QScrollArea):
    def __init__(self, parent=None, margins=(0, 0, 0, 0), spacing=10):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self.viewport().setAutoFillBackground(False)
        self.content = QWidget()
        self.content.setStyleSheet("background: transparent;")
        self.vbox = QVBoxLayout(self.content)
        self.vbox.setContentsMargins(*margins)
        self.vbox.setSpacing(spacing)
        self.setWidget(self.content)


class Toast(QWidget):
    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._text = ""
        self._kind = "info"
        self._effect = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self._effect)
        self._effect.setOpacity(0.0)
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(180)
        self._anim.valueChanged.connect(lambda v: self._effect.setOpacity(float(v)))
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._hide)
        self.hide()

    def show_message(self, text: str, kind: str = "info", duration: int = 2600):
        self._text = text
        self._kind = kind
        self.setFont(th.font(13, 500))
        fm = QFontMetrics(self.font())
        w = min(max(180, fm.horizontalAdvance(text) + 70), max(320, self.parent().width() - 80))
        self.setFixedSize(w, 40)
        self._reposition()
        self.show()
        self.raise_()
        self._anim.stop(); self._anim.setStartValue(self._effect.opacity()); self._anim.setEndValue(1.0); self._anim.start()
        self._timer.start(duration)
        self.update()

    def _reposition(self):
        pw = self.parent().width() if self.parent() else 800
        ph = self.parent().height() if self.parent() else 600
        self.move((pw - self.width()) // 2, ph - 74)

    def _hide(self):
        self._anim.stop(); self._anim.setStartValue(self._effect.opacity()); self._anim.setEndValue(0.0); self._anim.start()
        QTimer.singleShot(200, self.hide)

    def paintEvent(self, e):
        t = th.theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        p.setBrush(t.c("card", 0.95))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(r, r.height() / 2.0, r.height() / 2.0)
        glass.paint_glass(p, r, r.height() / 2.0, t, tone="menu", shadow=True)
        col = {"info": t.accent, "success": t.success, "warning": t.warning, "error": t.error}.get(self._kind, t.accent)
        icon_name = {"info": "info", "success": "check", "warning": "warning", "error": "error"}.get(self._kind, "info")
        pm = icons.pixmap(icon_name, col, 17)
        p.drawPixmap(14, (self.height() - 17) // 2, pm)
        p.setPen(t.c("text"))
        p.setFont(self.font())
        p.drawText(QRectF(40, 0, self.width() - 52, self.height()), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), self._text)
        p.end()


def show_toast(window: QWidget, text: str, kind: str = "info", duration: int = 2600):
    toast = getattr(window, "_toast", None)
    if toast is None or toast.parent() is not window:
        toast = Toast(window)
        window._toast = toast
    toast.show_message(text, kind, duration)


def refresh_theme(widget: QWidget):
    """主题切换后刷新所有自绘控件与样式。"""
    for w in [widget] + widget.findChildren(QWidget):
        try:
            if hasattr(w, "_sync_theme"):
                w._sync_theme()
            if isinstance(w, QLabel):
                continue
            w.update()
        except Exception:
            pass
    widget.update()


def open_color_dialog(parent, current: str, title: str = "选择颜色") -> str | None:
    col = QColorDialog.getColor(QColor(current), parent, title)
    if col.isValid():
        return col.name().upper()
    return None
