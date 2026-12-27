"""立体字建模与班级班牌 的参数面板。"""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPlainTextEdit, QLineEdit, QFrame
from PySide6.QtCore import Qt as _Qt

from . import theme as th
from .param_panels import _BasePanel
from .widgets import (FluentButton, IconButton, ToggleSwitch, FluentComboBox, SegmentControl, ColorPickerButton, ParamSlider,
                      make_field_row, show_toast)
from core.fonts import list_fonts, font_by_id
from core.signs_engine import ICONS


class SolidParamsPanel(_BasePanel):
    """立体字（实心艺术字）参数面板。"""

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

    def _edit_qss(self):
        t = th.theme()
        bg = th.rgba("#FFFFFF", 0.065 if t.dark else 0.78)
        bd = th.rgba("#FFFFFF", 0.15 if t.dark else 0.35)
        return (f"QPlainTextEdit {{ background: {bg}; color: {t.text}; border: 1px solid {bd}; border-radius: 12px; "
                f"padding: 7px 9px; font-size: 13px; selection-background-color: {t.accent}; }} "
                f"QPlainTextEdit:focus {{ border: 1px solid {t.accent}; }}")

    def _build_cards(self):
        st = self.state
        # ---------- 文字内容 ----------
        card = self.add_card("text", "文字内容与排版", "letters")
        ed = QPlainTextEdit(card); ed.setFixedHeight(60); ed.setPlaceholderText("输入文字：英文连笔如 Dream / Beauty，中文如 欢迎光临")
        ed.setFont(th.font(13)); ed.setPlainText(st.params.get("text", "")); ed.setStyleSheet(self._edit_qss())
        ed.textChanged.connect(self._on_text_changed)
        self._controls["text"] = ed
        self.text_edit = ed
        card.add_widget(ed)
        frow = QWidget(card); frl = QHBoxLayout(frow); frl.setContentsMargins(0, 0, 0, 0); frl.setSpacing(6)
        self.font_combo = FluentComboBox([], frow)
        self.font_combo.setMinimumWidth(150)
        frl.addWidget(self.font_combo, 1)
        btn_lib = IconButton("search", "本地字库（浏览本机已安装字体，搜索 / 预览 / 字符检测）…", 32, 16, parent=frow)
        btn_lib.clicked.connect(self._pick_local_font)
        frl.addWidget(btn_lib)
        card.add_widget(make_field_row("字体", frow, "也可在左侧“艺术字体”字库或本地字库中选择字体", parent=card))
        self.font_combo.currentIndexChanged.connect(self._on_font_changed)
        self._reload_fonts()
        self._adv_seg = SegmentControl([("1", "按字体步进（连笔衔接）"), ("0", "按外框等距（分字独立）")],
                                       "1" if st.params.get("use_advance", True) else "0", card)
        self._adv_seg.changed.connect(lambda k: (not self._syncing) and st.set_param("use_advance", k == "1", "切换排版方式", debounce=20))
        card.add_widget(self._adv_seg)
        hint = QLabel("英文花体/连笔字体请使用“按字体步进”，字间距为 0 时相邻字母自然连笔。", card)
        hint.setWordWrap(True); hint.setFont(th.font(11)); self._hint(hint)
        card.add_widget(hint)
        self.bind_slider(card, "height", "字高", 20, 300, 1, 1, "mm", "按文字中最高字符的字形高度定义")
        self.bind_slider(card, "letter_spacing", "字间距", -4, 40, 0.5, 1, "mm", "可输入负值让字母连接更紧密")
        self.bind_slider(card, "line_spacing", "行间距", 0.9, 2.2, 0.05, 2, "×")
        self.bind_slider(card, "scale", "整体缩放", 0.3, 2.0, 0.05, 2, "×")
        seg_al = SegmentControl([("center", "居中"), ("left", "左对齐"), ("right", "右对齐")], st.params.get("align", "center"), card)
        seg_al.changed.connect(lambda k: (not self._syncing) and st.set_param("align", k, "修改对齐方式", debounce=30))
        self._controls["align"] = seg_al
        card.add_widget(seg_al)
        # ---- 弧形排版（上拱 / 下拱）：调整半径或方向自动开启弧形排版
        self.bind_toggle(card, "arc_enabled", "弧形排版", "每个字沿圆弧旋转排布（上拱 / 下拱），适合拱形门头与招牌；每行文字独立成弧。点击上拱/下拱或调整弧形半径会自动开启")
        self.bind_slider(card, "arc_radius", "弧形半径", 80, 2000, 10, 0, "mm", "半径越小弧度越弯；调整半径会自动开启弧形排版", master="arc_enabled")
        seg_arc = SegmentControl([("up", "上拱（中间高）"), ("down", "下拱（中间低）")], st.params.get("arc_dir", "up"), card)
        seg_arc.changed.connect(lambda k: (not self._syncing) and self._on_segment("arc_dir", k, "切换弧形方向", master="arc_enabled", debounce=20))
        self._controls["arc_dir"] = seg_arc
        card.add_widget(seg_arc)
        arc_tip = QLabel("提示：点击上拱/下拱或调整弧形半径会自动开启「弧形排版」，模型立即按圆弧排布；半径越小弯曲越明显。", card)
        arc_tip.setWordWrap(True); arc_tip.setFont(th.font(11)); self._hint(arc_tip); card.add_widget(arc_tip)
        # ---- 尖脊字（广告行业“尖鼓字 / 尖脊字”：正面从轮廓边缘向笔画中线隆起成脊）
        self.bind_toggle(card, "sharp_enabled", "尖脊字（广告尖脊 / 尖鼓）",
                         "广告行业常用的尖脊字效果：笔画正面从轮廓边缘向笔画中心线隆起，沿笔画中线形成一条尖脊（屋脊形折面），外轮廓与字宽不变；发光字作用于透光面板，立体字作用于正面，可与弧形排版、倒角、3MF 导出叠加使用")
        self.bind_slider(card, "sharp_length", "尖脊高度", 1.0, 10.0, 0.5, 1, "mm", "笔画最宽处脊线抬高的最大高度（默认 5 mm）；调整高度会自动开启尖脊字", master="sharp_enabled")
        # ---- 图纸导入自动生成（DXF）
        row_o = QWidget(card); ol = QHBoxLayout(row_o); ol.setContentsMargins(0, 0, 0, 0); ol.setSpacing(6)
        self.btn_outline = FluentButton("导入 DXF 图纸自动生成…", "secondary", "import", row_o, height=30)
        self.btn_outline.setToolTip("导入 DXF 图纸（CorelDRAW / Illustrator / AutoCAD 导出的闭合轮廓），直接按图纸轮廓生成立体字（可叠加倒角、透明底板、背面连接筋）")
        self.btn_outline.clicked.connect(self._on_import_outline)
        ol.addWidget(self.btn_outline, 1)
        self.btn_outline_clear = IconButton("trash", "清除导入图纸（恢复按文字生成）", 30, 15, parent=row_o)
        self.btn_outline_clear.clicked.connect(self._on_clear_outline)
        ol.addWidget(self.btn_outline_clear)
        card.add_widget(row_o)
        self.lbl_outline = QLabel("", card); self.lbl_outline.setWordWrap(True); self.lbl_outline.setFont(th.font(11))
        card.add_widget(self.lbl_outline)
        self.bind_slider(card, "import_outline_scale", "图纸缩放", 0.1, 5.0, 0.05, 2, "×", "仅在导入 DXF 图纸时生效：1.00× = 1 DXF 单位按 1 mm")

        # ---------- 立体与笔画 ----------
        card = self.add_card("stroke", "立体与笔画", "box")
        self.bind_slider(card, "thickness", "立体厚度", 2, 60, 0.5, 1, "mm", "实心拉伸厚度（背面平整，无镂空）")
        self.bind_slider(card, "bold", "笔画加粗", 0, 3.0, 0.05, 2, "mm", "轮廓外扩量：花体/草书细线建议 0.4–1.2 mm，可显著提升打印强度")
        self.bind_toggle(card, "bridge", "连笔桥接", "对整体轮廓做闭运算，把相邻笔画/字母连接成连续底带（自动按整体单件输出）")
        self.bind_slider(card, "bridge_distance", "桥接距离", 0.5, 8.0, 0.25, 2, "mm")
        self.bind_toggle(card, "combine", "整体合并为单件", "把所有字形合并为一个零件输出；关闭时每个字为独立零件")
        tip = QLabel("立体字为纯实心立体几何：不生成底壳、透光面板与 LED；所有零件自动校验水密性与打印机范围。", card)
        tip.setWordWrap(True); tip.setFont(th.font(11)); self._hint(tip)
        card.add_widget(tip)

        # ---------- 字体倒角（圆滑过渡 · 打印友好） ----------
        card = self.add_card("bevel", "字体倒角（圆滑过渡 · 打印友好）", "face")
        self.bind_toggle(card, "bevel_enabled", "启用字体倒角",
                         "对立体字边缘做圆滑倒角：去掉锋利直角，边缘过渡连续、手感圆润、打印更耐磕碰")
        self.bind_slider(card, "bevel_size", "倒角大小", 0.2, 5.0, 0.1, 1, "mm", "沿边缘削去的宽度；圆弧 / S 形的圆弧半径≈该值，越大过渡越平缓（建议 0.8–2.5 mm）；调整会自动开启倒角", master="bevel_enabled")
        seg_prof = SegmentControl([("chamfer", "直线斜切"), ("round", "圆弧过渡"), ("soft", "S 形柔弧")], st.params.get("bevel_profile", "soft"), card)
        seg_prof.changed.connect(lambda k: (not self._syncing) and self._on_segment("bevel_profile", k, "切换倒角样式", master="bevel_enabled", debounce=30))
        self._controls["bevel_profile"] = seg_prof
        card.add_widget(seg_prof)
        self.bind_toggle(card, "bevel_auto_segments", "自动平滑分段（推荐）",
                         "按倒角大小以约 0.11 mm 弦长自动细分 6–24 段，弧面更圆滑；关闭后可在下方手动设置分段")
        self.bevel_seg_slider = self.bind_slider(card, "bevel_segments", "倒角分段", 1, 24, 1, 0, "段", "手动分段数（关闭自动平滑分段后生效；建议 ≥ 12，越大越圆滑）", master="bevel_enabled")
        seg_wh = SegmentControl([("front", "正面"), ("back", "背面"), ("both", "双面")], st.params.get("bevel_where", "front"), card)
        seg_wh.changed.connect(lambda k: (not self._syncing) and self._on_segment("bevel_where", k, "切换倒角位置", master="bevel_enabled", debounce=30))
        self._controls["bevel_where"] = seg_wh
        card.add_widget(seg_wh)
        self.bevel_tip = QLabel("", card)
        self.bevel_tip.setWordWrap(True); self.bevel_tip.setFont(th.font(11)); self._hint(self.bevel_tip)
        card.add_widget(self.bevel_tip)

        # ---------- 透明底板与背面连接筋 ----------
        card = self.add_card("backing", "透明底板与背面连接筋", "face")
        self.bind_toggle(card, "backing_enabled", "启用透明底板",
                         "在立体字下方加一层薄透明底板（如 0.6 mm 透明 PETG / 亚克力效果），文字凸起在底板上，整体可拿起；3MF 中为独立零件，可分配透明/浅色耗材")
        self.bind_slider(card, "backing_thickness", "底板厚度", 0.3, 3.0, 0.1, 1, "mm", "典型透明底厚度 0.6 mm；调整会自动开启透明底板", master="backing_enabled")
        self.bind_slider(card, "backing_margin", "底板轮廓外扩", 0.5, 12.0, 0.5, 1, "mm", "透明底板沿文字轮廓向外扩展的宽度；调整会自动开启透明底板", master="backing_enabled")
        self.bind_color(card, "backing_color", "透明底板颜色", "浅蓝 / 乳白模拟透明材料；3MF 中保留独立颜色")
        self.bind_toggle(card, "translucent_preview", "半透明预览", "仅影响屏幕预览透明度，不代表 3MF 中的真实透光率", rebuild=False)
        div_b = QFrame(card); div_b.setFixedHeight(1); div_b.setStyleSheet(f"background: {th.theme().border};")
        card.add_widget(div_b)
        self.bind_toggle(card, "connectors_enabled", "背面深色连接筋（断笔/断字补强）",
                         "字体笔画或字母不连贯、断开时，自动在背面底层加细小深色连接筋，把断开的部件连成整体；颜色偏深，正面看起来不明显")
        self.bind_slider(card, "connector_width", "连接筋宽度", 1.2, 6.0, 0.2, 1, "mm", "调整会自动开启背面连接筋", master="connectors_enabled")
        self.bind_slider(card, "connector_thickness", "连接筋厚度", 0.4, 3.0, 0.1, 1, "mm", "位于最底层（文字 / 透明底板之下），不改变正面外观；调整会自动开启连接筋", master="connectors_enabled")
        self.bind_slider(card, "connector_max_gap", "最大连接跨度", 2, 30, 1, 0, "mm", "只连接间距不超过该值的断开笔画 / 部件；调整会自动开启连接筋", master="connectors_enabled")
        self.bind_color(card, "connector_color", "连接筋颜色", "建议黑色 / 深灰，在背面不显眼")
        tip_bk = QLabel("层叠顺序（自下而上）：背面连接筋 → 透明底板 → 立体字。三者均为独立零件与颜色，导出 3MF 可分别分配耗材槽位。", card)
        tip_bk.setWordWrap(True); tip_bk.setFont(th.font(11)); self._hint(tip_bk)
        card.add_widget(tip_bk)

        # ---------- 颜色材料 ----------
        card = self.add_card("color", "颜色材料", "palette")
        self.bind_color(card, "color", "立体字颜色", "修改立体字颜色（实时更新预览）")
        self.mat_combo = FluentComboBox([], card)
        card.add_widget(make_field_row("材料预设", self.mat_combo, "从材料库选择颜色并应用到立体字", parent=card))
        self.mat_combo.currentIndexChanged.connect(self._apply_material)
        info = QLabel("提示：对象树点击色块可为单个字设置独立颜色；3MF 中每个字保留独立对象与颜色。", card)
        info.setWordWrap(True); info.setFont(th.font(11)); self._hint(info)
        card.add_widget(info)

        # ---------- 打印参数 ----------
        card = self.add_card("print", "打印参数", "printer")
        self.printer_combo = FluentComboBox([], card)
        card.add_widget(make_field_row("打印机", self.printer_combo, parent=card))
        self.printer_combo.currentIndexChanged.connect(self._on_printer_changed)
        self.print_info = QLabel("", card); self.print_info.setWordWrap(True); self.print_info.setFont(th.font(11))
        self.print_info.setStyleSheet(f"color: {th.theme().text_dim}; background: transparent;")
        card.add_widget(self.print_info)
        seg_l = SegmentControl([("assembly", "整体装配布局"), ("flat", "平铺打印布局")], st.params.get("export_layout", "assembly"), card)
        seg_l.changed.connect(lambda k: (not self._syncing) and st.set_param("export_layout", k, "切换导出布局", rebuild=False))
        self._controls["export_layout"] = seg_l
        card.add_widget(seg_l)
        self.issue_lbl = QLabel("", card); self.issue_lbl.setWordWrap(True); self.issue_lbl.setFont(th.font(11))
        card.add_widget(self.issue_lbl)
        b_exp = FluentButton("打开导出对话框…", "ghost", "export", card, height=32)
        b_exp.clicked.connect(self.exportRequested.emit)
        card.add_widget(b_exp)

    def _hint(self, lbl):
        lbl.setStyleSheet(f"color: {th.theme().text_mute}; background: transparent;")

    # ------------------------------------------------------------------
    def _reload_fonts(self):
        fonts = list_fonts(include_local=True)
        self._fonts = fonts
        self.font_combo.blockSignals(True)
        self.font_combo.clear()
        for f in fonts:
            cat = f.get("category", "")
            prefix = f"[{cat}] " if cat else ""
            self.font_combo.addItem(prefix + f["name"])
        cur = self.state.params.get("font_id", "")
        idx = next((i for i, f in enumerate(fonts) if f["id"] == cur), 0)
        self.font_combo.setCurrentIndex(idx)
        self.font_combo.blockSignals(False)

    def _on_font_changed(self, idx: int):
        if self._syncing or idx < 0 or idx >= len(self._fonts):
            return
        self.state.set_param("font_id", self._fonts[idx]["id"], "切换字体", debounce=40)

    def _on_text_changed(self):
        if self._syncing:
            return
        self.state.set_param("text", self._controls["text"].toPlainText(), "修改文字", debounce=480)

    def _apply_material(self, idx: int):
        if self._syncing or idx <= 0 or idx - 1 >= len(getattr(self, "_materials", [])):
            return
        m = self._materials[idx - 1]
        self.state.set_color_global("color", m.get("color", "#2F7BFF"), f"应用材料 {m.get('name', '')}")
        self.sync()

    def _reload_materials(self):
        mats = self.state.materials
        self._materials = mats
        self.mat_combo.blockSignals(True)
        self.mat_combo.clear()
        self.mat_combo.addItem("（不应用预设）")
        for m in mats:
            self.mat_combo.addItem(m.get("name", ""))
        self.mat_combo.setCurrentIndex(0)
        self.mat_combo.blockSignals(False)

    def _reload_printers(self):
        if not hasattr(self, "printer_combo"):
            return
        printers = self.state.printers
        self.printer_combo.blockSignals(True)
        self.printer_combo.clear()
        for p in printers:
            self.printer_combo.addItem(p.get("name", ""))
        cur = self.state.params.get("printer_id", "bambu_a1")
        self.printer_combo.setCurrentIndex(next((i for i, p in enumerate(printers) if p.get("id") == cur), 0))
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
        if self.state.kind != "solid":
            return
        res = self.state.result
        issues = res.issues if res else []
        errs = [i for i in issues if i.level == "error"]
        warns = [i for i in issues if i.level == "warning"]
        if not errs and not warns:
            self.issue_lbl.setText("几何校验通过：立体字网格水密，未发现错误或警告。")
            self.issue_lbl.setStyleSheet(f"color: {th.theme().success}; background: transparent;")
        else:
            self.issue_lbl.setText("\n".join([f"{'✕' if i.level == 'error' else '⚠'} {i.message}" for i in (errs + warns)[:3]]))
            self.issue_lbl.setStyleSheet(f"color: {th.theme().error if errs else th.theme().warning}; background: transparent;")

    def _on_param_changed(self, path: str):
        if self.state.kind == "solid" and path == "font_id":
            self.sync()
        if self.state.kind == "solid" and path == "align":
            self._sync_text_align()
        if self.state.kind == "solid" and path in ("bevel_enabled", "bevel_size", "bevel_profile", "bevel_segments", "bevel_auto_segments", "bevel_where"):
            self._sync_bevel_dynamic()
        if self.state.kind == "solid" and path in ("import_outline", "import_outline_name"):
            self._sync_outline()

    def _sync_bevel_dynamic(self):
        """倒角卡片动态提示：推荐分段 / 打印层高建议 / 手动分段行显隐。"""
        if self.state.kind != "solid" or not hasattr(self, "bevel_tip"):
            return
        from core.solid_engine import bevel_effective_segments, bevel_recommended_layer
        p = self.state.params
        en = bool(p.get("bevel_enabled", False))
        prof = p.get("bevel_profile", "soft")
        if prof not in ("chamfer", "round", "soft"):
            prof = "soft"
        size = max(0.1, float(p.get("bevel_size", 0.8)))
        auto = bool(p.get("bevel_auto_segments", True))
        manual = max(1, min(24, int(p.get("bevel_segments", 12))))
        segs = bevel_effective_segments(size, manual, prof, auto)
        rec = bevel_recommended_layer(size)
        if hasattr(self, "bevel_seg_slider"):
            self.bevel_seg_slider.setVisible((not auto) and prof != "chamfer")
        names = {"chamfer": "直线斜切（单段 45° 连续斜面）", "round": "圆弧过渡（真实 1/4 圆弧曲面）",
                 "soft": "S 形柔弧（五次平滑曲线，G2 曲率连续）"}
        if not en:
            txt = ("真实连续倒角（非逐层阶梯）：直线斜切 / 圆弧过渡 / S 形柔弧 三选一；圆弧与 S 形自动 6–24 段细分 + 解析平滑法线，"
                   "任意带孔字形（D、B、@ 等）都能完整倒角；仅作用于立体字本体（透明底板与连接筋不受影响）。")
        else:
            seg_txt = "1 段" if prof == "chamfer" else f"{segs} 段{'（自动平滑分段）' if auto else '（手动分段）'}"
            txt = (f"真实连续倒角（非逐层阶梯）：{names.get(prof, prof)} · {seg_txt} · 尺寸 {size:.1f} mm。\n"
                   f"打印建议：层高 ≤ {rec:.2f} mm 并开启切片软件「可变层高 / 自适应层高」，曲面过渡细腻、基本看不到层纹；倒角越大过渡越圆润、手感越舒服。")
        if self.bevel_tip.text() != txt:
            self.bevel_tip.setText(txt)
            self.bevel_tip.updateGeometry()
            p_w = self.bevel_tip.parentWidget()
            if p_w is not None:
                p_w.updateGeometry()
                if p_w.parentWidget() is not None:
                    p_w.parentWidget().updateGeometry()

    def _on_import_outline(self):
        from PySide6.QtWidgets import QFileDialog
        path, _ = QFileDialog.getOpenFileName(self, "选择 DXF 图纸（自动生成立体字）", "", "DXF 图纸 (*.dxf)")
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
            show_toast(self.window(), f"已导入图纸：{os.path.basename(path)}（{len(parts)} 个图形部件），正在自动生成立体字…", "success", 3200)

    def _on_clear_outline(self):
        self.state.clear_outline_file()
        self._sync_outline()

    def _sync_outline(self):
        if self.state.kind != "solid" or not hasattr(self, "lbl_outline"):
            return
        t = th.theme()
        name = self.state.params.get("import_outline_name") or ""
        on = bool(self.state.params.get("import_outline"))
        if on:
            self.lbl_outline.setText(f"当前使用导入图纸：{name}（按图纸轮廓直接拉伸成立体字；文字输入暂不生效，可点右侧清除恢复）")
            self.lbl_outline.setStyleSheet(f"color: {t.accent}; background: transparent;")
        else:
            self.lbl_outline.setText("图纸导入（可选）：导入 DXF 闭合轮廓可直接生成任意 Logo / 异形立体字；未导入时按上方文字生成。")
            self.lbl_outline.setStyleSheet(f"color: {t.text_mute}; background: transparent;")
        if hasattr(self, "btn_outline_clear"):
            self.btn_outline_clear.setVisible(on)

    def sync(self, *args):
        if self.state.kind != "solid":
            return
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
                elif isinstance(ctrl, SegmentControl):
                    ctrl.setCurrent(str(val), emit=False)
                elif isinstance(ctrl, ColorPickerButton):
                    if isinstance(val, str):
                        ctrl.set_color(val)
                elif isinstance(ctrl, QPlainTextEdit):
                    if ctrl.toPlainText() != str(val):
                        ctrl.blockSignals(True); ctrl.setPlainText(str(val)); ctrl.blockSignals(False)
                elif isinstance(ctrl, QLineEdit):
                    if ctrl.text() != str(val):
                        ctrl.blockSignals(True); ctrl.setText(str(val)); ctrl.blockSignals(False)
            # 字体 combo
            fonts = getattr(self, "_fonts", [])
            cur = self.state.params.get("font_id", "")
            idx = next((i for i, f in enumerate(fonts) if f["id"] == cur), -1)
            if idx >= 0 and self.font_combo.currentIndex() != idx:
                self.font_combo.blockSignals(True); self.font_combo.setCurrentIndex(idx); self.font_combo.blockSignals(False)
            # 排版方式 segmented
            cur_adv = "1" if self.state.params.get("use_advance", True) else "0"
            if self._adv_seg.current() != cur_adv:
                self._adv_seg.setCurrent(cur_adv, emit=False)
            self._sync_outline()
            self._sync_text_align()
            self._sync_bevel_dynamic()
        finally:
            self._syncing = False

    def on_selection(self, sel):
        if self.state.kind != "solid":
            return
        if sel and sel.get("kind") == "part":
            pid = sel.get("id", "")
            if pid == "S:backing" or pid.endswith(":conn"):
                self._switch_to("backing")
            else:
                self._switch_to("color")
        elif sel and sel.get("kind") == "letter":
            self._switch_to("text")


class ClassplateParamsPanel(_BasePanel):
    """班级班牌（侧向贴墙）参数面板。"""

    def __init__(self, state, parent=None):
        super().__init__(state, parent)
        self._build_cards()
        state.modelReady.connect(self.sync)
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
        p = st.params
        # ---------- 文字内容 ----------
        card = self.add_card("text", "班牌文字", "letters")
        self.f_class = QLineEdit(card); self.f_school = QLineEdit(card); self.f_motto = QLineEdit(card)
        for e in (self.f_class, self.f_school, self.f_motto):
            e.setMinimumWidth(190)
            e.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.f_class.setPlaceholderText("例如：高二（3）班")
        self.f_school.setPlaceholderText("例如：实验中学")
        self.f_motto.setPlaceholderText("例如：团结 · 勤奋 · 求实 · 创新")
        self.f_class.editingFinished.connect(lambda: self._on_line("class_text", self.f_class))
        self.f_school.editingFinished.connect(lambda: self._on_line("school_text", self.f_school))
        self.f_motto.editingFinished.connect(lambda: self._on_line("motto_text", self.f_motto))
        self.f_class.returnPressed.connect(self.f_class.editingFinished.emit)
        self.f_school.returnPressed.connect(self.f_school.editingFinished.emit)
        self.f_motto.returnPressed.connect(self.f_motto.editingFinished.emit)
        card.add_widget(make_field_row("班级名称", self.f_class, "主标题，居中显示", parent=card))
        card.add_widget(make_field_row("学校名称", self.f_school, "顶部小字", parent=card))
        card.add_widget(make_field_row("班训 / 格言", self.f_motto, "底部小字", parent=card))
        self.font_combo = FluentComboBox([], card)
        card.add_widget(make_field_row("字体", self.font_combo, parent=card))
        self.font_combo.currentIndexChanged.connect(self._on_font_changed)
        self.bind_slider(card, "class_text_height", "班级文字高度", 12, 60, 0.5, 1, "mm")
        self.bind_slider(card, "school_text_height", "学校文字高度", 8, 30, 0.5, 1, "mm")
        self.bind_slider(card, "motto_text_height", "班训文字高度", 6, 20, 0.5, 1, "mm")
        self.bind_slider(card, "letter_spacing", "字间距", 0, 8, 0.5, 1, "mm")

        # ---------- 版面尺寸 ----------
        card = self.add_card("size", "版面尺寸", "box")
        self.bind_slider(card, "board_w", "板面长度（离墙方向）", 120, 320, 1, 0, "mm")
        self.bind_slider(card, "board_h", "板面高度", 70, 200, 1, 0, "mm")
        self.bind_slider(card, "board_thickness", "板面厚度", 2, 14, 0.5, 1, "mm")
        self.bind_slider(card, "corner_radius", "圆角半径", 0, 40, 1, 0, "mm")
        self.bind_slider(card, "relief", "凸起浮雕高度", 0.4, 4.0, 0.1, 1, "mm", "文字与边框高出板面的高度")

        # ---------- 边框与装饰 ----------
        card = self.add_card("deco", "边框与双面浮雕", "face")
        self.bind_toggle(card, "border_enabled", "启用凸起边框")
        self.bind_slider(card, "border_width", "边框宽度", 1, 14, 0.5, 1, "mm")
        self.bind_slider(card, "border_height", "边框高度", 0.4, 4.0, 0.1, 1, "mm")
        self.bind_slider(card, "border_inset", "边框内缩", 0, 20, 0.5, 1, "mm")
        self.bind_toggle(card, "double_sided", "双面浮雕", "班牌垂直墙面悬挂，两侧均生成可读的凸起文字与边框")
        self.bind_toggle(card, "deco_stars", "班级名称两侧装饰星标")

        # ---------- 贴墙安装 ----------
        card = self.add_card("wall", "贴墙安装与连接臂", "hole")
        self.bind_toggle(card, "wall_plate_enabled", "启用贴墙安装板", "贴墙板背面平整可粘贴双面胶/免钉胶，并带真实沉头安装孔")
        self.bind_slider(card, "wall_w", "贴墙板宽度", 30, 140, 1, 0, "mm")
        self.bind_slider(card, "wall_h", "贴墙板高度", 60, 240, 1, 0, "mm")
        self.bind_slider(card, "wall_thickness", "贴墙板厚度", 3, 20, 0.5, 1, "mm")
        self.bind_slider(card, "arm_len", "连接臂长度", 0, 80, 1, 0, "mm", "班牌板面到墙面的距离")
        self.bind_slider(card, "arm_w", "连接臂宽度", 10, 60, 1, 0, "mm")
        self.bind_slider(card, "arm_h", "连接臂高度", 4, 30, 0.5, 1, "mm")
        seg_arm = SegmentControl([("1", "单臂"), ("2", "双臂")], str(int(st.params.get("arm_count", 2))), card)
        seg_arm.changed.connect(lambda k: (not self._syncing) and st.set_param("arm_count", int(k), "切换连接臂数量", debounce=20))
        self._controls["arm_count"] = seg_arm
        card.add_widget(seg_arm)
        seg_hole = SegmentControl([("2", "2 孔"), ("4", "4 孔")], str(int(st.params.get("mount_holes", 4))), card)
        seg_hole.changed.connect(lambda k: (not self._syncing) and st.set_param("mount_holes", int(k), "切换安装孔数量", debounce=20))
        self._controls["mount_holes"] = seg_hole
        card.add_widget(seg_hole)
        self.bind_slider(card, "hole_d", "安装孔径", 2.0, 8.0, 0.1, 1, "mm")
        self.bind_slider(card, "hole_cb", "沉头直径", 4.0, 14.0, 0.2, 1, "mm")
        self.bind_slider(card, "hole_cb_depth", "沉头深度", 0.5, 6.0, 0.1, 1, "mm")

        # ---------- 颜色材料 ----------
        card = self.add_card("color", "颜色材料", "palette")
        self.bind_color(card, "board_color", "板面颜色")
        self.bind_color(card, "border_color", "边框 / 星标颜色")
        self.bind_color(card, "text_color", "班级文字颜色")
        self.bind_color(card, "sub_color", "学校 / 班训文字颜色")
        self.bind_color(card, "wall_color", "贴墙板颜色")
        self.bind_color(card, "arm_color", "连接臂颜色")

        # ---------- 打印参数 ----------
        card = self.add_card("print", "打印参数", "printer")
        self.printer_combo = FluentComboBox([], card)
        card.add_widget(make_field_row("打印机", self.printer_combo, parent=card))
        self.printer_combo.currentIndexChanged.connect(self._on_printer_changed)
        self.print_info = QLabel("", card); self.print_info.setWordWrap(True); self.print_info.setFont(th.font(11))
        self.print_info.setStyleSheet(f"color: {th.theme().text_dim}; background: transparent;")
        card.add_widget(self.print_info)
        seg_l = SegmentControl([("assembly", "整体装配布局"), ("flat", "平铺打印布局")], st.params.get("export_layout", "assembly"), card)
        seg_l.changed.connect(lambda k: (not self._syncing) and st.set_param("export_layout", k, "切换导出布局", rebuild=False))
        self._controls["export_layout"] = seg_l
        card.add_widget(seg_l)
        self.issue_lbl = QLabel("", card); self.issue_lbl.setWordWrap(True); self.issue_lbl.setFont(th.font(11))
        card.add_widget(self.issue_lbl)
        b_exp = FluentButton("打开导出对话框…", "ghost", "export", card, height=32)
        b_exp.clicked.connect(self.exportRequested.emit)
        card.add_widget(b_exp)

    def _reload_fonts(self):
        fonts = list_fonts(include_local=True)
        self._fonts = fonts
        self.font_combo.blockSignals(True)
        self.font_combo.clear()
        for f in fonts:
            cat = f.get("category", "")
            self.font_combo.addItem((f"[{cat}] " if cat else "") + f["name"])
        cur = self.state.params.get("font_id", "")
        self.font_combo.setCurrentIndex(next((i for i, f in enumerate(fonts) if f["id"] == cur), 0))
        self.font_combo.blockSignals(False)

    def _on_font_changed(self, idx: int):
        if self._syncing or idx < 0 or idx >= len(getattr(self, "_fonts", [])):
            return
        self.state.set_param("font_id", self._fonts[idx]["id"], "切换班牌字体", debounce=40)

    def _on_line(self, key: str, edit: QLineEdit):
        if self._syncing:
            return
        txt = edit.text().strip()
        if self.state.params.get(key) != txt:
            self.state.set_param(key, txt, "修改班牌文字", debounce=260)
            if key == "class_text" and txt:
                self.state.doc["name"] = txt
                self.state.documentChanged.emit()

    def _reload_printers(self):
        if not hasattr(self, "printer_combo"):
            return
        printers = self.state.printers
        self.printer_combo.blockSignals(True)
        self.printer_combo.clear()
        for p in printers:
            self.printer_combo.addItem(p.get("name", ""))
        cur = self.state.params.get("printer_id", "bambu_a1")
        self.printer_combo.setCurrentIndex(next((i for i, p in enumerate(printers) if p.get("id") == cur), 0))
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
        if self.state.kind != "classplate":
            return
        res = self.state.result
        issues = res.issues if res else []
        errs = [i for i in issues if i.level == "error"]
        warns = [i for i in issues if i.level == "warning"]
        if not errs and not warns:
            self.issue_lbl.setText("几何校验通过：班牌各零件水密，未发现错误或警告。")
            self.issue_lbl.setStyleSheet(f"color: {th.theme().success}; background: transparent;")
        else:
            self.issue_lbl.setText("\n".join([f"{'✕' if i.level == 'error' else '⚠'} {i.message}" for i in (errs + warns)[:3]]))
            self.issue_lbl.setStyleSheet(f"color: {th.theme().error if errs else th.theme().warning}; background: transparent;")

    def sync(self, *args):
        if self.state.kind != "classplate":
            return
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
                elif isinstance(ctrl, SegmentControl):
                    ctrl.setCurrent(str(val), emit=False)
                elif isinstance(ctrl, ColorPickerButton):
                    if isinstance(val, str):
                        ctrl.set_color(val)
                elif isinstance(ctrl, QLineEdit):
                    if ctrl.text() != str(val):
                        ctrl.blockSignals(True); ctrl.setText(str(val)); ctrl.blockSignals(False)
            p = self.state.params
            for key, ed in (("class_text", getattr(self, "f_class", None)), ("school_text", getattr(self, "f_school", None)),
                            ("motto_text", getattr(self, "f_motto", None))):
                if ed is not None and ed.text() != str(p.get(key, "")):
                    ed.blockSignals(True); ed.setText(str(p.get(key, ""))); ed.blockSignals(False)
                    ed.setCursorPosition(0)
            fonts = getattr(self, "_fonts", [])
            cur = p.get("font_id", "")
            idx = next((i for i, f in enumerate(fonts) if f["id"] == cur), -1)
            if idx >= 0 and self.font_combo.currentIndex() != idx:
                self.font_combo.blockSignals(True); self.font_combo.setCurrentIndex(idx); self.font_combo.blockSignals(False)
        finally:
            self._syncing = False

    def on_selection(self, sel):
        if self.state.kind != "classplate":
            return
        if sel and sel.get("kind") == "part":
            pid = sel.get("id", "")
            if pid in ("S:wall", "S:arm1", "S:arm2"):
                self._switch_to("wall")
            elif pid in ("S:text_main", "S:text_main_back", "S:text_sub", "S:text_sub_back"):
                self._switch_to("text")
            elif pid in ("S:border", "S:border_back", "S:deco", "S:deco_back"):
                self._switch_to("deco")
            else:
                self._switch_to("size")

    def _on_theme(self):
        self._sync_theme()
        self._reload_fonts()
        self._reload_printers()


class BoxParamsPanel(_BasePanel):
    """名片座（单格 / 两格 / 三格斜插式名片架）参数面板：格数与尺寸、前面文字与图案、凹凸方式、颜色、打印参数。"""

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
        state.themeChanged.connect(self._on_theme)
        self.sync()
        self._refresh_issues()
        self._on_theme()

    def _on_theme(self):
        self._sync_theme()
        self._reload_printers()

    def _edit_qss(self):
        t = th.theme()
        bg = th.rgba("#FFFFFF", 0.065 if t.dark else 0.78)
        bd = th.rgba("#FFFFFF", 0.15 if t.dark else 0.35)
        return (f"QPlainTextEdit {{ background: {bg}; color: {t.text}; border: 1px solid {bd}; border-radius: 12px; "
                f"padding: 7px 9px; font-size: 13px; selection-background-color: {t.accent}; }} "
                f"QPlainTextEdit:focus {{ border: 1px solid {t.accent}; }}")

    def _hint(self, lbl):
        lbl.setStyleSheet(f"color: {th.theme().text_mute}; background: transparent;")

    def _build_cards(self):
        st = self.state
        p0 = st.params
        # ---------- 格数与尺寸 ----------
        card = self.add_card("size", "格数与尺寸", "box")
        seg_slots = SegmentControl([("1", "单格"), ("2", "两格"), ("3", "三格")], str(int(p0.get("slots", 1))), card)
        seg_slots.setFixedHeight(34)
        seg_slots.changed.connect(lambda k: (not self._syncing) and self.state.set_box_slots(int(k)))
        self._controls["slots"] = seg_slots
        card.add_widget(seg_slots)
        tip_s = QLabel("单格 = 一排名片；两格 / 三格 = 阶梯式多排（后排更高），切换格数会自动套用推荐深度与背高，仍可手动微调。", card)
        tip_s.setWordWrap(True); tip_s.setFont(th.font(11)); self._hint(tip_s)
        card.add_widget(tip_s)
        self.bind_slider(card, "width", "名片座宽度", 70, 160, 1, 0, "mm", "标准名片宽 90 mm，建议 ≥ 97 mm（两侧壁 + 净宽）")
        self.bind_slider(card, "row_depth", "每格深度", 18, 45, 1, 0, "mm", "每一排格子的前后深度；总深度 = 格数 × 每格深度")
        self.bind_slider(card, "front_height", "前面板高度", 12, 45, 1, 0, "mm", "正面竖直挡板高度，前面文字就印在这块面板上")
        self.bind_slider(card, "back_height", "最高背板高度", 20, 75, 1, 0, "mm", "最后一排背部最高点高度")
        self.bind_slider(card, "step_height", "每格台阶升高", 4, 25, 1, 0, "mm", "后排托底比前排抬高多少（两格 / 三格生效）")
        self.bind_slider(card, "lip_height", "每格前挡边高度", 3, 14, 0.5, 1, "mm", "后排格子前缘挡边高出托底的高度，防止名片前滑")
        self.bind_slider(card, "lean_angle", "斜靠角度", 55, 80, 1, 0, "°", "名片向后斜靠的角度（与水平面夹角），越大越直立")
        self.bind_slider(card, "wall", "壁厚", 2.0, 6.0, 0.2, 1, "mm")
        self.bind_slider(card, "base_thickness", "底板厚度", 1.5, 6.0, 0.2, 1, "mm")
        self.bind_slider(card, "corner_radius", "底板圆角", 0, 15, 0.5, 1, "mm")
        self.size_info = QLabel("", card); self.size_info.setWordWrap(True); self.size_info.setFont(th.font(11))
        self.size_info.setStyleSheet(f"color: {th.theme().text_dim}; background: transparent;")
        card.add_widget(self.size_info)

        # ---------- 前面文字与图案 ----------
        card = self.add_card("text", "前面文字与图案", "letters")
        ed = QPlainTextEdit(card); ed.setFixedHeight(56); ed.setPlaceholderText("输入名片座正前面的文字，例如：名片 / 欢迎取阅 / 公司名称")
        ed.setFont(th.font(13)); ed.setPlainText(p0.get("text", "")); ed.setStyleSheet(self._edit_qss())
        ed.textChanged.connect(self._on_text_changed)
        self._controls["text"] = ed
        card.add_widget(ed)
        self.font_combo = FluentComboBox([], card)
        card.add_widget(make_field_row("字体", self.font_combo, parent=card))
        self.font_combo.currentIndexChanged.connect(self._on_font_changed)
        self._reload_fonts()
        self.bind_slider(card, "text_height", "文字高度", 3, 30, 0.5, 1, "mm", "前面文字高度（受前面板高度限制，过大时自动缩小）")
        self.bind_slider(card, "letter_spacing", "字间距", 0, 12, 0.5, 1, "mm")
        self.bind_slider(card, "relief", "浮雕高度 / 嵌入深度", 0.4, 3.0, 0.1, 1, "mm", "凸出模式下为高出前面板的高度；镶嵌 / 凹刻模式下为嵌入挖槽深度")
        self.bind_combo(card, "icon", "左侧图标", [(k, v) for k, v in ICONS.items()])
        self.bind_combo(card, "icon2", "右侧图标", [(k, v) for k, v in ICONS.items()])
        self.bind_slider(card, "icon_size", "图标大小", 3, 22, 0.5, 1, "mm")
        self.bind_toggle(card, "border_enabled", "前面加边框", "在前面板外圈生成一圈边框（随浮雕方式凸出 / 镶嵌 / 凹刻）")
        self.bind_slider(card, "border_width", "边框宽度", 0.5, 6.0, 0.2, 1, "mm")
        self.bind_slider(card, "border_inset", "边框内缩", 1, 12, 0.5, 1, "mm")
        tip_t = QLabel("前面板按一行居中排布：左侧图标 → 文字 → 右侧图标；文字过宽 / 过高时自动缩小并提示。", card)
        tip_t.setWordWrap(True); tip_t.setFont(th.font(11)); self._hint(tip_t)
        card.add_widget(tip_t)

        # ---------- 凹凸方式（凸出 / 凹刻 / 镶嵌平色） ----------
        card = self.add_card("relief", "前面凹凸方式（凸出 / 凹刻 / 镶嵌平色）", "spark")
        seg_rm = SegmentControl([("raised", "凸出浮雕"), ("inlay", "镶嵌平齐"), ("engraved", "凹刻内嵌")],
                                p0.get("relief_mode", "raised"), card)
        seg_rm.changed.connect(lambda k: (not self._syncing) and st.set_param("relief_mode", k, "切换浮雕方式", debounce=20))
        self._controls["relief_mode"] = seg_rm
        seg_rm.setFixedHeight(34)
        card.add_widget(seg_rm)
        tip_r = QLabel("• 凸出浮雕：文字 / 边框 / 图标高出前面板，可直接摸到凹凸。\n"
                       "• 镶嵌平齐：彩色零件嵌入前面板并与前面齐平（平的、颜色不同）——真实的二维布尔挖槽 + 独立色块，适合多色打印撞色效果。\n"
                       "• 凹刻内嵌：彩色零件嵌入并略低于前面板表面（约 0.4 mm），形成内凹描边质感。",
                       card)
        tip_r.setWordWrap(True); tip_r.setFont(th.font(11)); self._hint(tip_r)
        card.add_widget(tip_r)

        # ---------- 颜色材料 ----------
        card = self.add_card("color", "颜色材料", "palette")
        self.bind_color(card, "body_color", "名片座主体颜色", "底板 / 前面板 / 侧板 / 斜靠格整体颜色（实时更新预览）")
        self.bind_color(card, "border_color", "边框颜色", "前面边框颜色（镶嵌 / 凹刻模式下为独立撞色块）")
        self.bind_color(card, "text_color", "文字颜色", "前面文字颜色（镶嵌 / 凹刻模式下为独立撞色块）")
        self.bind_color(card, "icon_color", "图标颜色", "装饰图标颜色")
        tip_c = QLabel("提示：镶嵌平齐 / 凹刻模式下，把文字设为与主体反差大的颜色即可得到“平的颜色不一样”的撞色效果；对象树点击色块可为单个零件另设颜色。", card)
        tip_c.setWordWrap(True); tip_c.setFont(th.font(11)); self._hint(tip_c)
        card.add_widget(tip_c)

        # ---------- 打印参数 ----------
        card = self.add_card("print", "打印参数", "printer")
        self.printer_combo = FluentComboBox([], card)
        card.add_widget(make_field_row("打印机", self.printer_combo, parent=card))
        self.printer_combo.currentIndexChanged.connect(self._on_printer_changed)
        self.print_info = QLabel("", card); self.print_info.setWordWrap(True); self.print_info.setFont(th.font(11))
        self.print_info.setStyleSheet(f"color: {th.theme().text_dim}; background: transparent;")
        card.add_widget(self.print_info)
        seg_l = SegmentControl([("assembly", "整体装配布局"), ("flat", "平铺打印布局")], p0.get("export_layout", "assembly"), card)
        seg_l.changed.connect(lambda k: (not self._syncing) and st.set_param("export_layout", k, "切换导出布局", rebuild=False))
        self._controls["export_layout"] = seg_l
        card.add_widget(seg_l)
        self.issue_lbl = QLabel("", card); self.issue_lbl.setWordWrap(True); self.issue_lbl.setFont(th.font(11))
        card.add_widget(self.issue_lbl)
        b_exp = FluentButton("打开导出对话框…", "ghost", "export", card, height=32)
        b_exp.clicked.connect(self.exportRequested.emit)
        card.add_widget(b_exp)

    # ------------------------------------------------------------------
    def _reload_fonts(self):
        fonts = list_fonts(include_local=True)
        self._fonts = fonts
        self.font_combo.blockSignals(True)
        self.font_combo.clear()
        for f in fonts:
            cat = f.get("category", "")
            self.font_combo.addItem((f"[{cat}] " if cat else "") + f["name"])
        cur = self.state.params.get("font_id", "")
        idx = next((i for i, f in enumerate(fonts) if f["id"] == cur), 0)
        self.font_combo.setCurrentIndex(idx)
        self.font_combo.blockSignals(False)

    def _on_font_changed(self, idx: int):
        if self._syncing or idx < 0 or idx >= len(self._fonts):
            return
        self.state.set_param("font_id", self._fonts[idx]["id"], "切换字体", debounce=40)

    def _on_text_changed(self):
        if self._syncing:
            return
        self.state.set_param("text", self._controls["text"].toPlainText(), "修改文字", debounce=480)

    def _reload_printers(self):
        if not hasattr(self, "printer_combo"):
            return
        printers = self.state.printers
        self.printer_combo.blockSignals(True)
        self.printer_combo.clear()
        for p in printers:
            self.printer_combo.addItem(p.get("name", ""))
        cur = self.state.params.get("printer_id", "bambu_a1")
        self.printer_combo.setCurrentIndex(next((i for i, p in enumerate(printers) if p.get("id") == cur), 0))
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
        if self.state.kind != "box":
            return
        res = self.state.result
        issues = res.issues if res else []
        errs = [i for i in issues if i.level == "error"]
        warns = [i for i in issues if i.level == "warning"]
        if not errs and not warns:
            self.issue_lbl.setText("几何校验通过：名片座网格水密，未发现错误或警告。")
            self.issue_lbl.setStyleSheet(f"color: {th.theme().success}; background: transparent;")
        else:
            self.issue_lbl.setText("\n".join([f"{'✕' if i.level == 'error' else '⚠'} {i.message}" for i in (errs + warns)[:3]]))
            self.issue_lbl.setStyleSheet(f"color: {th.theme().error if errs else th.theme().warning}; background: transparent;")

    def _on_param_changed(self, path: str):
        if self.state.kind == "box" and path in ("slots", "width", "row_depth", "back_height", "front_height", "wall", "step_height"):
            self._update_size_info()

    def _update_size_info(self):
        p = self.state.params
        if self.state.kind != "box":
            return
        W = float(p.get("width", 98)); rd = float(p.get("row_depth", 36)); slots = int(p.get("slots", 1))
        wall = float(p.get("wall", 3.0)); Hb = float(p.get("back_height", 32))
        inner_w = W - 2 * wall
        D = slots * rd
        fits = inner_w >= 91.0
        line = f"{'单格两格三格'[2 * (slots - 1):2 * slots]} · 格内净宽 {inner_w:.1f} mm · 总深 {D:.1f} mm · 最高 {Hb:.1f} mm"
        line += " · 可放标准名片（90×54 mm）" if fits else " · 净宽不足 91 mm，放不下标准名片"
        res = self.state.result
        if res is not None and res.stats.get("row_slots"):
            line += " · 每格容卡 " + " / ".join(f"{v:.1f}" for v in res.stats["row_slots"]) + " mm"
        self.size_info.setText(line)

    def sync(self, *args):
        if self.state.kind != "box":
            return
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
                            cb.setCurrentIndex(i)
                            break
                    cb.blockSignals(False)
                elif isinstance(ctrl, SegmentControl):
                    ctrl.setCurrent(str(val), emit=False)
                elif isinstance(ctrl, ColorPickerButton):
                    if isinstance(val, str):
                        ctrl.set_color(val)
                elif isinstance(ctrl, QPlainTextEdit):
                    if ctrl.toPlainText() != str(val):
                        ctrl.blockSignals(True); ctrl.setPlainText(str(val)); ctrl.blockSignals(False)
            fonts = getattr(self, "_fonts", [])
            cur = self.state.params.get("font_id", "")
            idx = next((i for i, f in enumerate(fonts) if f["id"] == cur), -1)
            if idx >= 0 and self.font_combo.currentIndex() != idx:
                self.font_combo.blockSignals(True); self.font_combo.setCurrentIndex(idx); self.font_combo.blockSignals(False)
            self._update_size_info()
        finally:
            self._syncing = False

    def on_selection(self, sel):
        if self.state.kind != "box":
            return
        if sel and sel.get("kind") == "part":
            pid = sel.get("id", "")
            if pid in ("B:text", "B:icon", "B:icon2", "B:border"):
                self._switch_to("relief")
            else:
                self._switch_to("size")
        elif sel and sel.get("kind") == "letter":
            self._switch_to("size")
