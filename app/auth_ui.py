"""令牌验证界面：首次启动 / 授权到期时连接羽电科技服务器完成 5 天令牌验证。

设计为不可绕过的启动闸门：只有成功连接服务器并取得有效令牌（或本地令牌仍在 5 天有效期内）才能进入主界面。
"""
from __future__ import annotations

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import QDialog, QVBoxLayout, QHBoxLayout, QLabel, QFrame, QWidget

from . import theme as th
from . import branding
from .widgets import FluentButton
from core import auth


def _qss() -> str:
    t = th.theme()
    card_bg = th.rgba(t.card, 0.86) if t.dark else th.rgba("#FFFFFF", 0.78)
    card_bd = th.rgba(t.border_strong, 0.85) if t.dark else th.rgba("#FFFFFF", 0.96)
    return (
        f"QDialog {{ background: {t.bg1}; }} "
        f"QLabel {{ color: {t.text}; background: transparent; }} "
        f"#authBrand {{ color: {t.accent}; font-size: 12px; font-weight: 700; letter-spacing: 1px; }} "
        f"#authTitle {{ font-size: 22px; font-weight: 800; }} "
        f"#authDesc {{ color: {t.text_dim}; font-size: 13px; }} "
        f"#authCard {{ background: {card_bg}; border: 1px solid {card_bd}; border-radius: 16px; }} "
        f"#authState {{ font-size: 14px; font-weight: 700; }} "
        f"#authExp {{ color: {t.text}; font-size: 12px; }} "
        f"#authMuted {{ color: {t.text_dim}; font-size: 11px; }} "
        f"#authRule {{ color: {t.text_dim}; font-size: 12px; }} "
        f"#authProgress {{ color: {t.accent}; font-size: 12px; font-weight: 600; }} "
        f"#authError {{ color: #FF6B6B; font-size: 12px; }} "
    )


class _AuthWorker(QThread):
    progress = Signal(str)
    done = Signal(object)
    failed = Signal(str)

    def run(self):
        try:
            st = auth.activate(progress=lambda m: self.progress.emit(m))
            self.done.emit(st)
        except Exception as exc:
            self.failed.emit(str(exc))


class TokenGateDialog(QDialog):
    """令牌验证对话框：展示当前授权状态、设备标识、连接服务器验证按钮与结果反馈。"""

    def __init__(self, parent=None, reason: str = "", force: bool = False):
        super().__init__(parent)
        self.reason = reason
        self.force = force
        self.result_status: dict | None = None
        self._worker: _AuthWorker | None = None
        self.setWindowTitle("SignForge 3D · 令牌验证")
        self.setModal(True)
        self.setMinimumWidth(580)
        self._build_ui()
        self.setStyleSheet(_qss())
        self._refresh_status()

    # ------------------------------------------------------------ UI
    def _build_ui(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(26, 24, 26, 20)
        lay.setSpacing(12)
        head = QHBoxLayout()
        head.setSpacing(14)
        ep = branding.emblem_pixmap(58, 1.0)
        if ep is not None:
            il = QLabel(self)
            il.setPixmap(ep)
            il.setFixedSize(58, 58)
            head.addWidget(il)
        tcol = QVBoxLayout()
        tcol.setSpacing(2)
        brand = QLabel(f"{branding.BRAND_NAME}  ·  {branding.BRAND_PINYIN}", self)
        brand.setObjectName("authBrand")
        title = QLabel("令牌验证", self)
        title.setObjectName("authTitle")
        tcol.addWidget(brand)
        tcol.addWidget(title)
        head.addLayout(tcol, 1)
        lay.addLayout(head)

        desc = QLabel(
            "为了保护软件正常使用，SignForge 3D 需要连接羽电科技服务器完成令牌验证。"
            "验证成功后令牌有效期为 5 天，期间可离线使用；5 天到期后需要重新连接服务器验证。",
            self,
        )
        desc.setObjectName("authDesc")
        desc.setWordWrap(True)
        lay.addWidget(desc)

        card = QFrame(self)
        card.setObjectName("authCard")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(16, 14, 16, 14)
        cl.setSpacing(6)
        self.lbl_state = QLabel("", card)
        self.lbl_state.setObjectName("authState")
        self.lbl_exp = QLabel("", card)
        self.lbl_exp.setObjectName("authExp")
        self.lbl_exp.setWordWrap(True)
        self.lbl_dev = QLabel("", card)
        self.lbl_dev.setObjectName("authMuted")
        self.lbl_dev.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.lbl_rule = QLabel(
            f"令牌有效期：{auth.TOKEN_VALID_DAYS} 天  ·  验证服务器：羽电科技（yudian.runs-on.dev）  ·  设备标识：{auth.mask_device_id(auth.get_device_id())}",
            card,
        )
        self.lbl_rule.setObjectName("authMuted")
        self.lbl_rule.setWordWrap(True)
        cl.addWidget(self.lbl_state)
        cl.addWidget(self.lbl_exp)
        cl.addWidget(self.lbl_rule)
        lay.addWidget(card)

        self.lbl_progress = QLabel("", self)
        self.lbl_progress.setObjectName("authProgress")
        self.lbl_progress.setWordWrap(True)
        lay.addWidget(self.lbl_progress)

        self.lbl_error = QLabel("", self)
        self.lbl_error.setObjectName("authError")
        self.lbl_error.setWordWrap(True)
        self.lbl_error.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.lbl_error)

        btns = QHBoxLayout()
        btns.setSpacing(10)
        self.btn_exit = FluentButton("退出软件", "secondary", None, self, height=38)
        self.btn_exit.clicked.connect(self.reject)
        btns.addWidget(self.btn_exit)
        btns.addStretch(1)
        self.btn_verify = FluentButton(
            "重新验证令牌（续期 5 天）" if self.force else "连接服务器验证令牌",
            "primary", "lock", self, height=38,
        )
        self.btn_verify.clicked.connect(self._start_verify)
        btns.addWidget(self.btn_verify)
        lay.addLayout(btns)

    # ------------------------------------------------------------ 状态
    def _status_texts(self) -> tuple[str, str]:
        st = auth.token_status()
        if st["valid"]:
            state = f"✓ 当前令牌有效（剩余 {auth.format_remaining(st['remaining_seconds'])}）"
            exp = f"有效期至：{auth.format_time(st['expires_at'])}（验证后 {st['valid_days']} 天内有效）"
        elif st["expired"]:
            state = "✗ 令牌已过期，需要重新连接服务器验证"
            exp = f"上次令牌已于 {auth.format_time(st['expires_at'])} 到期；重新验证后将获得新的 {auth.TOKEN_VALID_DAYS} 天有效期。"
        elif st["reason"] == "clock":
            state = "✗ 系统时间异常，需要重新连接服务器验证"
            exp = "检测到系统时间早于令牌签发时间，请校准系统时间后重新连接服务器验证。"
        elif st["reason"] == "invalid":
            state = "✗ 本地令牌无效，需要重新连接服务器验证"
            exp = "本地保存的令牌已损坏或与本机设备标识不匹配，请重新连接服务器验证。"
        else:
            state = "尚未完成令牌验证"
            exp = f"首次使用需要连接羽电科技服务器完成验证，验证成功后 {auth.TOKEN_VALID_DAYS} 天内无需再次联网。"
        return state, exp

    def _refresh_status(self):
        state, exp = self._status_texts()
        self.lbl_state.setText(state)
        t = th.theme()
        col = "#3DD68C" if state.startswith("✓") else (t.text if state.startswith("尚未") else "#FFB454")
        self.lbl_state.setStyleSheet(f"color: {col}; font-size: 14px; font-weight: 700; background: transparent;")
        self.lbl_exp.setText(exp)

    # ------------------------------------------------------------ 验证
    def _start_verify(self):
        if self._worker is not None and self._worker.isRunning():
            return
        self.lbl_error.setText("")
        self.lbl_progress.setText("正在准备连接验证服务器…")
        self.btn_verify.setEnabled(False)
        self.btn_verify.setText("正在验证令牌…")
        self.btn_exit.setEnabled(False)
        self._worker = _AuthWorker(self)
        self._worker.progress.connect(self._on_progress)
        self._worker.done.connect(self._on_done)
        self._worker.failed.connect(self._on_failed)
        self._worker.start()

    def _on_progress(self, msg: str):
        self.lbl_progress.setText(msg)

    def _on_done(self, st):
        if self._worker is not None:
            self._worker.wait(1500)
        self.result_status = st if isinstance(st, dict) else None
        self.lbl_progress.setText(
            f"✓ 验证成功！令牌有效期至 {auth.format_time((st or {}).get('expires_at', 0))}（{auth.TOKEN_VALID_DAYS} 天内有效）"
        )
        self._refresh_status()
        self.accept()

    def _on_failed(self, msg: str):
        if self._worker is not None:
            self._worker.wait(1500)
        self.lbl_progress.setText("")
        self.lbl_error.setText(f"✗ {msg}")
        self.btn_verify.setEnabled(True)
        self.btn_verify.setText("重新验证令牌（续期 5 天）" if self.force else "连接服务器验证令牌")
        self.btn_exit.setEnabled(True)

    def reject(self):
        if self._worker is not None and self._worker.isRunning():
            return
        super().reject()

    def closeEvent(self, e):
        if self._worker is not None and self._worker.isRunning():
            e.ignore()
            return
        super().closeEvent(e)


def run_gate(parent=None, reason: str = "", force: bool = False) -> tuple[bool, dict | None]:
    """检查令牌，必要时弹出验证对话框。返回 (是否已授权, 令牌状态)。"""
    if not force and auth.is_skipped():
        return True, None
    st = auth.token_status()
    if st["valid"] and not force:
        return True, st
    dlg = TokenGateDialog(parent=parent, reason=reason or st.get("reason", ""), force=force)
    rc = dlg.exec()
    ok = rc == QDialog.DialogCode.Accepted and bool((dlg.result_status or {}).get("valid"))
    return ok, dlg.result_status or st


def prompt_verify(parent=None) -> bool:
    """手动重新验证 / 续期令牌（设置页调用）。"""
    ok, _st = run_gate(parent, force=True)
    return ok
