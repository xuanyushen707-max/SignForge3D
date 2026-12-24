"""发光字建模工作区：对象树 + 3D 视口 + 参数面板。"""
from __future__ import annotations

import math

from PySide6.QtCore import Qt, QEvent, QPoint, QTimer
from PySide6.QtGui import QPainter, QColor, QPen
from PySide6.QtWidgets import QWidget, QHBoxLayout, QVBoxLayout, QSplitter, QLabel, QSizePolicy

from .. import theme as th
from .. import icons
from .. import glass
from ..widgets import show_toast
from ..object_tree import ObjectTreePanel
from ..param_panels import LetterParamsPanel
from ..viewport import Viewport


class EmptyHint(QWidget):
    """3D 视口空状态提示（叠在视口上方）。"""

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._title = "开始创建发光字"
        self._sub = "在右侧输入文字并调整结构参数，模型会自动生成；\n也可以点击顶部“生成模型”。"
        self.hide()

    def set_text(self, title: str, sub: str):
        self._title = title
        self._sub = sub
        self.update()

    def paintEvent(self, e):
        t = th.theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = self.width(), self.height()
        cx, cy = w / 2, h / 2 - 10
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(t.c("overlay", 0.86))
        p.setPen(QPen(t.c("border", 0.9), 1.0))
        p.drawRoundedRect(int(cx - 190), int(cy - 72), 380, 150, 14, 14)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(t.c("accent", 0.14))
        p.drawEllipse(int(cx - 22), int(cy - 58), 44, 44)
        pm = icons.pixmap("spark", t.accent, 24)
        p.drawPixmap(int(cx - 12), int(cy - 48), pm)
        p.setPen(t.c("text"))
        p.setFont(th.font(15, 600))
        p.drawText(int(cx - 170), int(cy + 2), 340, 26, int(Qt.AlignmentFlag.AlignCenter), self._title)
        p.setPen(t.c("text_dim"))
        p.setFont(th.font(12))
        p.drawText(int(cx - 172), int(cy + 30), 344, 44, int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop), self._sub)
        p.end()


class _ModelingBase(QWidget):
    """建模页通用逻辑（供发光字建模与警示牌制作复用）。"""

    def __init__(self, state, parent=None):
        super().__init__(parent)
        self.state = state
        self._pick_mode: str | None = None
        self._fit_pending = True
        self._last_doc = None
        self._last_bounds = None
        self.viewport: Viewport | None = None
        state.modelStarted.connect(self._on_model_started)
        state.modelProgress.connect(self._on_model_progress)
        state.modelReady.connect(self._on_model_ready)
        state.modelFailed.connect(self._on_model_failed)
        state.visibilityChanged.connect(self._on_visibility)
        state.selectionChanged.connect(self._on_selection_changed)
        state.documentChanged.connect(self._on_document_changed)
        state.paramsChanged.connect(self._on_params_changed)
        state.themeChanged.connect(self._on_theme_changed)

    def _attach_viewport(self, vp: Viewport):
        self.viewport = vp
        vp.partClicked.connect(self._on_part_clicked)
        vp.itemClicked.connect(self._on_item_clicked)
        vp.pointPicked.connect(self._on_point_picked)
        vp.surfacePicked.connect(self._on_surface_picked)
        vp.itemDragFinished.connect(self._on_item_drag_finished)
        vp.pickModeCancelled.connect(lambda: self._set_pick_mode(None))
        vp.explodeChanged.connect(self._on_explode_changed)

    # ---- 状态回调
    def _on_document_changed(self):
        if self.state.doc is not self._last_doc:
            self._last_doc = self.state.doc
            self._fit_pending = True
            self._last_bounds = None
            self._set_pick_mode(None)
        self._refresh_empty()

    def _on_model_started(self, msg: str):
        if self.viewport:
            self.viewport.set_busy(True, msg or "正在计算几何…")

    def _on_model_progress(self, p: float, msg: str):
        if self.viewport:
            self.viewport.set_busy(True, msg)

    def _on_model_failed(self, msg: str):
        if self.viewport:
            self.viewport.set_busy(False)
        show_toast(self.window(), f"几何计算失败：{msg}", "error", 4200)

    def _on_model_ready(self, result, params):
        vp = self.viewport
        if vp is None:
            return
        st = self.state
        vp.set_printer(st.printer())
        vp.set_result(result, params)
        vp.set_visibility(st.hidden, st.locked)
        self._sync_selection_to_viewport(st.selection)
        res = st.result
        if res is not None and res.bounds[3] > res.bounds[0]:
            p = st.printer()
            sm = float(p.get("margin", 0) or 0)
            ax, ay = p.get("x", 256) - 2 * sm, p.get("y", 256) - 2 * sm
            out = res.size[0] > ax + 0.01 or res.size[1] > ay + 0.01
            vp.set_bed_out(out)
        b_new = tuple(res.bounds) if (res is not None and res.bounds[3] > res.bounds[0]) else None
        if self._fit_pending:
            self._fit_pending = False
            vp.fit_view(animate=False)
        elif b_new is not None and self._last_bounds is not None:
            # 文字 / 图纸 / 尺寸变化较大时自动重新居中并适配视图，避免模型偏左或被裁切
            b0 = self._last_bounds
            s0 = (b0[3] - b0[0], b0[4] - b0[1], b0[5] - b0[2])
            s1 = (b_new[3] - b_new[0], b_new[4] - b_new[1], b_new[5] - b_new[2])
            d0 = math.sqrt(sum(v * v for v in s0)) or 1.0
            d1 = math.sqrt(sum(v * v for v in s1))
            c0 = ((b0[0] + b0[3]) / 2.0, (b0[1] + b0[4]) / 2.0, (b0[2] + b0[5]) / 2.0)
            c1 = ((b_new[0] + b_new[3]) / 2.0, (b_new[1] + b_new[4]) / 2.0, (b_new[2] + b_new[5]) / 2.0)
            cd = math.dist(c0, c1)
            ratio = max(d1 / d0, d0 / max(d1, 1e-6))
            if ratio > 1.12 or cd > 0.06 * max(d0, d1):
                vp.fit_view(animate=False)
        self._last_bounds = b_new
        vp.set_busy(False)
        self._refresh_empty()

    def _on_visibility(self):
        if self.viewport:
            self.viewport.set_visibility(self.state.hidden, self.state.locked)
            self._sync_selection_to_viewport(self.state.selection)

    def _on_params_changed(self, path: str):
        if self.viewport is None:
            return
        if path == "translucent_preview":
            self.viewport.set_result(self.state.result, self.state.params)
            self.viewport.set_visibility(self.state.hidden, self.state.locked)
            self._sync_selection_to_viewport(self.state.selection)
        elif path == "printer_id":
            self.viewport.set_printer(self.state.printer())

    def _on_theme_changed(self):
        if self.viewport:
            self.viewport.set_theme_refresh()

    def _on_explode_changed(self, v: float):
        self.state.params["explode"] = float(v)

    def _on_selection_changed(self, sel):
        self._sync_selection_to_viewport(sel)

    def _sync_selection_to_viewport(self, sel):
        vp = self.viewport
        if vp is None:
            return
        if sel and sel.get("kind") == "part":
            vp.set_selected_part(sel.get("id"))
            vp.set_selected_item(None)
        elif sel and sel.get("kind") in ("led", "mount"):
            vp.set_selected_part(None)
            item = next((it for it in vp._items if it["type"] == sel.get("kind") and it["id"] == sel.get("id")), None)
            if item is not None:
                vp.set_selected_item(dict(item))
            else:
                vp.set_selected_item(None)
        else:
            vp.set_selected_part(None)
            vp.set_selected_item(None)
            if vp._isolate:
                vp.set_isolate(False)

    # ---- 视口交互
    def _on_part_clicked(self, pid):
        st = self.state
        if pid is None:
            st.select(None)
            return
        if pid in st.locked:
            show_toast(self.window(), "该部件已锁定，解锁后才能选择。", "warning")
            return
        st.select_part(pid)

    def _on_item_clicked(self, item: dict | None):
        if not item:
            return
        if item["type"] == "led":
            self.state.select_led(item["id"])
        elif item["type"] == "mount":
            self.state.select_mount(item["id"])

    def _set_pick_mode(self, mode: str | None):
        self._pick_mode = mode
        if self.viewport:
            self.viewport.set_pick_mode(mode)
        for panel_attr in ("panel", "sign_panel"):
            panel = getattr(self, panel_attr, None)
            if panel is not None and hasattr(panel, "set_pick_btn_state"):
                panel.set_pick_btn_state(mode)

    def _on_point_picked(self, x: float, y: float, z: float):
        raise NotImplementedError

    def _on_surface_picked(self, pid: str, x: float, y: float, z: float, nx: float, ny: float, nz: float):
        st = self.state
        mode = self._pick_mode
        res = st.result
        if res is None:
            return
        part = res.part(pid) if pid else None
        sinfo = getattr(res, "stand_info", None)
        standing = bool(sinfo and sinfo.get("enabled"))
        # 立牌立起时：本地 (x,y,z) -> 世界 (x, -z, y - ly_min + sh)
        # 逆变换：本地 x = X，本地 y = Z - sh + ly_min，本地 z = -Y；法线逆变换同理
        if standing:
            sh_ = float(sinfo.get("height", 0.0)); ly_min_ = float(sinfo.get("ly_min", 0.0))
            lx, ly, lz = x, z - sh_ + ly_min_, -y
            lnx, lny = nx, nz            # 本地 XY 平面内的法线分量
            large_face = abs(ny) > 0.5   # 正面/背面（法线沿世界 Y）
        else:
            lx, ly, lz = x, y, z
            lnx, lny = nx, ny
            large_face = abs(nz) > 0.5

        if mode == "mount":
            # 底面 / 顶面（立起后为正面/背面）：落点 XY 作为安装孔中心；侧壁：拒绝并提示
            if large_face:
                li = self._find_letter_at(lx, ly)
                if li is None:
                    show_toast(self.window(), "请在某个字的底面（背板）范围内点击放置安装孔。", "warning")
                    return
                mid = st.add_mount(li, lx, ly)
                self._set_pick_mode(None)
                if mid:
                    show_toast(self.window(), f"已在 字 {li + 1} 添加安装孔（{lx:.1f}, {ly:.1f}）", "success")
            else:
                show_toast(self.window(), "这是侧面：安装孔请点击底面/顶面；侧面开孔请使用“在模型表面点击开引线孔”。", "warning")
            return
        if mode == "side_hole":
            d = float(st.side_hole_editor.get("diameter", 5.0))
            if not large_face:
                if part is not None and part.kind != "base":
                    show_toast(self.window(), "请在底壳（侧壁）上点击开引线孔。", "warning")
                    return
                li = self._find_letter_at(lx, ly)
                if li is None:
                    show_toast(self.window(), "请在某个字的底壳侧壁上点击。", "warning")
                    return
                ln = (lnx * lnx + lny * lny) ** 0.5 or 1.0
                sid = st.add_side_hole(li, lx, ly, max(1.0, lz), lnx / ln, lny / ln)
                self._set_pick_mode(None)
                if sid:
                    show_toast(self.window(), f"已在 字 {li + 1} 侧壁开 Ø{d:g} mm 引线孔（三维布尔贯通侧壁）", "success")
            else:
                li = self._find_letter_at(lx, ly)
                if li is None:
                    show_toast(self.window(), "请在某个字的底面/顶面范围内点击添加走线孔。", "warning")
                    return
                mid = st.add_mount(li, lx, ly, mtype="wire", overrides={"diameter": d})
                self._set_pick_mode(None)
                if mid:
                    show_toast(self.window(), f"已在 字 {li + 1} 背板添加 Ø{d:g} mm 走线孔（{lx:.1f}, {ly:.1f}）", "success")
            return
        if mode == "led":
            if st.params.get("led", {}).get("mode") != "manual":
                return
            li = self._find_letter_at(lx, ly)
            if li is None:
                show_toast(self.window(), "请在某个字的字腔区域内点击放置 LED 灯条。", "warning")
                return
            lid = st.add_led(li, lx, ly)
            self._set_pick_mode(None)
            if lid:
                show_toast(self.window(), f"已在 字 {li + 1} 添加 LED 灯条（{lx:.1f}, {ly:.1f}），生成时自动添加单向倒钩卡扣", "success")
            return

    def _on_point_picked(self, x: float, y: float, z: float):
        st = self.state
        mode = self._pick_mode
        res = st.result
        if res is not None and getattr(res, "stand_info", None) and res.stand_info.get("enabled"):
            show_toast(self.window(), "立牌已立起：请直接点击模型可见表面（正面/底面/侧壁）进行拾取。", "warning")
            return
        if mode == "mount":
            li = self._find_letter_at(x, y)
            if li is None:
                show_toast(self.window(), "请在某个字的背板材料区域内点击放置孔位。", "warning")
                return
            mid = st.add_mount(li, x, y)
            self._set_pick_mode(None)
            if mid:
                show_toast(self.window(), f"已在 字 {li + 1} 添加孔位（{x:.1f}, {y:.1f}）", "success")
        elif mode == "led":
            if st.params.get("led", {}).get("mode") != "manual":
                return
            li = self._find_letter_at(x, y)
            if li is None:
                show_toast(self.window(), "请在某个字的字腔区域内点击放置 LED 灯条。", "warning")
                return
            lid = st.add_led(li, x, y)
            self._set_pick_mode(None)
            if lid:
                show_toast(self.window(), f"已在 字 {li + 1} 添加 LED 灯条（{x:.1f}, {y:.1f}）", "success")
        elif mode == "side_hole":
            show_toast(self.window(), "请旋转视角后点击底壳侧壁开引线孔（点击底面/顶面则添加背板走线孔）。", "warning")

    def _on_item_drag_finished(self, iid: str, x: float, y: float):
        st = self.state
        sel = st.selection
        if not sel:
            return
        if sel.get("kind") == "led":
            st.move_led(iid, x, y, rebuild=True)
        elif sel.get("kind") == "mount":
            st.move_mount(iid, x, y)

    def _refresh_empty(self):
        pass

    def _find_letter_at(self, x: float, y: float):
        """返回包含点 (x,y)（字形本地坐标）的字的索引（优先面积最小者）。"""
        res = self.state.result
        if res is None:
            return None
        from shapely.geometry import Point
        pt = Point(x, y)
        best = None
        best_area = 1e18
        for L in res.letters:
            g = L.get("geom")
            if g is None or g.is_empty:
                continue
            try:
                if g.buffer(0.01).contains(pt):
                    a = g.area
                    if a < best_area:
                        best_area = a
                        best = L["index"]
            except Exception:
                continue
        return best


class ModelingPage(_ModelingBase):
    def __init__(self, state, parent=None):
        super().__init__(state, parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.splitter.setHandleWidth(5)
        self.splitter.setChildrenCollapsible(False)
        self.tree = ObjectTreePanel(state, self.splitter)
        self.center = QWidget(self.splitter)
        cl = QVBoxLayout(self.center)
        cl.setContentsMargins(0, 0, 0, 0)
        self.vp_frame = glass.GlassFrame(self.center)
        fl = QVBoxLayout(self.vp_frame)
        fl.setContentsMargins(12, 12, 12, 12)
        fl.setSpacing(0)
        self.viewport = Viewport(self.vp_frame, show_controls=True)
        fl.addWidget(self.viewport)
        self.vp_frame.set_clip_target(self.viewport)
        cl.addWidget(self.vp_frame)
        self.empty_hint = EmptyHint(self.viewport)
        self.viewport.installEventFilter(self)
        self.panel = LetterParamsPanel(state, self.splitter)
        self.splitter.addWidget(self.tree)
        self.splitter.addWidget(self.center)
        self.splitter.addWidget(self.panel)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setStretchFactor(2, 0)
        self.splitter.setSizes([280, 850, 360])
        lay.addWidget(self.splitter)
        self._attach_viewport(self.viewport)
        self.tree.isolateRequested.connect(self._isolate_part)
        self.panel.pickModeRequested.connect(self._set_pick_mode)
        self.panel.exportRequested.connect(lambda: self.window().open_export_dialog())
        self.viewport.set_printer(state.printer())
        self._refresh_empty()

    def _isolate_part(self, pid: str):
        self.viewport.set_selected_part(pid)
        self.viewport.set_isolate(True)
        self.viewport._on_isolate_clicked() if not self.viewport.btn_isolate.isChecked() else None

    def eventFilter(self, obj, ev):
        if obj is self.viewport and ev.type() == QEvent.Type.Resize:
            self.empty_hint.setGeometry(0, 0, self.viewport.width(), self.viewport.height())
        return super().eventFilter(obj, ev)

    def _refresh_empty(self):
        res = self.state.result
        if self.state.kind != "letters":
            self.empty_hint.hide()
            return
        if res is None or not res.parts:
            self.empty_hint.setGeometry(0, 0, self.viewport.width(), self.viewport.height())
            if res is not None and res.errors:
                self.empty_hint.set_text("未能生成模型", res.errors[0].message + ("\n" + res.errors[0].hint if res.errors[0].hint else ""))
            else:
                self.empty_hint.set_text("开始创建发光字", "在右侧输入文字并调整结构参数，模型会自动生成；\n也可以点击顶部“生成模型”。")
            self.empty_hint.show()
            self.empty_hint.raise_()
        else:
            self.empty_hint.hide()
