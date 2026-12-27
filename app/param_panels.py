"""右侧参数面板：发光字建模（7 张可折叠卡片）与警示牌制作。"""
from __future__ import annotations

import os
import shutil

from PySide6.QtCore import Qt, Signal, QTimer, QPoint, QRectF
from PySide6.QtGui import QFontMetrics, QPainter
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QFrame, QLineEdit, QPlainTextEdit,
                               QFileDialog, QSizePolicy, QPushButton, QInputDialog, QMessageBox, QDialog)

from . import theme as th
from . import icons
from . import glass
from .widgets import (FluentButton, IconButton, ToggleSwitch, FluentSlider, NumberBox, FluentComboBox,
                      SegmentControl, CollapsibleCard, ColorPickerButton, ParamSlider, ScrollPanel, Divider,
                      make_field_row, make_toggle_row, show_toast)
from core.fonts import list_fonts, refresh_fonts, get_face
from core.engine import HOLE_TYPES
from core.signs_engine import SIGN_TEMPLATES, SHAPES, ICONS
from core.project import app_data_dir

CARD_TITLES = {
    "text": ("文字字体", "letters"),
    "base": ("底壳结构", "box"),
    "face": ("透光面板", "face"),
    "led": ("LED 灯条与卡扣", "led"),
    "mount": ("安装孔位", "hole"),
    "stand": ("立牌底座", "bed"),
    "color": ("颜色材料", "palette"),
    "print": ("打印参数", "printer"),
}


class _BasePanel(QWidget):
    pickModeRequested = Signal(object)
    exportRequested = Signal()
    issuesRequested = Signal()

    def __init__(self, state, parent=None):
        super().__init__(parent)
        self.state = state
        self._syncing = False
        self.cards: dict[str, CollapsibleCard] = {}
        self._controls: dict[str, object] = {}
        self._rows: dict[str, QWidget] = {}
        if hasattr(state, "fontsChanged"):
            state.fontsChanged.connect(self._on_fonts_changed)
        self._build_shell()

    def _build_shell(self):
        self.setObjectName("paramPanel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.setMinimumWidth(336)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        # 头部
        header = QWidget(self)
        header.setFixedHeight(46)
        hl = QHBoxLayout(header)
        hl.setContentsMargins(14, 0, 8, 0)
        hl.setSpacing(6)
        ic = QLabel(header); ic.setPixmap(icons.pixmap("settings", th.theme().accent, 16))
        hl.addWidget(ic)
        ttl = QLabel("参数设置", header); ttl.setFont(th.font(13, 600)); ttl.setObjectName("ppTitle")
        hl.addWidget(ttl)
        self.ctx_lbl = QLabel("", header); self.ctx_lbl.setFont(th.font(11)); self.ctx_lbl.setObjectName("ppCtx")
        hl.addWidget(self.ctx_lbl)
        hl.addStretch(1)
        btn_reset = IconButton("refresh", "重置全部参数", 28, 15, parent=header)
        btn_reset.clicked.connect(self._reset_all)
        hl.addWidget(btn_reset)
        root.addWidget(header)
        line = QFrame(self); line.setFixedHeight(1); line.setObjectName("ppLine")
        root.addWidget(line)
        # ---- 我的参数预设栏
        pbar = QWidget(self); pbar.setObjectName("presetBar")
        pl = QHBoxLayout(pbar); pl.setContentsMargins(10, 8, 8, 2); pl.setSpacing(6)
        self.preset_combo = FluentComboBox([], pbar, height=30)
        self.preset_combo.setToolTip("选择并应用已保存的参数预设（按当前模型类型保存）")
        self.preset_combo.setMinimumWidth(140)
        pl.addWidget(self.preset_combo, 1)
        self.btn_preset_save = IconButton("save", "保存当前参数为预设", 30, 15, parent=pbar)
        self.btn_preset_save.clicked.connect(self._on_save_preset)
        pl.addWidget(self.btn_preset_save)
        self.btn_preset_del = IconButton("trash", "删除当前选中的预设", 30, 15, parent=pbar)
        self.btn_preset_del.clicked.connect(self._on_delete_preset)
        pl.addWidget(self.btn_preset_del)
        root.addWidget(pbar)
        self._preset_ids: list[str] = []
        self.preset_combo.currentIndexChanged.connect(self._on_preset_picked)
        if hasattr(self.state, "presetsChanged"):
            self.state.presetsChanged.connect(self._reload_presets)
        self._reload_presets()
        # 滚动区
        self.scroll_outer = QWidget(self)
        ol = QVBoxLayout(self.scroll_outer)
        ol.setContentsMargins(0, 0, 0, 0)
        root.addWidget(self.scroll_outer, 1)
        self.scroll = ScrollPanel(self.scroll_outer, margins=(10, 10, 10, 14), spacing=10)
        ol.addWidget(self.scroll)
        self.vbox = self.scroll.vbox
        self.vbox.addStretch(1)

    def _sync_theme(self):
        t = th.theme()
        self.setStyleSheet(f"#paramPanel {{ background: transparent; border: none; }}"
                           f"#ppTitle {{ color: {t.text}; background: transparent; }}"
                           f"#ppCtx {{ color: {t.accent}; background: transparent; }}"
                           f"#ppLine {{ background: {th.rgba(t.border_strong, 0.55)}; }}"
                           f"#presetBar {{ background: transparent; }}")
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        glass.paint_glass(p, QRectF(1.5, 1.5, self.width() - 3.0, self.height() - 3.0), 20.0, th.theme(), tone="panel")
        p.end()

    def _reload_presets(self, *args):
        if not hasattr(self, "preset_combo"):
            return
        try:
            presets = self.state.list_presets(self.state.kind)
        except Exception:
            presets = []
        self._preset_ids = [p["id"] for p in presets]
        self.preset_combo.blockSignals(True)
        self.preset_combo.clear()
        self.preset_combo.addItem("应用预设…")
        for p in presets:
            self.preset_combo.addItem(str(p.get("name", "预设")))
        self.preset_combo.setCurrentIndex(0)
        self.preset_combo.blockSignals(False)

    def _on_preset_picked(self, idx: int):
        if idx <= 0 or idx - 1 >= len(self._preset_ids):
            return
        name = self.preset_combo.currentText()
        ok = self.state.apply_preset(self._preset_ids[idx - 1])
        if ok:
            show_toast(self.window(), f"已应用参数预设：{name}", "success", 2200)
        else:
            show_toast(self.window(), "预设与当前模型类型不匹配或已不存在。", "warning", 2400)
            self._reload_presets()

    def _on_save_preset(self):
        default_name = f"{self.state.doc.get('name', '') or '当前'} 预设"
        name, ok = QInputDialog.getText(self, "保存参数预设", "预设名称（同名将覆盖）：", text=default_name)
        if not ok:
            return
        name = (name or "").strip()
        if not name:
            show_toast(self.window(), "预设名称不能为空。", "warning", 2200)
            return
        rec = self.state.save_preset(name)
        self._reload_presets()
        try:
            i = self._preset_ids.index(rec["id"])
            self.preset_combo.blockSignals(True)
            self.preset_combo.setCurrentIndex(i + 1)
            self.preset_combo.blockSignals(False)
        except Exception:
            pass
        show_toast(self.window(), f"已保存参数预设：{rec['name']}", "success", 2200)

    def _on_delete_preset(self):
        idx = self.preset_combo.currentIndex()
        if idx <= 0 or idx - 1 >= len(self._preset_ids):
            show_toast(self.window(), "请先在下拉框中选择要删除的预设。", "warning", 2200)
            return
        pid = self._preset_ids[idx - 1]
        name = self.preset_combo.currentText()
        ret = QMessageBox.question(self, "删除预设", f"确定删除预设「{name}」吗？",
                                   QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
        if ret != QMessageBox.StandardButton.Yes:
            return
        self.state.delete_preset(pid)
        self._reload_presets()

    def _reset_all(self):
        self.state.reset_all_params()

    def add_card(self, key: str, title: str, icon: str, expanded: bool = True, summary: str = "") -> CollapsibleCard:
        card = CollapsibleCard(title, icon, expanded=expanded, parent=self.scroll.content, summary=summary)
        self.vbox.insertWidget(self.vbox.count() - 1, card)
        self.cards[key] = card
        return card

    def _add_row(self, card: CollapsibleCard, key: str, w: QWidget):
        card.add_widget(w)
        self._rows[key] = w
        return w

    # ---- 绑定辅助
    def bind_slider(self, card: CollapsibleCard, path: str, label: str, mn: float, mx: float, step: float,
                    dec: int = 1, unit: str = "mm", hint: str = "", label_text: str | None = None, row_key: str | None = None,
                    master: str | None = None):
        """绑定滑块控件；master 指定上级开关参数路径，用户拖动/点击滑块时会自动开启上级开关（避免开关未开时调整无效）。"""
        v = float(self.state.get_param(path, mn) or 0.0)
        ps = ParamSlider(label if label_text is None else label_text, mn, mx, v, step, dec, unit, hint, card)
        ps.valueChanged.connect(lambda val, p=path, lb=label, ms=master: self._on_slider(p, val, lb, ms))
        self._controls[path] = ps
        if row_key:
            self._rows[row_key] = ps
        card.add_widget(ps)
        return ps

    def _sync_control_value(self, path: str):
        """把某个参数的当前值同步回对应控件（不触发参数写回）。"""
        ctrl = self._controls.get(path)
        val = self.state.get_param(path)
        if ctrl is None or val is None:
            return
        was = self._syncing
        self._syncing = True
        try:
            if isinstance(ctrl, ParamSlider):
                ctrl.setValue(float(val))
            elif isinstance(ctrl, ToggleSwitch):
                ctrl.blockSignals(True); ctrl.setChecked(bool(val)); ctrl.blockSignals(False)
                try:
                    ctrl._animate(bool(val))
                except Exception:
                    ctrl._pos = 1.0 if val else 0.0
                    ctrl.update()
            elif isinstance(ctrl, SegmentControl):
                ctrl.setCurrent(str(val), emit=False)
        finally:
            self._syncing = was

    def _on_slider(self, path: str, val: float, label: str, master: str | None = None):
        if self._syncing:
            return
        updates = {path: float(val)}
        if master and not bool(self.state.get_param(master)):
            updates[master] = True
        if len(updates) > 1:
            self.state.set_params_batch(updates, label, debounce=140)
            self._sync_control_value(master)
        else:
            self.state.set_param(path, float(val), label, debounce=160)

    def _on_segment(self, path: str, value, label: str, master: str | None = None, debounce: int = 30):
        """分段控件通用回调：同步写入参数；master 指定上级开关时自动开启。"""
        if self._syncing:
            return
        updates = {path: value}
        if master and not bool(self.state.get_param(master)):
            updates[master] = True
        if len(updates) > 1:
            self.state.set_params_batch(updates, label, debounce=debounce)
            self._sync_control_value(master)
        else:
            self.state.set_param(path, value, label, debounce=debounce)

    def bind_toggle(self, card: CollapsibleCard, path: str, label: str, hint: str = "", rebuild: bool = True, row_key: str | None = None):
        tg = ToggleSwitch(card, bool(self.state.get_param(path, False)))
        w = make_toggle_row(label, tg, hint, card)
        tg.toggled.connect(lambda v, p=path, lb=label, rb=rebuild: (not self._syncing) and self.state.set_param(p, bool(v), f"切换{lb}", rebuild=rb))
        self._controls[path] = tg
        if row_key:
            self._rows[row_key] = w
        card.add_widget(w)
        return tg

    def bind_combo(self, card: CollapsibleCard, path: str, label: str, items: list[tuple[object, str]], hint: str = "", label_text: str | None = None):
        cb = FluentComboBox([t for _, t in items], card)
        cb.setMinimumWidth(150)
        cur = self.state.get_param(path, items[0][0] if items else None)
        for i, (val, _) in enumerate(items):
            if val == cur:
                cb.setCurrentIndex(i)
                break
        def on_idx(i, p=path, lb=label, its=items):
            if self._syncing or i < 0:
                return
            self.state.set_param(p, its[i][0], lb, debounce=20)
        cb.currentIndexChanged.connect(on_idx)
        self._controls[path] = (cb, items)
        w = make_field_row(label if label_text is None else label_text, cb, hint, parent=card)
        card.add_widget(w)
        return cb

    def bind_color(self, card: CollapsibleCard, path: str, label: str, hint: str = "", live_apply: bool = True):
        cur = self.state.get_param(path, "#2F7BFF")
        cpb = ColorPickerButton(cur if isinstance(cur, str) else "#2F7BFF", card)
        cpb.colorChanged.connect(lambda c, p=path, lb=label: self._on_color(p, c, lb))
        self._controls[path] = cpb
        w = make_field_row(label, cpb, hint, parent=card)
        card.add_widget(w)
        return cpb

    def _on_color(self, path: str, color: str, label: str):
        if self._syncing:
            return
        self.state.set_color_global(path, color, f"修改{label}")

    def _on_fonts_changed(self):
        """本地字库后台预热完成：刷新字体下拉列表与当前选中项。"""
        try:
            if hasattr(self, "_reload_fonts"):
                self._reload_fonts()
            if hasattr(self, "sync"):
                self.sync()
        except Exception:
            pass

    def _pick_local_font(self):
        """打开本地字库浏览器（搜索 / 预览 / 字符检测）并应用所选字体。"""
        from .font_dialog import LocalFontDialog
        dlg = LocalFontDialog(current_id=self.state.params.get("font_id", ""), parent=self.window())
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.selected_font():
            f = dlg.selected_font()
            self.state.set_param("font_id", f["id"], f"切换字体：{f['name']}", debounce=40)
            try:
                self.sync()
            except Exception:
                pass
            show_toast(self.window(), f"已应用字体：{f['name']}", "success", 2200)

    def _sync_text_align(self):
        """让文字输入框的文本对齐方式跟随“对齐方式”参数（居中 / 左对齐 / 右对齐），默认居中。"""
        ed = getattr(self, "text_edit", None)
        if ed is None:
            return
        align = str(self.state.get_param("align", "center") or "center")
        flag = {"left": Qt.AlignmentFlag.AlignLeft, "right": Qt.AlignmentFlag.AlignRight}.get(align, Qt.AlignmentFlag.AlignHCenter)
        opt = ed.document().defaultTextOption()
        if opt.alignment() != flag:
            opt.setAlignment(flag)
            ed.document().setDefaultTextOption(opt)
            ed.viewport().update()

    # ---- 同步
    def sync(self, *args):
        self._syncing = True
        try:
            for path, ctrl in self._controls.items():
                val = self.state.get_param(path)
                if val is None:
                    continue
                if isinstance(ctrl, ParamSlider):
                    ctrl.setValue(float(val))
                elif isinstance(ctrl, ToggleSwitch):
                    ctrl.blockSignals(True); ctrl.setChecked(bool(val)); ctrl._pos = 1.0 if val else 0.0; ctrl.blockSignals(False); ctrl.update()
                elif isinstance(ctrl, tuple) and isinstance(ctrl[0], FluentComboBox):
                    cb, items = ctrl
                    cb.blockSignals(True)
                    for i, (v, _) in enumerate(items):
                        if v == val:
                            cb.setCurrentIndex(i); break
                    cb.blockSignals(False)
                elif isinstance(ctrl, SegmentControl):
                    ctrl.setCurrent(str(val), emit=False)
                elif isinstance(ctrl, ColorPickerButton):
                    if isinstance(val, str):
                        ctrl.set_color(val)
                elif isinstance(ctrl, QLineEdit):
                    if ctrl.text() != str(val):
                        ctrl.blockSignals(True); ctrl.setText(str(val)); ctrl.blockSignals(False)
                elif isinstance(ctrl, QPlainTextEdit):
                    if ctrl.toPlainText() != str(val):
                        ctrl.blockSignals(True); ctrl.setPlainText(str(val)); ctrl.blockSignals(False)
            self._sync_dynamic()
        finally:
            self._syncing = False

    def _sync_dynamic(self):
        pass

    def _switch_to(self, card_key: str | None):
        if card_key is None or card_key not in self.cards:
            return
        for k, card in self.cards.items():
            card.set_expanded(k == card_key, animate=True)
        target = self.cards[card_key]
        target.flash()
        def scroll():
            sb = self.scroll.verticalScrollBar()
            sb.setValue(max(0, min(sb.maximum(), target.y() - 6)))
        QTimer.singleShot(240, scroll)


# ================================================================ 发光字参数面板

class LetterParamsPanel(_BasePanel):
    def __init__(self, state, parent=None):
        super().__init__(state, parent)
        self._build_cards()
        state.modelReady.connect(self.sync)
        state.paramsChanged.connect(self._on_param_changed)
        state.documentChanged.connect(self.sync)
        state.undoStateChanged.connect(self.sync)
        state.selectionChanged.connect(self.on_selection)
        state.issuesChanged.connect(self._refresh_issues)
        state.printersChanged.connect(self._reload_printers)
        state.materialsChanged.connect(self._reload_materials)
        state.themeChanged.connect(self._on_theme)
        self.sync()
        self._refresh_issues()
        self._on_theme()

    def _on_theme(self):
        self._sync_theme()
        self._reload_printers()
        self._reload_materials()

    # ------------------------------------------------------------ 卡片构建
    def _build_cards(self):
        st = self.state
        # ---------- 1. 文字字体 ----------
        card = self.add_card("text", *CARD_TITLES["text"])
        ed = QPlainTextEdit(card); ed.setFixedHeight(58); ed.setPlaceholderText("输入文字，例如：羽电 / OPEN / 欢迎光临")
        ed.setFont(th.font(13)); ed.setPlainText(st.params.get("text", ""))
        ed.setStyleSheet(self._edit_qss())
        ed.textChanged.connect(self._on_text_changed)
        self._controls["text"] = ed
        self.text_edit = ed
        card.add_widget(ed)
        # 字体 + 导入
        row = QWidget(card); rl = QHBoxLayout(row); rl.setContentsMargins(0, 0, 0, 0); rl.setSpacing(6)
        self.font_combo = FluentComboBox([], row); self.font_combo.setMinimumWidth(150)
        rl.addWidget(self.font_combo, 1)
        btn_imp = IconButton("import", "导入本地 TTF / OTF 字体文件", 32, 16, parent=row)
        btn_imp.clicked.connect(self._import_font)
        rl.addWidget(btn_imp)
        btn_lib = IconButton("search", "本地字库（浏览本机已安装字体）…", 32, 16, parent=row)
        btn_lib.clicked.connect(self._pick_local_font)
        rl.addWidget(btn_lib)
        card.add_widget(make_field_row("字体", row, "支持中文、英文、数字与本地字体", parent=card))
        self.font_combo.currentIndexChanged.connect(self._on_font_changed)
        self._reload_fonts()
        self.bind_slider(card, "height", "字高", 30, 300, 1, 1, "mm", "按字形可见外接框高度定义")
        self.bind_slider(card, "letter_spacing", "字间距", 0, 60, 0.5, 1, "mm")
        self.bind_slider(card, "line_spacing", "行间距", 0.8, 2.4, 0.05, 2, "×")
        self.bind_slider(card, "scale", "整体缩放", 0.3, 2.0, 0.05, 2, "×")
        seg = SegmentControl([("center", "居中"), ("left", "左对齐"), ("right", "右对齐")], st.params.get("align", "center"), card)
        seg.changed.connect(lambda k: (not self._syncing) and st.set_param("align", k, "修改对齐方式", debounce=30))
        self._controls["align"] = seg
        card.add_widget(seg)
        # ---- 弧形排版（上拱 / 下拱）：调整半径或方向自动开启弧形排版
        self.bind_toggle(card, "arc_enabled", "弧形排版", "每个字沿圆弧旋转排布（上拱 / 下拱），适合拱形门头与招牌；每行文字独立成弧。点击上拱/下拱或调整弧形半径会自动开启")
        self.bind_slider(card, "arc_radius", "弧形半径", 80, 2000, 10, 0, "mm", "半径越小弧度越弯；调整半径会自动开启弧形排版", master="arc_enabled")
        seg_arc = SegmentControl([("up", "上拱（中间高）"), ("down", "下拱（中间低）")], st.params.get("arc_dir", "up"), card)
        seg_arc.changed.connect(lambda k: (not self._syncing) and self._on_segment("arc_dir", k, "切换弧形方向", master="arc_enabled", debounce=20))
        self._controls["arc_dir"] = seg_arc
        card.add_widget(seg_arc)
        arc_tip = QLabel("提示：点击上拱/下拱或调整弧形半径会自动开启「弧形排版」，模型立即按圆弧排布；半径越小弯曲越明显。", card)
        arc_tip.setWordWrap(True); arc_tip.setFont(th.font(11)); arc_tip.setStyleSheet(f"color: {th.theme().text_mute}; background: transparent;"); card.add_widget(arc_tip)
        # ---- 尖脊字（广告行业“尖鼓字 / 尖脊字”：正面从轮廓边缘向笔画中线隆起成脊）
        self.bind_toggle(card, "sharp_enabled", "尖脊字（广告尖脊 / 尖鼓）",
                         "广告行业常用的尖脊字效果：笔画正面从轮廓边缘向笔画中心线隆起，沿笔画中线形成一条尖脊（屋脊形折面），外轮廓与字宽不变；发光字作用于透光面板，立体字作用于正面，可与弧形排版、倒角、3MF 导出叠加使用")
        self.bind_slider(card, "sharp_length", "尖脊高度", 1.0, 10.0, 0.5, 1, "mm", "笔画最宽处脊线抬高的最大高度（默认 5 mm）；调整高度会自动开启尖脊字", master="sharp_enabled")
        # ---- 图纸导入自动生成（DXF）
        row_o = QWidget(card); ol = QHBoxLayout(row_o); ol.setContentsMargins(0, 0, 0, 0); ol.setSpacing(6)
        self.btn_outline = FluentButton("导入 DXF 图纸自动生成…", "secondary", "import", row_o, height=30)
        self.btn_outline.setToolTip("导入 DXF 图纸（CorelDRAW / Illustrator / AutoCAD 等导出的闭合轮廓），自动生成底壳、透光面板、LED 灯条与卡扣等完整模型")
        self.btn_outline.clicked.connect(self._on_import_outline)
        ol.addWidget(self.btn_outline, 1)
        self.btn_outline_clear = IconButton("trash", "清除导入图纸（恢复按文字生成）", 30, 15, parent=row_o)
        self.btn_outline_clear.clicked.connect(self._on_clear_outline)
        ol.addWidget(self.btn_outline_clear)
        card.add_widget(row_o)
        self.lbl_outline = QLabel("", card); self.lbl_outline.setWordWrap(True); self.lbl_outline.setFont(th.font(11))
        card.add_widget(self.lbl_outline)
        self.bind_slider(card, "import_outline_scale", "图纸缩放", 0.1, 5.0, 0.05, 2, "×", "仅在导入 DXF 图纸时生效：1.00× = 1 DXF 单位按 1 mm")

        # ---------- 2. 底壳结构 ----------
        card = self.add_card("base", *CARD_TITLES["base"])
        seg = SegmentControl([("friction", "嵌入式摩擦配合"), ("snap", "弹性卡扣式（实验）"), ("flat", "平盖胶粘式")], st.params.get("structure", "friction"), card)
        seg.changed.connect(lambda k: (not self._syncing) and st.set_param("structure", k, "切换结构方案", debounce=30))
        self._controls["structure"] = seg
        card.add_widget(seg)
        self.bind_slider(card, "depth", "底壳总深度", 10, 90, 0.5, 1, "mm", "底板 + 腔体 + 面板嵌入段的总高度")
        self.bind_slider(card, "wall", "侧壁厚度", 1.2, 6.0, 0.1, 2, "mm", "低于 0.8mm 将提示壁厚不足")
        self.bind_slider(card, "back_thickness", "背板厚度", 0.8, 8.0, 0.1, 2, "mm")
        self.bind_toggle(card, "ribs", "加强筋", "在字腔内生成竖向加强筋，提升大尺寸字的刚度")
        self.bind_slider(card, "rib_thickness", "加强筋厚度", 0.8, 3.0, 0.1, 2, "mm", master="ribs")
        self.bind_slider(card, "rib_spacing", "加强筋间距", 8, 60, 1, 0, "mm", master="ribs")

        # ---------- 3. 透光面板 ----------
        card = self.add_card("face", *CARD_TITLES["face"])
        self.bind_slider(card, "face_thickness", "面板厚度", 0.8, 6.0, 0.1, 2, "mm")
        self.bind_slider(card, "face_embed", "面板嵌入深度", 0.2, 6.0, 0.1, 2, "mm", "面板嵌入底壳顶部卡槽的深度")
        self.bind_slider(card, "rebate", "卡槽宽度", 0.4, 4.0, 0.1, 2, "mm", "底壳顶缘内侧为承托面板而让出的台阶宽度")
        self.bind_slider(card, "clearance", "单侧装配间隙", 0.05, 0.6, 0.05, 2, "mm", "FDM 工艺建议 0.15–0.30 mm，属于真实几何间隙")
        self.top_edge_lbl = QLabel("0.00 mm", card)
        self.top_edge_lbl.setFont(th.font(12, 600, mono=True)); self.top_edge_lbl.setStyleSheet(f"color: {th.theme().text}; background: transparent;")
        card.add_widget(make_field_row("顶部边缘高度", self.top_edge_lbl, "= 面板厚度 − 嵌入深度（自动计算）", parent=card))
        self.bind_toggle(card, "translucent_preview", "半透明外观预览", "仅影响屏幕预览透明度，不代表 3MF 中的真实透光率", rebuild=False)

        # ---------- 4. LED 灯条与卡扣 ----------
        card = self.add_card("led", *CARD_TITLES["led"])
        self.bind_toggle(card, "led.enabled", "启用 LED 灯条与单向倒钩卡扣", "生成灯条参考实体，并在灯条两侧自动生成立式悬臂倒钩卡扣（单向锁紧：下压卡入、上拔锁死，可打印）")
        self.bind_slider(card, "led.length", "灯条长度", 10, 160, 1, 1, "mm", "LED 灯条（硬灯条 / 铝基灯条）的长度", master="led.enabled")
        self.bind_slider(card, "led.width", "灯条宽度", 4, 30, 0.5, 1, "mm", "灯条截面宽度（卡扣两侧夹壁的夹持方向）", master="led.enabled")
        self.bind_slider(card, "led.height", "灯条高度", 1.5, 15, 0.5, 1, "mm", "灯条截面高度/厚度", master="led.enabled")
        self.bind_slider(card, "led.tolerance", "安装公差", 0.1, 0.8, 0.05, 2, "mm", "灯条与卡扣夹壁/压桥之间的单侧间隙", master="led.enabled")
        self.bind_slider(card, "led.clip_wall", "卡扣壁厚", 0.8, 3.0, 0.1, 1, "mm", master="led.enabled")
        self.bind_slider(card, "led.clip_width", "卡扣宽度", 2.5, 12.0, 0.5, 1, "mm", "每根卡柱沿灯条长度方向的宽度", master="led.enabled")
        self.bind_slider(card, "led.clip_bridge", "倒钩高度", 0.6, 4.0, 0.1, 1, "mm", "卡柱顶部单向倒钩的竖向高度（斜面导入 + 水平锁紧肩）", master="led.enabled")
        self.bind_slider(card, "led.grip", "倒钩卡紧量", 0.2, 2.5, 0.1, 2, "mm", "倒钩伸过灯条侧边的水平距离：灯条压入后倒钩扣住灯条顶边，只能下压不能上拔", master="led.enabled")
        self.bind_slider(card, "led.clips_per_strip", "每根灯条卡扣对数", 1, 4, 1, 0, "对", master="led.enabled")
        self.bind_slider(card, "led.spacing", "灯条间距", 2, 60, 1, 0, "mm", "相邻灯条之间的间距（自动布局）", master="led.enabled")
        self.bind_slider(card, "led.margin", "边界安全距离", 0, 10, 0.5, 1, "mm", "灯条/卡扣到内腔侧壁的最小距离", master="led.enabled")
        cpb = ColorPickerButton(st.params["led"].get("preview_color", "#FFD166"), card)
        cpb.colorChanged.connect(self._on_led_preview_color)
        self._controls["led.preview_color"] = cpb
        card.add_widget(make_field_row("LED 预览颜色", cpb, "仅用于 3D 视图与参考实体", parent=card))
        seg2 = SegmentControl([("auto", "自动布局"), ("manual", "手动布局")], st.params["led"].get("mode", "auto"), card)
        seg2.changed.connect(lambda k: (not self._syncing) and st.set_led_mode(k))
        self._controls["led.mode"] = seg2
        card.add_widget(seg2)
        self.btn_pick_led = FluentButton("在字腔中点击添加 LED 灯条", "primary", "plus", card, height=32)
        self.btn_pick_led.setCheckable(True)
        self.btn_pick_led.clicked.connect(self._toggle_pick_led)
        self.btn_pick_led.hide()
        card.add_widget(self.btn_pick_led)
        self.led_hint = QLabel("单向倒钩卡扣：灯条两侧各立一根悬臂卡柱，柱顶倒钩朝内；灯条自上而下压入时被斜面撑开，越过后倒钩回弹扣住灯条顶边（单向锁紧）。手动布局：设置灯条长宽高后点击上方按钮，在 3D 视图字腔中单击放置（可拖动、旋转），生成时自动添加卡扣。", card)
        self.led_hint.setWordWrap(True); self.led_hint.setFont(th.font(11))
        self.led_hint.setStyleSheet(f"color: {th.theme().text_mute}; background: transparent;")
        card.add_widget(self.led_hint)
        # 选中灯条编辑器
        self.led_editor = QWidget(card)
        el = QVBoxLayout(self.led_editor); el.setContentsMargins(0, 0, 0, 0); el.setSpacing(8)
        self.led_sel_lbl = QLabel("选中灯条", self.led_editor); self.led_sel_lbl.setFont(th.font(12, 600))
        self.led_sel_lbl.setStyleSheet(f"color: {th.theme().accent}; background: transparent;")
        el.addWidget(self.led_sel_lbl)
        r1 = QWidget(self.led_editor); h1 = QHBoxLayout(r1); h1.setContentsMargins(0, 0, 0, 0); h1.setSpacing(6)
        lx = QLabel("X", r1); lx.setFont(th.font(12)); lx.setStyleSheet(f"color: {th.theme().text_dim}; background: transparent;")
        h1.addWidget(lx)
        self.led_x = NumberBox(0, -500, 500, 0.5, 1, "mm", r1, 84); h1.addWidget(self.led_x)
        ly = QLabel("Y", r1); ly.setFont(th.font(12)); ly.setStyleSheet(f"color: {th.theme().text_dim}; background: transparent;")
        h1.addWidget(ly)
        self.led_y = NumberBox(0, -500, 500, 0.5, 1, "mm", r1, 84); h1.addWidget(self.led_y)
        el.addWidget(r1)
        self.led_x.valueEdited.connect(lambda v: self._edit_led_pos("x", v))
        self.led_y.valueEdited.connect(lambda v: self._edit_led_pos("y", v))
        r2 = QWidget(self.led_editor); h2 = QHBoxLayout(r2); h2.setContentsMargins(0, 0, 0, 0); h2.setSpacing(6)
        b_rot = FluentButton("旋转 15°", "secondary", "refresh", r2, height=30); b_rot.clicked.connect(lambda: self._led_action("rot"))
        b_del = FluentButton("删除灯条", "subtle", "trash", r2, height=30); b_del.clicked.connect(lambda: self._led_action("del"))
        h2.addWidget(b_rot); h2.addWidget(b_del); h2.addStretch(1)
        el.addWidget(r2)
        self.led_editor.hide()
        card.add_widget(self.led_editor)
        # ---- 侧面引线孔（三维布尔开孔，供灯条导线引出）
        div_sh = QFrame(card); div_sh.setFixedHeight(1); div_sh.setStyleSheet(f"background: {th.theme().border};")
        card.add_widget(div_sh)
        sh_lbl = QLabel("引线孔（灯条导线引出）", card); sh_lbl.setFont(th.font(12, 600))
        sh_lbl.setStyleSheet(f"color: {th.theme().text_dim}; background: transparent;")
        card.add_widget(sh_lbl)
        self.sh_dia = ParamSlider("引线孔直径", 1.5, 14.0, float(getattr(st, "side_hole_editor", {}).get("diameter", 5.0)), 0.5, 1, "mm",
                                  "在底壳侧壁点击开孔（真实三维布尔减法贯通侧壁）；点击底面/顶面则添加背板走线孔", card)
        self.sh_dia.valueChanged.connect(lambda v: self._set_side_editor("diameter", v))
        card.add_widget(self.sh_dia)
        self.btn_pick_side = FluentButton("在模型表面点击开引线孔", "secondary", "target", card, height=32)
        self.btn_pick_side.setCheckable(True)
        self.btn_pick_side.clicked.connect(self._toggle_pick_side)
        card.add_widget(self.btn_pick_side)
        self.side_hint = QLabel("旋转视角后点击底壳侧壁任意位置即可开孔，导线可从侧面或底面引出；点击底面/顶面则添加背板走线孔。立牌立起后同样在可见侧壁/底面上点击。", card)
        self.side_hint.setWordWrap(True); self.side_hint.setFont(th.font(11))
        self.side_hint.setStyleSheet(f"color: {th.theme().text_mute}; background: transparent;")
        card.add_widget(self.side_hint)

        # ---------- 5. 安装孔位 ----------
        card = self.add_card("mount", *CARD_TITLES["mount"])
        self.mount_type_combo = FluentComboBox([HOLE_TYPES[k] for k in ("through", "counterbore", "wire", "magnet", "keyhole", "post", "custom")], card)
        self._mount_type_keys = ["through", "counterbore", "wire", "magnet", "keyhole", "post", "custom"]
        self.mount_type_combo.currentIndexChanged.connect(self._on_mount_type_changed)
        card.add_widget(make_field_row("新增孔位类型", self.mount_type_combo, "选择后点击“在模型上点击放置”或添加到当前选中字", parent=card))
        self.mount_dia = ParamSlider("孔径 / 柱体直径", 1.0, 20.0, 3.4, 0.1, 2, "mm", parent=card)
        self.mount_depth = ParamSlider("槽深 / 柱高", 0.4, 20.0, 1.2, 0.1, 2, "mm", parent=card)
        self.mount_cbd = ParamSlider("沉头直径 / 螺丝孔径", 1.5, 20.0, 6.2, 0.1, 2, "mm", parent=card)
        self.mount_cbdd = ParamSlider("沉头深度", 0.2, 6.0, 1.2, 0.1, 2, "mm", parent=card)
        self.mount_dia.valueChanged.connect(lambda v: self._set_editor("diameter", v))
        self.mount_depth.valueChanged.connect(lambda v: self._set_editor("depth", v))
        self.mount_cbd.valueChanged.connect(lambda v: self._set_editor("cb_diameter", v))
        self.mount_cbdd.valueChanged.connect(lambda v: self._set_editor("cb_depth", v))
        card.add_widget(self.mount_dia); card.add_widget(self.mount_depth); card.add_widget(self.mount_cbd); card.add_widget(self.mount_cbdd)
        rp = QWidget(card); hp = QHBoxLayout(rp); hp.setContentsMargins(0, 0, 0, 0); hp.setSpacing(6)
        self.btn_pick_mount = FluentButton("在模型上点击放置", "primary", "target", rp, height=32)
        self.btn_pick_mount.setCheckable(True)
        self.btn_pick_mount.clicked.connect(self._toggle_pick_mount)
        hp.addWidget(self.btn_pick_mount, 1)
        card.add_widget(rp)
        # 选中孔位编辑器
        self.mount_editor_box = QWidget(card)
        ml = QVBoxLayout(self.mount_editor_box); ml.setContentsMargins(0, 0, 0, 0); ml.setSpacing(8)
        div = QFrame(self.mount_editor_box); div.setFixedHeight(1); div.setStyleSheet(f"background: {th.theme().border};"); ml.addWidget(div)
        self.mount_sel_lbl = QLabel("选中孔位", self.mount_editor_box); self.mount_sel_lbl.setFont(th.font(12, 600))
        self.mount_sel_lbl.setStyleSheet(f"color: {th.theme().accent}; background: transparent;")
        ml.addWidget(self.mount_sel_lbl)
        r3 = QWidget(self.mount_editor_box); h3 = QHBoxLayout(r3); h3.setContentsMargins(0, 0, 0, 0); h3.setSpacing(6)
        lx = QLabel("X", r3); lx.setFont(th.font(12)); lx.setStyleSheet(f"color: {th.theme().text_dim}; background: transparent;")
        h3.addWidget(lx)
        self.mount_x = NumberBox(0, -500, 500, 0.5, 1, "mm", r3, 84); h3.addWidget(self.mount_x)
        ly = QLabel("Y", r3); ly.setFont(th.font(12)); ly.setStyleSheet(f"color: {th.theme().text_dim}; background: transparent;")
        h3.addWidget(ly)
        self.mount_y = NumberBox(0, -500, 500, 0.5, 1, "mm", r3, 84); h3.addWidget(self.mount_y)
        ml.addWidget(r3)
        self.mount_x.valueEdited.connect(lambda v: self._edit_mount("x", v))
        self.mount_y.valueEdited.connect(lambda v: self._edit_mount("y", v))
        self.mount_xy_row = r3
        self.sel_mount_dia = ParamSlider("孔径 / 柱体直径", 1.0, 20.0, 3.4, 0.1, 2, "mm", parent=self.mount_editor_box)
        self.sel_mount_depth = ParamSlider("槽深 / 柱高", 0.4, 20.0, 1.2, 0.1, 2, "mm", parent=self.mount_editor_box)
        self.sel_mount_cbd = ParamSlider("沉头直径 / 螺丝孔径", 1.5, 20.0, 6.2, 0.1, 2, "mm", parent=self.mount_editor_box)
        self.sel_mount_dia.valueChanged.connect(lambda v: self._edit_mount("diameter", v))
        self.sel_mount_depth.valueChanged.connect(lambda v: self._edit_mount("depth", v))
        self.sel_mount_cbd.valueChanged.connect(lambda v: self._edit_mount("cb_diameter", v))
        ml.addWidget(self.sel_mount_dia); ml.addWidget(self.sel_mount_depth); ml.addWidget(self.sel_mount_cbd)
        r4 = QWidget(self.mount_editor_box); h4 = QHBoxLayout(r4); h4.setContentsMargins(0, 0, 0, 0); h4.setSpacing(5)
        for txt, icon_name, fn in (("复制", "copy", lambda: self._mount_action("copy")), ("镜像", "refresh", lambda: self._mount_action("mirror")),
                                   ("阵列2孔", "plus", lambda: self._mount_action("arr2")), ("阵列4孔", "plus", lambda: self._mount_action("arr4"))):
            b = FluentButton(txt, "secondary", icon_name, r4, height=30)
            b.clicked.connect(fn)
            h4.addWidget(b)
        ml.addWidget(r4)
        r5 = QWidget(self.mount_editor_box); h5 = QHBoxLayout(r5); h5.setContentsMargins(0, 0, 0, 0); h5.setSpacing(6)
        b_iso = FluentButton("独立显示", "subtle", "isolate", r5, height=30); b_iso.clicked.connect(lambda: self._mount_action("isolate"))
        b_del = FluentButton("删除孔位", "danger", "trash", r5, height=30); b_del.clicked.connect(lambda: self._mount_action("del"))
        h5.addWidget(b_iso); h5.addWidget(b_del); h5.addStretch(1)
        ml.addWidget(r5)
        self.mount_editor_box.hide()
        card.add_widget(self.mount_editor_box)
        # 孔位列表
        self.mount_list = QWidget(card)
        self.mount_list_l = QVBoxLayout(self.mount_list); self.mount_list_l.setContentsMargins(0, 0, 0, 0); self.mount_list_l.setSpacing(4)
        card.add_widget(self.mount_list)

        # ---------- 6. 立牌底座 ----------
        card = self.add_card("stand", "立牌底座", "bed")
        self.bind_toggle(card, "stand.enabled", "启用立牌底座（立牌发光字）", "文字整体立起并立在底座顶面上（正面朝向观察者，不再平躺）；底座内部空心、开口在最下方，底座与字连接处自动开接线孔供灯条导线穿入底座")
        seg_st = SegmentControl([("rounded", "圆角底座"), ("box", "直角底座"), ("stepped", "双层台阶")], st.params["stand"].get("style", "rounded"), card)
        seg_st.changed.connect(lambda k: (not self._syncing) and self._on_segment("stand.style", k, "切换底座样式", master="stand.enabled", debounce=20))
        self._controls["stand.style"] = seg_st
        card.add_widget(seg_st)
        self.bind_slider(card, "stand.width", "底座长度", 0, 800, 5, 0, "mm", "0 = 自动（文字总宽 + 40 mm）", master="stand.enabled")
        self.bind_slider(card, "stand.depth", "底座深度", 0, 150, 1, 0, "mm", "0 = 自动（底壳深度 + 16 mm）", master="stand.enabled")
        self.bind_slider(card, "stand.height", "底座高度", 10, 80, 1, 0, "mm", master="stand.enabled")
        self.bind_slider(card, "stand.wall", "底座壁厚", 1.2, 6.0, 0.2, 1, "mm", "空心底座侧壁厚度（内部中空）", master="stand.enabled")
        self.bind_slider(card, "stand.top_thickness", "底座顶板厚度", 1.2, 6.0, 0.2, 1, "mm", "空心底座顶板厚度（底部开口）", master="stand.enabled")
        self.bind_toggle(card, "stand.wire_hole_enabled", "底座与字连接处开接线孔", "在每个字底部与底座顶板连接处自动开圆形接线孔，灯条导线可穿入空心底座")
        self.bind_slider(card, "stand.wire_hole_d", "接线孔直径", 2.0, 12.0, 0.5, 1, "mm", master="stand.enabled")
        self.bind_slider(card, "stand.radius", "圆角半径", 0, 40, 1, 0, "mm", row_key="row_stand_radius", master="stand.enabled")
        self.bind_slider(card, "stand.step_height", "台阶高度", 2, 30, 1, 0, "mm", row_key="row_stand_step1", master="stand.enabled")
        self.bind_slider(card, "stand.step_inset", "台阶内缩", 2, 30, 1, 0, "mm", row_key="row_stand_step2", master="stand.enabled")
        self.bind_color(card, "stand.color", "底座颜色", "立牌底座颜色")

        # ---------- 6. 颜色材料 ----------
        card = self.add_card("color", *CARD_TITLES["color"])
        self.bind_color(card, "base_color", "底壳颜色", "修改底壳（含侧壁、背板）颜色")
        self.bind_color(card, "face_color", "透光面板颜色", "修改透光面板颜色（建议乳白/冰蓝透光材料）")
        self.bind_color(card, "led_seat_color", "LED 安装件颜色")
        self.mat_base = FluentComboBox([], card); self.mat_face = FluentComboBox([], card)
        card.add_widget(make_field_row("底壳材料预设", self.mat_base, "从材料库选择颜色并应用到全局底壳", parent=card))
        card.add_widget(make_field_row("面板材料预设", self.mat_face, "从材料库选择颜色并应用到全局透光面板", parent=card))
        self.mat_base.currentIndexChanged.connect(lambda i: self._apply_material(i, "base_color"))
        self.mat_face.currentIndexChanged.connect(lambda i: self._apply_material(i, "face_color"))
        info = QLabel("提示：屏幕预览透明度 ≠ 实际打印透光率；3MF 中保留独立颜色与零件身份。可在对象树点击色块为单个部件设置独立颜色。", card)
        info.setWordWrap(True); info.setFont(th.font(11)); info.setStyleSheet(f"color: {th.theme().text_mute}; background: transparent;")
        card.add_widget(info)

        # ---------- 7. 打印参数 ----------
        card = self.add_card("print", *CARD_TITLES["print"])
        self.printer_combo = FluentComboBox([], card)
        card.add_widget(make_field_row("打印机", self.printer_combo, "来自 profiles/printers.json，可在“打印机配置”页编辑", parent=card))
        self.printer_combo.currentIndexChanged.connect(self._on_printer_changed)
        self.print_info = QLabel("", card); self.print_info.setWordWrap(True); self.print_info.setFont(th.font(11))
        self.print_info.setStyleSheet(f"color: {th.theme().text_dim}; background: transparent;")
        card.add_widget(self.print_info)
        seg = SegmentControl([("assembly", "整体装配布局"), ("flat", "平铺打印布局")], st.params.get("export_layout", "assembly"), card)
        seg.changed.connect(lambda k: (not self._syncing) and st.set_param("export_layout", k, "切换导出布局", rebuild=False))
        self._controls["export_layout"] = seg
        card.add_widget(seg)
        self.issue_box = QVBoxLayout()
        card.add_layout(self.issue_box)
        self.issue_lbl = QLabel("", card); self.issue_lbl.setWordWrap(True); self.issue_lbl.setFont(th.font(11))
        self.issue_lbl.setStyleSheet(f"color: {th.theme().text_mute}; background: transparent;")
        card.add_widget(self.issue_lbl)
        b_exp = FluentButton("打开导出对话框…", "ghost", "export", card, height=32)
        b_exp.clicked.connect(self.exportRequested.emit)
        card.add_widget(b_exp)

    def _edit_qss(self):
        t = th.theme()
        bg = th.rgba("#FFFFFF", 0.065 if t.dark else 0.78)
        bd = th.rgba("#FFFFFF", 0.15 if t.dark else 0.35)
        return (f"QPlainTextEdit {{ background: {bg}; color: {t.text}; border: 1px solid {bd}; border-radius: 12px; "
                f"padding: 7px 9px; font-size: 13px; selection-background-color: {t.accent}; }} "
                f"QPlainTextEdit:focus {{ border: 1px solid {t.accent}; }}")

    # ------------------------------------------------------------ 字体
    def _reload_fonts(self):
        fonts = list_fonts(include_local=True)
        self._fonts = fonts
        self.font_combo.blockSignals(True)
        self.font_combo.clear()
        for f in fonts:
            self.font_combo.addItem(f["name"])
        cur = self.state.params.get("font_id", "msyhbd.ttc#0")
        idx = next((i for i, f in enumerate(fonts) if f["id"] == cur), 0)
        self.font_combo.setCurrentIndex(idx)
        self.font_combo.blockSignals(False)

    def _on_font_changed(self, idx: int):
        if self._syncing or idx < 0 or idx >= len(self._fonts):
            return
        f = self._fonts[idx]
        self.state.set_param("font_id", f["id"], "切换字体", debounce=40)

    def _import_font(self):
        path, _ = QFileDialog.getOpenFileName(self, "导入本地字体", "", "字体文件 (*.ttf *.otf *.ttc)")
        if not path:
            return
        try:
            dst_dir = os.path.join(app_data_dir(), "fonts")
            os.makedirs(dst_dir, exist_ok=True)
            dst = os.path.join(dst_dir, os.path.basename(path))
            if os.path.abspath(path) != os.path.abspath(dst):
                shutil.copyfile(path, dst)
            refresh_fonts()
            self._reload_fonts()
            for i, f in enumerate(self._fonts):
                if os.path.abspath(f["path"]).lower() == os.path.abspath(dst).lower():
                    self.font_combo.setCurrentIndex(i)
                    break
            show_toast(self.window(), f"已导入字体：{os.path.basename(path)}", "success")
        except Exception as exc:
            show_toast(self.window(), f"字体导入失败：{exc}", "error")

    def _on_text_changed(self):
        if self._syncing:
            return
        txt = self._controls["text"].toPlainText()
        self.state.set_param("text", txt, "修改文字", debounce=480)

    # ------------------------------------------------------------ 其他回调
    def _on_led_preview_color(self, color: str):
        if self._syncing:
            return
        st = self.state
        st._push_undo("修改 LED 预览颜色", "led.preview_color")
        st.params["led"]["preview_color"] = color
        st.dirty = True
        st.paramsChanged.emit("led.preview_color")
        st._apply_colors_live()

    def _on_param_changed(self, path: str):
        if self.state.kind != "letters":
            return
        if path == "led.type" or path.startswith("led.") or path.startswith("stand."):
            self._sync_dynamic()
        if path == "printer_id":
            self._refresh_print_info()
        if path == "align":
            self._sync_text_align()
        if path in ("import_outline", "import_outline_name"):
            self._sync_outline()

    def _on_import_outline(self):
        from PySide6.QtWidgets import QFileDialog
        path, _ = QFileDialog.getOpenFileName(self, "选择 DXF 图纸（自动生成发光字）", "", "DXF 图纸 (*.dxf)")
        if not path:
            return
        try:
            from core.dxf_import import load_outline_parts
            parts = load_outline_parts(path)
            if not parts:
                raise ValueError("未找到闭合轮廓")
        except Exception as exc:
            show_toast(self.window(), f"DXF 图纸读取失败：{exc}", "error", 4200)
            return
        if self.state.import_outline_file(path):
            show_toast(self.window(), f"已导入图纸：{os.path.basename(path)}（{len(parts)} 个图形部件），正在自动生成…", "success", 3200)

    def _on_clear_outline(self):
        self.state.clear_outline_file()
        self._sync_outline()

    def _sync_outline(self):
        if self.state.kind != "letters" or not hasattr(self, "lbl_outline"):
            return
        t = th.theme()
        name = self.state.params.get("import_outline_name") or ""
        on = bool(self.state.params.get("import_outline"))
        if on:
            self.lbl_outline.setText(f"当前使用导入图纸：{name}（底壳 / 透光面板 / LED 等按图纸轮廓自动生成；文字输入暂不生效，可点右侧清除恢复）")
            self.lbl_outline.setStyleSheet(f"color: {t.accent}; background: transparent;")
        else:
            self.lbl_outline.setText("图纸导入（可选）：导入 DXF 闭合轮廓可自动生成任意 Logo / 异形发光字；未导入时按上方文字生成。")
            self.lbl_outline.setStyleSheet(f"color: {t.text_mute}; background: transparent;")
        if hasattr(self, "btn_outline_clear"):
            self.btn_outline_clear.setVisible(on)

    def _set_editor(self, key: str, val: float):
        if self._syncing:
            return
        self.state.mount_editor[key] = float(val)

    def _on_mount_type_changed(self, idx: int):
        if idx < 0:
            return
        key = self._mount_type_keys[idx]
        ed = self.state.mount_editor
        ed["type"] = key
        # 按类型调整默认值
        presets = {"through": (3.4, 1.2, 6.2, 1.2), "counterbore": (3.4, 1.2, 6.2, 1.2), "wire": (5.0, 1.2, 6.2, 1.2),
                   "magnet": (6.0, 1.2, 6.2, 1.2), "keyhole": (4.0, 6.0, 6.2, 1.2), "post": (7.0, 6.0, 2.2, 1.2), "custom": (3.0, 1.2, 6.2, 1.2)}
        d, dp, cbd, cbdd = presets.get(key, (3.4, 1.2, 6.2, 1.2))
        ed.update({"diameter": d, "depth": dp, "cb_diameter": cbd, "cb_depth": cbdd})
        self._syncing = True
        self.mount_dia.setValue(d); self.mount_depth.setValue(dp); self.mount_cbd.setValue(cbd); self.mount_cbdd.setValue(cbdd)
        self._syncing = False
        self._sync_dynamic()

    def _toggle_pick_mount(self):
        on = self.btn_pick_mount.isChecked()
        self.btn_pick_mount.setText("点击模型放置中…（再次点击取消）" if on else "在模型上点击放置")
        self.pickModeRequested.emit("mount" if on else None)

    def _toggle_pick_led(self):
        on = self.btn_pick_led.isChecked()
        self.btn_pick_led.setText("点击字腔放置灯条中…（再次点击取消）" if on else "在字腔中点击添加 LED 灯条")
        self.pickModeRequested.emit("led" if on else None)

    def _toggle_pick_side(self):
        on = self.btn_pick_side.isChecked()
        self.btn_pick_side.setText("点击底壳侧壁开孔中…（再次点击取消）" if on else "在模型表面点击开引线孔")
        self.pickModeRequested.emit("side_hole" if on else None)

    def _set_side_editor(self, key: str, val):
        if self._syncing:
            return
        self.state.side_hole_editor[key] = float(val)

    def set_pick_btn_state(self, mode):
        on = (mode == "mount")
        self.btn_pick_mount.blockSignals(True)
        self.btn_pick_mount.setChecked(on)
        self.btn_pick_mount.setText("点击模型放置中…（再次点击取消）" if on else "在模型上点击放置")
        self.btn_pick_mount.blockSignals(False)
        on_l = (mode == "led")
        if hasattr(self, "btn_pick_led"):
            self.btn_pick_led.blockSignals(True)
            self.btn_pick_led.setChecked(on_l)
            self.btn_pick_led.setText("点击字腔放置灯条中…（再次点击取消）" if on_l else "在字腔中点击添加 LED 灯条")
            self.btn_pick_led.blockSignals(False)
        on_s = (mode == "side_hole")
        if hasattr(self, "btn_pick_side"):
            self.btn_pick_side.blockSignals(True)
            self.btn_pick_side.setChecked(on_s)
            self.btn_pick_side.setText("点击底壳侧壁开孔中…（再次点击取消）" if on_s else "在模型表面点击开引线孔")
            self.btn_pick_side.blockSignals(False)

    # LED 编辑
    def _edit_led_pos(self, axis: str, v: float):
        if self._syncing:
            return
        st = self.state
        sel = st.selection
        if sel and sel.get("kind") == "led":
            letter, idx = st._led_index(sel["id"])
            if letter is None:
                return
            lay = st._led_manual_layout()
            arr = lay.setdefault(str(letter), [])
            if idx < len(arr):
                st._push_undo("修改 LED 位置", "led.layout")
                arr[idx][axis] = round(float(v), 2)
                st.dirty = True
                st.schedule_build(10)

    def _led_action(self, act: str):
        sel = self.state.selection
        if not sel or sel.get("kind") != "led":
            return
        if act == "rot":
            self.state.rotate_led(sel["id"], 15.0)
        elif act == "del":
            self.state.remove_led(sel["id"])

    # 孔位编辑
    def _edit_mount(self, field: str, v: float):
        if self._syncing:
            return
        sel = self.state.selection
        if sel and sel.get("kind") == "mount":
            self.state.update_mount(sel["id"], field, float(v))

    def _mount_action(self, act: str):
        st = self.state
        sel = st.selection
        if not sel or sel.get("kind") != "mount":
            return
        if act == "copy":
            st.duplicate_mount(sel["id"])
        elif act == "mirror":
            st.mirror_mount(sel["id"])
        elif act == "arr2":
            st.array_mounts(sel["id"], 2, 24.0)
        elif act == "arr4":
            st.array_mounts(sel["id"], 4, 24.0)
        elif act == "del":
            st.remove_mount(sel["id"])
        elif act == "isolate":
            st.select_part(f"L{sel.get('letter', 0)}:base")

    def _apply_material(self, idx: int, key: str):
        if self._syncing or idx < 0 or idx >= len(getattr(self, "_materials", [])):
            return
        m = self._materials[idx]
        self.state.set_color_global(key, m.get("color", "#2F7BFF"), f"应用材料 {m.get('name', '')}")
        self.sync()

    def _reload_materials(self):
        mats = self.state.materials
        self._materials = mats
        for combo in (getattr(self, "mat_base", None), getattr(self, "mat_face", None)):
            if combo is None:
                continue
            combo.blockSignals(True)
            combo.clear()
            combo.addItem("（不应用预设）")
            for m in mats:
                combo.addItem(m.get("name", ""))
            combo.setCurrentIndex(0)
            combo.blockSignals(False)

    def _reload_printers(self):
        if not hasattr(self, "printer_combo"):
            return
        printers = self.state.printers
        self.printer_combo.blockSignals(True)
        self.printer_combo.clear()
        for p in printers:
            self.printer_combo.addItem(p.get("name", ""))
        cur = self.state.params.get("printer_id", "bambu_a1")
        idx = next((i for i, p in enumerate(printers) if p.get("id") == cur), 0)
        self.printer_combo.setCurrentIndex(idx)
        self.printer_combo.blockSignals(False)
        self._refresh_print_info()

    def _on_printer_changed(self, idx: int):
        if self._syncing or idx < 0 or idx >= len(self.state.printers):
            return
        self.state.set_param("printer_id", self.state.printers[idx].get("id"), "切换打印机", debounce=10)
        self._refresh_print_info()

    def _refresh_print_info(self):
        if not hasattr(self, "print_info"):
            return
        p = self.state.printer()
        sm = float(p.get("margin", 0) or 0)
        ax, ay, az = p.get("x", 256) - 2 * sm, p.get("y", 256) - 2 * sm, p.get("z", 256) - 2 * sm
        verified = "" if p.get("verified", True) else "（规格待核实）"
        self.print_info.setText(
            f"打印平台：{p.get('x')} × {p.get('y')} × {p.get('z')} mm{verified}\n"
            f"可用范围：{ax:.0f} × {ay:.0f} × {az:.0f} mm（安全边距 {sm:g} mm）\n"
            f"喷嘴 {p.get('nozzle', 0.4)} mm · 建议最小壁厚 {p.get('min_wall', 0.8)} mm · 颜色槽 {p.get('colors', 1)}")

    def _refresh_issues(self):
        if not hasattr(self, "issue_lbl") or self.state.kind != "letters":
            return
        res = self.state.result
        issues = res.issues if res else []
        errs = [i for i in issues if i.level == "error"]
        warns = [i for i in issues if i.level == "warning"]
        infos = [i for i in issues if i.level == "info"]
        if not errs and not warns:
            self.issue_lbl.setText(f"几何校验通过：所有打印零件网格水密，未发现错误或警告。" + (f"（{len(infos)} 条提示）" if infos else ""))
            self.issue_lbl.setStyleSheet(f"color: {th.theme().success}; background: transparent;")
        else:
            lines = []
            for i in (errs + warns)[:3]:
                lines.append(f"{'✕' if i.level == 'error' else '⚠'} {i.message}")
            if len(errs) + len(warns) > 3:
                lines.append(f"… 共 {len(errs)} 个错误 / {len(warns)} 个警告")
            self.issue_lbl.setText("\n".join(lines))
            self.issue_lbl.setStyleSheet(f"color: {th.theme().error if errs else th.theme().warning}; background: transparent;")

    def _sync_dynamic(self):
        if self.state.kind != "letters":
            return
        self._sync_outline()
        self._sync_text_align()
        t = th.theme()
        st = self.state
        p = st.params
        led = p.get("led", {})
        stand = p.get("stand", {}) or {}
        if hasattr(self, "led_hint"):
            self.led_hint.setStyleSheet(f"color: {t.text_mute}; background: transparent;")
        if hasattr(self, "side_hint"):
            self.side_hint.setStyleSheet(f"color: {t.text_mute}; background: transparent;")
        if hasattr(self, "btn_pick_led"):
            self.btn_pick_led.setVisible(led.get("mode", "auto") == "manual" and led.get("enabled", True))
        # 顶部边缘高度
        t_panel = float(p.get("face_thickness", 2.0)); emb = float(p.get("face_embed", 1.2))
        struct = p.get("structure", "friction")
        top_edge = max(0.0, t_panel - min(emb, t_panel)) if struct != "flat" else t_panel
        if hasattr(self, "top_edge_lbl"):
            self.top_edge_lbl.setText(f"{top_edge:.2f} mm" + ("（平盖，面板置于顶缘）" if struct == "flat" else ""))
        # 立牌底座条件行
        sstyle = stand.get("style", "rounded")
        if "row_stand_radius" in self._rows:
            self._rows["row_stand_radius"].setVisible(sstyle in ("rounded", "stepped"))
        for k in ("row_stand_step1", "row_stand_step2"):
            if k in self._rows:
                self._rows[k].setVisible(sstyle == "stepped")
        # 孔位默认编辑器可见性
        mt = st.mount_editor.get("type", "through")
        self.mount_cbd.setVisible(mt in ("counterbore", "post"))
        self.mount_cbdd.setVisible(mt == "counterbore")
        self.mount_depth.setVisible(mt in ("magnet", "keyhole", "post", "counterbore"))
        # 选中态：LED / 孔位 / 上下文提示
        sel = st.selection
        self._refresh_ctx(sel)
        # 灯条编辑器
        show_led = bool(sel and sel.get("kind") == "led")
        self.led_editor.setVisible(show_led)
        if show_led:
            led_obj = next((l for l in (st.result.leds if st.result else []) if l["id"] == sel["id"]), None)
            if led_obj:
                letter, idx = st._led_index(sel["id"])
                name = f"当前选中：灯条 #{idx + 1} · 字 {letter + 1}"
                if not led_obj.get("auto") and led.get("mode") == "auto":
                    name += "（自动）"
                self.led_sel_lbl.setText(name)
                self.led_sel_lbl.setStyleSheet(f"color: {t.accent}; background: transparent;")
                self.led_x.setValue(led_obj["x"]); self.led_y.setValue(led_obj["y"])
        # 孔位编辑器
        show_m = bool(sel and sel.get("kind") == "mount")
        self.mount_editor_box.setVisible(show_m)
        if show_m:
            m = next((m for m in (st.result.mounts if st.result else []) if m.get("id") == sel["id"]), None)
            if m:
                is_side = m.get("type") == "side_wire" or m.get("_side")
                self.mount_sel_lbl.setText("当前选中：" + m.get("_name", "孔位"))
                self.mount_sel_lbl.setStyleSheet(f"color: {t.accent}; background: transparent;")
                self._syncing = True
                self.mount_x.setValue(float(m.get("x", 0))); self.mount_y.setValue(float(m.get("y", 0)))
                self.sel_mount_dia.setValue(float(m.get("diameter", 3.4)))
                self.sel_mount_depth.setValue(float(m.get("depth", 1.2)))
                self.sel_mount_cbd.setValue(float(m.get("cb_diameter", 6.2)))
                self._syncing = False
                mtype = m.get("type", "through")
                if hasattr(self, "mount_xy_row"):
                    self.mount_xy_row.setVisible(not is_side)
                self.sel_mount_depth.setVisible((mtype in ("magnet", "keyhole", "post")) and not is_side)
                self.sel_mount_cbd.setVisible((mtype in ("counterbore", "post")) and not is_side)
                self.sel_mount_dia.setVisible(True)
        self._rebuild_mount_list()

    def _refresh_ctx(self, sel):
        lb = ""
        if sel:
            k = sel.get("kind")
            if k == "part":
                part = self.state.result.part(sel.get("id")) if self.state.result else None
                if part is not None and part.id == "G:stand":
                    lb = "已选：立牌底座"
                else:
                    pname = {"base": "底壳", "face": "透光面板", "led_seat": "LED灯条卡扣", "led_ref": "LED灯条(参考)", "post": "螺丝柱"}.get(sel.get("part_kind"), "部件")
                    lb = f"已选：字 {sel.get('letter', 0) + 1} · {pname}" if sel.get("letter") is not None else f"已选：{pname}"
            elif k == "led":
                lb = f"已选：灯条 #{int(sel.get('id', ':0').split(':')[-1]) + 1}"
            elif k == "mount":
                lb = "已选：安装孔位"
        self.ctx_lbl.setText(lb)

    def _rebuild_mount_list(self):
        while self.mount_list_l.count():
            item = self.mount_list_l.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        mounts = self.state.params.get("mounts", [])
        if not mounts:
            return
        t = th.theme()
        lbl = QLabel(f"孔位列表（{len(mounts)}）", self.mount_list)
        lbl.setFont(th.font(11, 600)); lbl.setStyleSheet(f"color: {t.text_dim}; background: transparent;")
        self.mount_list_l.addWidget(lbl)
        sel = self.state.selection
        for i, m in enumerate(mounts):
            row = QWidget(self.mount_list)
            row.setFixedHeight(30)
            row.setCursor(Qt.CursorShape.PointingHandCursor)
            is_sel = bool(sel and sel.get("kind") == "mount" and sel.get("id") == m.get("id"))
            row.setStyleSheet(
                f"QWidget {{ background: {'rgba(47,123,255,0.18)' if is_sel else t.field}; border-radius: 6px; }} "
                f"QLabel {{ background: transparent; color: {t.text if is_sel else t.text_dim}; font-size: 12px; }}")
            hl = QHBoxLayout(row); hl.setContentsMargins(8, 0, 4, 0); hl.setSpacing(4)
            l1 = QLabel(f"{HOLE_TYPES.get(m.get('type', 'through'), m.get('type'))} · 字{m.get('letter', 0) + 1}", row)
            hl.addWidget(l1, 1)
            l2 = QLabel(f"({m.get('x', 0):.1f}, {m.get('y', 0):.1f})", row)
            l2.setFont(th.font(11, 500, mono=True)); hl.addWidget(l2)
            bd = IconButton("trash", "删除该孔位", 24, 13, parent=row)
            mid = m.get("id")
            bd.clicked.connect(lambda _=False, mid=mid: self.state.remove_mount(mid))
            hl.addWidget(bd)
            def on_click(ev, mid=mid, row=row):
                if ev.type() == ev.Type.MouseButtonRelease:
                    self.state.select_mount(mid)
            row.mouseReleaseEvent = lambda e, mid=mid: self.state.select_mount(mid)
            self.mount_list_l.addWidget(row)

    # ------------------------------------------------------------ 选中联动
    def on_selection(self, sel):
        st = self.state
        if st.kind != "letters":
            return
        if sel is None:
            self._sync_dynamic()
            return
        k = sel.get("kind")
        target = None
        if k == "part":
            pk = sel.get("part_kind")
            if sel.get("id") == "G:stand":
                target = "stand"
            else:
                target = {"base": "base", "post": "base", "face": "face", "led_seat": "led", "led_ref": "led"}.get(pk)
        elif k == "led":
            target = "led"
        elif k == "mount":
            target = "mount"
        elif k == "letter":
            target = "text"
        if target:
            self._switch_to(target)
        self._sync_dynamic()


class SignParamsPanel(_BasePanel):
    templateRequested = Signal(str)
    imageImportRequested = Signal()

    def __init__(self, state, parent=None):
        super().__init__(state, parent)
        self._build_cards()
        state.modelReady.connect(self.sync)
        state.paramsChanged.connect(lambda *_: self._sync_dynamic())
        state.documentChanged.connect(self.sync)
        state.undoStateChanged.connect(self.sync)
        state.selectionChanged.connect(self.on_selection)
        state.issuesChanged.connect(self._refresh_issues)
        state.printersChanged.connect(self._reload_printers)
        state.themeChanged.connect(self._on_theme)
        self.sync()
        self._refresh_issues()
        self._on_theme()

    def _on_theme(self):
        self._sync_theme()
        self._reload_printers()

    def _build_cards(self):
        st = self.state
        # 模板
        card = self.add_card("template", "模板与形状", "sign")
        self.tpl_combo = FluentComboBox([SIGN_TEMPLATES[k]["name"] for k in SIGN_TEMPLATES], card)
        self._tpl_keys = list(SIGN_TEMPLATES.keys())
        self.tpl_combo.currentIndexChanged.connect(self._on_template)
        card.add_widget(make_field_row("预设模板", self.tpl_combo, "模板仅为设计起点，未经标准核验不代表符合强制安全标识标准", parent=card))
        b_img = FluentButton("从图片识别颜色与图案…", "secondary", "search", card, height=32)
        b_img.setToolTip("选择一张警示牌图片，离线识别其大致配色、形状与图案，可生成凸出/镶嵌/凹刻的彩色警示牌")
        b_img.clicked.connect(self.imageImportRequested.emit)
        card.add_widget(b_img)
        seg = SegmentControl([(k, v) for k, v in SHAPES.items()], st.params.get("shape", "rounded_rect"), card)
        seg.changed.connect(lambda k: (not self._syncing) and st.set_param("shape", k, "切换外形", debounce=20))
        self._controls["shape"] = seg
        card.add_widget(seg)
        self.bind_slider(card, "width", "长度", 60, 600, 1, 0, "mm")
        self.bind_slider(card, "height", "宽度 / 高度", 60, 400, 1, 0, "mm")
        self.bind_slider(card, "thickness", "底板厚度", 1.2, 10, 0.2, 1, "mm")
        self.bind_slider(card, "corner_radius", "圆角半径", 0, 60, 1, 0, "mm")

        # 文字图标
        card = self.add_card("text", "文字与图标", "letters")
        ed = QPlainTextEdit(card); ed.setFixedHeight(62); ed.setPlaceholderText("标牌文字，支持多行")
        ed.setFont(th.font(13)); ed.setPlainText(st.params.get("text", "")); ed.setStyleSheet(self._edit_qss())
        ed.textChanged.connect(self._on_text_changed)
        self._controls["text"] = ed
        card.add_widget(ed)
        seg_relief = SegmentControl([("raised", "凸出浮雕"), ("inlay", "镶嵌平齐"), ("engraved", "凹刻内嵌")], st.params.get("relief_mode", "raised"), card)
        seg_relief.changed.connect(lambda k: (not self._syncing) and st.set_param("relief_mode", k, "切换彩色浮雕方式", debounce=20))
        self._controls["relief_mode"] = seg_relief
        card.add_widget(seg_relief)
        tip_rel = QLabel("凸出：边框/图标/文字高出板面；镶嵌：作为独立色块嵌入底板顶面并与板面齐平；凹刻：嵌入并低于板面（真实二维布尔挖槽 + 独立彩色零件）。", card)
        tip_rel.setWordWrap(True); tip_rel.setFont(th.font(11)); tip_rel.setStyleSheet(f"color: {th.theme().text_mute}; background: transparent;")
        card.add_widget(tip_rel)
        self.bind_slider(card, "text_height", "文字高度", 10, 100, 0.5, 1, "mm")
        self.bind_slider(card, "relief", "凸起高度", 0.4, 5.0, 0.1, 1, "mm", "文字与图标高出底板表面的高度")
        self.bind_slider(card, "letter_spacing", "字间距", 0, 20, 0.5, 1, "mm")
        self.bind_slider(card, "line_spacing", "行间距", 0.9, 2.4, 0.05, 2, "×")
        self.icon_combo = FluentComboBox([v for v in ICONS.values()], card)
        self._icon_keys = list(ICONS.keys())
        card.add_widget(make_field_row("图标", self.icon_combo, "内置矢量图标，以真实几何生成", parent=card))
        self.icon_combo.currentIndexChanged.connect(self._on_icon)
        self.icon2_combo = FluentComboBox([v for v in ICONS.values()], card)
        card.add_widget(make_field_row("第二图标", self.icon2_combo, "车牌/装饰牌：左右两侧装饰图标（五角星、爱心、皇冠等）", parent=card))
        self.icon2_combo.currentIndexChanged.connect(self._on_icon2)
        self.bind_slider(card, "icon_size", "图标尺寸", 12, 140, 1, 0, "mm")

        # 边框
        card = self.add_card("border", "边框", "face")
        self.bind_toggle(card, "border_enabled", "启用凸起边框")
        self.bind_slider(card, "border_width", "边框宽度", 1, 20, 0.5, 1, "mm", master="border_enabled")
        self.bind_slider(card, "border_height", "边框高度", 0.4, 5.0, 0.1, 1, "mm", master="border_enabled")
        self.bind_slider(card, "border_inset", "边框内缩", 0, 40, 0.5, 1, "mm", master="border_enabled")
        self.bind_toggle(card, "border2_enabled", "启用装饰内边框（双线边框）", "在边框内侧再生成一圈细凸起线，常用于装饰性车牌")
        self.bind_slider(card, "border2_width", "内边框宽度", 0.6, 6.0, 0.2, 1, "mm", master="border2_enabled")
        self.bind_slider(card, "border2_inset", "内边框内缩", 0.0, 12.0, 0.5, 1, "mm", master="border2_enabled")

        # 安装孔位
        card = self.add_card("mount", "安装孔位", "hole")
        self.mount_type_combo = FluentComboBox(["普通圆形通孔", "走线孔", "沉头螺丝孔", "背部磁铁槽"], card)
        self._mount_type_keys = ["through", "wire", "counterbore", "magnet"]
        self.mount_type_combo.currentIndexChanged.connect(self._on_mount_type_changed)
        card.add_widget(make_field_row("新增孔位类型", self.mount_type_combo, parent=card))
        self.mount_dia = ParamSlider("孔径", 1.0, 20.0, 4.2, 0.1, 2, "mm", parent=card)
        self.mount_dia.valueChanged.connect(lambda v: self._set_editor("diameter", v))
        card.add_widget(self.mount_dia)
        rp = QWidget(card); hp = QHBoxLayout(rp); hp.setContentsMargins(0, 0, 0, 0); hp.setSpacing(6)
        self.btn_pick_mount = FluentButton("在标牌上点击放置", "primary", "target", rp, height=32)
        self.btn_pick_mount.setCheckable(True)
        self.btn_pick_mount.clicked.connect(self._toggle_pick_mount)
        hp.addWidget(self.btn_pick_mount, 1)
        card.add_widget(rp)
        self.mount_editor_box = QWidget(card)
        ml = QVBoxLayout(self.mount_editor_box); ml.setContentsMargins(0, 0, 0, 0); ml.setSpacing(8)
        div = QFrame(self.mount_editor_box); div.setFixedHeight(1); div.setStyleSheet(f"background: {th.theme().border};"); ml.addWidget(div)
        self.mount_sel_lbl = QLabel("选中孔位", self.mount_editor_box); self.mount_sel_lbl.setFont(th.font(12, 600))
        self.mount_sel_lbl.setStyleSheet(f"color: {th.theme().accent}; background: transparent;")
        ml.addWidget(self.mount_sel_lbl)
        r3 = QWidget(self.mount_editor_box); h3 = QHBoxLayout(r3); h3.setContentsMargins(0, 0, 0, 0); h3.setSpacing(6)
        lx = QLabel("X", r3); lx.setFont(th.font(12)); h3.addWidget(lx)
        self.mount_x = NumberBox(0, -500, 500, 1, 1, "mm", r3, 84); h3.addWidget(self.mount_x)
        ly = QLabel("Y", r3); ly.setFont(th.font(12)); h3.addWidget(ly)
        self.mount_y = NumberBox(0, -500, 500, 1, 1, "mm", r3, 84); h3.addWidget(self.mount_y)
        ml.addWidget(r3)
        self.mount_x.valueEdited.connect(lambda v: self._edit_mount("x", v))
        self.mount_y.valueEdited.connect(lambda v: self._edit_mount("y", v))
        r5 = QWidget(self.mount_editor_box); h5 = QHBoxLayout(r5); h5.setContentsMargins(0, 0, 0, 0); h5.setSpacing(6)
        b_copy = FluentButton("复制", "secondary", "copy", r5, height=30); b_copy.clicked.connect(lambda: self._mount_action("copy"))
        b_del = FluentButton("删除孔位", "danger", "trash", r5, height=30); b_del.clicked.connect(lambda: self._mount_action("del"))
        h5.addWidget(b_copy); h5.addWidget(b_del); h5.addStretch(1)
        ml.addWidget(r5)
        self.mount_editor_box.hide()
        card.add_widget(self.mount_editor_box)

        # 立牌灯箱底座
        card = self.add_card("stand", "立牌灯箱底座", "bed")
        self.bind_toggle(card, "stand.enabled", "启用立牌灯箱底座", "自动把标牌立起并立在底座上；底座内部空心、开口在最下方，标牌与底座连接处自动开接线孔")
        seg_st = SegmentControl([("rounded", "圆角底座"), ("box", "直角底座"), ("stepped", "双层台阶")], st.params["stand"].get("style", "rounded"), card)
        seg_st.changed.connect(lambda k: (not self._syncing) and self._on_segment("stand.style", k, "切换底座样式", master="stand.enabled", debounce=20))
        self._controls["stand.style"] = seg_st
        card.add_widget(seg_st)
        self.bind_slider(card, "stand.width", "底座长度", 0, 800, 5, 0, "mm", "0 = 自动（标牌宽度 + 40 mm）", master="stand.enabled")
        self.bind_slider(card, "stand.depth", "底座深度", 0, 150, 1, 0, "mm", "0 = 自动（标牌总厚 + 16 mm）", master="stand.enabled")
        self.bind_slider(card, "stand.height", "底座高度", 10, 80, 1, 0, "mm", master="stand.enabled")
        self.bind_slider(card, "stand.wall", "底座壁厚", 1.2, 6.0, 0.2, 1, "mm", "空心底座侧壁厚度", master="stand.enabled")
        self.bind_slider(card, "stand.top_thickness", "底座顶板厚度", 1.2, 6.0, 0.2, 1, "mm", "空心底座顶板厚度（底部开口）", master="stand.enabled")
        self.bind_toggle(card, "stand.wire_hole_enabled", "底座与标牌连接处开接线孔", "在标牌底部与底座顶板连接处自动开圆形接线孔（2 个），供导线穿入空心底座")
        self.bind_slider(card, "stand.wire_hole_d", "接线孔直径", 2.0, 12.0, 0.5, 1, "mm", master="stand.enabled")
        self.bind_slider(card, "stand.radius", "圆角半径", 0, 40, 1, 0, "mm", row_key="row_sign_stand_radius", master="stand.enabled")
        self.bind_slider(card, "stand.step_height", "台阶高度", 2, 30, 1, 0, "mm", row_key="row_sign_stand_step1", master="stand.enabled")
        self.bind_slider(card, "stand.step_inset", "台阶内缩", 2, 30, 1, 0, "mm", row_key="row_sign_stand_step2", master="stand.enabled")
        self.bind_color(card, "stand.color", "底座颜色", "立牌底座颜色")

        # 颜色
        card = self.add_card("color", "颜色材料", "palette")
        self.bind_color(card, "plate_color", "底板颜色")
        self.bind_color(card, "border_color", "边框颜色")
        self.bind_color(card, "text_color", "文字颜色")
        self.bind_color(card, "icon_color", "图标颜色")
        info = QLabel("多色标牌以真实分区几何生成：底板、边框、文字、图标均为独立对象，可在 3MF 中保留独立颜色。", card)
        info.setWordWrap(True); info.setFont(th.font(11)); info.setStyleSheet(f"color: {th.theme().text_mute}; background: transparent;")
        card.add_widget(info)

        # 打印
        card = self.add_card("print", "打印参数", "printer")
        self.printer_combo = FluentComboBox([], card)
        card.add_widget(make_field_row("打印机", self.printer_combo, parent=card))
        self.printer_combo.currentIndexChanged.connect(self._on_printer_changed)
        self.print_info = QLabel("", card); self.print_info.setWordWrap(True); self.print_info.setFont(th.font(11))
        self.print_info.setStyleSheet(f"color: {th.theme().text_dim}; background: transparent;")
        card.add_widget(self.print_info)
        self.issue_lbl = QLabel("", card); self.issue_lbl.setWordWrap(True); self.issue_lbl.setFont(th.font(11))
        card.add_widget(self.issue_lbl)
        b_exp = FluentButton("打开导出对话框…", "ghost", "export", card, height=32)
        b_exp.clicked.connect(self.exportRequested.emit)
        card.add_widget(b_exp)

    def _edit_qss(self):
        return LetterParamsPanel._edit_qss(self)

    def _on_template(self, idx: int):
        if self._syncing or idx < 0:
            return
        self.templateRequested.emit(self._tpl_keys[idx])

    def _on_text_changed(self):
        if self._syncing:
            return
        self.state.set_param("text", self._controls["text"].toPlainText(), "修改标牌文字", debounce=480)

    def _on_icon(self, idx: int):
        if self._syncing or idx < 0:
            return
        self.state.set_param("icon", self._icon_keys[idx], "切换图标", debounce=20)

    def _on_icon2(self, idx: int):
        if self._syncing or idx < 0:
            return
        self.state.set_param("icon2", self._icon_keys[idx], "切换第二图标", debounce=20)

    def _set_editor(self, key, val):
        if not self._syncing:
            self.state.mount_editor[key] = float(val)

    def _on_mount_type_changed(self, idx):
        if idx < 0:
            return
        key = self._mount_type_keys[idx]
        self.state.mount_editor["type"] = key
        self.state.mount_editor["diameter"] = 4.2 if key != "magnet" else 6.0
        self._syncing = True
        self.mount_dia.setValue(self.state.mount_editor["diameter"])
        self._syncing = False

    def _toggle_pick_mount(self):
        on = self.btn_pick_mount.isChecked()
        self.btn_pick_mount.setText("点击标牌放置中…（再次点击取消）" if on else "在标牌上点击放置")
        self.pickModeRequested.emit("mount" if on else None)

    def set_pick_btn_state(self, mode):
        on = (mode == "mount")
        self.btn_pick_mount.blockSignals(True)
        self.btn_pick_mount.setChecked(on)
        self.btn_pick_mount.setText("点击标牌放置中…（再次点击取消）" if on else "在标牌上点击放置")
        self.btn_pick_mount.blockSignals(False)

    def _edit_mount(self, field, v):
        if self._syncing:
            return
        sel = self.state.selection
        if sel and sel.get("kind") == "mount":
            self.state.update_mount(sel["id"], field, float(v))

    def _mount_action(self, act):
        st = self.state
        sel = st.selection
        if not sel or sel.get("kind") != "mount":
            return
        if act == "copy":
            st.duplicate_mount(sel["id"])
        elif act == "del":
            st.remove_mount(sel["id"])

    def _reload_printers(self):
        if not hasattr(self, "printer_combo"):
            return
        printers = self.state.printers
        self.printer_combo.blockSignals(True)
        self.printer_combo.clear()
        for p in printers:
            self.printer_combo.addItem(p.get("name", ""))
        cur = self.state.params.get("printer_id", "bambu_a1")
        idx = next((i for i, p in enumerate(printers) if p.get("id") == cur), 0)
        self.printer_combo.setCurrentIndex(idx)
        self.printer_combo.blockSignals(False)
        p = self.state.printer()
        sm = float(p.get("margin", 0) or 0)
        self.print_info.setText(f"打印平台：{p.get('x')} × {p.get('y')} × {p.get('z')} mm · 可用范围 {p.get('x') - 2 * sm:.0f} × {p.get('y') - 2 * sm:.0f} × {p.get('z') - 2 * sm:.0f} mm")

    def _on_printer_changed(self, idx):
        if self._syncing or idx < 0 or idx >= len(self.state.printers):
            return
        self.state.set_param("printer_id", self.state.printers[idx].get("id"), "切换打印机", debounce=10)
        self._reload_printers()

    def _refresh_issues(self):
        if self.state.kind != "sign":
            return
        res = self.state.result
        issues = res.issues if res else []
        errs = [i for i in issues if i.level == "error"]
        warns = [i for i in issues if i.level == "warning"]
        if not errs and not warns:
            self.issue_lbl.setText("几何校验通过：底板、边框、文字、图标均为水密实体。")
            self.issue_lbl.setStyleSheet(f"color: {th.theme().success}; background: transparent;")
        else:
            txt = "\n".join([f"{'✕' if i.level == 'error' else '⚠'} {i.message}" for i in (errs + warns)[:3]])
            self.issue_lbl.setText(txt)
            self.issue_lbl.setStyleSheet(f"color: {th.theme().error if errs else th.theme().warning}; background: transparent;")

    def sync(self, *args):
        if self.state.kind != "sign":
            return
        super().sync(*args)
        p = self.state.params
        tpl = p.get("template")
        if hasattr(self, "tpl_combo") and tpl in getattr(self, "_tpl_keys", []):
            self.tpl_combo.blockSignals(True); self.tpl_combo.setCurrentIndex(self._tpl_keys.index(tpl)); self.tpl_combo.blockSignals(False)
        if hasattr(self, "icon_combo") and p.get("icon") in getattr(self, "_icon_keys", []):
            self.icon_combo.blockSignals(True); self.icon_combo.setCurrentIndex(self._icon_keys.index(p.get("icon"))); self.icon_combo.blockSignals(False)
        if hasattr(self, "icon2_combo") and p.get("icon2", "none") in getattr(self, "_icon_keys", []):
            self.icon2_combo.blockSignals(True); self.icon2_combo.setCurrentIndex(self._icon_keys.index(p.get("icon2", "none"))); self.icon2_combo.blockSignals(False)
        self._sync_dynamic()

    def _sync_dynamic(self):
        st = self.state
        if st.kind != "sign":
            return
        sel = st.selection
        stand = st.params.get("stand", {}) or {}
        sstyle = stand.get("style", "rounded")
        if hasattr(self, "_rows"):
            if "row_sign_stand_radius" in self._rows:
                self._rows["row_sign_stand_radius"].setVisible(sstyle in ("rounded", "stepped"))
            for k in ("row_sign_stand_step1", "row_sign_stand_step2"):
                if k in self._rows:
                    self._rows[k].setVisible(sstyle == "stepped")
        show_m = bool(sel and sel.get("kind") == "mount")
        if hasattr(self, "mount_editor_box"):
            self.mount_editor_box.setVisible(show_m)
        if show_m:
            m = next((m for m in (st.result.mounts if st.result else []) if m.get("id") == sel["id"]), None)
            if m:
                if hasattr(self, "mount_sel_lbl"):
                    self.mount_sel_lbl.setText("当前选中：" + m.get("_name", "孔位"))
                self._syncing = True
                self.mount_x.setValue(float(m.get("x", 0))); self.mount_y.setValue(float(m.get("y", 0)))
                self._syncing = False

    def on_selection(self, sel):
        st = self.state
        if st.kind != "sign":
            return
        if sel and sel.get("kind") == "mount":
            self._switch_to("mount")
        elif sel and sel.get("kind") == "part":
            pid = sel.get("id", "")
            if pid in ("S:text", "S:icon", "S:icon2"):
                self._switch_to("text")
            elif pid in ("S:border", "S:border2"):
                self._switch_to("border")
            elif pid == "S:stop":
                self._switch_to("stand")
            elif pid == "S:stand":
                self._switch_to("stand")
            elif pid == "S:plate":
                self._switch_to("template")
        self._sync_dynamic()
