"""开机动画：羽电工作室品牌启动画面（徽标淡入 + 标题 + 进度条 + 淡出衔接主窗口）。"""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, QVariantAnimation, QEasingCurve, QRectF
from PySide6.QtGui import (QPainter, QColor, QPen, QBrush, QLinearGradient, QRadialGradient, QPainterPath)
from PySide6.QtWidgets import QApplication, QWidget

from . import theme as th
from . import branding
from core.project import APP_VERSION


class SplashScreen(QWidget):
    W, H = 680, 430
    DURATION = 1700

    def __init__(self):
        super().__init__(None, Qt.WindowType.SplashScreen | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedSize(self.W, self.H)
        self._t = 0.0
        self._fade = 1.0
        self._phase = 0.0
        self._closing = False
        self._emblem = branding.emblem_pixmap(124, 1.0)
        scr = QApplication.primaryScreen()
        if scr is not None:
            g = scr.availableGeometry()
            self.move(g.center().x() - self.W // 2, g.center().y() - self.H // 2)
        self._anim = QVariantAnimation(self)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.setDuration(self.DURATION)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_tick)
        self._fade_anim = QVariantAnimation(self)
        self._fade_anim.setDuration(280)
        self._fade_anim.setStartValue(1.0)
        self._fade_anim.setEndValue(0.0)
        self._fade_anim.valueChanged.connect(self._on_fade)
        self._fade_anim.finished.connect(self._done)
        self._shimmer = QTimer(self)
        self._shimmer.setInterval(30)
        self._shimmer.timeout.connect(self._on_shimmer)

    def start(self):
        if not self._anim.state() == QVariantAnimation.State.Running:
            self._anim.start()
        self._shimmer.start()

    def set_progress(self, t: float):
        """供测试 / 截图设置动画进度（0..1）。"""
        self._t = max(0.0, min(1.0, float(t)))
        self.update()

    def _on_tick(self, v):
        self._t = float(v)
        self.update()

    def _on_shimmer(self):
        self._phase = (self._phase + 0.035) % 1.0
        self.update()

    def _on_fade(self, v):
        self._fade = float(v)
        self.update()

    def finish(self, window=None):
        """显示主窗口并淡出关闭开机画面。"""
        if self._closing:
            return
        self._closing = True
        self._anim.stop()
        if window is not None:
            try:
                window.show()
            except Exception:
                pass
        self._fade_anim.start()

    def _done(self):
        self._shimmer.stop()
        self.close()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and not self._closing:
            self._anim.stop()
            self._t = 1.0
            self.update()
        super().mouseReleaseEvent(e)

    @staticmethod
    def _ease(x: float) -> float:
        x = max(0.0, min(1.0, x))
        return 1.0 - (1.0 - x) ** 3

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        fade = max(0.0, min(1.0, self._fade))
        w, h = self.width(), self.height()
        r = QRectF(1.0, 1.0, w - 2.0, h - 2.0)
        # 卡片背景：深色石墨渐变 + 科技蓝描边
        bg = QLinearGradient(0, 0, w, h)
        bg.setColorAt(0.0, QColor("#0D121A"))
        bg.setColorAt(0.55, QColor("#111A28"))
        bg.setColorAt(1.0, QColor("#0A0F16"))
        p.setOpacity(fade)
        p.setPen(QPen(QColor(47, 123, 255, 120), 1.4))
        p.setBrush(QBrush(bg))
        p.drawRoundedRect(r, 18, 18)
        cp = QPainterPath()
        cp.addRoundedRect(r, 18, 18)
        p.save()
        p.setClipPath(cp)
        glow = QRadialGradient(w * 0.5, 118.0, 280.0)
        glow.setColorAt(0.0, QColor(47, 123, 255, 78))
        glow.setColorAt(1.0, QColor(47, 123, 255, 0))
        p.fillRect(self.rect(), glow)
        # 顶部高光线
        top_line = QLinearGradient(40, 0, w - 40, 0)
        top_line.setColorAt(0.0, QColor(255, 255, 255, 0))
        top_line.setColorAt(0.5, QColor(120, 180, 255, 140))
        top_line.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.setPen(QPen(QBrush(top_line), 1.2))
        p.drawLine(40, 1, w - 40, 1)
        p.restore()

        t = self._t
        ease = self._ease
        # ---- 徽标：淡入 + 由小到大
        a_logo = ease(t / 0.45)
        if self._emblem is not None and a_logo > 0.01:
            sz = int(124 * (0.86 + 0.14 * a_logo))
            pm = self._emblem.scaled(sz, sz, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            p.setOpacity(fade * a_logo)
            p.drawPixmap(int(w / 2 - pm.width() / 2), int(48 - (pm.height() - 124) / 2), pm)
        # ---- 软件名
        a_title = ease((t - 0.16) / 0.32)
        p.setOpacity(fade * a_title)
        p.setPen(QColor("#F4F7FB"))
        p.setFont(th.font(32, 700))
        p.drawText(QRectF(0, 194, w, 46), int(Qt.AlignmentFlag.AlignCenter), "SignForge 3D")
        p.setPen(QColor("#9FB0C8"))
        p.setFont(th.font(12))
        p.drawText(QRectF(0, 244, w, 22), int(Qt.AlignmentFlag.AlignCenter), "参数化发光字 · 立体字 · 标牌 · 名片座 建模软件")
        # ---- 羽电工作室品牌行
        a_brand = ease((t - 0.32) / 0.3)
        p.setOpacity(fade * a_brand)
        sep = QLinearGradient(w / 2 - 170, 0, w / 2 + 170, 0)
        sep.setColorAt(0.0, QColor(47, 123, 255, 0))
        sep.setColorAt(0.5, QColor(47, 123, 255, 150))
        sep.setColorAt(1.0, QColor(47, 123, 255, 0))
        p.setPen(QPen(QBrush(sep), 1.0))
        p.drawLine(int(w / 2 - 170), 286, int(w / 2 + 170), 286)
        p.setPen(QColor("#FFC53D"))
        p.setFont(th.font(16, 600))
        p.drawText(QRectF(0, 294, w, 28), int(Qt.AlignmentFlag.AlignCenter),
                   f"{branding.BRAND_NAME}  ·  {branding.BRAND_PINYIN}")
        p.setPen(QColor("#7C8AA0"))
        p.setFont(th.font(11))
        p.drawText(QRectF(0, 326, w, 20), int(Qt.AlignmentFlag.AlignCenter),
                   f"{branding.BRAND_TAGLINE}   ·   v{APP_VERSION}")
        # ---- 进度条（填充 + 流光）
        bx, by, bw, bh = 160.0, 376.0, w - 320.0, 5.0
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 26))
        p.drawRoundedRect(QRectF(bx, by, bw, bh), 2.5, 2.5)
        fill = max(0.06, min(1.0, 0.1 + 0.9 * t))
        fg = QLinearGradient(bx, 0, bx + bw, 0)
        fg.setColorAt(0.0, QColor("#2F7BFF"))
        fg.setColorAt(1.0, QColor("#66A6FF"))
        p.setClipRect(QRectF(bx, by - 4, bw * fill, bh + 8))
        p.setBrush(QBrush(fg))
        p.drawRoundedRect(QRectF(bx, by, bw, bh), 2.5, 2.5)
        # 流光：在已填充区域内移动的亮带
        sx = bx + (bw * fill + 60) * self._phase - 30
        sh = QLinearGradient(sx - 40, 0, sx + 40, 0)
        sh.setColorAt(0.0, QColor(255, 255, 255, 0))
        sh.setColorAt(0.5, QColor(255, 255, 255, 170))
        sh.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.setBrush(QBrush(sh))
        p.drawRect(QRectF(sx - 40, by, 80, bh))
        p.setClipping(False)
        p.setPen(QColor("#6F7E94"))
        p.setFont(th.font(10))
        p.drawText(QRectF(0, 390, w, 18), int(Qt.AlignmentFlag.AlignCenter), "正在加载字体与建模引擎…")
        p.end()
