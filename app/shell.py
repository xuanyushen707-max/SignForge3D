"""应用外壳：顶部工具栏、左侧 Fluent 导航栏、底部状态栏与校验问题弹窗。"""
from __future__ import annotations

import time

from PySide6.QtCore import Qt, Signal, QRectF, QPointF, QEasingCurve, QVariantAnimation, QTimer, QSize
from PySide6.QtGui import QPainter, QPen, QColor, QFontMetrics, QLinearGradient, QBrush
from PySide6.QtWidgets import QWidget, QHBoxLayout, QVBoxLayout, QLabel, QFrame, QSizePolicy, QScrollArea, QApplication

from . import theme as th
from . import icons
from . import glass
from .widgets import FluentButton, IconButton, ScrollPanel

NAV_ITEMS = [
    ("letters", "发光字建模", "letters"),
    ("solid", "立体字建模", "cube"),
    ("sign", "警示牌制作", "sign"),
    ("classplate", "班牌制作", "classplate"),
    ("box", "名片座制作", "box"),
    ("projects", "项目管理", "projects"),
    ("printers", "打印机配置", "printer"),
    ("materials", "材料管理", "materials"),
    ("settings", "软件设置", "settings"),
]


class TopBar(QWidget):
    projectsClicked = Signal()
    newClicked = Signal()
    openClicked = Signal()
    saveClicked = Signal()
    undoClicked = Signal()
    redoClicked = Signal()
    generateClicked = Signal()
    exportClicked = Signal()
    bambuClicked = Signal()
    themeClicked = Signal()

    def __init__(self, state, parent=None):
        super().__init__(parent)
        self.state = state
        self.setFixedHeight(54)
        self.setObjectName("topBar")
        hl = QHBoxLayout(self)
        hl.setContentsMargins(14, 0, 12, 0)
        hl.setSpacing(4)
        # 品牌区
        self._logo = QLabel(self)
        self._logo.setFixedSize(34, 34)
        hl.addWidget(self._logo)
        name_col = QVBoxLayout(); name_col.setContentsMargins(6, 0, 6, 0); name_col.setSpacing(0)
        self._name = QLabel("SignForge 3D", self); self._name.setFont(th.font(15, 700))
        self._sub = QLabel("参数化发光字与多色标识建模", self); self._sub.setFont(th.font(11))
        name_col.addWidget(self._name); name_col.addWidget(self._sub)
        hl.addLayout(name_col)
        hl.addSpacing(10)
        self._sep1 = self._sep(hl)
        # 项目操作
        self.btn_projects = FluentButton("项目管理", "subtle", "projects", self, height=34)
        self.btn_new = FluentButton("新建", "subtle", "new", self, height=34)
        self.btn_open = FluentButton("打开", "subtle", "open", self, height=34)
        self.btn_save = FluentButton("保存", "subtle", "save", self, height=34)
        for b, sig in ((self.btn_projects, self.projectsClicked), (self.btn_new, self.newClicked),
                       (self.btn_open, self.openClicked), (self.btn_save, self.saveClicked)):
            b.clicked.connect(sig.emit)
            hl.addWidget(b)
        self.btn_projects.setToolTip("进入项目管理页面")
        self.btn_new.setToolTip("新建项目 (Ctrl+N)")
        self.btn_open.setToolTip("打开 .signforge 项目 (Ctrl+O)")
        self.btn_save.setToolTip("保存项目 (Ctrl+S)")
        self._sep2 = self._sep(hl)
        self.btn_undo = FluentButton("撤销", "subtle", "undo", self, height=34)
        self.btn_redo = FluentButton("重做", "subtle", "redo", self, height=34)
        self.btn_undo.clicked.connect(self.undoClicked.emit)
        self.btn_redo.clicked.connect(self.redoClicked.emit)
        hl.addWidget(self.btn_undo); hl.addWidget(self.btn_redo)
        hl.addStretch(1)
        # 主要操作
        self.btn_generate = FluentButton("生成模型", "primary", "generate", self, height=36)
        self.btn_generate.setToolTip("按当前参数重新计算几何模型 (F5)")
        self.btn_generate.clicked.connect(self.generateClicked.emit)
        hl.addWidget(self.btn_generate)
        hl.addSpacing(4)
        self.btn_export = FluentButton("导出彩色 3MF", "secondary", "export", self, height=36)
        self.btn_export.setToolTip("导出彩色 3MF（整体装配 / 平铺布局 / STL / 颜色清单）并自动校验 (Ctrl+E)")
        self.btn_export.clicked.connect(self.exportClicked.emit)
        hl.addWidget(self.btn_export)
        hl.addSpacing(4)
        self.btn_bambu = FluentButton("Bambu Studio 打印", "accent", "printer", self, height=36)
        self.btn_bambu.setToolTip("一键发布到 Bambu Studio：导出整体装配彩色 3MF 并自动用 Bambu Studio 打开，直接切片并 3D 打印")
        self.btn_bambu.clicked.connect(self.bambuClicked.emit)
        hl.addWidget(self.btn_bambu)
        hl.addSpacing(6)
        self.btn_theme = IconButton("theme_dark", "切换深色 / 浅色主题", 36, 18, parent=self)
        self.btn_theme.clicked.connect(self.themeClicked.emit)
        hl.addWidget(self.btn_theme)
        self.refresh_theme()
        self.update_history(False, "", False, "")
        state.undoStateChanged.connect(self._on_history)

    def _sep(self, layout):
        w = QWidget(self); w.setFixedSize(1, 22)
        layout.addSpacing(4); layout.addWidget(w); layout.addSpacing(4)
        return w

    def _on_history(self):
        st = self.state
        self.update_history(st.can_undo(), st.undo_label(), st.can_redo(), st.redo_label())

    def update_history(self, can_undo: bool, undo_label: str, can_redo: bool, redo_label: str):
        self.btn_undo.setEnabled(can_undo)
        self.btn_redo.setEnabled(can_redo)
        self.btn_undo.setToolTip(f"撤销：{undo_label} (Ctrl+Z)" if can_undo else "撤销 (Ctrl+Z)")
        self.btn_redo.setToolTip(f"重做：{redo_label} (Ctrl+Y)" if can_redo else "重做 (Ctrl+Y)")

    def refresh_theme(self):
        t = th.theme()
        self._name.setStyleSheet(f"color: {t.text}; background: transparent;")
        self._sub.setStyleSheet(f"color: {t.text_mute}; background: transparent;")
        for s in (self._sep1, self._sep2):
            s.setStyleSheet(f"background: {th.rgba(t.border_strong, 0.7)}; border-radius: 1px;")
        self.btn_theme.set_icon_name("theme_light" if t.dark else "theme_dark")
        # logo：羽电工作室徽标（资源缺失时回退到自绘 SF 图标）
        size = 34
        from PySide6.QtGui import QPixmap
        from . import branding
        dpr = float(QApplication.instance().devicePixelRatio())
        ep = branding.emblem_pixmap(size, dpr)
        if ep is not None:
            self._logo.setPixmap(ep)
            self._logo.setToolTip("SignForge 3D · 羽电工作室 出品")
            self.update()
            return
        pm = QPixmap(int(size * dpr), int(size * dpr))
        pm.setDevicePixelRatio(dpr)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        grad = QLinearGradient(0, 0, size, size)
        grad.setColorAt(0.0, QColor("#4C8FFF" if t.dark else "#3B82F6"))
        grad.setColorAt(1.0, QColor("#1F5FD6" if t.dark else "#1A5BD0"))
        p.setPen(Qt.PenStyle.NoPen); p.setBrush(QBrush(grad))
        p.drawRoundedRect(QRectF(0, 0, size, size), 9, 9)
        gp = icons.pixmap("logo", "#FFFFFF", 22, dpr=dpr, sw=1.8)
        p.drawPixmap(int((size - 22) / 2), int((size - 22) / 2), gp)
        p.end()
        self._logo.setPixmap(pm)
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        glass.paint_glass(p, QRectF(1.0, 1.0, self.width() - 2.0, self.height() - 2.0), 18.0, th.theme(), tone="panel")
        p.end()


class NavRail(QWidget):
    currentChanged = Signal(int)
    themeToggleRequested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedWidth(86)
        self.setMouseTracking(True)
        self._current = 0
        self._hover = -1
        self._ind = 0.0
        self._theme_hover = False
        self._item_h = 60
        self._top = 12
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(220)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(lambda v: (setattr(self, "_ind", float(v)), self.update()))
        self._theme_rect = QRectF()

    def current(self) -> int:
        return self._current

    def setCurrent(self, idx: int, emit: bool = False):
        idx = max(0, min(len(NAV_ITEMS) - 1, int(idx)))
        if idx == self._current:
            return
        self._current = idx
        self._anim.stop()
        self._anim.setStartValue(self._ind)
        self._anim.setEndValue(float(idx))
        self._anim.start()
        if emit:
            self.currentChanged.emit(idx)

    def _index_at(self, y: float) -> int:
        if y < self._top or y > self._top + len(NAV_ITEMS) * self._item_h:
            return -1
        return int((y - self._top) // self._item_h)

    def mouseMoveEvent(self, e):
        idx = self._index_at(e.position().y())
        th_hov = self._theme_rect.contains(e.position())
        if idx != self._hover or th_hov != self._theme_hover:
            self._hover = idx
            self._theme_hover = th_hov
            self.setCursor(Qt.CursorShape.PointingHandCursor if (idx >= 0 or th_hov) else Qt.CursorShape.ArrowCursor)
            self.update()

    def leaveEvent(self, e):
        self._hover = -1
        self._theme_hover = False
        self.update()

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            return
        if self._theme_rect.contains(e.position()):
            self.themeToggleRequested.emit()
            return
        idx = self._index_at(e.position().y())
        if idx >= 0 and idx != self._current:
            self.setCurrent(idx, emit=True)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._theme_rect = QRectF(self.width() / 2 - 21, self.height() - 88, 42, 34)

    def paintEvent(self, e):
        t = th.theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = self.width(), self.height()
        glass.paint_glass(p, QRectF(1.0, 1.0, w - 2.0, h - 2.0), 22.0, t, tone="panel")
        # 悬浮高亮（hover）玻璃胶囊
        if 0 <= self._hover < len(NAV_ITEMS) and self._hover != self._current:
            hy = self._top + self._hover * self._item_h
            glass.paint_glass(p, QRectF(10, hy + 4, w - 20, self._item_h - 8), 15.0, t, tone="pill", shadow=False)
        # 选中胶囊（随指示动画平滑滑动）
        iy = self._top + self._ind * self._item_h
        glass.paint_glass(p, QRectF(10, iy + 4, w - 20, self._item_h - 8), 15.0, t, tone="accent", shadow=False)
        for i, (key, label, icon_name) in enumerate(NAV_ITEMS):
            y = self._top + i * self._item_h
            active = i == self._current
            hovered = i == self._hover
            icon_col = QColor("#FFFFFF") if active else (t.c("text") if hovered else t.c("text_dim"))
            pm = icons.pixmap(icon_name, icon_col.name(), 21, sw=1.65)
            p.drawPixmap(int(w / 2 - 10.5), int(y + 8), pm)
            p.setPen(QColor("#FFFFFF") if active else (t.c("text") if hovered else t.c("text_mute")))
            p.setFont(th.font(11, 600 if active else 400))
            p.drawText(QRectF(2, y + 32, w - 4, 17), int(Qt.AlignmentFlag.AlignCenter), label)
        # 底部：主题切换 + 版本
        tr = self._theme_rect
        if self._theme_hover:
            glass.paint_glass(p, tr.adjusted(0, 0, 0, 0), 12.0, t, tone="pill", shadow=False)
        pm = icons.pixmap("theme_light" if t.dark else "theme_dark", t.accent if self._theme_hover else t.text_dim, 17)
        p.drawPixmap(int(tr.center().x() - 8.5), int(tr.center().y() - 8.5), pm)
        p.setPen(t.c("text_mute"))
        p.setFont(th.font(10))
        from core.project import APP_VERSION as _AV
        p.drawText(QRectF(0, h - 46, w - 1, 18), int(Qt.AlignmentFlag.AlignCenter), f"v{_AV}")
        p.setFont(th.font(9))
        p.setPen(t.c("text_mute", 0.9))
        p.drawText(QRectF(0, h - 30, w - 1, 18), int(Qt.AlignmentFlag.AlignCenter), "Liquid Glass")
        p.end()


class _MiniProgress(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(120, 8)
        self._busy = False
        self._value = 0.0
        self._phase = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)

    def set_busy(self, busy: bool):
        self._busy = busy
        if busy and not self._timer.isActive():
            self._timer.start()
        elif not busy:
            self._timer.stop()
        self.update()

    def set_value(self, v: float):
        self._value = max(0.0, min(1.0, float(v)))
        self.update()

    def _tick(self):
        self._phase = (self._phase + 0.035) % 1.0
        self.update()

    def paintEvent(self, e):
        t = th.theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(0, 1, self.width(), self.height() - 2)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(t.c("text", 0.10 if t.dark else 0.12))
        p.drawRoundedRect(r, 3, 3)
        if self._busy:
            w = r.width()
            seg = max(24.0, w * 0.3)
            x = -seg + (w + seg) * self._phase
            p.setClipRect(r)
            grad = QLinearGradient(x, 0, x + seg, 0)
            grad.setColorAt(0.0, t.c("accent", 0.0)); grad.setColorAt(0.5, t.c("accent")); grad.setColorAt(1.0, t.c("accent", 0.0))
            p.setBrush(QBrush(grad))
            p.drawRoundedRect(QRectF(x, r.y(), seg, r.height()), 3, 3)
        else:
            fw = r.width() * max(0.02, self._value)
            fg = QLinearGradient(r.x(), 0, r.x() + fw, 0)
            fg.setColorAt(0.0, t.c("accent").lighter(112)); fg.setColorAt(1.0, t.c("accent_hover"))
            p.setBrush(QBrush(fg))
            p.drawRoundedRect(QRectF(r.x(), r.y(), fw, r.height()), 3, 3)
        p.end()


class _IssueChip(QWidget):
    clicked = Signal()

    def __init__(self, level: str, parent=None):
        super().__init__(parent)
        self.level = level
        self.count = 0
        self._hover = False
        self.setFixedHeight(22)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("点击查看校验错误" if level == "error" else "点击查看校验警告")
        self._update_width()

    def set_count(self, n: int):
        self.count = int(n)
        self._update_width()
        self.update()

    def _update_width(self):
        fm = QFontMetrics(th.font(11, 600))
        self.setFixedWidth(24 + fm.horizontalAdvance(f"{self.count}"))

    def enterEvent(self, e):
        self._hover = True; self.update()

    def leaveEvent(self, e):
        self._hover = False; self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()

    def paintEvent(self, e):
        t = th.theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        col = t.c("error") if self.level == "error" else t.c("warning")
        active = self.count > 0
        if self._hover:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(th.qcolor(col if active else t.c("text"), 0.12))
            p.drawRoundedRect(QRectF(0, 1, self.width(), self.height() - 2), 6, 6)
        fg = col if active else t.c("text_mute")
        pm = icons.pixmap("error" if self.level == "error" else "warning", fg.name(), 13, sw=1.8)
        p.drawPixmap(5, 4, pm)
        p.setPen(fg)
        p.setFont(th.font(11, 600))
        p.drawText(QRectF(21, 0, self.width() - 22, self.height()), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), str(self.count))
        p.end()


class IssuePopup(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(14, 12, 14, 12)
        self._lay.setSpacing(8)
        self._scroll = ScrollPanel(self, margins=(0, 0, 6, 0), spacing=8)
        self._lay.addWidget(self._scroll)
        self.setFixedWidth(440)

    def set_issues(self, issues: list, title: str = "几何校验结果"):
        while self._scroll.vbox.count():
            item = self._scroll.vbox.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        t = th.theme()
        hd = QLabel(title, self._scroll.content); hd.setFont(th.font(13, 600)); hd.setStyleSheet(f"color: {t.text}; background: transparent;")
        self._scroll.vbox.addWidget(hd)
        if not issues:
            ok = QLabel("✓ 未发现错误或警告。所有打印零件网格水密，模型在打印机平台范围内。", self._scroll.content)
            ok.setWordWrap(True); ok.setFont(th.font(12)); ok.setStyleSheet(f"color: {t.success}; background: transparent;")
            self._scroll.vbox.addWidget(ok)
        order = {"error": 0, "warning": 1, "info": 2}
        for it in sorted(issues, key=lambda i: order.get(i.level, 3)):
            col = {"error": t.error, "warning": t.warning, "info": t.info}.get(it.level, t.info)
            icon_name = {"error": "error", "warning": "warning", "info": "info"}.get(it.level, "info")
            row = QWidget(self._scroll.content)
            hl = QHBoxLayout(row); hl.setContentsMargins(0, 0, 0, 0); hl.setSpacing(8)
            ic = QLabel(row); ic.setPixmap(icons.pixmap(icon_name, col, 15)); ic.setFixedWidth(18)
            ic.setStyleSheet("background: transparent;"); hl.addWidget(ic)
            txt = f"{it.message}" + (f"\n建议：{it.hint}" if it.hint else "")
            lb = QLabel(txt, row); lb.setWordWrap(True); lb.setFont(th.font(12))
            lb.setStyleSheet(f"color: {t.text if it.level != 'info' else t.text_dim}; background: transparent;")
            hl.addWidget(lb, 1)
            self._scroll.vbox.addWidget(row)
        self._scroll.vbox.addStretch(1)
        self.adjustSize()
        h = min(self.sizeHint().height(), 380)
        self.setFixedHeight(max(120, h))

    def paintEvent(self, e):
        t = th.theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        p.setBrush(t.c("card", 0.975))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(r, 18, 18)
        glass.paint_glass(p, r, 18.0, t, tone="menu", shadow=False)
        p.end()


class StatusBar(QWidget):
    issuesClicked = Signal()

    def __init__(self, state, parent=None):
        super().__init__(parent)
        self.state = state
        self.setFixedHeight(34)
        self._building = False
        self._progress_val = 0.0
        self._last_ms = 0.0
        hl = QHBoxLayout(self)
        hl.setContentsMargins(14, 0, 10, 0)
        hl.setSpacing(10)
        self.lbl_size = QLabel("模型 —", self)
        self.lbl_size.setFont(th.font(12, 500))
        hl.addWidget(self.lbl_size)
        self._sep(hl)
        self.lbl_printer = QLabel("打印机 —", self)
        self.lbl_printer.setFont(th.font(12))
        hl.addWidget(self.lbl_printer)
        hl.addStretch(1)
        self.progress = _MiniProgress(self)
        hl.addWidget(self.progress)
        self.lbl_progress = QLabel("就绪", self)
        self.lbl_progress.setFont(th.font(12, 500))
        self.lbl_progress.setMinimumWidth(110)
        hl.addWidget(self.lbl_progress)
        hl.addStretch(1)
        self.lbl_status = QLabel("就绪", self)
        self.lbl_status.setFont(th.font(12))
        self.lbl_status.setMaximumWidth(320)
        hl.addWidget(self.lbl_status)
        self._sep(hl)
        self.chip_err = _IssueChip("error", self); self.chip_err.set_count(0)
        self.chip_warn = _IssueChip("warning", self); self.chip_warn.set_count(0)
        self.chip_err.clicked.connect(self.issuesClicked.emit)
        self.chip_warn.clicked.connect(self.issuesClicked.emit)
        hl.addWidget(self.chip_err); hl.addWidget(self.chip_warn)
        self._sync_theme()
        state.modelStarted.connect(self._on_started)
        state.modelProgress.connect(self._on_progress)
        state.modelReady.connect(self._on_ready)
        state.modelFailed.connect(self._on_failed)
        state.statusMessage.connect(self._on_status)
        state.issuesChanged.connect(self._on_issues)
        state.documentChanged.connect(self._on_doc)
        state.themeChanged.connect(self._sync_theme)
        self._on_doc()

    def _sep(self, hl):
        w = QWidget(self); w.setFixedSize(1, 14); w.setObjectName("sbSep")
        hl.addWidget(w)
        return w

    def _sync_theme(self):
        t = th.theme()
        self.setStyleSheet(f"StatusBar {{ background: transparent; border: none; }} "
                           f"StatusBar QLabel {{ color: {t.text_dim}; background: transparent; }} "
                           f"#sbSep {{ background: {th.rgba(t.border_strong, 0.75)}; border-radius: 1px; }}")
        self.update()

    def refresh_theme(self):
        self._sync_theme()

    def paintEvent(self, e):
        t = th.theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        glass.paint_glass(p, QRectF(1.0, 1.0, self.width() - 2.0, self.height() - 2.0), 17.0, t, tone="panel")
        p.end()

    def _on_doc(self):
        self._on_issues()
        res = self.state.result
        if res is None:
            self.lbl_size.setText("模型 —")
            self.lbl_progress.setText("就绪")
            self.progress.set_busy(False)
        p = self.state.printer()
        self.lbl_printer.setText(f"打印机 {p.get('name', '—')} · {p.get('x')}×{p.get('y')}×{p.get('z')} mm")
        self.lbl_status.setText("就绪")

    def _on_started(self, msg: str):
        self._building = True
        self._progress_val = 0.0
        self.progress.set_busy(True)
        self.progress.set_value(0.0)
        self.lbl_progress.setText("计算中…")
        self.lbl_status.setText(msg or "正在计算几何…")

    def _on_progress(self, p: float, msg: str):
        self._building = True
        self._progress_val = float(p)
        self.progress.set_busy(True)
        self.progress.set_value(p)
        self.lbl_progress.setText(f"计算中 {int(round(p * 100))}%")
        self.lbl_status.setText(msg)

    def _on_ready(self, result, params):
        self._building = False
        self.progress.set_busy(False)
        self.progress.set_value(1.0)
        ms = result.stats.get("ms", 0)
        self.lbl_progress.setText(f"完成 · {ms:.0f} ms")
        self.lbl_size.setText(f"模型 {result.size[0]:.1f} × {result.size[1]:.1f} × {result.size[2]:.1f} mm · {result.stats.get('triangles', 0):,} 面 · {result.stats.get('parts', 0)} 件")
        p = self.state.printer()
        self.lbl_printer.setText(f"打印机 {p.get('name', '—')} · {p.get('x')}×{p.get('y')}×{p.get('z')} mm")
        self._on_issues()

    def _on_failed(self, msg: str):
        self._building = False
        self.progress.set_busy(False)
        self.lbl_progress.setText("计算失败")
        self.lbl_status.setText(msg[:120])

    def _on_status(self, msg: str):
        self.lbl_status.setText(msg)

    def _on_issues(self):
        res = self.state.result
        n_err = len(res.errors) if res else 0
        n_warn = len(res.warnings) if res else 0
        self.chip_err.set_count(n_err)
        self.chip_warn.set_count(n_warn)
