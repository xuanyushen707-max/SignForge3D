"""启动/到期自动校验界面：自动连接羽电科技服务器检查更新（5 天令牌有效期）。

不展示设备标识、服务器地址、错误码或令牌规则说明：首次启动或令牌到期时只显示
「正在连接服务器检查更新」并自动完成连接，成功后直接进入主界面；仅在多次重试仍失败时
显示简洁的「暂时无法连接服务器，请检查网络后重试」与重试/退出按钮。
"""
from __future__ import annotations

import math
import threading
import time

from PySide6.QtCore import Qt, QTimer, QThread, Signal, QRectF
from PySide6.QtGui import QPainter, QColor, QLinearGradient, QBrush, QPen, QRadialGradient, QPainterPath
from PySide6.QtWidgets import QDialog, QVBoxLayout, QHBoxLayout, QLabel, QWidget, QApplication

from . import theme as th
from . import branding
from .widgets import FluentButton
from core import auth
from core.project import APP_VERSION


class _SlideBar(QWidget):
    """简洁的流光进度条（不显示百分比）。"""

    def __init__(self, parent=None, width: int = 260):
        super().__init__(parent)
        self.setFixedSize(width, 6)
        self._phase = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(28)
        self._timer.timeout.connect(self._tick)

    def start(self):
        if not self._timer.isActive():
            self._timer.start()

    def stop(self):
        self._timer.stop()

    def _tick(self):
        self._phase = (self._phase + 0.018) % 1.0
        self.update()

    def paintEvent(self, _e):
        t = th.theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = self.width(), self.height()
        track = QColor(255, 255, 255, 26) if t.dark else QColor(95, 124, 158, 40)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(track)
        p.drawRoundedRect(QRectF(0, 0, w, h), h / 2.0, h / 2.0)
        # 往返滑动高光
        seg = w * 0.34
        x = (w - seg) * (0.5 - 0.5 * math.cos(self._phase * 6.283185307179586))
        grad = QLinearGradient(x, 0, x + seg, 0)
        acc = QColor(t.accent)
        c0 = QColor(acc); c0.setAlpha(0)
        c1 = QColor(acc); c1.setAlpha(255)
        c2 = QColor(t.accent_hover); c2.setAlpha(255)
        c3 = QColor(acc); c3.setAlpha(0)
        grad.setColorAt(0.0, c0); grad.setColorAt(0.25, c1); grad.setColorAt(0.75, c2); grad.setColorAt(1.0, c3)
        p.setBrush(QBrush(grad))
        p.drawRoundedRect(QRectF(x, 0, seg, h), h / 2.0, h / 2.0)
        p.end()


class _AuthWorker(QThread):
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, cancel, attempts: int = 2, timeout: float = 10.0, parent=None):
        super().__init__(parent)
        self._cancel = cancel
        self._attempts = max(1, int(attempts))
        self._timeout = float(timeout)

    def run(self):
        for i in range(self._attempts):
            if self._cancel():
                return
            try:
                st = auth.activate(timeout=self._timeout, cancel=self._cancel)
                if st and st.get("valid"):
                    self.done.emit(st)
                    return
            except Exception:
                pass
            if i < self._attempts - 1:
                for _ in range(12):
                    if self._cancel():
                        return
                    time.sleep(0.1)
        if not self._cancel():
            self.failed.emit("无法连接服务器")


class AutoAuthDialog(QDialog):
    """自动连接服务器检查更新（5 天令牌验证）的极简启动界面。"""

    def __init__(self, parent=None, force: bool = False):
        super().__init__(parent)
        self.force = force
        self.result_status: dict | None = None
        self._worker: _AuthWorker | None = None
        self._cancel = threading.Event()
        self._failed = False
        self._started = False
        self.title_text = "正在连接服务器检查更新"
        self.setWindowTitle("SignForge 3D")
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setModal(True)
        self.setFixedSize(520, 300)
        self._build_ui()
        self._apply_style()

    # ------------------------------------------------------------ UI
    def _build_ui(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(34, 26, 34, 20)
        lay.setSpacing(6)
        ep = branding.emblem_pixmap(64, 1.0)
        if ep is not None:
            il = QLabel(self)
            il.setPixmap(ep)
            il.setFixedSize(64, 64)
            il.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lay.addWidget(il, 0, Qt.AlignmentFlag.AlignHCenter)
        brand = QLabel(f"{branding.BRAND_NAME}  ·  {branding.BRAND_PINYIN}", self)
        brand.setObjectName("authBrand")
        brand.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(brand)
        lay.addSpacing(6)
        self.lbl_title = QLabel("正在连接服务器检查更新", self)
        self.lbl_title.setObjectName("authTitle")
        self.lbl_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.lbl_title)
        self.lbl_sub = QLabel("正在连接服务器，请稍候…", self)
        self.lbl_sub.setObjectName("authSub")
        self.lbl_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_sub.setWordWrap(True)
        lay.addWidget(self.lbl_sub)
        lay.addSpacing(10)
        self.bar = _SlideBar(self, 260)
        lay.addWidget(self.bar, 0, Qt.AlignmentFlag.AlignHCenter)
        lay.addStretch(1)
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addStretch(1)
        self.btn_exit = FluentButton("退出软件", "secondary", None, self, height=34)
        self.btn_exit.clicked.connect(self.reject)
        self.btn_retry = FluentButton("重试", "primary", "refresh", self, height=34)
        self.btn_retry.clicked.connect(self.retry)
        self.btn_exit.hide()
        self.btn_retry.hide()
        row.addWidget(self.btn_exit)
        row.addWidget(self.btn_retry)
        row.addStretch(1)
        lay.addLayout(row)
        foot = QLabel(f"羽电工作室 · SignForge 3D v{APP_VERSION}", self)
        foot.setObjectName("authFoot")
        foot.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(foot)

    def _apply_style(self):
        t = th.theme()
        self.setStyleSheet(
            f"QLabel {{ color: {t.text}; background: transparent; }} "
            f"#authBrand {{ color: {t.accent}; font-size: 11px; font-weight: 700; letter-spacing: 1px; }} "
            f"#authTitle {{ font-size: 20px; font-weight: 800; }} "
            f"#authSub {{ color: {t.text_dim}; font-size: 12px; }} "
            f"#authFoot {{ color: {t.text_mute}; font-size: 10px; }} "
        )

    def paintEvent(self, _e):
        t = th.theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = self.width(), self.height()
        rect = QRectF(1.5, 1.5, w - 3.0, h - 3.0)
        path = QPainterPath()
        path.addRoundedRect(rect, 22.0, 22.0)
        grad = QLinearGradient(0, 0, w, h)
        grad.setColorAt(0.0, QColor(t.bg1))
        grad.setColorAt(1.0, QColor(t.bg0))
        p.fillPath(path, QBrush(grad))
        p.save()
        p.setClipPath(path)
        acc = QColor(t.accent)
        glow = QRadialGradient(w * 0.5, h * 0.02, w * 0.75)
        g0 = QColor(acc); g0.setAlpha(64 if t.dark else 34)
        g1 = QColor(acc); g1.setAlpha(0)
        glow.setColorAt(0.0, g0)
        glow.setColorAt(1.0, g1)
        p.fillRect(self.rect(), QBrush(glow))
        p.restore()
        pen = QColor(255, 255, 255, 34) if t.dark else QColor(255, 255, 255, 200)
        p.setPen(QPen(pen, 1.2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        p.end()

    def _center(self):
        scr = QApplication.primaryScreen()
        if scr is not None:
            g = scr.availableGeometry()
            parent = self.parentWidget()
            if parent is not None and parent.isVisible():
                c = parent.window().frameGeometry().center()
                self.move(c.x() - self.width() // 2, c.y() - self.height() // 2)
            else:
                self.move(g.center().x() - self.width() // 2, g.center().y() - self.height() // 2)

    def showEvent(self, e):
        super().showEvent(e)
        if not self._started:
            self._started = True
            self._center()
            QTimer.singleShot(60, self._start_connect)

    # ------------------------------------------------------------ 自动连接
    def _start_connect(self):
        if self._worker is not None and self._worker.isRunning():
            return
        self._failed = False
        self._cancel = threading.Event()
        self.title_text = "正在连接服务器检查更新"
        self.lbl_title.setText(self.title_text)
        self.lbl_sub.setText("正在连接服务器，请稍候…")
        self.lbl_sub.setStyleSheet("")
        self.bar.show()
        self.bar.start()
        self.btn_retry.hide()
        self.btn_exit.hide()
        self._worker = _AuthWorker(self._cancel.is_set, attempts=2, timeout=10.0, parent=self)
        self._worker.done.connect(self._on_done)
        self._worker.failed.connect(self._on_failed)
        self._worker.start()

    def retry(self):
        if self._worker is not None and self._worker.isRunning():
            return
        self._start_connect()

    def _on_done(self, st):
        if self._worker is not None:
            self._worker.wait(1200)
        self.result_status = st if isinstance(st, dict) else None
        if not (self.result_status and self.result_status.get("valid")):
            self._on_failed("无法连接服务器")
            return
        self.bar.stop()
        self.accept()

    def _on_failed(self, _msg: str):
        if self._worker is not None:
            self._worker.wait(1200)
        self._failed = True
        self.bar.stop()
        self.bar.hide()
        self.title_text = "暂时无法连接服务器"
        self.lbl_title.setText(self.title_text)
        self.lbl_sub.setText("请检查网络连接后重试")
        t = th.theme()
        self.lbl_sub.setStyleSheet(f"color: {t.text_dim}; font-size: 12px; background: transparent;")
        self.btn_exit.show()
        self.btn_retry.show()

    def reject(self):
        self._cancel.set()
        if self._worker is not None and self._worker.isRunning():
            self._worker.wait(9000)
        super().reject()

    def closeEvent(self, e):
        self._cancel.set()
        if self._worker is not None and self._worker.isRunning():
            self._worker.wait(9000)
        e.accept()


def run_gate(parent=None, reason: str = "", force: bool = False) -> tuple[bool, dict | None]:
    """检查本地令牌；无效/过期或 force 时显示自动连接界面并自动联网验证。返回 (是否已授权, 令牌状态)。"""
    if not force and auth.is_skipped():
        return True, None
    st = auth.token_status()
    if st["valid"] and not force:
        return True, st
    dlg = AutoAuthDialog(parent=parent, force=force)
    rc = dlg.exec()
    ok = rc == QDialog.DialogCode.Accepted and bool((dlg.result_status or {}).get("valid"))
    return ok, dlg.result_status or st


def prompt_verify(parent=None) -> bool:
    """手动重新验证 / 续期令牌（设置页调用）。"""
    ok, _st = run_gate(parent, force=True)
    return ok
