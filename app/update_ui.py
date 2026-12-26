"""联网更新 UI：启动自动检查 / 手动检查 / 新版本提示 / 下载进度与一键更新。"""
from __future__ import annotations

import os
import sys
import threading
import time

from PySide6.QtCore import Qt, QObject, Signal, QThread, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel, QProgressBar, QMessageBox, QApplication)

from . import theme as th
from .widgets import FluentButton, show_toast
from core import updater
from core.project import APP_VERSION


def _qss() -> str:
    t = th.theme()
    card_bg = th.rgba(t.card, 0.82) if t.dark else th.rgba("#FFFFFF", 0.72)
    card_bd = th.rgba(t.border_strong, 0.85) if t.dark else th.rgba("#FFFFFF", 0.95)
    bar_bg = th.rgba("#FFFFFF", 0.10) if t.dark else th.rgba("#5F7C9E", 0.20)
    return (
        f"QDialog {{ background: {t.bg1}; }} "
        f"QLabel {{ color: {t.text}; background: transparent; }} "
        f"#upTitle {{ font-size: 18px; font-weight: 700; }} "
        f"#upSub {{ color: {t.text_dim}; font-size: 12px; }} "
        f"#upNotes {{ color: {t.text}; font-size: 13px; background: {card_bg}; border: 1px solid {card_bd}; border-radius: 14px; padding: 12px; }} "
        f"#upMuted {{ color: {t.text_mute}; font-size: 11px; }} "
        f"QProgressBar {{ background: {bar_bg}; border: none; border-radius: 7px; height: 14px; text-align: center; color: {t.text}; font-size: 11px; }} "
        f"QProgressBar::chunk {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {t.accent}, stop:1 {t.accent_hover}); border-radius: 7px; }} "
    )


class UpdatePromptDialog(QDialog):
    """发现新版本提示框：显示版本号 / 更新说明 / 一键更新按钮。"""

    def __init__(self, info: dict, parent=None):
        super().__init__(parent)
        self.info = info
        self.setWindowTitle("发现新版本")
        self.setModal(True)
        self.setMinimumWidth(560)
        self.setStyleSheet(_qss())
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 20, 22, 18)
        lay.setSpacing(10)
        ver = info.get("version", "")
        cur = info.get("current_version") or APP_VERSION
        title = QLabel(f"发现新版本  v{ver}", self); title.setObjectName("upTitle"); lay.addWidget(title)
        sub = QLabel(f"当前版本 v{cur}  →  最新版本 v{ver}    来源：{'羽电科技官网' if info.get('source') == 'manifest' else 'GitHub Releases'}", self)
        sub.setObjectName("upSub"); lay.addWidget(sub)
        notes_txt = (info.get("notes") or "包含功能更新与问题修复，建议更新到最新版本。").strip()
        if len(notes_txt) > 1600:
            notes_txt = notes_txt[:1600] + "…"
        notes = QLabel(notes_txt, self); notes.setObjectName("upNotes"); notes.setWordWrap(True)
        notes.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(notes)
        sz = int(info.get("size_bytes") or 0)
        sz_txt = f"{sz / 1048576:.1f} MB" if sz > 0 else "—"
        hint = QLabel(
            ("点击「一键更新」将自动下载新版本安装包并覆盖更新，完成后自动重启软件。"
             if getattr(sys, "frozen", False) else
             "当前为源码运行模式：点击「前往下载」将打开 GitHub 发布页下载最新安装包。")
            + f"  更新包约 {sz_txt}。", self)
        hint.setObjectName("upMuted"); hint.setWordWrap(True); lay.addWidget(hint)
        btns = QHBoxLayout(); btns.setSpacing(8); btns.addStretch(1)
        b_later = FluentButton("暂不更新", "secondary", None, self, height=34)
        b_later.clicked.connect(self.reject)
        self.btn_update = FluentButton("一键更新" if getattr(sys, "frozen", False) else "前往下载", "primary", "refresh", self, height=34)
        self.btn_update.clicked.connect(self.accept)
        btns.addWidget(b_later); btns.addWidget(self.btn_update)
        lay.addLayout(btns)


class _DownloadWorker(QThread):
    progress = Signal(int, int)
    ready = Signal(str)
    failed = Signal(str)

    def __init__(self, info: dict, parent=None):
        super().__init__(parent)
        self.info = info
        self._cancel = threading.Event()

    def cancel(self):
        self._cancel.set()

    def run(self):
        try:
            def prog(done, total):
                self.progress.emit(int(done), int(total))
            bat = updater.start_update(self.info, progress=prog, cancel=self._cancel.is_set)
            self.ready.emit(bat)
        except Exception as exc:
            self.failed.emit(str(exc))


class UpdateProgressDialog(QDialog):
    """下载与安装更新进度框（下载 → 校验 → 解压 → 启动更新脚本 → 退出重启）。"""

    def __init__(self, info: dict, parent=None):
        super().__init__(parent)
        self.info = info
        self.worker = None
        self.finished_ok = False
        self.setWindowTitle("正在更新")
        self.setModal(True)
        self.setMinimumWidth(520)
        self.setStyleSheet(_qss())
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 20, 22, 18)
        lay.setSpacing(10)
        self.lbl_title = QLabel(f"正在下载新版本 v{info.get('version', '')}…", self)
        self.lbl_title.setObjectName("upTitle"); lay.addWidget(self.lbl_title)
        self.bar = QProgressBar(self)
        self.bar.setRange(0, 1000); self.bar.setValue(0); self.bar.setTextVisible(True)
        lay.addWidget(self.bar)
        self.lbl_detail = QLabel("准备下载…", self); self.lbl_detail.setObjectName("upSub"); lay.addWidget(self.lbl_detail)
        self.lbl_note = QLabel("下载完成后将校验文件完整性，并自动覆盖安装到当前目录；软件会自动重启。请保持网络畅通，不要重复点击。", self)
        self.lbl_note.setObjectName("upMuted"); self.lbl_note.setWordWrap(True); lay.addWidget(self.lbl_note)
        row = QHBoxLayout(); row.addStretch(1)
        self.btn_cancel = FluentButton("取消", "secondary", None, self, height=34)
        self.btn_cancel.clicked.connect(self._cancel)
        row.addWidget(self.btn_cancel)
        lay.addLayout(row)
        self._t0 = time.time()
        self._last = (0, 0)

    def start(self):
        self.worker = _DownloadWorker(self.info, self)
        self.worker.progress.connect(self._on_progress)
        self.worker.ready.connect(self._on_ready)
        self.worker.failed.connect(self._on_failed)
        self._t0 = time.time()
        self.worker.start()

    def _on_progress(self, done: int, total: int):
        self._last = (done, total)
        if total > 0:
            self.bar.setRange(0, 1000)
            self.bar.setValue(min(1000, int(done * 1000 / total)))
            pct = done * 100.0 / total
            self.bar.setFormat(f"{pct:.1f}%")
        else:
            self.bar.setRange(0, 0)
        dt = max(0.2, time.time() - self._t0)
        speed = done / dt / 1048576.0
        if total > 0:
            self.lbl_detail.setText(f"已下载 {done / 1048576.0:.1f} / {total / 1048576.0:.1f} MB  ·  {speed:.2f} MB/s")
        else:
            self.lbl_detail.setText(f"已下载 {done / 1048576.0:.1f} MB  ·  {speed:.2f} MB/s")

    def _on_ready(self, bat: str):
        self.finished_ok = True
        self.bar.setRange(0, 1000); self.bar.setValue(1000); self.bar.setFormat("100%")
        self.lbl_title.setText("更新包已就绪，正在重启并应用更新…")
        self.lbl_detail.setText("软件将自动关闭，随后完成文件替换并重新启动新版本。")
        self.btn_cancel.setEnabled(False)
        self.accept()

    def _on_failed(self, msg: str):
        self.lbl_title.setText("更新失败")
        self.lbl_detail.setText(msg[:200])
        self.btn_cancel.setText("关闭")
        self.btn_cancel.setEnabled(True)

    def _cancel(self):
        if self.worker is not None and self.worker.isRunning():
            self.worker.cancel()
            self.worker.wait(3000)
        self.reject()

    def closeEvent(self, e):
        if self.worker is not None and self.worker.isRunning() and not self.finished_ok:
            self.worker.cancel()
            self.worker.wait(2000)
        super().closeEvent(e)


class _CheckBridge(QObject):
    done = Signal(object, str)

    def __init__(self, callback, parent=None):
        super().__init__(parent)
        self._callback = callback
        self.done.connect(self._on_done)

    def _on_done(self, info, err):
        try:
            self._callback(info, err)
        except Exception:
            pass


def _auto_check_disabled() -> bool:
    if os.environ.get(updater.NO_CHECK_ENV):
        return True
    if "--smoke" in sys.argv or "--no-update-check" in sys.argv:
        return True
    return False


def prompt_and_update(parent, info: dict):
    """显示新版本提示并执行一键更新（或源码模式打开下载页）。"""
    dlg = UpdatePromptDialog(info, parent)
    if dlg.exec() != QDialog.DialogCode.Accepted:
        return False
    if not getattr(sys, "frozen", False):
        try:
            QDesktopServices.openUrl(QUrl(info.get("release_page") or updater.RELEASES_PAGE))
        except Exception:
            pass
        QMessageBox.information(parent, "源码运行模式",
                                "当前为源码运行模式，无法自动覆盖程序。\n已为你打开 GitHub 发布页，可下载最新安装包；\n打包版软件支持全自动「一键更新」。")
        return False
    prog = UpdateProgressDialog(info, parent)
    prog.start()
    rc = prog.exec()
    if rc == QDialog.DialogCode.Accepted and prog.finished_ok:
        app = QApplication.instance()
        if app is not None:
            app.quit()
        return True
    return False


def check_async(parent, state, manual: bool = False) -> None:
    """后台联网检查更新。manual=False 为启动自动检查：无新版本静默跳过，仅在有新版本时弹窗。"""
    if manual:
        try:
            QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            QGuiApplication.processEvents()
        except Exception:
            pass
    if not manual:
        if _auto_check_disabled():
            return
        try:
            if not bool(state.settings.get("auto_update_check", True)):
                return
        except Exception:
            pass
    # 防止重复检查
    if getattr(parent, "_update_checking", False):
        return
    parent._update_checking = True
    cur = APP_VERSION
    murl = ""
    try:
        murl = str(state.settings.get("update_manifest_url", "") or "")
    except Exception:
        pass

    def _work():
        try:
            info = updater.check_for_update(cur, manifest_url=murl or None)
            bridge.done.emit(info, "")
        except Exception as exc:
            bridge.done.emit(None, str(exc))

    def _on_done(info, err):
        parent._update_checking = False
        try:
            QGuiApplication.restoreOverrideCursor()
        except Exception:
            pass
        if err:
            if manual:
                QMessageBox.warning(parent, "检查更新失败", f"无法联网检查更新：\n{err[:300]}\n\n请检查网络连接，或前往官网 / GitHub 发布页手动下载。")
            return
        if not info:
            if manual:
                QMessageBox.information(parent, "检查更新", f"当前已是最新版本 v{cur}。")
            return
        prompt_and_update(parent, info)

    bridge = _CheckBridge(lambda info, err: _on_done(info, err), parent)
    parent._update_bridge = bridge
    threading.Thread(target=_work, name="SignForgeUpdateCheck", daemon=True).start()
