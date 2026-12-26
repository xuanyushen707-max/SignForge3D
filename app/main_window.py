"""主窗口：组装顶部工具栏、导航栏、页面栈与状态栏；导出对话框与报告。"""
from __future__ import annotations

import os
import time
import json

from PySide6.QtCore import Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QShortcut, QKeySequence, QIcon, QPixmap, QPainter, QColor, QBrush, QLinearGradient, QPen
from PySide6.QtWidgets import (QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QStackedWidget, QLabel, QFrame,
                               QDialog, QLineEdit, QFileDialog, QMessageBox, QSizePolicy, QApplication)

from . import theme as th
from . import glass
from . import icons
from .widgets import (FluentButton, IconButton, ToggleSwitch, ScrollPanel, show_toast, make_toggle_row, make_field_row)
from .state import AppState
from .shell import TopBar, NavRail, StatusBar, IssuePopup
from .pages.modeling import ModelingPage
from .pages.signs import SignPage
from .pages.solid import SolidPage
from .pages.classplate import ClassplatePage
from .pages.box import BoxPage
from .pages.others import ProjectsPage, PrintersPage, MaterialsPage, SettingsPage, page_qss
from core import project as proj
from core import bambu_studio
from core.export3mf import validate_3mf

PAGE_KEYS = ["letters", "solid", "sign", "classplate", "box", "projects", "printers", "materials", "settings"]
KIND_PAGE = {"letters": 0, "solid": 1, "sign": 2, "classplate": 3, "box": 4}
KIND_LABEL = {"letters": "发光字", "solid": "立体字", "sign": "警示牌", "classplate": "班牌", "box": "名片座"}


def apply_dark_titlebar(widget, dark: bool | None = None, caption_hex: str | None = None, text_hex: str | None = None):
    """Windows 11 DWM：设置标题栏深色/浅色与标题栏颜色，使原生标题栏与 Fluent 界面一致。"""
    try:
        import ctypes
        hwnd = int(widget.winId())
        t = th.theme()
        is_dark = t.dark if dark is None else dark
        v = ctypes.c_int(1 if is_dark else 0)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(v), ctypes.sizeof(v))
        c = QColor(caption_hex or t.bg1)
        cref = ctypes.c_int(c.red() | (c.green() << 8) | (c.blue() << 16))
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(cref), ctypes.sizeof(cref))
        tc = QColor(text_hex or t.text)
        tref = ctypes.c_int(tc.red() | (tc.green() << 8) | (tc.blue() << 16))
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 36, ctypes.byref(tref), ctypes.sizeof(tref))
    except Exception:
        pass


def _dialog_qss(t: th.Theme) -> str:
    card_bg = th.rgba(t.card, 0.78) if t.dark else th.rgba(t.card, 0.86)
    card_bd = th.rgba(t.border_strong, 0.85) if t.dark else th.rgba("#FFFFFF", 0.95)
    ed_bg = th.rgba("#FFFFFF", 0.07) if t.dark else th.rgba("#FFFFFF", 0.80)
    ed_bd = th.rgba("#FFFFFF", 0.16) if t.dark else th.rgba("#7E97B8", 0.35)
    return (f"QDialog {{ background: {t.bg1}; }} "
            f"QLabel {{ color: {t.text}; background: transparent; }} "
            f"#dlgTitle {{ color: {t.text}; font-size: 17px; font-weight: 600; background: transparent; }} "
            f"#dlgSub {{ color: {t.text_dim}; font-size: 12px; background: transparent; }} "
            f"#dlgCard {{ background: {card_bg}; border: 1px solid {card_bd}; border-radius: 18px; }} "
            f"#dlgMuted {{ color: {t.text_mute}; font-size: 11px; background: transparent; }} "
            f"QLineEdit {{ background: {ed_bg}; color: {t.text}; border: 1px solid {ed_bd}; border-radius: 10px; padding: 7px 10px; font-size: 13px; }} "
            f"QLineEdit:focus {{ border: 1px solid {t.accent}; }} "
            f"QScrollArea {{ background: transparent; border: none; }}")


class ExportDialog(QDialog):
    def showEvent(self, e):
        super().showEvent(e)
        QTimer.singleShot(0, lambda: apply_dark_titlebar(self))

    def __init__(self, state: AppState, parent=None):
        super().__init__(parent)
        self.state = state
        self.setWindowTitle("导出彩色 3MF")
        self.setModal(True)
        self.setMinimumWidth(600)
        t = th.theme()
        self.setStyleSheet(_dialog_qss(t))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 20, 22, 18)
        lay.setSpacing(12)
        res = state.result
        tl = QLabel("导出彩色 3MF 并自动校验", self); tl.setObjectName("dlgTitle"); lay.addWidget(tl)
        sub = QLabel(f"项目：{state.doc.get('name', '未命名')} · 模型尺寸 {res.size[0]:.1f} × {res.size[1]:.1f} × {res.size[2]:.1f} mm · "
                     f"打印机 {state.printer().get('name', '')}" if res else "模型尚未生成", self)
        sub.setObjectName("dlgSub"); sub.setWordWrap(True); lay.addWidget(sub)
        # 选项卡片
        card = QFrame(self); card.setObjectName("dlgCard")
        cl = QVBoxLayout(card); cl.setContentsMargins(16, 12, 16, 12); cl.setSpacing(8)
        self.tg_asm = ToggleSwitch(card, True)
        self.tg_flat = ToggleSwitch(card, True)
        self.tg_stl = ToggleSwitch(card, True)
        self.tg_manifest = ToggleSwitch(card, True)
        cl.addWidget(make_toggle_row("整体装配彩色 3MF", self.tg_asm, "保留所有打印零件为独立对象与颜色资源（basematerials），适合查看与归档", card))
        cl.addWidget(make_toggle_row("平铺打印布局彩色 3MF", self.tg_flat, "按打印机平台自动排布每个打印零件，避免重叠，适合直接拖入切片软件", card))
        cl.addWidget(make_toggle_row("STL 分件导出", self.tg_stl, "每个零件独立 STL（不保留颜色信息）", card))
        cl.addWidget(make_toggle_row("颜色 / 部件清单（JSON + CSV）", self.tg_manifest, "记录零件颜色、可打印标识、三角面数与校验结果", card))
        self.tg_dxf = ToggleSwitch(card, True)
        cl.addWidget(make_toggle_row("DXF 图纸（面板 / 底板轮廓）", self.tg_dxf,
                                     "发光字：导出透光面板轮廓、底壳底板轮廓（外轮廓 / 字腔内腔 / 安装孔分层）DXF 图纸，可用于激光切割、雕刻机、CNC；立体字：导出整体轮廓 DXF", card))
        self.tg_zip = ToggleSwitch(card, False)
        cl.addWidget(make_toggle_row("打包为 ZIP 压缩包", self.tg_zip,
                                     "把本次导出的全部文件（3MF / STL 分件 / 清单 / DXF）打包为一个 ZIP，方便分享、存档或发给打印厂", card))
        lay.addWidget(card)
        # 输出位置
        row1 = QWidget(self); h1 = QHBoxLayout(row1); h1.setContentsMargins(0, 0, 0, 0); h1.setSpacing(6)
        default_dir = os.path.join(os.path.expanduser("~"), "Documents", "SignForge3D 导出")
        self.ed_dir = QLineEdit(default_dir, row1)
        self.ed_dir.setCursorPosition(0)
        self.ed_dir.setToolTip(default_dir)
        self.ed_dir.setMinimumWidth(320)
        b_browse = FluentButton("浏览…", "secondary", "projects", row1, height=32)
        b_browse.clicked.connect(self._browse)
        h1.addWidget(self.ed_dir, 1); h1.addWidget(b_browse)
        lay.addWidget(make_field_row("输出文件夹", row1))
        row2 = QWidget(self); h2 = QHBoxLayout(row2); h2.setContentsMargins(0, 0, 0, 0); h2.setSpacing(6)
        base = "".join(c if c not in '\\/:*?"<>|' else "_" for c in (state.doc.get("name") or "SignForge"))
        self.ed_base = QLineEdit(base, row2)
        h2.addWidget(self.ed_base, 1)
        lay.addWidget(make_field_row("文件名前缀", row2))
        # 预检状态
        self.lbl_check = QLabel("", self); self.lbl_check.setWordWrap(True); self.lbl_check.setFont(th.font(12))
        lay.addWidget(self.lbl_check)
        self.lbl_est = QLabel("", self); self.lbl_est.setObjectName("dlgMuted"); self.lbl_est.setWordWrap(True)
        lay.addWidget(self.lbl_est)
        notes = QLabel("导出后会用独立解析器重新读取 3MF，校验单位、对象数量、部件分组、颜色资源与网格水密性。"
                       "标准 3MF 颜色不等于拓竹/切片软件的 AMS 耗材映射；导入后请在切片软件中确认颜色槽位分配。", self)
        notes.setObjectName("dlgMuted"); notes.setWordWrap(True); lay.addWidget(notes)
        btns = QHBoxLayout(); btns.setSpacing(8); btns.addStretch(1)
        b_cancel = FluentButton("取消", "secondary", None, self, height=34); b_cancel.clicked.connect(self.reject)
        self.btn_ok = FluentButton("导出并校验", "primary", "export", self, height=34)
        self.btn_ok.clicked.connect(self._accept)
        btns.addWidget(b_cancel); btns.addWidget(self.btn_ok)
        lay.addLayout(btns)
        self._update_check()

    def _update_check(self):
        t = th.theme()
        ok, msg = self.state.preflight_export()
        if not ok:
            self.lbl_check.setText("✕ " + msg)
            self.lbl_check.setStyleSheet(f"color: {t.error}; background: transparent;")
            self.lbl_est.setText("")
            self.btn_ok.setEnabled(False)
            return
        self.btn_ok.setEnabled(True)
        res = self.state.result
        try:
            from core.export3mf import estimate_material
            est = estimate_material(res)
            self.lbl_est.setText(
                f"耗材估算（{est['material']} {est['density_g_cm3']} g/cm³ · {est['filament_diameter_mm']} mm 线材）："
                f"{est['parts_count']} 个打印件，约 {est['total_volume_cm3']:.1f} cm³ / {est['total_weight_g']:.1f} g / "
                f"{est['total_filament_m']:.1f} m 线材（不含支撑与损耗）")
        except Exception:
            self.lbl_est.setText("")
        n_warn = len(res.warnings)
        if n_warn:
            self.lbl_check.setText(f"⚠ 存在 {n_warn} 个警告（不阻止导出，确认后仍可继续）：{res.warnings[0].message}")
            self.lbl_check.setStyleSheet(f"color: {t.warning}; background: transparent;")
        else:
            self.lbl_check.setText(f"✓ 预检通过：可导出 {len([p for p in res.parts if p.printable and not p.mesh.is_empty])} 个打印零件，无错误或警告。")
            self.lbl_check.setStyleSheet(f"color: {t.success}; background: transparent;")

    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, "选择输出文件夹", self.ed_dir.text() or os.path.expanduser("~"))
        if d:
            self.ed_dir.setText(d)

    def options(self) -> dict:
        return {"assembly_3mf": self.tg_asm.isChecked(), "flat_3mf": self.tg_flat.isChecked(),
                "stl": self.tg_stl.isChecked(), "manifest": self.tg_manifest.isChecked(), "dxf": self.tg_dxf.isChecked(),
                "zip": self.tg_zip.isChecked()}

    def _accept(self):
        if not any(v for k, v in self.options().items() if k != "zip"):
            show_toast(self, "请至少选择一种导出内容。", "warning")
            return
        if not self.ed_dir.text().strip():
            show_toast(self, "请选择输出文件夹。", "warning")
            return
        self.accept()

    def values(self):
        return {"out_dir": self.ed_dir.text().strip(), "base": self.ed_base.text().strip() or "SignForge", "options": self.options()}


class ReportDialog(QDialog):
    def showEvent(self, e):
        super().showEvent(e)
        QTimer.singleShot(0, lambda: apply_dark_titlebar(self))

    def __init__(self, report: dict, out_dir: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("导出结果与校验报告")
        self.setModal(True)
        self.resize(680, 560)
        t = th.theme()
        self.setStyleSheet(_dialog_qss(t))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 20, 22, 18)
        lay.setSpacing(10)
        ok = bool(report.get("ok"))
        err = report.get("error", "")
        if err:
            title, sub, col, ic = "导出失败", err, t.error, "error"
        elif ok:
            title, sub, col, ic = "导出完成 · 已通过独立校验", f"共写出 {len(report.get('files', []))} 个文件到：{out_dir}", t.success, "check"
        else:
            title, sub, col, ic = "文件已写出，但校验发现问题", "请检查下方报告后修正参数重新导出。", t.warning, "warning"
        hd = QHBoxLayout(); hd.setSpacing(10)
        icl = QLabel(self); icl.setPixmap(icons.pixmap(ic, col, 26)); icl.setFixedSize(30, 30); hd.addWidget(icl)
        colv = QVBoxLayout(); colv.setSpacing(2)
        tl = QLabel(title, self); tl.setObjectName("dlgTitle"); tl.setStyleSheet(f"color: {col}; font-size: 17px; font-weight: 600; background: transparent;")
        colv.addWidget(tl)
        sl = QLabel(sub, self); sl.setObjectName("dlgSub"); sl.setWordWrap(True); colv.addWidget(sl)
        hd.addLayout(colv, 1)
        lay.addLayout(hd)
        scroll = ScrollPanel(self, margins=(0, 0, 6, 0), spacing=8)
        lay.addWidget(scroll, 1)
        if report.get("files"):
            h1 = QLabel("输出文件", scroll.content); h1.setStyleSheet(f"color: {t.text}; font-size: 13px; font-weight: 600; background: transparent;")
            scroll.vbox.addWidget(h1)
            for f in report["files"]:
                row = QFrame(scroll.content); row.setObjectName("dlgCard")
                hl = QHBoxLayout(row); hl.setContentsMargins(12, 7, 12, 7); hl.setSpacing(8)
                ic2 = QLabel(row); ic2.setPixmap(icons.pixmap("check" if os.path.exists(f) else "warning", t.success if os.path.exists(f) else t.warning, 14)); hl.addWidget(ic2)
                lb = QLabel(os.path.relpath(f, out_dir), row); lb.setStyleSheet(f"color: {t.text}; font-size: 12px; background: transparent;")
                lb.setWordWrap(True); hl.addWidget(lb, 1)
                try:
                    sz = os.path.getsize(f)
                    sb = QLabel(f"{sz / 1024:.1f} KB", row); sb.setObjectName("dlgMuted"); hl.addWidget(sb)
                except OSError:
                    pass
                scroll.vbox.addWidget(row)
        for rep in report.get("reports", []):
            h2 = QLabel(f"3MF 校验 · {os.path.basename(rep['path'])}", scroll.content)
            h2.setStyleSheet(f"color: {t.text}; font-size: 13px; font-weight: 600; background: transparent; margin-top: 6px;")
            scroll.vbox.addWidget(h2)
            card = QFrame(scroll.content); card.setObjectName("dlgCard")
            cl = QVBoxLayout(card); cl.setContentsMargins(14, 10, 14, 10); cl.setSpacing(4)
            bb = rep.get("bbox") or {}
            size = bb.get("size")
            lines = [
                ("校验结果", "通过" if rep.get("ok") else "未通过", t.success if rep.get("ok") else t.error),
                ("单位", str(rep.get("unit")), t.success if rep.get("unit") == "millimeter" else t.error),
                ("网格对象 / 组件", f"{rep.get('meshes', 0)} / {rep.get('components', 0)}", t.text_dim),
                ("颜色资源", f"{len(rep.get('colors', []))} 种：" + "、".join(f"{c['name']} {c['color']}" for c in rep.get("colors", [])[:6]), t.text_dim),
                ("整体尺寸 (mm)", f"{size[0]:.2f} × {size[1]:.2f} × {size[2]:.2f}" if size else "—", t.text_dim),
            ]
            for k, v, c in lines:
                hl = QHBoxLayout(); hl.setSpacing(8)
                kl = QLabel(k, card); kl.setStyleSheet(f"color: {t.text_mute}; font-size: 12px; background: transparent;"); kl.setFixedWidth(112); hl.addWidget(kl)
                vl = QLabel(str(v), card); vl.setStyleSheet(f"color: {c.name() if isinstance(c, QColor) else c}; font-size: 12px; background: transparent;")
                vl.setWordWrap(True); hl.addWidget(vl, 1)
                cl.addLayout(hl)
            for it in rep.get("issues", []):
                il = QLabel("✕ " + str(it), card); il.setWordWrap(True); il.setStyleSheet(f"color: {t.error}; font-size: 12px; background: transparent;")
                cl.addWidget(il)
            scroll.vbox.addWidget(card)
        scroll.vbox.addStretch(1)
        btns = QHBoxLayout(); btns.setSpacing(8); btns.addStretch(1)
        b_dir = FluentButton("打开输出文件夹", "secondary", "projects", self, height=34)
        b_dir.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(out_dir)))
        b_close = FluentButton("关闭", "primary", None, self, height=34); b_close.clicked.connect(self.accept)
        btns.addWidget(b_dir); btns.addWidget(b_close)
        lay.addLayout(btns)


class MainWindow(QMainWindow):
    def __init__(self, parent=None):
        super().__init__(parent)
        if th.theme_mode() != "dark":
            th.set_theme_mode("dark")
        self.state = AppState(self)
        self.setWindowTitle("SignForge 3D — 参数化发光字与多色标识建模")
        self.setMinimumSize(1240, 760)
        self.resize(1500, 930)
        self._issue_popup = None
        self._build_icon()
        self._build_ui()
        self._wire()
        self._shortcuts()
        # 启动主题已在 main.py 中预设为深色；这里只同步设置项，不再重复应用全局 QSS 与全量主题重绘（显著加快启动）
        self.state.settings["theme"] = "dark"
        self.nav.setCurrent(0, emit=False)
        self.stack.setCurrentIndex(0)
        # 启动即加载默认发光字项目并生成真实模型
        QTimer.singleShot(60, lambda: self.state.new_document("letters"))
        QTimer.singleShot(120, self._apply_dwm)
        # 启动后自动联网检查更新（有新版弹窗一键更新，无新版静默跳过）
        QTimer.singleShot(2400, self._auto_check_update)
        # 令牌到期检查：每次启动 + 运行期间每分钟检查，过期后重新连接服务器验证
        self._auth_prompt_open = False
        self._auth_timer = QTimer(self)
        self._auth_timer.setInterval(60_000)
        self._auth_timer.timeout.connect(self._check_token_validity)
        self._auth_timer.start()
        QTimer.singleShot(8000, self._check_token_validity)
        self._apply_root_theme()
        self._update_title()

    def _apply_root_theme(self):
        self._root.setStyleSheet("#ambientRoot { background: transparent; }")
        self._root.update()

    def _auto_check_update(self):
        try:
            from . import update_ui
            update_ui.check_async(self, self.state, manual=False)
        except Exception:
            pass

    def _check_token_validity(self):
        """令牌有效期内离线使用；过期 / 无效时弹出令牌验证闸门，验证失败退出软件。"""
        try:
            from core import auth
            if auth.is_skipped():
                return
            st = auth.token_status()
            if st.get("valid"):
                return
            if getattr(self, "_auth_prompt_open", False):
                return
            self._auth_prompt_open = True
            try:
                from . import auth_ui
                ok, _st = auth_ui.run_gate(self, reason=st.get("reason", ""))
            finally:
                self._auth_prompt_open = False
            if ok:
                try:
                    self.page_settings._update_auth_label()
                except Exception:
                    pass
            else:
                from PySide6.QtWidgets import QApplication
                QApplication.quit()
        except Exception:
            pass

    # ------------------------------------------------------------ 图标 / DWM
    def _build_icon(self):
        from . import branding
        ic = QIcon()
        ep = branding.emblem_pixmap(256, 1.0)
        if ep is not None:
            src = ep
            for size in (32, 64, 128, 256):
                pm = src.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
                ic.addPixmap(pm)
            self.setWindowIcon(ic)
            return
        for size in (32, 64, 128, 256):
            pm = QPixmap(size, size)
            pm.fill(Qt.GlobalColor.transparent)
            p = QPainter(pm)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            grad = QLinearGradient(0, 0, size, size)
            grad.setColorAt(0.0, QColor("#4C8FFF")); grad.setColorAt(1.0, QColor("#1F5FD6"))
            p.setPen(Qt.PenStyle.NoPen); p.setBrush(QBrush(grad))
            p.drawRoundedRect(0, 0, size, size, size * 0.24, size * 0.24)
            gp = icons.pixmap("logo", "#FFFFFF", int(size * 0.62), dpr=1.0, sw=1.9)
            p.drawPixmap(int(size * 0.19), int(size * 0.19), gp)
            p.end()
            ic.addPixmap(pm)
        self.setWindowIcon(ic)

    def _apply_dwm(self):
        apply_dark_titlebar(self)

    # ------------------------------------------------------------ UI 组装
    def _build_ui(self):
        root = glass.AmbientWidget(self)
        root.setObjectName("ambientRoot")
        self._root = root
        self.setCentralWidget(root)
        rl = QVBoxLayout(root)
        rl.setContentsMargins(12, 10, 12, 10)
        rl.setSpacing(10)
        self.topbar = TopBar(self.state, root)
        rl.addWidget(self.topbar)
        mid = QWidget(root)
        mid.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        mid.setStyleSheet("background: transparent;")
        ml = QHBoxLayout(mid)
        ml.setContentsMargins(0, 0, 0, 0)
        ml.setSpacing(10)
        self.nav = NavRail(mid)
        ml.addWidget(self.nav)
        self.stack = QStackedWidget(mid)
        self.stack.setObjectName("stack")
        self.stack.setStyleSheet("QStackedWidget#stack { background: transparent; border: none; }")
        ml.addWidget(self.stack, 1)
        rl.addWidget(mid, 1)
        self.status = StatusBar(self.state, root)
        rl.addWidget(self.status)
        self.page_modeling = ModelingPage(self.state, self.stack)
        self.page_solid = SolidPage(self.state, self.stack)
        self.page_signs = SignPage(self.state, self.stack)
        self.page_classplate = ClassplatePage(self.state, self.stack)
        self.page_box = BoxPage(self.state, self.stack)
        self.page_projects = ProjectsPage(self.state, self.stack)
        self.page_printers = PrintersPage(self.state, self.stack)
        self.page_materials = MaterialsPage(self.state, self.stack)
        self.page_settings = SettingsPage(self.state, self.stack)
        self.pages = [self.page_modeling, self.page_solid, self.page_signs, self.page_classplate, self.page_box,
                      self.page_projects, self.page_printers, self.page_materials, self.page_settings]
        for p in self.pages:
            self.stack.addWidget(p)

    def _wire(self):
        st = self.state
        tb = self.topbar
        tb.projectsClicked.connect(lambda: self.nav.setCurrent(5, emit=True))
        tb.newClicked.connect(lambda: self._new_doc())
        tb.openClicked.connect(self._open_dialog)
        tb.saveClicked.connect(lambda: self._save())
        tb.undoClicked.connect(st.undo)
        tb.redoClicked.connect(st.redo)
        tb.generateClicked.connect(self._generate)
        tb.exportClicked.connect(self.open_export_dialog)
        tb.bambuClicked.connect(self.publish_to_bambu)
        tb.themeClicked.connect(st.toggle_theme)
        self.nav.currentChanged.connect(self._on_nav)
        self.nav.themeToggleRequested.connect(st.toggle_theme)
        self.page_projects.openRequested.connect(self._open_path)
        self.page_projects.newRequested.connect(lambda kind: self._new_doc(kind))
        self.status.issuesClicked.connect(self._show_issues)
        st.themeChanged.connect(self._on_theme)
        st.documentChanged.connect(self._update_title)
        st.documentChanged.connect(self._sync_page_to_kind)
        st.paramsChanged.connect(lambda *_: self._update_title())
        st.modelReady.connect(lambda *_: self._update_title())
        st.modelStarted.connect(self._on_build_started)
        st.modelReady.connect(self._on_build_done)
        st.modelFailed.connect(self._on_build_done)

    def _shortcuts(self):
        def sc(seq, fn):
            s = QShortcut(QKeySequence(seq), self)
            s.activated.connect(fn)
            return s
        sc("Ctrl+N", lambda: self._new_doc())
        sc("Ctrl+O", self._open_dialog)
        sc("Ctrl+S", lambda: self._save())
        sc("Ctrl+Shift+S", lambda: self._save(save_as=True))
        sc("Ctrl+Z", self.state.undo)
        sc("Ctrl+Y", self.state.redo)
        sc("Ctrl+Shift+Z", self.state.redo)
        sc("F5", self._generate)
        sc("Ctrl+E", self.open_export_dialog)
        sc("Delete", self._delete_selected)

    # ------------------------------------------------------------ 动作
    def _generate(self):
        self.state.start_build()
        self.status.lbl_status.setText("已请求重新生成模型…")

    def _on_build_started(self, msg: str):
        self.topbar.btn_generate.setText("计算中…")
        self.topbar.btn_generate.setEnabled(False)

    def _on_build_done(self, *args):
        self.topbar.btn_generate.setText("生成模型")
        self.topbar.btn_generate.setEnabled(True)

    def _new_doc(self, kind: str | None = None):
        if kind is None:
            idx = self.nav.current()
            kind = {0: "letters", 1: "solid", 2: "sign", 3: "classplate", 4: "box"}.get(idx, "letters")
        if self.state.dirty and self.state.result is not None:
            ret = QMessageBox.question(self, "新建项目", "当前项目有尚未保存的修改，确定新建项目吗？",
                                       QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
            if ret != QMessageBox.StandardButton.Yes:
                return
        target = KIND_PAGE.get(kind, 0)
        self.nav.setCurrent(target, emit=False)
        self.stack.setCurrentIndex(target)
        self.state.new_document(kind)
        self._update_title()

    def _open_dialog(self):
        path, _ = QFileDialog.getOpenFileName(self, "打开 SignForge 3D 项目", proj.projects_dir(), "SignForge 项目 (*.signforge)")
        if path:
            self._open_path(path)

    def _open_path(self, path: str):
        if self.state.dirty and self.state.result is not None:
            ret = QMessageBox.question(self, "打开项目", "当前项目有尚未保存的修改，确定打开其它项目吗？",
                                       QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
            if ret != QMessageBox.StandardButton.Yes:
                return
        if self.state.open_project(path):
            kind = self.state.kind
            idx = KIND_PAGE.get(kind, 0)
            self.nav.setCurrent(idx, emit=False)
            self.stack.setCurrentIndex(idx)
            show_toast(self, f"已打开项目：{os.path.basename(path)}", "success")
        else:
            show_toast(self, "打开项目失败：文件格式无效或已损坏。", "error")
        self._update_title()

    def _save(self, save_as: bool = False):
        if save_as:
            base = os.path.join(proj.projects_dir(), f"{(self.state.doc.get('name') or '项目')}{proj.PROJECT_EXT}")
            path, _ = QFileDialog.getSaveFileName(self, "另存为 SignForge 3D 项目", base, "SignForge 项目 (*.signforge)")
            if not path:
                return
            saved = self.state.save_project(path)
        else:
            saved = self.state.save_project()
        if saved:
            show_toast(self, f"已保存：{os.path.basename(saved)}", "success")
            self.state.projectsChanged.emit()
        else:
            show_toast(self, "保存失败，请检查磁盘权限。", "error")
        self._update_title()

    def _delete_selected(self):
        sel = self.state.selection
        if not sel or self.state.kind != "letters":
            return
        if sel.get("kind") == "led":
            self.state.remove_led(sel["id"])
        elif sel.get("kind") == "mount":
            self.state.remove_mount(sel["id"])

    def _on_nav(self, idx: int):
        if idx in (0, 1, 2, 3, 4):
            want = PAGE_KEYS[idx]
            if self.state.kind != want:
                if self.state.dirty and self.state.result is not None:
                    ret = QMessageBox.question(self, "切换工作区", f"切换到“{['发光字建模', '立体字建模', '警示牌制作', '班牌制作', '名片座制作'][idx]}”将新建一个{KIND_LABEL.get(want, '')}项目（当前未保存的修改不会保留）。是否继续？",
                                               QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
                    if ret != QMessageBox.StandardButton.Yes:
                        self.nav.setCurrent(KIND_PAGE.get(self.state.kind, 0), emit=False)
                        return
                self.stack.setCurrentIndex(idx)
                self.state.new_document(want)
                self._update_title()
                return
        self.stack.setCurrentIndex(idx)

    def _on_theme(self):
        t = th.theme()
        self._apply_root_theme()
        self.topbar.refresh_theme()
        self.nav.update()
        self.status.refresh_theme()
        for p in self.pages:
            try:
                p.apply_theme()
            except Exception:
                pass
        for page_attr in ("page_modeling", "page_solid", "page_signs", "page_classplate", "page_box"):
            page = getattr(self, page_attr, None)
            if page is not None:
                panel = getattr(page, "panel", None) or getattr(page, "sign_panel", None)
                if panel is not None and hasattr(panel, "on_selection"):
                    try:
                        panel.on_selection(self.state.selection)
                    except Exception:
                        pass
        self.page_settings._sync_theme()
        from .widgets import refresh_theme
        refresh_theme(self)
        self._apply_dwm()

    def _sync_page_to_kind(self):
        idx = self.stack.currentIndex()
        if idx in (0, 1, 2, 3, 4):
            want = KIND_PAGE.get(self.state.kind, 0)
            if idx != want:
                self.nav.setCurrent(want, emit=False)
                self.stack.setCurrentIndex(want)

    def _update_title(self):
        name = self.state.doc.get("name") or "未命名项目"
        star = " *" if self.state.dirty else ""
        self.setWindowTitle(f"{name}{star} — SignForge 3D")

    def _show_issues(self):
        if self._issue_popup is not None:
            try:
                self._issue_popup.close()
            except Exception:
                pass
        pop = IssuePopup(self)
        res = self.state.result
        pop.set_issues(res.issues if res else [], "几何校验结果")
        gp = self.status.mapToGlobal(self.status.rect().topRight())
        x = gp.x() - pop.width() - 12
        y = gp.y() - pop.height() - 6
        pop.move(max(8, x), max(8, y))
        pop.show(); pop.raise_()
        self._issue_popup = pop

    # ------------------------------------------------------------ 导出
    def open_export_dialog(self):
        st = self.state
        if st.result is None or st.is_building:
            show_toast(self, "模型尚未生成完成，请稍候再导出。", "warning")
            return
        if st.kind != self._page_kind():
            show_toast(self, "请先切换到当前项目对应的工作区。", "warning")
            return
        dlg = ExportDialog(st, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        vals = dlg.values()
        ok, msg = st.preflight_export()
        if not ok:
            QMessageBox.warning(self, "无法导出", msg)
            return
        if st.result.warnings:
            ret = QMessageBox.question(self, "存在校验警告",
                                       f"当前模型存在 {len(st.result.warnings)} 个警告：\n{st.result.warnings[0].message}\n\n是否仍要继续导出？",
                                       QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
            if ret != QMessageBox.StandardButton.Yes:
                return
        out_dir = vals["out_dir"]
        try:
            os.makedirs(out_dir, exist_ok=True)
        except Exception as exc:
            QMessageBox.warning(self, "无法创建输出文件夹", str(exc))
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            report = st.export_document(out_dir, vals["base"], vals["options"])
        except Exception as exc:
            import traceback; traceback.print_exc()
            report = {"ok": False, "files": [], "reports": [], "error": f"{type(exc).__name__}: {exc}"}
        finally:
            QApplication.restoreOverrideCursor()
        self._last_export_dir = out_dir
        self._last_export_report = report
        if report.get("ok"):
            st.statusMessage.emit(f"导出完成并通过校验：{len(report.get('files', []))} 个文件")
            show_toast(self, "导出完成，已通过独立 3MF 校验", "success")
        elif report.get("error"):
            show_toast(self, f"导出失败：{report['error']}", "error", 4200)
        else:
            show_toast(self, "导出完成，但校验发现问题，请查看报告", "warning", 3600)
        rdlg = ReportDialog(report, out_dir, self)
        rdlg.exec()

    # ------------------------------------------------------------ 一键发布到 Bambu Studio
    def publish_to_bambu(self):
        st = self.state
        if st.result is None or st.is_building:
            show_toast(self, "模型尚未生成完成，请稍候再发布到 Bambu Studio。", "warning")
            return
        if st.kind != self._page_kind():
            show_toast(self, "请先切换到当前项目对应的工作区。", "warning")
            return
        ok, msg = st.preflight_export()
        if not ok:
            QMessageBox.warning(self, "无法发布到 Bambu Studio", msg)
            return
        exe = bambu_studio.find_bambu_studio((st.settings.get("bambu_studio_path") or "").strip() or None)
        if not exe:
            QMessageBox.information(self, "定位 Bambu Studio",
                                    "未自动找到 Bambu Studio（bambu-studio.exe）。\n\n请在接下来的窗口中选择 Bambu Studio 主程序，"
                                    "通常在 C:\\Program Files\\Bambu Studio\\bambu-studio.exe；选择后会记住该路径。")
            path, _ = QFileDialog.getOpenFileName(self, "选择 Bambu Studio 程序（bambu-studio.exe）",
                                                  os.environ.get("ProgramFiles", "C:\\Program Files"),
                                                  "Bambu Studio (bambu-studio.exe);;可执行文件 (*.exe)")
            if not path:
                show_toast(self, "未找到 Bambu Studio，已取消发布。", "warning")
                return
            exe = path
            st.update_setting("bambu_studio_path", exe)
        elif exe != (st.settings.get("bambu_studio_path") or ""):
            st.update_setting("bambu_studio_path", exe)
        res = bambu_studio.publish(st, exe)
        if not res.get("ok"):
            show_toast(self, f"发布到 Bambu Studio 失败：{res.get('error', '未知错误')}", "error", 4200)
            return
        st.statusMessage.emit(f"已发布到 Bambu Studio：{os.path.basename(res['file'])}")
        show_toast(self, f"已导出彩色 3MF 并用 Bambu Studio 打开：\n{os.path.basename(res['file'])}\n在 Bambu Studio 中确认耗材颜色与打印参数，切片后即可发送打印。", "success", 4200)

    def _page_kind(self) -> str:
        idx = self.stack.currentIndex()
        return PAGE_KEYS[idx] if 0 <= idx <= 4 else "letters"

    def closeEvent(self, e):
        try:
            if self.state.dirty and self.state.result is not None:
                self.state.doc["ui"] = {"hidden": sorted(self.state.hidden), "locked": sorted(self.state.locked), "selected": self.state.selection}
                proj.autosave(self.state.doc)
        except Exception:
            pass
        super().closeEvent(e)
