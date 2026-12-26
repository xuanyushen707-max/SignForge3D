"""项目管理、打印机配置、材料管理、软件设置 页面。"""
from __future__ import annotations

import os
import time
import copy

from PySide6.QtCore import Qt, Signal, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QFrame, QLineEdit,
                               QFileDialog, QMessageBox, QSizePolicy, QScrollArea)

from .. import theme as th
from .. import icons
from .. import branding
from ..widgets import (FluentButton, IconButton, ToggleSwitch, FluentSlider, NumberBox, FluentComboBox,
                       SegmentControl, ColorPickerButton, ScrollPanel, ParamSlider, Divider, make_field_row,
                       make_toggle_row, show_toast)
from core import project as proj
from core.project import APP_VERSION


def page_qss(t: th.Theme) -> str:
    dark = t.dark
    card_bg = th.rgba("#FFFFFF", 0.075) if dark else th.rgba("#FFFFFF", 0.64)
    card_bd = th.rgba("#FFFFFF", 0.16) if dark else th.rgba("#FFFFFF", 0.94)
    row_bg = th.rgba("#FFFFFF", 0.055) if dark else th.rgba("#FFFFFF", 0.52)
    row_hover = th.rgba("#FFFFFF", 0.10) if dark else th.rgba("#FFFFFF", 0.80)
    row_bd = th.rgba("#FFFFFF", 0.13) if dark else th.rgba("#5F7C9E", 0.26)
    sub_bg = th.rgba("#FFFFFF", 0.045) if dark else th.rgba("#FFFFFF", 0.42)
    return (f"#pageRoot {{ background: transparent; }}"
            f"#pageTitle {{ color: {t.text}; font-size: 22px; font-weight: 700; background: transparent; }}"
            f"#pageSub {{ color: {t.text_dim}; font-size: 12px; background: transparent; }}"
            f"#cardFrame {{ background: {card_bg}; border: 1px solid {card_bd}; border-radius: 18px; }}"
            f"#rowFrame {{ background: {row_bg}; border: 1px solid {row_bd}; border-radius: 12px; }}"
            f"#rowFrame:hover {{ background: {row_hover}; }}"
            f"#sectionTitle {{ color: {t.text}; font-size: 14px; font-weight: 600; background: transparent; }}"
            f"#fieldLabel {{ color: {t.text_dim}; font-size: 12px; background: transparent; }}"
            f"#muted {{ color: {t.text_mute}; font-size: 11px; background: transparent; }}"
            f"#badge {{ color: {t.accent}; background: {t.accent_soft}; border-radius: 9px; padding: 2px 8px; font-size: 11px; }}"
            f"#badgeWarn {{ color: {t.warning}; background: rgba(245,165,36,0.14); border-radius: 9px; padding: 2px 8px; font-size: 11px; }}"
            f"#badgeOk {{ color: {t.success}; background: rgba(54,201,126,0.14); border-radius: 9px; padding: 2px 8px; font-size: 11px; }}"
            f"QScrollArea {{ background: transparent; border: none; }}")


class _Page(QWidget):
    def __init__(self, state, parent=None):
        super().__init__(parent)
        self.setObjectName("pageRoot")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.state = state
        self._build()
        state.themeChanged.connect(self.apply_theme)
        self.apply_theme()

    def apply_theme(self):
        self.setStyleSheet(page_qss(th.theme()))

    def make_header(self, title: str, sub: str, actions: list[QWidget] | None = None) -> QWidget:
        w = QWidget(self)
        hl = QVBoxLayout(w)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(4)
        top = QHBoxLayout(); top.setContentsMargins(0, 0, 0, 0); top.setSpacing(8)
        tl = QLabel(title, w); tl.setObjectName("pageTitle"); top.addWidget(tl)
        top.addStretch(1)
        for a in actions or []:
            top.addWidget(a)
        hl.addLayout(top)
        sl = QLabel(sub, w); sl.setObjectName("pageSub"); sl.setWordWrap(True); hl.addWidget(sl)
        return w

    def card(self, parent=None) -> QFrame:
        f = QFrame(parent if parent is not None else self)
        f.setObjectName("cardFrame")
        return f

    def build(self):
        pass


# ================================================================ 项目管理

class ProjectsPage(_Page):
    openRequested = Signal(str)
    newRequested = Signal(str)

    def _build(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(28, 22, 28, 18)
        outer.setSpacing(14)
        actions = []
        for kind, label, variant, icon_name in (("letters", "新建发光字项目", "primary", "generate"),
                                                 ("solid", "新建立体字项目", "secondary", "cube"),
                                                 ("sign", "新建警示牌项目", "secondary", "sign"),
                                                 ("classplate", "新建班牌项目", "secondary", "classplate"),
                                                 ("box", "新建名片座项目", "secondary", "box")):
            b = FluentButton(label, variant, icon_name, self)
            b.clicked.connect(lambda _=False, k=kind: self.newRequested.emit(k))
            actions.append(b)
        b_open = FluentButton("打开项目文件…", "secondary", "open", self)
        b_open.clicked.connect(self._open_file)
        actions.append(b_open)
        brand_chip = QWidget(self)
        _bl = QHBoxLayout(brand_chip); _bl.setContentsMargins(0, 0, 4, 0); _bl.setSpacing(6)
        _ep = branding.emblem_pixmap(24, 1.0)
        if _ep is not None:
            _icl = QLabel(brand_chip); _icl.setPixmap(_ep); _bl.addWidget(_icl)
        _bll = QLabel(branding.BRAND_NAME, brand_chip); _bll.setObjectName("fieldLabel"); _bl.addWidget(_bll)
        actions.append(brand_chip)
        outer.addWidget(self.make_header("项目管理", "打开、保存与自动保存的 SignForge 3D 项目（发光字 / 立体字 / 警示牌·车牌·钥匙牌 / 班级班牌 / 名片座）。项目文件为版本化 JSON（.signforge），包含字体引用、参数、颜色、孔位与 LED 布局。",
                                         actions))
        self.scroll = ScrollPanel(self, margins=(0, 0, 6, 0), spacing=8)
        outer.addWidget(self.scroll, 1)
        self.state.projectsChanged.connect(self.refresh)
        self.state.statusMessage.connect(lambda *_: None)
        self.refresh()

    def showEvent(self, e):
        super().showEvent(e)
        self.refresh()

    def _open_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "打开 SignForge 3D 项目", proj.projects_dir(), "SignForge 项目 (*.signforge)")
        if path:
            self.openRequested.emit(path)

    def refresh(self, *args):
        # 清空
        while self.scroll.vbox.count():
            item = self.scroll.vbox.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        items = proj.list_projects()
        t = th.theme()
        if not items:
            empty = QLabel("还没有保存的项目。\n\n点击右上角“新建发光字项目”开始设计，按 Ctrl+S 保存后项目会出现在这里；\n编辑过程中也会定期自动保存。", self.scroll.content)
            empty.setObjectName("pageSub"); empty.setAlignment(Qt.AlignmentFlag.AlignCenter); empty.setWordWrap(True)
            empty.setMinimumHeight(240)
            self.scroll.vbox.addWidget(empty)
        for it in items[:60]:
            row = QFrame(self.scroll.content); row.setObjectName("rowFrame"); row.setFixedHeight(66)
            hl = QHBoxLayout(row); hl.setContentsMargins(14, 8, 10, 8); hl.setSpacing(10)
            k_icon = {"letters": "letters", "solid": "cube", "sign": "sign", "classplate": "classplate", "box": "box"}.get(it["kind"], "projects")
            k_label = {"letters": "发光字", "solid": "立体字", "sign": "警示牌/车牌/钥匙牌", "classplate": "班牌", "box": "名片座"}.get(it["kind"], "项目")
            ic = QLabel(row); ic.setPixmap(icons.pixmap(k_icon, t.accent, 20)); hl.addWidget(ic)
            col = QVBoxLayout(); col.setContentsMargins(0, 0, 0, 0); col.setSpacing(2)
            top = QHBoxLayout(); top.setContentsMargins(0, 0, 0, 0); top.setSpacing(6)
            nm = QLabel(it["name"], row); nm.setStyleSheet(f"color: {t.text}; font-size: 13px; font-weight: 600; background: transparent;")
            top.addWidget(nm)
            bg = QLabel(k_label, row); bg.setObjectName("badge"); top.addWidget(bg)
            if it["autosave"]:
                ba = QLabel("自动保存", row); ba.setObjectName("badgeWarn"); top.addWidget(ba)
            top.addStretch(1)
            col.addLayout(top)
            ts = time.strftime("%Y-%m-%d %H:%M", time.localtime(it["mtime"]))
            meta = QLabel(f"{ts} · {it['size'] / 1024:.1f} KB · {it['path']}", row)
            meta.setObjectName("muted"); col.addWidget(meta)
            hl.addLayout(col, 1)
            b_open = FluentButton("打开", "subtle", "open", row, height=30)
            path = it["path"]
            b_open.clicked.connect(lambda _=False, p=path: self.openRequested.emit(p))
            hl.addWidget(b_open)
            b_del = IconButton("trash", "删除此项目文件", 30, 15, parent=row)
            b_del.clicked.connect(lambda _=False, p=path, n=it["name"]: self._delete(p, n))
            hl.addWidget(b_del)
            self.scroll.vbox.addWidget(row)
        self.scroll.vbox.addStretch(1)

    def _delete(self, path: str, name: str):
        ret = QMessageBox.question(self, "删除项目", f"确定删除项目“{name}”吗？\n此操作不可撤销。",
                                   QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
        if ret == QMessageBox.StandardButton.Yes:
            try:
                os.remove(path)
                show_toast(self.window(), f"已删除：{name}", "info")
            except Exception as exc:
                show_toast(self.window(), f"删除失败：{exc}", "error")
            self.refresh()


# ================================================================ 打印机配置

class PrintersPage(_Page):
    def _build(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(28, 22, 28, 18)
        outer.setSpacing(14)
        b_add = FluentButton("新增自定义打印机", "primary", "plus", self)
        b_add.clicked.connect(self._add_printer)
        outer.addWidget(self.make_header("打印机配置", "已内置主流 3D 打印机预设（拓竹 / 创想三维 / 纵维立方 / Prusa / Snapmaker / 闪铸 / 爱乐酷 / 起迪等，含多色、双喷头与四头机型），可在建模页“打印参数”中直接选择；配置保存在 profiles/printers.json，可编辑并保存。标注“待核实”的规格请在首次使用前按官方资料确认。", [b_add]))
        split = QHBoxLayout(); split.setSpacing(14)
        outer.addLayout(split, 1)
        # 左列表
        left = self.card(); left.setFixedWidth(330)
        ll = QVBoxLayout(left); ll.setContentsMargins(10, 10, 10, 10); ll.setSpacing(6)
        self.list_scroll = ScrollPanel(left, margins=(0, 0, 0, 0), spacing=6)
        ll.addWidget(self.list_scroll)
        split.addWidget(left)
        # 右编辑
        right = self.card()
        rl = QVBoxLayout(right); rl.setContentsMargins(18, 16, 18, 16); rl.setSpacing(10)
        self.ed_title = QLabel("编辑打印机", right); self.ed_title.setObjectName("sectionTitle"); rl.addWidget(self.ed_title)
        self.scroll_ed = ScrollPanel(right, margins=(0, 0, 8, 0), spacing=9)
        rl.addWidget(self.scroll_ed, 1)
        form = self.scroll_ed.vbox
        self.f_name = QLineEdit(); self.f_brand = QLineEdit(); self.f_source = QLineEdit(); self.f_notes = QLineEdit()
        for ed in (self.f_name, self.f_brand, self.f_source, self.f_notes):
            ed.setMinimumWidth(300)
            ed.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        form.addWidget(make_field_row("名称", self.f_name))
        form.addWidget(make_field_row("品牌", self.f_brand))
        grid = QGridLayout(); grid.setHorizontalSpacing(10); grid.setVerticalSpacing(8)
        self.f_x = NumberBox(256, 50, 2000, 1, 0, "mm"); self.f_y = NumberBox(256, 50, 2000, 1, 0, "mm"); self.f_z = NumberBox(256, 50, 2000, 1, 0, "mm")
        self.f_margin = NumberBox(6, 0, 50, 1, 0, "mm"); self.f_nozzle = NumberBox(0.4, 0.1, 1.2, 0.05, 2, "mm"); self.f_minwall = NumberBox(0.8, 0.4, 3.0, 0.1, 1, "mm")
        self.f_colors = NumberBox(4, 1, 16, 1, 0, "色", width=80)
        self.f_toolheads = NumberBox(1, 1, 12, 1, 0, "头", width=80)
        for i, (lb, wd) in enumerate((("X 尺寸", self.f_x), ("Y 尺寸", self.f_y), ("Z 尺寸", self.f_z),
                                      ("安全边距", self.f_margin), ("喷嘴直径", self.f_nozzle), ("建议最小壁厚", self.f_minwall),
                                      ("颜色槽数", self.f_colors), ("喷头数量", self.f_toolheads))):
            row = QWidget(); hl = QHBoxLayout(row); hl.setContentsMargins(0, 0, 0, 0)
            l = QLabel(lb, row); l.setObjectName("fieldLabel"); l.setFixedWidth(92); hl.addWidget(l)
            hl.addStretch(1); hl.addWidget(wd)
            grid.addWidget(row, i // 2, i % 2)
        gw = QWidget(); gw.setLayout(grid); form.addWidget(gw)
        form.addWidget(make_field_row("规格来源", self.f_source))
        form.addWidget(make_field_row("备注", self.f_notes))
        self.tg_verified = ToggleSwitch()
        form.addWidget(make_toggle_row("规格已核实", self.tg_verified, "取消勾选后，平台显示“待核实”提示"))
        form.addStretch(1)
        btns = QHBoxLayout(); btns.setSpacing(8)
        b_save = FluentButton("保存修改", "primary", "save", right, height=34); b_save.clicked.connect(self._save)
        b_apply = FluentButton("设为当前项目打印机", "secondary", "printer", right, height=34); b_apply.clicked.connect(self._apply_to_project)
        b_del = FluentButton("删除", "subtle", "trash", right, height=34); b_del.clicked.connect(self._delete)
        btns.addWidget(b_save); btns.addWidget(b_apply); btns.addStretch(1); btns.addWidget(b_del)
        rl.addLayout(btns)
        split.addWidget(right, 1)
        self._selected_id = None
        self.state.printersChanged.connect(self.refresh)
        self.state.documentChanged.connect(self._sync_current_mark)
        self.refresh()

    def refresh(self, *args):
        while self.list_scroll.vbox.count():
            item = self.list_scroll.vbox.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        t = th.theme()
        cur_proj = self.state.params.get("printer_id")
        if self._selected_id is None or not any(p.get("id") == self._selected_id for p in self.state.printers):
            self._selected_id = cur_proj if any(p.get("id") == cur_proj for p in self.state.printers) else self.state.printers[0]["id"]
        for p in self.state.printers:
            pid = p.get("id")
            sel = pid == self._selected_id
            row = QFrame(); row.setObjectName("rowFrame"); row.setFixedHeight(68)
            row.setStyleSheet(f"#rowFrame {{ background: {th.rgba(t.accent, 0.24 if t.dark else 0.15) if sel else (th.rgba('#FFFFFF', 0.055) if t.dark else th.rgba('#FFFFFF', 0.52))}; border: 1px solid {t.accent if sel else (th.rgba('#FFFFFF', 0.13) if t.dark else th.rgba('#5F7C9E', 0.26))}; border-radius: 12px; }}")
            row.setCursor(Qt.CursorShape.PointingHandCursor)
            hl = QHBoxLayout(row); hl.setContentsMargins(12, 8, 10, 8); hl.setSpacing(8)
            col = QVBoxLayout(); col.setContentsMargins(0, 0, 0, 0); col.setSpacing(2)
            top = QHBoxLayout(); top.setSpacing(6); top.setContentsMargins(0, 0, 0, 0)
            nm = QLabel(p.get("name", ""), row); nm.setStyleSheet(f"color: {t.text}; font-size: 13px; font-weight: 600; background: transparent;"); top.addWidget(nm)
            ths = int(p.get("toolheads", 1) or 1)
            if ths >= 2:
                bt = QLabel(f"{ths} 头", row); bt.setObjectName("badge"); top.addWidget(bt)
            elif int(p.get("colors", 1) or 1) > 1:
                bt = QLabel("多色", row); bt.setObjectName("badge"); top.addWidget(bt)
            if pid == cur_proj:
                b = QLabel("当前", row); b.setObjectName("badge"); top.addWidget(b)
            if not p.get("verified", True):
                b2 = QLabel("待核实", row); b2.setObjectName("badgeWarn"); top.addWidget(b2)
            top.addStretch(1)
            col.addLayout(top)
            meta_txt = f"{p.get('x')} × {p.get('y')} × {p.get('z')} mm · 喷嘴 {p.get('nozzle', 0.4)} · {p.get('colors', 1)} 色"
            if ths >= 2:
                meta_txt += f" · {ths} 喷头"
            meta = QLabel(meta_txt, row)
            meta.setObjectName("muted"); col.addWidget(meta)
            hl.addLayout(col, 1)
            row.mouseReleaseEvent = lambda e, pid=pid: self._select(pid)
            self.list_scroll.vbox.addWidget(row)
        self.list_scroll.vbox.addStretch(1)
        self._load_editor()

    def _sync_current_mark(self):
        self.refresh()

    def _select(self, pid: str):
        self._selected_id = pid
        self.refresh()

    def _load_editor(self):
        p = next((x for x in self.state.printers if x.get("id") == self._selected_id), None)
        if not p:
            return
        self.ed_title.setText(f"编辑打印机 · {p.get('name', '')}")
        self.f_name.setText(p.get("name", "")); self.f_brand.setText(p.get("brand", ""))
        self.f_source.setText(p.get("source", "")); self.f_notes.setText(p.get("notes", ""))
        for ed in (self.f_name, self.f_brand, self.f_source, self.f_notes):
            ed.setCursorPosition(0)
        self.f_x.setValue(float(p.get("x", 256))); self.f_y.setValue(float(p.get("y", 256))); self.f_z.setValue(float(p.get("z", 256)))
        self.f_margin.setValue(float(p.get("margin", 6))); self.f_nozzle.setValue(float(p.get("nozzle", 0.4)))
        self.f_minwall.setValue(float(p.get("min_wall", 0.8))); self.f_colors.setValue(float(p.get("colors", 4)))
        self.f_toolheads.setValue(float(p.get("toolheads", 1) or 1))
        self.tg_verified.blockSignals(True); self.tg_verified.setChecked(bool(p.get("verified", True)))
        self.tg_verified._pos = 1.0 if p.get("verified", True) else 0.0; self.tg_verified.blockSignals(False)

    def _save(self):
        printers = copy.deepcopy(self.state.printers)
        for p in printers:
            if p.get("id") == self._selected_id:
                p.update({"name": self.f_name.text().strip() or p.get("name"), "brand": self.f_brand.text().strip(),
                          "x": int(self.f_x.value()), "y": int(self.f_y.value()), "z": int(self.f_z.value()),
                          "margin": int(self.f_margin.value()), "nozzle": round(self.f_nozzle.value(), 2),
                          "min_wall": round(self.f_minwall.value(), 2), "colors": int(self.f_colors.value()),
                          "toolheads": int(self.f_toolheads.value()), "multicolor": int(self.f_colors.value()) > 1,
                          "source": self.f_source.text().strip(), "notes": self.f_notes.text().strip(),
                          "verified": self.tg_verified.isChecked()})
                break
        self.state.save_printers(printers)
        show_toast(self.window(), "打印机配置已保存到 profiles/printers.json", "success")

    def _apply_to_project(self):
        self.state.set_param("printer_id", self._selected_id, "切换当前打印机", debounce=10)
        show_toast(self.window(), "已设为当前项目的打印机", "success")
        self.refresh()

    def _add_printer(self):
        printers = copy.deepcopy(self.state.printers)
        n = len([p for p in printers if p.get("id", "").startswith("custom_")]) + 1
        pid = f"custom_{int(time.time())}"
        printers.append({"id": pid, "name": f"自定义打印机 {n}", "brand": "自定义", "x": 256, "y": 256, "z": 256,
                         "margin": 5, "nozzle": 0.4, "min_wall": 0.8, "colors": 1, "multicolor": False, "toolheads": 1,
                         "source": "用户自定义", "verified": True, "notes": ""})
        self._selected_id = pid
        self.state.save_printers(printers)
        show_toast(self.window(), "已新增自定义打印机，请填写规格后保存", "info")

    def _delete(self):
        if self._selected_id == self.state.params.get("printer_id"):
            show_toast(self.window(), "当前项目正在使用该打印机，无法删除。", "warning")
            return
        ret = QMessageBox.question(self, "删除打印机", "确定删除该打印机预设吗？", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
        if ret != QMessageBox.StandardButton.Yes:
            return
        printers = [p for p in self.state.printers if p.get("id") != self._selected_id]
        self._selected_id = None
        self.state.save_printers(printers)
        show_toast(self.window(), "已删除打印机预设", "info")


# ================================================================ 材料管理

class MaterialsPage(_Page):
    def _build(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(28, 22, 28, 18)
        outer.setSpacing(14)
        b_add = FluentButton("新增材料", "primary", "plus", self)
        b_add.clicked.connect(self._add)
        outer.addWidget(self.make_header("材料管理", "材料库用于颜色选择器的快捷预设与多色 3MF 的颜色规划。屏幕上的半透明仅为预览效果，3MF 不表达真实透光率。", [b_add]))
        split = QHBoxLayout(); split.setSpacing(14)
        outer.addLayout(split, 1)
        self.scroll = ScrollPanel(self, margins=(0, 0, 8, 0), spacing=10)
        split.addWidget(self.scroll, 1)
        right = self.card(); right.setFixedWidth(320)
        rl = QVBoxLayout(right); rl.setContentsMargins(18, 16, 18, 16); rl.setSpacing(10)
        ttl = QLabel("编辑材料", right); ttl.setObjectName("sectionTitle"); rl.addWidget(ttl)
        self.e_name = QLineEdit(); self.e_name.setMinimumWidth(190); self.e_name.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.e_type = FluentComboBox(["PLA", "PETG", "ABS", "TPU", "光敏树脂", "其它"])
        self.e_color = ColorPickerButton("#2F7BFF")
        self.e_trans = ToggleSwitch()
        rl.addWidget(make_field_row("材料名称", self.e_name))
        rl.addWidget(make_field_row("材料类型", self.e_type))
        rl.addWidget(make_field_row("颜色", self.e_color))
        rl.addWidget(make_toggle_row("透光材料（半透明预览）", self.e_trans, "仅影响屏幕预览外观", right))
        info = QLabel("颜色将用于“颜色材料”卡片中的底壳/面板材料预设。", right); info.setObjectName("muted"); info.setWordWrap(True)
        rl.addWidget(info)
        rl.addStretch(1)
        btns = QHBoxLayout(); btns.setSpacing(8)
        b_save = FluentButton("保存修改", "primary", "save", right); b_save.clicked.connect(self._save)
        b_del = FluentButton("删除", "subtle", "trash", right); b_del.clicked.connect(self._delete)
        btns.addWidget(b_save); btns.addStretch(1); btns.addWidget(b_del)
        rl.addLayout(btns)
        split.addWidget(right)
        self._sel_id = None
        self._mat_rows: dict[str, QFrame] = {}
        self.state.materialsChanged.connect(self.refresh)
        self.refresh()

    def refresh(self, *args):
        while self.scroll.vbox.count():
            item = self.scroll.vbox.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self._mat_rows.clear()
        t = th.theme()
        mats = self.state.materials
        if self._sel_id is None or not any(m.get("id") == self._sel_id for m in mats):
            self._sel_id = mats[0]["id"] if mats else None
        grid = QGridLayout(); grid.setSpacing(10); grid.setContentsMargins(0, 0, 0, 0)
        for i, m in enumerate(mats):
            mid = m.get("id")
            sel = mid == self._sel_id
            c = QFrame(); c.setObjectName("cardFrame"); c.setFixedHeight(74); c.setMinimumWidth(230)
            c.setStyleSheet(f"#cardFrame {{ background: {th.rgba(t.accent, 0.20 if t.dark else 0.12) if sel else (th.rgba('#FFFFFF', 0.065) if t.dark else th.rgba('#FFFFFF', 0.62))}; border: 1.6px solid {t.accent if sel else (th.rgba('#FFFFFF', 0.16) if t.dark else th.rgba('#FFFFFF', 0.94))}; border-radius: 18px; }}")
            c.setCursor(Qt.CursorShape.PointingHandCursor)
            hl = QHBoxLayout(c); hl.setContentsMargins(12, 10, 12, 10); hl.setSpacing(10)
            sw = _SwatchCircle(m.get("color", "#2F7BFF"), m.get("translucent", False), c)
            hl.addWidget(sw)
            col = QVBoxLayout(); col.setContentsMargins(0, 0, 0, 0); col.setSpacing(2)
            nm = QLabel(m.get("name", ""), c); nm.setStyleSheet(f"color: {t.text}; font-size: 13px; font-weight: 600; background: transparent;"); col.addWidget(nm)
            row = QHBoxLayout(); row.setSpacing(5); row.setContentsMargins(0, 0, 0, 0)
            b1 = QLabel(m.get("type", "PLA"), c); b1.setObjectName("badge"); row.addWidget(b1)
            if m.get("translucent"):
                b2 = QLabel("透光", c); b2.setObjectName("badgeOk"); row.addWidget(b2)
            row.addStretch(1); col.addLayout(row)
            hx = QLabel(m.get("color", "").upper(), c); hx.setStyleSheet(f"color: {t.text_mute}; font-size: 11px; background: transparent;"); col.addWidget(hx)
            hl.addLayout(col, 1)
            c.mouseReleaseEvent = lambda e, mid=mid: self._select(mid)
            grid.addWidget(c, i // 2, i % 2)
            self._mat_rows[mid] = c
        self.scroll.vbox.addLayout(grid)
        self.scroll.vbox.addStretch(1)
        self._load_editor()

    def _select(self, mid):
        self._sel_id = mid
        self.refresh()

    def _load_editor(self):
        m = next((x for x in self.state.materials if x.get("id") == self._sel_id), None)
        if not m:
            return
        self.e_name.setText(m.get("name", "")); self.e_name.setCursorPosition(0)
        types = ["PLA", "PETG", "ABS", "TPU", "光敏树脂", "其它"]
        self.e_type.setCurrentIndex(types.index(m.get("type")) if m.get("type") in types else 0)
        self.e_color.set_color(m.get("color", "#2F7BFF"))
        self.e_trans.blockSignals(True); self.e_trans.setChecked(bool(m.get("translucent", False)))
        self.e_trans._pos = 1.0 if m.get("translucent") else 0.0; self.e_trans.blockSignals(False)

    def _save(self):
        mats = copy.deepcopy(self.state.materials)
        for m in mats:
            if m.get("id") == self._sel_id:
                m.update({"name": self.e_name.text().strip() or m.get("name"), "type": self.e_type.currentText(),
                          "color": self.e_color.color(), "translucent": self.e_trans.isChecked()})
        self.state.save_materials(mats)
        show_toast(self.window(), "材料已保存", "success")

    def _add(self):
        mats = copy.deepcopy(self.state.materials)
        mid = "mat_" + str(int(time.time()))
        mats.append({"id": mid, "name": "新材料", "type": "PLA", "color": "#7C5CFF", "translucent": False})
        self._sel_id = mid
        self.state.save_materials(mats)

    def _delete(self):
        if len(self.state.materials) <= 1:
            show_toast(self.window(), "至少保留一种材料。", "warning")
            return
        mats = [m for m in self.state.materials if m.get("id") != self._sel_id]
        self._sel_id = None
        self.state.save_materials(mats)


class _SwatchCircle(QWidget):
    def __init__(self, color: str, translucent: bool, parent=None):
        super().__init__(parent)
        self._color = QColor(color)
        self._trans = translucent
        self.setFixedSize(36, 36)

    def paintEvent(self, e):
        t = th.theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        c = QColor(self._color); 
        if self._trans:
            c.setAlpha(170)
        p.setBrush(c); p.setPen(QPen(t.c("border_strong"), 1.5))
        p.drawEllipse(2, 2, 32, 32)
        if self._trans:
            p.setPen(QPen(QColor(255, 255, 255, 160), 2.0))
            p.drawArc(8, 10, 20, 16, 30 * 16, 120 * 16)
        p.end()


# ================================================================ 软件设置

class SettingsPage(_Page):
    def _build(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(28, 22, 28, 18)
        outer.setSpacing(14)
        outer.addWidget(self.make_header("软件设置", "外观主题、建模精度、自动保存与软件信息。所有设置即时生效。"))
        scroll = ScrollPanel(self, margins=(0, 0, 8, 0), spacing=12)
        outer.addWidget(scroll, 1)
        t = th.theme()
        # ---- 外观
        c1 = self.card(); l1 = QVBoxLayout(c1); l1.setContentsMargins(18, 16, 18, 16); l1.setSpacing(10)
        t1 = QLabel("外观", c1); t1.setObjectName("sectionTitle"); l1.addWidget(t1)
        self.theme_seg = SegmentControl([("dark", "深色主题"), ("light", "浅色主题")], th.theme_mode(), c1)
        self.theme_seg.setFixedWidth(260)
        l1.addWidget(make_field_row("界面主题", self.theme_seg, "默认高级深色主题，可一键切换浅色主题", parent=c1, label_width=110))
        self.theme_seg.changed.connect(lambda k: (not self._syncing) and self.state.set_theme(k))
        accent_row = QWidget(c1); al = QHBoxLayout(accent_row); al.setContentsMargins(0, 0, 0, 0); al.setSpacing(8)
        sw = _SwatchCircle("#2F7BFF", False, accent_row); al.addWidget(sw)
        lb = QLabel("科技蓝 #2F7BFF · 主要强调色（用于主按钮、选中态与进度）", accent_row); lb.setObjectName("fieldLabel"); al.addWidget(lb); al.addStretch(1)
        l1.addWidget(make_field_row("强调色", accent_row, parent=c1, label_width=110))
        scroll.vbox.addWidget(c1)
        # ---- 建模与性能
        c2 = self.card(); l2 = QVBoxLayout(c2); l2.setContentsMargins(18, 16, 18, 16); l2.setSpacing(10)
        t2 = QLabel("建模与性能", c2); t2.setObjectName("sectionTitle"); l2.addWidget(t2)
        self.ps_tol = ParamSlider("曲线离散精度", 0.01, 0.10, float(self.state.settings.get("curve_tol", 0.03)), 0.005, 3, "mm",
                                  "字形贝塞尔曲线展平容差：越小越精细，计算量越大（默认 0.03 mm）", c2)
        self.ps_tol.valueChanged.connect(lambda v: self.state.update_setting("curve_tol", round(float(v), 3)))
        l2.addWidget(self.ps_tol)
        self.tg_auto = ToggleSwitch(c2, bool(self.state.settings.get("autosave", True)))
        self.tg_auto.toggled.connect(lambda v: self.state.update_setting("autosave", bool(v)))
        l2.addWidget(make_toggle_row("自动保存", self.tg_auto, "编辑后每 45 秒自动保存到本地自动保存目录", c2))
        note = QLabel("几何计算在后台线程执行，参数修改会防抖 240 ms 后自动重建模型，过期结果会被自动丢弃。", c2)
        note.setObjectName("muted"); note.setWordWrap(True); l2.addWidget(note)
        scroll.vbox.addWidget(c2)
        # ---- Bambu Studio 一键打印
        c_bs = self.card(); lbs = QVBoxLayout(c_bs); lbs.setContentsMargins(18, 16, 18, 16); lbs.setSpacing(8)
        t_bs = QLabel("Bambu Studio 一键打印", c_bs); t_bs.setObjectName("sectionTitle"); lbs.addWidget(t_bs)
        self.lbl_bambu = QLabel("", c_bs); self.lbl_bambu.setObjectName("fieldLabel"); self.lbl_bambu.setWordWrap(True)
        lbs.addWidget(self.lbl_bambu)
        row_b = QHBoxLayout(); row_b.setSpacing(8)
        b_pick = FluentButton("选择 bambu-studio.exe…", "secondary", "printer", c_bs)
        b_pick.clicked.connect(self._pick_bambu)
        b_det = FluentButton("重新检测", "subtle", "refresh", c_bs)
        b_det.clicked.connect(self._sync_bambu)
        row_b.addWidget(b_pick); row_b.addWidget(b_det); row_b.addStretch(1)
        lbs.addLayout(row_b)
        note_b = QLabel("顶部工具栏“Bambu Studio 打印”按钮会一键导出整体装配彩色 3MF 并调用 Bambu Studio 打开（自动识别 C:\\Program Files\\Bambu Studio 等常见安装位置与注册表）；未安装时会提示选择 bambu-studio.exe 并记住路径。在 Bambu Studio 中确认耗材颜色与打印参数后切片即可发送打印。", c_bs)
        note_b.setObjectName("muted"); note_b.setWordWrap(True); lbs.addWidget(note_b)
        scroll.vbox.addWidget(c_bs)
        # ---- 软件更新（联网检查 + 一键更新）
        from core import updater as _updater
        from .. import update_ui as _update_ui
        c_up = self.card(); lup = QVBoxLayout(c_up); lup.setContentsMargins(18, 16, 18, 16); lup.setSpacing(8)
        t_up = QLabel("软件更新", c_up); t_up.setObjectName("sectionTitle"); lup.addWidget(t_up)
        self.lbl_up_cur = QLabel(f"当前版本：v{APP_VERSION} · 官方更新清单：{_updater.MANIFEST_URL}", c_up)
        self.lbl_up_cur.setObjectName("fieldLabel"); self.lbl_up_cur.setWordWrap(True); lup.addWidget(self.lbl_up_cur)
        self.tg_auto_update = ToggleSwitch(c_up, bool(self.state.settings.get("auto_update_check", True)))
        self.tg_auto_update.toggled.connect(lambda v: self.state.update_setting("auto_update_check", bool(v)))
        lup.addWidget(make_toggle_row("启动时自动检查更新", self.tg_auto_update,
                                      "打开软件后自动联网检查新版本：有新版本时弹窗并支持一键更新；没有新版本则静默跳过，不打扰使用", c_up))
        row_up = QHBoxLayout(); row_up.setSpacing(8)
        self.btn_check_update = FluentButton("立即检查新版本", "secondary", "refresh", c_up, height=34)
        self.btn_check_update.clicked.connect(lambda: _update_ui.check_async(self.window(), self.state, manual=True))
        b_site = FluentButton("访问官网软件页", "subtle", "projects", c_up, height=34)
        b_site.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(_updater.SITE_SOFTWARE_URL)))
        b_rel = FluentButton("GitHub 发布页", "ghost", "export", c_up, height=34)
        b_rel.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(_updater.RELEASES_PAGE)))
        row_up.addWidget(self.btn_check_update); row_up.addWidget(b_site); row_up.addWidget(b_rel); row_up.addStretch(1)
        lup.addLayout(row_up)
        # 令牌验证状态（5 天有效期，到期后需重新连接服务器验证）
        self.lbl_auth = QLabel("", c_up)
        self.lbl_auth.setObjectName("fieldLabel"); self.lbl_auth.setWordWrap(True); lup.addWidget(self.lbl_auth)
        row_auth = QHBoxLayout(); row_auth.setSpacing(8)
        self.btn_reverify = FluentButton("重新验证令牌", "secondary", "lock", c_up, height=34)
        self.btn_reverify.clicked.connect(self._reverify_token)
        row_auth.addWidget(self.btn_reverify); row_auth.addStretch(1)
        lup.addLayout(row_auth)
        self._update_auth_label()
        scroll.vbox.addWidget(c_up)
        # ---- 关于与许可
        c3 = self.card(); l3 = QVBoxLayout(c3); l3.setContentsMargins(18, 16, 18, 16); l3.setSpacing(10)
        t3 = QLabel("关于与许可", c3); t3.setObjectName("sectionTitle"); l3.addWidget(t3)
        # ---- 羽电工作室品牌标识
        _brow = QHBoxLayout(); _brow.setSpacing(12); _brow.setContentsMargins(0, 0, 0, 0)
        _ep48 = branding.emblem_pixmap(52, 1.0)
        if _ep48 is not None:
            _il = QLabel(c3); _il.setPixmap(_ep48); _il.setFixedSize(52, 52); _brow.addWidget(_il)
        _bcol = QVBoxLayout(); _bcol.setSpacing(2); _bcol.setContentsMargins(0, 0, 0, 0)
        _bt1 = QLabel(f"{branding.BRAND_NAME}  ·  {branding.BRAND_PINYIN}", c3)
        _bt1.setStyleSheet(f"color: {th.theme().text}; font-size: 15px; font-weight: 700; background: transparent;")
        _bt2 = QLabel("SignForge 3D 由羽电工作室独立开发 · 个人与商铺可免费使用，禁止二次售卖（详见 LICENSE 与 使用说明.md）", c3)
        _bt2.setObjectName("muted"); _bt2.setWordWrap(True)
        _bcol.addWidget(_bt1); _bcol.addWidget(_bt2); _brow.addLayout(_bcol, 1)
        l3.addLayout(_brow)
        _banner = branding.LogoBanner(420, 200, c3)
        l3.addWidget(_banner)
        info = QLabel(
            f"<b>SignForge 3D</b> v{APP_VERSION} · 参数化分体式发光字与多色标识建模软件<br><br>"
            "界面：PySide6 原生控件自研 Apple Liquid Glass 液态玻璃风格（深色/浅色主题、圆角玻璃卡片、流畅动画）。<br>"
            "关于 QFluentWidgets：经核实其开源许可为 <b>GPLv3</b>（仅限非商业项目，闭源商业发布需购买商业授权，见 qfluentwidgets.com/price），"
            "不适合未来闭源商业发布，因此本软件不依赖、也未复制其组件源码，而是以 PySide6 原生自绘控件实现相同视觉风格。<br><br>"
            "几何内核：fontTools（字形轮廓）+ skia-pathops（非零环绕清理）+ shapely（二维布尔与缓冲偏移）+ manifold3d（实体内核与拉伸）+ 自研网格/校验模块。<br>"
            "导出：标准 3MF Core（OPC/ZIP，毫米单位，basematerials 颜色资源，独立对象与装配组件），导出后由独立解析器重新读取校验；另支持 STL 分件与颜色清单。")
        info.setWordWrap(True); info.setStyleSheet(f"color: {th.theme().text_dim}; font-size: 12px; background: transparent; line-height: 150%;")
        l3.addWidget(info)
        btn_row = QHBoxLayout(); btn_row.setSpacing(8)
        b_dir = FluentButton("打开数据目录", "secondary", "projects", c3)
        b_dir.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(proj.app_data_dir())))
        b_lic = FluentButton("查看 profiles/printers.json", "ghost", "printer", c3)
        b_lic.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(proj.PRINTERS_FILE)) if os.path.exists(proj.PRINTERS_FILE) else None)
        btn_row.addWidget(b_dir); btn_row.addWidget(b_lic); btn_row.addStretch(1)
        l3.addLayout(btn_row)
        scroll.vbox.addWidget(c3)
        scroll.vbox.addStretch(1)
        self._syncing = False
        self._sync_bambu()
        self.state.themeChanged.connect(self._sync_theme)
        self.state.settingsChanged.connect(self._sync_settings)

    def _sync_theme(self):
        self._syncing = True
        self.theme_seg.setCurrent(th.theme_mode(), emit=False)
        self._syncing = False

    def _sync_settings(self):
        self._syncing = True
        self.ps_tol.setValue(float(self.state.settings.get("curve_tol", 0.03)))
        v = bool(self.state.settings.get("autosave", True))
        self.tg_auto.blockSignals(True); self.tg_auto.setChecked(v); self.tg_auto._pos = 1.0 if v else 0.0; self.tg_auto.blockSignals(False); self.tg_auto.update()
        self._syncing = False
        self._sync_bambu()
        self._update_auth_label()

    def _update_auth_label(self):
        from core import auth as _auth
        if not hasattr(self, "lbl_auth"):
            return
        try:
            if _auth.is_skipped():
                self.lbl_auth.setText("令牌验证：当前为开发 / 自检模式（已跳过服务器令牌验证）")
                return
            st = _auth.token_status()
            if st["valid"]:
                self.lbl_auth.setText(
                    f"令牌验证：✓ 已通过 · 有效期至 {_auth.format_time(st['expires_at'])}"
                    f"（剩余 {_auth.format_remaining(st['remaining_seconds'])}，到期后需重新连接服务器验证）")
            elif st["expired"]:
                self.lbl_auth.setText(f"令牌验证：✗ 已过期（{_auth.format_time(st['expires_at'])} 到期），请点击「重新验证令牌」连接服务器")
            else:
                self.lbl_auth.setText("令牌验证：未完成，请点击「重新验证令牌」连接羽电科技服务器（验证后有效期 5 天）")
        except Exception as exc:
            self.lbl_auth.setText(f"令牌验证：状态读取失败（{exc}）")

    def _reverify_token(self):
        from .. import auth_ui as _auth_ui
        from ..widgets import show_toast as _toast
        from core import auth as _auth
        _auth_ui.prompt_verify(self.window())
        self._update_auth_label()
        st = _auth.token_status()
        if st.get("valid"):
            try:
                _toast(self.window(), f"令牌验证成功，有效期至 {_auth.format_time(st['expires_at'])}", "success")
            except Exception:
                pass

    def _sync_bambu(self):
        from core import bambu_studio
        if not hasattr(self, "lbl_bambu"):
            return
        cur = (self.state.settings.get("bambu_studio_path") or "").strip()
        exe = bambu_studio.find_bambu_studio(cur or None)
        if exe:
            tag = "（手动指定）" if cur and exe == cur else "（自动检测）"
            self.lbl_bambu.setText(f"已定位 Bambu Studio{tag}：{exe}")
        else:
            self.lbl_bambu.setText("未检测到 Bambu Studio。请先安装 Bambu Studio，或点击下方按钮手动选择 bambu-studio.exe（通常在 C:\\Program Files\\Bambu Studio\\）。")

    def _pick_bambu(self):
        import os as _os
        from PySide6.QtWidgets import QFileDialog as _QFD
        from ..widgets import show_toast as _toast
        path, _ = _QFD.getOpenFileName(self, "选择 Bambu Studio 程序（bambu-studio.exe）",
                                       _os.environ.get("ProgramFiles", "C:\\Program Files"),
                                       "Bambu Studio (bambu-studio.exe);;可执行文件 (*.exe)")
        if path:
            self.state.update_setting("bambu_studio_path", path)
            self._sync_bambu()
            _toast(self.window(), "已保存 Bambu Studio 路径", "success")
