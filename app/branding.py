"""品牌资源（羽电工作室标识）：开机动画 / 顶栏 / 关于页共用。"""
from __future__ import annotations

import os
import sys

from PySide6.QtCore import Qt, QRectF
from PySide6.QtGui import QPixmap, QPainter, QColor, QPen, QBrush, QLinearGradient
from PySide6.QtWidgets import QWidget

BRAND_NAME = "羽电工作室"
BRAND_PINYIN = "YU DIAN GONG ZUO SHI"
BRAND_TAGLINE = "个人与商铺可免费使用 · 禁止二次售卖"


def asset_dir() -> str:
    cands = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        cands.append(os.path.join(meipass, "assets"))
    if getattr(sys, "frozen", False):
        exe_dir = os.path.dirname(sys.executable)
        cands.append(os.path.join(exe_dir, "assets"))
        cands.append(os.path.join(exe_dir, "_internal", "assets"))
    cands.append(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets"))
    for c in cands:
        if os.path.isdir(c):
            return c
    return ""


def asset_path(name: str) -> str:
    d = asset_dir()
    if d:
        p = os.path.join(d, name)
        if os.path.isfile(p):
            return p
    return ""


def emblem_pixmap(size: int, dpr: float = 1.0):
    """返回羽电工作室圆形徽标（透明底 PNG）缩放后的 QPixmap；资源缺失时返回 None。"""
    p = asset_path("logo_emblem.png")
    if not p:
        return None
    pm = QPixmap(p)
    if pm.isNull():
        return None
    pm = pm.scaled(int(size * dpr), int(size * dpr), Qt.AspectRatioMode.KeepAspectRatio,
                   Qt.TransformationMode.SmoothTransformation)
    pm.setDevicePixelRatio(dpr)
    return pm


class LogoBanner(QWidget):
    """浅色圆角卡片上的完整品牌标识（徽标 + 羽电工作室 + YU DIAN GONG ZUO SHI）。"""

    def __init__(self, width: int = 420, height: int = 200, parent=None):
        super().__init__(parent)
        self.setFixedSize(width, height)
        p = asset_path("logo_full.png")
        self._full = QPixmap(p) if p else QPixmap()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        r = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        grad = QLinearGradient(0, 0, self.width(), self.height())
        grad.setColorAt(0.0, QColor("#F4F5F7"))
        grad.setColorAt(1.0, QColor("#E4E7EC"))
        p.setPen(QPen(QColor("#D2D7DE"), 1.0))
        p.setBrush(QBrush(grad))
        p.drawRoundedRect(r, 12, 12)
        if not self._full.isNull():
            inner_w, inner_h = self.width() - 28, self.height() - 24
            sc = min(inner_w / self._full.width(), inner_h / self._full.height())
            tw, th_ = max(1, int(self._full.width() * sc)), max(1, int(self._full.height() * sc))
            pm = self._full.scaled(tw, th_, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            p.drawPixmap((self.width() - pm.width()) // 2, (self.height() - pm.height()) // 2, pm)
        p.end()
