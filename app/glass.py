"""Apple Liquid Glass（液态玻璃）视觉工具：环境光背景 + 玻璃材质绘制。

全部基于 PySide6 原生 QPainter 自绘，未使用/复制任何第三方组件源码。
设计要点：
  * 深色：石墨蓝黑环境 + 蓝 / 靛紫 / 青 / 暖橙大色斑；面板为半透明玻璃，带左上镜面高光与
    右下折射色晕、1px 高光渐变描边、柔和投影与顶部内高光；
  * 浅色：乳白云雾 + 淡蓝 / 淡紫 / 蜜桃色斑；白色磨砂玻璃 + 白色高光边。
"""
from __future__ import annotations

from PySide6.QtCore import Qt, QRectF, QPointF, QEvent
from PySide6.QtGui import (QPainter, QPainterPath, QLinearGradient, QRadialGradient, QColor, QPen, QBrush, QRegion)
from PySide6.QtWidgets import QWidget

from . import theme as th


# ================================================================ 环境背景

def paint_ambient(p: QPainter, w: int, h: int, t=None) -> None:
    """绘制主窗口的液态玻璃环境背景（渐变底 + 柔和彩色光斑 + 顶部柔光）。"""
    t = t or th.theme()
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    g = QLinearGradient(0, 0, 0, max(1, h))
    g.setColorAt(0.0, QColor(t.ambient_top))
    g.setColorAt(0.52, QColor(t.ambient_mid))
    g.setColorAt(1.0, QColor(t.ambient_bot))
    p.fillRect(0, 0, w, h, QBrush(g))
    m = float(max(w, h))

    def orb(cx, cy, rad, color_hex, alpha):
        c = QColor(color_hex)
        rg = QRadialGradient(QPointF(cx, cy), max(1.0, rad))
        rg.setColorAt(0.0, QColor(c.red(), c.green(), c.blue(), int(alpha)))
        rg.setColorAt(0.42, QColor(c.red(), c.green(), c.blue(), int(alpha * 0.58)))
        rg.setColorAt(0.75, QColor(c.red(), c.green(), c.blue(), int(alpha * 0.20)))
        rg.setColorAt(1.0, QColor(c.red(), c.green(), c.blue(), 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(rg))
        p.drawEllipse(QPointF(cx, cy), rad, rad)

    if t.dark:
        orb(w * 0.06, h * 0.04, m * 0.64, t.orb1, 195)
        orb(w * 1.00, h * 0.16, m * 0.58, t.orb2, 160)
        orb(w * 0.02, h * 0.92, m * 0.62, t.orb3, 128)
        orb(w * 0.96, h * 0.90, m * 0.54, t.orb4, 72)
        orb(w * 0.52, h * 0.52, m * 0.66, t.orb2, 58)
    else:
        orb(w * 0.06, h * 0.04, m * 0.62, t.orb1, 135)
        orb(w * 1.00, h * 0.14, m * 0.55, t.orb2, 120)
        orb(w * 0.02, h * 0.94, m * 0.60, t.orb3, 95)
        orb(w * 0.98, h * 0.92, m * 0.52, t.orb4, 85)
        orb(w * 0.50, h * 0.52, m * 0.62, t.orb1, 40)
    # 顶部柔光 + 四角轻微压暗（景深）
    rg = QRadialGradient(QPointF(w * 0.5, h * 0.12), m * 0.85)
    rg.setColorAt(0.0, QColor(255, 255, 255, 22 if t.dark else 70))
    rg.setColorAt(1.0, QColor(255, 255, 255, 0))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(rg))
    p.drawRect(0, 0, w, h)
    if t.dark:
        vg = QLinearGradient(0, h * 0.62, 0, h)
        vg.setColorAt(0.0, QColor(0, 3, 10, 0))
        vg.setColorAt(1.0, QColor(0, 3, 10, 70))
        p.fillRect(0, 0, w, h, QBrush(vg))
    p.restore()


class AmbientWidget(QWidget):
    """主窗口根容器：自绘液态玻璃环境背景。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("ambientRoot")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)

    def paintEvent(self, e):
        p = QPainter(self)
        paint_ambient(p, self.width(), self.height())
        p.end()


# ================================================================ 玻璃材质

def _soft_shadow(p: QPainter, r: QRectF, radius: float, t, strength: float = 1.0, tint: QColor | None = None) -> None:
    """用多层低透明度圆角矩形模拟柔和投影（无模糊滤镜，性能友好）。"""
    p.save()
    if tint is not None:
        base = QColor(tint)
        max_a = 46 if t.dark else 52
    elif t.dark:
        base = QColor(0, 4, 14)
        max_a = 30
    else:
        base = QColor(52, 78, 118)
        max_a = 24
    layers = 7
    for i in range(layers):
        sp = i * 1.15
        a = int(max_a * strength * (1.0 - i / float(layers)) ** 1.4)
        if a <= 0:
            continue
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(base.red(), base.green(), base.blue(), a))
        p.drawRoundedRect(r.adjusted(-sp, -sp + 4.0, sp, sp + 4.0), radius + sp, radius + sp)
    p.restore()


def paint_glass(p: QPainter, rect, radius: float = 18.0, t=None, tone: str = "panel",
                hover: float = 0.0, opacity: float = 1.0, shadow: bool = True,
                tint: QColor | str | None = None, accent: QColor | str | None = None,
                rim: float = 1.0) -> None:
    """绘制一块液态玻璃材质。

    tone: panel / card / field / pill / menu / accent / danger
      panel  — 大面板（侧栏 / 参数面板 / 导航）
      card   — 卡片、分组
      field  — 输入框 / 下拉框 / 分段控件底
      pill   — 按钮 / 胶囊
      menu   — 浮层 / 弹窗
      accent — 科技蓝强调（主按钮 / 选中态）
      danger — 错误红强调
    """
    t = t or th.theme()
    r = QRectF(rect)
    radius = max(0.0, min(float(radius), r.width() / 2.0, r.height() / 2.0))
    dark = bool(t.dark)
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    if opacity < 0.999:
        p.setOpacity(max(0.0, p.opacity() * opacity))
    hover = max(0.0, min(1.0, float(hover)))
    inner = r.adjusted(0.75, 0.75, -0.75, -0.75)
    path = QPainterPath()
    path.addRoundedRect(inner, radius, radius)

    colored = tone in ("accent", "danger")
    if shadow:
        if colored:
            base_col = QColor(accent) if accent is not None else QColor(t.accent if tone == "accent" else t.error)
            _soft_shadow(p, inner, radius, t, strength=0.85, tint=base_col)
        else:
            _soft_shadow(p, inner, radius, t, strength=0.9 if tone in ("panel", "card", "menu") else 0.55)

    # ---- 1) 半透明底
    if colored:
        base_col = QColor(accent) if accent is not None else QColor(t.accent if tone == "accent" else t.error)
        g = QLinearGradient(inner.topLeft(), inner.bottomLeft())
        top_c = base_col.lighter(128 if dark else 112) if hover < 0.5 else base_col.lighter(140 if dark else 118)
        g.setColorAt(0.0, top_c)
        g.setColorAt(0.48, base_col)
        g.setColorAt(1.0, base_col.darker(124))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(g))
        p.drawPath(path)
    else:
        if dark:
            a_top, a_bot = {"panel": (28, 12), "card": (24, 11), "field": (26, 14), "pill": (32, 15),
                            "menu": (46, 34)}.get(tone, (24, 11))
            g = QLinearGradient(inner.topLeft(), inner.bottomLeft())
            g.setColorAt(0.0, QColor(255, 255, 255, int(min(255, a_top + 20 * hover))))
            g.setColorAt(0.52, QColor(228, 240, 255, int(min(255, (a_top + a_bot) / 2 + 12 * hover))))
            g.setColorAt(1.0, QColor(255, 255, 255, int(min(255, a_bot + 8 * hover))))
        else:
            a_top, a_bot = {"panel": (176, 126), "card": (196, 150), "field": (222, 192), "pill": (212, 172),
                            "menu": (248, 243)}.get(tone, (180, 130))
            g = QLinearGradient(inner.topLeft(), inner.bottomLeft())
            g.setColorAt(0.0, QColor(255, 255, 255, int(min(255, a_top + 10 * hover))))
            g.setColorAt(0.52, QColor(255, 255, 255, int(min(255, (a_top + a_bot) / 2))))
            g.setColorAt(1.0, QColor(255, 255, 255, int(a_bot)))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(g))
        p.drawPath(path)

    # ---- 2) 内部高光 / 折射色晕 / 顶部玻璃反光
    p.save()
    p.setClipPath(path)
    tint_c = QColor(tint) if tint is not None else QColor(t.accent)
    if not colored:
        # 左上镜面柔光
        r_sheen = max(inner.width(), inner.height()) * 0.95
        rg = QRadialGradient(QPointF(inner.left() + inner.width() * 0.16, inner.top() - inner.height() * 0.20), max(1.0, r_sheen))
        if dark:
            rg.setColorAt(0.0, QColor(255, 255, 255, 40 + int(22 * hover)))
            rg.setColorAt(0.34, QColor(196, 220, 255, 15 + int(8 * hover)))
            rg.setColorAt(1.0, QColor(255, 255, 255, 0))
        else:
            rg.setColorAt(0.0, QColor(255, 255, 255, 185))
            rg.setColorAt(0.38, QColor(255, 255, 255, 66))
            rg.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(rg))
        p.drawPath(path)
        # 右下折射色晕（玻璃厚度感）
        rg2 = QRadialGradient(QPointF(inner.right(), inner.bottom()), max(1.0, max(inner.width(), inner.height()) * 0.82))
        if dark:
            rg2.setColorAt(0.0, QColor(tint_c.red(), tint_c.green(), tint_c.blue(), 26 + int(14 * hover)))
            rg2.setColorAt(1.0, QColor(tint_c.red(), tint_c.green(), tint_c.blue(), 0))
        else:
            rg2.setColorAt(0.0, QColor(tint_c.red(), tint_c.green(), tint_c.blue(), 24))
            rg2.setColorAt(1.0, QColor(tint_c.red(), tint_c.green(), tint_c.blue(), 0))
        p.setBrush(QBrush(rg2))
        p.drawPath(path)
    # 顶部内高光条（玻璃厚度：上亮下透）
    gh = min(38.0, max(6.0, inner.height() * 0.42))
    gloss = QRectF(inner.left() + radius * 0.7, inner.top() + 1.0, max(0.0, inner.width() - radius * 1.4), gh)
    if gloss.width() > 2 and gloss.height() > 2:
        gg = QLinearGradient(gloss.topLeft(), gloss.bottomLeft())
        if colored:
            gg.setColorAt(0.0, QColor(255, 255, 255, 112))
            gg.setColorAt(0.45, QColor(255, 255, 255, 36))
            gg.setColorAt(1.0, QColor(255, 255, 255, 0))
        elif dark:
            gg.setColorAt(0.0, QColor(255, 255, 255, 44))
            gg.setColorAt(1.0, QColor(255, 255, 255, 0))
        else:
            gg.setColorAt(0.0, QColor(255, 255, 255, 150))
            gg.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.setBrush(QBrush(gg))
        p.setPen(Qt.PenStyle.NoPen)
        rr = min(12.0, gloss.height() / 2.0)
        p.drawRoundedRect(gloss, rr, rr)
    # 底部极淡反光（液态玻璃边缘厚度）
    if not colored and inner.height() > 18:
        bh = min(14.0, inner.height() * 0.25)
        hg = QLinearGradient(0, inner.bottom() - bh, 0, inner.bottom())
        if dark:
            hg.setColorAt(0.0, QColor(190, 220, 255, 0))
            hg.setColorAt(1.0, QColor(190, 220, 255, 22))
        else:
            hg.setColorAt(0.0, QColor(255, 255, 255, 0))
            hg.setColorAt(1.0, QColor(255, 255, 255, 90))
        p.setBrush(QBrush(hg))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRect(QRectF(inner.left(), inner.bottom() - bh, inner.width(), bh))
    p.restore()

    # ---- 3) 1px 高光渐变描边（左上亮 → 右下淡）
    if rim > 0.0:
        bg = QLinearGradient(inner.topLeft(), inner.bottomRight())
        if colored:
            bg.setColorAt(0.0, QColor(255, 255, 255, 172 if dark else 205))
            bg.setColorAt(0.42, QColor(255, 255, 255, 58))
            bg.setColorAt(1.0, QColor(0, 0, 0, 42))
            bw = 1.25
        elif dark:
            bg.setColorAt(0.0, QColor(255, 255, 255, 132 + int(36 * hover)))
            bg.setColorAt(0.36, QColor(210, 230, 255, 40 + int(18 * hover)))
            bg.setColorAt(1.0, QColor(255, 255, 255, 14))
            bw = 1.15
        else:
            bg.setColorAt(0.0, QColor(255, 255, 255, 242))
            bg.setColorAt(0.46, QColor(255, 255, 255, 128))
            bg.setColorAt(1.0, QColor(108, 140, 186, 108))
            bw = 1.1
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QBrush(bg), bw * rim))
        p.drawPath(path)
    p.restore()


def glass_group_rect(widget, margin: float = 2.0, radius: float = 20.0, top: bool = True, bottom: bool = True) -> QRectF:
    r = QRectF(margin, margin, max(1.0, widget.width() - 2 * margin), max(1.0, widget.height() - 2 * margin))
    if not top:
        r.setTop(-radius)
    if not bottom:
        r.setBottom(widget.height() + radius)
    return r


class GlassPanel(QWidget):
    """圆角玻璃面板容器：paintEvent 自绘液态玻璃，子控件保持透明背景。"""

    def __init__(self, parent=None, radius: float = 20.0, tone: str = "panel", margin: float = 2.0):
        super().__init__(parent)
        self._g_radius = radius
        self._g_tone = tone
        self._g_margin = margin

    def paintEvent(self, e):
        p = QPainter(self)
        paint_glass(p, QRectF(self._g_margin, self._g_margin, self.width() - 2 * self._g_margin,
                              self.height() - 2 * self._g_margin), self._g_radius, th.theme(), tone=self._g_tone)
        p.end()


class _ViewportBezel(QWidget):
    """视口内框高光描边（覆盖在视口之上、透明不挡鼠标），让圆角屏幕与玻璃框衔接自然。"""

    def __init__(self, frame):
        super().__init__(frame)
        self._frame = frame
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def paintEvent(self, e):
        f = self._frame
        t = f._clip_target
        if t is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        th_ = th.theme()
        r = QRectF(t.x() + 0.8, t.y() + 0.8, max(1.0, t.width() - 1.6), max(1.0, t.height() - 1.6))
        rad = min(f._inner_radius, r.width() / 2.0, r.height() / 2.0)
        g = QLinearGradient(r.topLeft(), r.bottomRight())
        if th_.dark:
            g.setColorAt(0.0, QColor(255, 255, 255, 120))
            g.setColorAt(0.42, QColor(205, 228, 255, 44))
            g.setColorAt(1.0, QColor(255, 255, 255, 24))
        else:
            g.setColorAt(0.0, QColor(255, 255, 255, 235))
            g.setColorAt(0.5, QColor(255, 255, 255, 125))
            g.setColorAt(1.0, QColor(105, 136, 178, 132))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QBrush(g), 1.5))
        p.drawRoundedRect(r, rad, rad)
        p.setPen(QPen(QColor(0, 0, 0, 48 if th_.dark else 26), 1.0))
        p.drawRoundedRect(r.adjusted(-1.0, -1.0, 1.0, 1.0), rad + 1.0, rad + 1.0)
        p.end()


class GlassFrame(QWidget):
    """视口外框：圆角液态玻璃边框容器（内部放 3D 视口，自动圆角裁切 + 玻璃内框描边）。

    视口通过 set_clip_target() 注册后：
      * 按圆角路径 setMask，四角不再以直角“刺”出玻璃圆角；
      * 外框绘制玻璃包边 + 内框底衬，上方叠加 1.5px 抗锯齿高光内框线，形成「玻璃包边 + 圆角屏幕」层次。
    """

    def __init__(self, parent=None, radius: float = 24.0, margin: float = 2.0, inner_radius: float = 16.0):
        super().__init__(parent)
        self._g_radius = radius
        self._g_margin = margin
        self._inner_radius = inner_radius
        self._clip_target = None
        self._bezel = None

    def set_clip_target(self, w):
        self._clip_target = w
        w.installEventFilter(self)
        self._bezel = _ViewportBezel(self)
        self._bezel.raise_()
        self._sync_clip()

    def _sync_clip(self):
        t = self._clip_target
        if t is None:
            return
        if t.width() > 2 and t.height() > 2:
            rad = min(self._inner_radius, t.width() / 2.0, t.height() / 2.0)
            path = QPainterPath()
            path.addRoundedRect(QRectF(0, 0, t.width(), t.height()), rad, rad)
            try:
                t.setMask(QRegion(path.toFillPolygon().toPolygon()))
            except Exception:
                pass
        if self._bezel is not None:
            self._bezel.setGeometry(self.rect())
            self._bezel.raise_()
            self._bezel.update()

    def eventFilter(self, obj, ev):
        if obj is self._clip_target and ev.type() in (QEvent.Type.Resize, QEvent.Type.Move, QEvent.Type.Show):
            self._sync_clip()
        return super().eventFilter(obj, ev)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._sync_clip()

    def paintEvent(self, e):
        th_ = th.theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        paint_glass(p, QRectF(self._g_margin, self._g_margin,
                              max(1.0, self.width() - 2 * self._g_margin),
                              max(1.0, self.height() - 2 * self._g_margin)),
                    self._g_radius, th_, tone="panel")
        t = self._clip_target
        if t is not None and t.width() > 2:
            r = QRectF(t.x() - 1.0, t.y() - 1.0, t.width() + 2.0, t.height() + 2.0)
            rad = self._inner_radius + 1.0
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, 46 if th_.dark else 24))
            p.drawRoundedRect(r, rad, rad)
        p.end()
