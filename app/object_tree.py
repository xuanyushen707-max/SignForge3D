"""对象树面板：字 → 底壳 / 透光面板 / LED安装件 / LED实例 / 螺丝孔 / 磁铁槽 等。"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal, QRectF, QPoint, QSize, QTimer
from PySide6.QtGui import QPainter, QPen, QColor, QFontMetrics, QCursor
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QFrame, QScrollArea, QMenu,
                               QApplication, QSizePolicy)

from . import theme as th
from . import glass
from . import icons
from .widgets import IconButton, _ColorPopup, show_toast


class _TreeRow(QWidget):
    clicked = Signal(dict)
    eyeClicked = Signal(str)
    lockClicked = Signal(str)
    colorClicked = Signal(str, QPoint)
    menuRequested = Signal(dict, QPoint)

    def __init__(self, data: dict, parent=None):
        super().__init__(parent)
        self.data = data
        self._hover = False
        self._hover_zone = ""
        self.setFixedHeight(30)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor if data.get("selectable", True) else Qt.CursorShape.ArrowCursor)

    def _zones(self):
        """返回可交互热点矩形（局部坐标）。"""
        w = self.width()
        z = {}
        if self.data.get("can_lock"):
            z["lock"] = QRectF(w - 26, 4, 22, 22)
        if self.data.get("can_hide"):
            z["eye"] = QRectF(w - 48, 4, 22, 22)
        if self.data.get("can_color"):
            z["color"] = QRectF(w - 70, 4, 22, 22)
        return z

    def mouseMoveEvent(self, e):
        zone = ""
        p = e.position()
        for k, r in self._zones().items():
            if r.contains(p):
                zone = k
                break
        if zone != self._hover_zone:
            self._hover_zone = zone
            self.update()
        super().mouseMoveEvent(e)

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self._hover_zone = ""
        self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.RightButton:
            self.menuRequested.emit(self.data, self.mapToGlobal(e.position().toPoint()))
            return
        if e.button() != Qt.MouseButton.LeftButton:
            return
        p = e.position()
        for k, r in self._zones().items():
            if r.contains(p):
                if k == "eye":
                    self.eyeClicked.emit(self.data.get("part_id", ""))
                elif k == "lock":
                    self.lockClicked.emit(self.data.get("part_id", ""))
                elif k == "color":
                    self.colorClicked.emit(self.data["part_id"], self.mapToGlobal(QPoint(self.width() - 82, self.height())))
                return
        self.clicked.emit(self.data)

    def paintEvent(self, e):
        t = th.theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        d = self.data
        level = d.get("level", 0)
        w, h = self.width(), self.height()
        r = QRectF(2, 1, w - 4, h - 2)
        selected = d.get("selected", False)
        if selected:
            p.setPen(QPen(t.c("accent", 0.55), 1.0))
            p.setBrush(t.c("accent", 0.16 if t.dark else 0.12))
            p.drawRoundedRect(r, 7, 7)
            p.setBrush(t.c("accent"))
            p.drawRoundedRect(QRectF(3, 7, 3, h - 14), 1.5, 1.5)
        elif self._hover and d.get("hoverable", True):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(t.c("text", 0.055))
            p.drawRoundedRect(r, 7, 7)
        x = 10 + level * 12
        cy = h / 2.0
        # chevron（可展开行）
        if d.get("expandable"):
            pm = icons.pixmap("chevron-down" if d.get("expanded", True) else "chevron-right", t.text_mute, 12)
            p.drawPixmap(int(x - 2), int(cy - 6), pm)
        x += 15
        # 图标
        icon_col = t.text_dim
        if d.get("kind") == "letter":
            icon_col = t.text
        if d.get("kind") == "root":
            icon_col = t.accent
        pm = icons.pixmap(d.get("icon", "cube"), icon_col, 15, sw=1.6)
        p.drawPixmap(int(x), int(cy - 7.5), pm)
        x += 21
        # 颜色点
        if d.get("color"):
            p.setPen(QPen(t.c("border_strong"), 1.0))
            p.setBrush(QColor(d["color"]))
            p.drawRoundedRect(QRectF(x, cy - 5.5, 11, 11), 3, 3)
            x += 17
        # 标题
        right_reserve = 76 if (d.get("can_color") or d.get("can_hide") or d.get("can_lock")) else 10
        dim = d.get("dimmed", False)
        col = t.c("text_mute") if dim else (t.c("text") if level <= 2 else t.c("text_dim"))
        if selected:
            col = t.c("text")
        weight = 600 if level <= 1 else (500 if level == 2 else 400)
        font = th.font(12 if level >= 3 else 12, weight)
        p.setFont(font)
        p.setPen(col)
        fm = QFontMetrics(font)
        text_rect_w = w - x - right_reserve
        text = fm.elidedText(d.get("title", ""), Qt.TextElideMode.ElideRight, max(20, int(text_rect_w)))
        p.drawText(QRectF(x, 0, text_rect_w, h), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), text)
        # 徽标（字数/尺寸/数量）—— 右对齐在操作图标左侧
        badge = d.get("badge")
        if badge:
            p.setFont(th.font(10, 500))
            bfm = QFontMetrics(th.font(10, 500))
            bw = bfm.horizontalAdvance(badge)
            bx = w - right_reserve - bw - 4
            if bx > x + 36:
                p.setPen(t.c("text_mute"))
                p.drawText(QRectF(bx, 0, bw + 2, h), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), badge)
        # 右侧操作图标
        zones = self._zones()
        if "color" in zones:
            pm = icons.pixmap("palette", t.accent if self._hover_zone == "color" else t.text_mute, 15)
            p.drawPixmap(int(zones["color"].x() + 3), int(cy - 7.5), pm)
        if "eye" in zones:
            hidden = d.get("hidden", False)
            pm = icons.pixmap("eye-off" if hidden else "eye", t.warning if hidden else (t.accent if self._hover_zone == "eye" else t.text_mute), 15)
            p.drawPixmap(int(zones["eye"].x() + 3), int(cy - 7.5), pm)
        if "lock" in zones:
            locked = d.get("locked", False)
            pm = icons.pixmap("lock" if locked else "unlock", t.warning if locked else (t.accent if self._hover_zone == "lock" else t.text_mute), 15)
            p.drawPixmap(int(zones["lock"].x() + 3), int(cy - 7.5), pm)
        p.end()


class ObjectTreePanel(QWidget):
    """左侧对象树。数据由 AppState 驱动。"""
    isolateRequested = Signal(str)

    def __init__(self, state, parent=None):
        super().__init__(parent)
        self.state = state
        self.setObjectName("objectTree")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setMinimumWidth(222)
        self._collapsed: set[str] = set()
        self._popup = None
        self._rows: list[_TreeRow] = []
        self._build_ui()
        state.modelReady.connect(self.refresh)
        state.documentChanged.connect(self.refresh)
        state.visibilityChanged.connect(self.refresh)
        state.selectionChanged.connect(self._on_selection)
        state.themeChanged.connect(self.refresh)
        state.modelStarted.connect(lambda *_: None)
        self.refresh()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        # 头部
        header = QWidget(self)
        header.setFixedHeight(46)
        hl = QHBoxLayout(header)
        hl.setContentsMargins(14, 0, 8, 0)
        hl.setSpacing(6)
        ic = QLabel(header)
        ic.setPixmap(icons.pixmap("cube", th.theme().accent, 16))
        hl.addWidget(ic)
        title = QLabel("对象树", header)
        title.setFont(th.font(13, 600))
        title.setObjectName("treeTitle")
        hl.addWidget(title)
        self.count_lbl = QLabel("", header)
        self.count_lbl.setFont(th.font(11))
        self.count_lbl.setObjectName("treeCount")
        hl.addWidget(self.count_lbl)
        hl.addStretch(1)
        self.btn_show_all = IconButton("eye", "显示全部隐藏的对象", 28, 15, parent=header)
        self.btn_show_all.clicked.connect(self._show_all)
        hl.addWidget(self.btn_show_all)
        self.btn_collapse = IconButton("chevron-down", "折叠 / 展开全部字", 28, 15, parent=header)
        self.btn_collapse.clicked.connect(self._toggle_collapse_all)
        hl.addWidget(self.btn_collapse)
        root.addWidget(header)
        line = QFrame(self)
        line.setFixedHeight(1)
        line.setObjectName("treeLine")
        root.addWidget(line)
        # 滚动区
        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self.scroll.viewport().setAutoFillBackground(False)
        self.content = QWidget()
        self.content.setStyleSheet("background: transparent;")
        self.vbox = QVBoxLayout(self.content)
        self.vbox.setContentsMargins(6, 8, 6, 10)
        self.vbox.setSpacing(1)
        self.vbox.addStretch(1)
        self.scroll.setWidget(self.content)
        root.addWidget(self.scroll, 1)
        self.empty = QLabel("", self.scroll)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setWordWrap(True)
        self.empty.setFont(th.font(12))
        self.empty.hide()
        self._sync_theme()

    def _sync_theme(self):
        t = th.theme()
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.setStyleSheet(f"#objectTree {{ background: transparent; border: none; }}"
                           f"#treeTitle {{ color: {t.text}; background: transparent; }}"
                           f"#treeCount {{ color: {t.text_mute}; background: transparent; }}"
                           f"#treeLine {{ background: {th.rgba(t.border_strong, 0.6)}; }}")
        self.update()

    def paintEvent(self, e):
        t = th.theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        glass.paint_glass(p, QRectF(1.5, 1.5, self.width() - 3.0, self.height() - 3.0), 20.0, t, tone="panel")
        p.end()

    def _show_all(self):
        self.state.set_visible_ids(list(self.state.hidden), False)

    def _toggle_collapse_all(self):
        letters = [l for l in (self.state.result.letters if self.state.result else [])]
        if not letters:
            return
        keys = [f"letter:{l['index']}" for l in letters]
        if all(k in self._collapsed for k in keys):
            for k in keys:
                self._collapsed.discard(k)
        else:
            self._collapsed.update(keys)
            self._collapsed.add("letters")
        self.refresh()

    def _on_selection(self, sel):
        # 仅刷新行状态
        for r in self._rows:
            d = r.data
            if d.get("sel") is not None:
                d["selected"] = (sel is not None and d["sel"] == sel)
                r.update()

    def refresh(self, *args):
        t = th.theme()
        for r in self._rows:
            r.setParent(None)
            r.deleteLater()
        self._rows.clear()
        res = self.state.result
        # 清理尾部 stretch 外的旧项
        while self.vbox.count() > 1:
            item = self.vbox.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        rows = self._build_rows()
        for d in rows:
            row = _TreeRow(d, self.content)
            row.clicked.connect(self._on_row_clicked)
            row.eyeClicked.connect(self.state.toggle_hidden)
            row.lockClicked.connect(self.state.toggle_locked)
            row.colorClicked.connect(self._open_color_popup)
            row.menuRequested.connect(self._open_menu)
            self.vbox.insertWidget(self.vbox.count() - 1, row)
            self._rows.append(row)
        # 空状态
        if res is None:
            self.empty.setText("尚无模型\n\n在右侧设置文字与结构参数，\n点击顶部“生成模型”开始。")
            self.empty.setStyleSheet(f"color: {t.text_mute}; background: transparent; padding: 24px;")
            self.empty.show()
        elif not rows:
            self.empty.setText("请输入文字并生成模型")
            self.empty.setStyleSheet(f"color: {t.text_mute}; background: transparent; padding: 24px;")
            self.empty.show()
        else:
            self.empty.hide()
        self.empty.setGeometry(8, 60, max(100, self.width() - 16), 120)
        self.empty.raise_()
        self._update_count()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.empty.setGeometry(8, 70, max(100, self.width() - 16), 120)

    def _update_count(self):
        res = self.state.result
        if res is None:
            self.count_lbl.setText("")
            return
        n_parts = len([p for p in res.parts if p.printable])
        n_led = len(res.leds)
        n_m = len(res.mounts)
        self.count_lbl.setText(f"{len(res.letters)} 字 · {n_parts} 件" + (f" · {n_led} LED" if n_led else "") + (f" · {n_m} 孔" if n_m else ""))

    def _build_rows(self) -> list[dict]:
        st = self.state
        res = st.result
        rows: list[dict] = []
        params = st.params
        sel = st.selection
        doc = st.doc
        root_title = doc.get("name") or "未命名项目"
        kind_meta = {
            "letters": ("projects", "发光字建模"),
            "solid": ("letters", "立体字"),
            "sign": ("sign", "警示牌 / 车牌 / 钥匙牌"),
            "classplate": ("classplate", "班级班牌"),
            "box": ("box", "名片座"),
        }
        root_icon, root_badge = kind_meta.get(st.kind, ("projects", ""))
        rows.append({"key": "root", "level": 0, "title": root_title, "icon": root_icon,
                     "kind": "root", "expandable": False, "selectable": False, "hoverable": False,
                     "badge": root_badge, "part_id": None})
        if res is None:
            return rows
        if st.kind != "letters":
            group_title = {
                "sign": f"标牌 · {params.get('name', '')}",
                "solid": f"立体字 · {res.stats.get('mode', '')}",
                "classplate": f"班牌 · {params.get('class_text', params.get('name', ''))}",
                "box": f"名片座 · {'单格两格三格'[2 * (int(params.get('slots', 1)) - 1):2 * int(params.get('slots', 1))]} {params.get('width', 0):.0f}×{params.get('row_depth', 0) * int(params.get('slots', 1)):.0f}×{params.get('back_height', 0):.0f} mm",
            }.get(st.kind, params.get("name", ""))
            rows.append({"key": st.kind, "level": 1, "title": group_title, "icon": root_icon, "kind": "group",
                         "expandable": False, "selectable": False, "hoverable": False})
            for part in res.parts:
                pid = part.id
                if part.mesh is None or part.mesh.is_empty:
                    continue
                ic = part.meta.get("icon") or {"base": "box", "face": "face"}.get(part.kind, "cube")
                s_part = {"kind": "part", "id": pid, "letter": part.letter, "part_kind": part.kind}
                rows.append({"key": f"part:{pid}", "level": 2, "title": part.name, "icon": ic, "kind": "part",
                             "color": part.color, "part_id": pid, "sel": s_part, "selected": sel == s_part,
                             "hidden": pid in st.hidden, "locked": pid in st.locked,
                             "can_hide": True, "can_lock": True, "can_color": True,
                             "dimmed": not part.printable,
                             "badge": f"{part.mesh.tri_count} 面" if part.kind in ("base",) and st.kind != "classplate" else ""})
            for m in res.mounts:
                mid = m.get("id", "")
                lt = m.get("_letter", 0) or 0
                s2 = {"kind": "mount", "id": mid, "letter": lt}
                rows.append({"key": f"mount:{mid}", "level": 2, "title": m.get("_name", "孔位"), "icon": "hole", "kind": "mount",
                             "sel": s2, "selected": sel == s2, "badge": f"({m.get('x', 0):.0f}, {m.get('y', 0):.0f})"})
            return rows

        n_letters = len(res.letters)
        expanded_letters = "letters" not in self._collapsed
        rows.append({"key": "letters", "level": 1, "title": f"发光字 · {n_letters} 个字", "icon": "letters", "kind": "group",
                     "expandable": True, "expanded": expanded_letters, "selectable": False, "hoverable": True})
        if not expanded_letters:
            return rows
        pc = params.get("part_colors", {})
        for sp in res.parts:
            if sp.id == "G:stand" and sp.mesh is not None and not sp.mesh.is_empty:
                s_st = {"kind": "part", "id": sp.id, "letter": sp.letter, "part_kind": sp.kind}
                rows.append({"key": "part:G:stand", "level": 2, "title": "立牌底座", "icon": "bed", "kind": "part",
                             "color": sp.color, "part_id": sp.id, "sel": s_st, "selected": sel == s_st,
                             "hidden": sp.id in st.hidden, "locked": sp.id in st.locked,
                             "can_hide": True, "can_lock": True, "can_color": True})
        for li, L in enumerate(res.letters):
            lkey = f"letter:{li}"
            lexp = lkey not in self._collapsed
            s_letter = {"kind": "letter", "id": lkey, "letter": li}
            rows.append({"key": lkey, "level": 2, "title": f"字 {li + 1} · {L['char']}", "icon": "letters", "kind": "letter",
                         "expandable": True, "expanded": lexp, "badge": f"{L['w']:.0f} × {L['h']:.0f} mm"})
            if not lexp:
                continue
            letter_parts = [p for p in res.parts if p.letter == li]
            order = {"base": 0, "face": 1, "post": 2, "led_seat": 3, "led_ref": 4}
            letter_parts.sort(key=lambda p: (order.get(p.kind, 5), p.id))
            for part in letter_parts:
                if part.mesh is None or part.mesh.is_empty:
                    continue
                pid = part.id
                s_part = {"kind": "part", "id": pid, "letter": li, "part_kind": part.kind}
                icon = {"base": "box", "face": "face", "led_seat": "led", "led_ref": "spark", "post": "hole"}.get(part.kind, "cube")
                if part.kind == "base":
                    title = "底壳"
                elif part.kind == "face":
                    title = "透光面板"
                elif part.kind == "led_seat":
                    title = f"LED灯条卡扣 ×{len([l for l in res.leds if l['letter'] == li])}"
                elif part.kind == "led_ref":
                    title = f"LED灯条（参考）×{len([l for l in res.leds if l['letter'] == li])}"
                else:
                    title = part.name.split(" · ")[0]
                badge = f"{part.mesh.tri_count} 面" if part.kind in ("base", "face") else ""
                rows.append({"key": f"part:{pid}", "level": 3, "title": title, "icon": icon, "kind": "part",
                             "color": part.color, "part_id": pid, "sel": s_part, "selected": sel == s_part,
                             "hidden": pid in st.hidden, "locked": pid in st.locked,
                             "can_hide": True, "can_lock": True, "can_color": part.kind != "led_ref" or True,
                             "dimmed": part.kind == "led_ref", "badge": badge})
                if part.kind == "led_seat":
                    # 该字的 LED 实例
                    leds = [l for l in res.leds if l["letter"] == li]
                    for k, led in enumerate(leds):
                        s_led = {"kind": "led", "id": led["id"], "letter": li}
                        rows.append({"key": f"led:{led['id']}", "level": 4, "title": f"灯条 #{k + 1}" + ("（手动）" if not led.get("auto") else ""),
                                     "icon": "led", "kind": "led", "color": led.get("color"), "sel": s_led,
                                     "selected": sel == s_led, "hidden": pid in st.hidden,
                                     "badge": f"({led['x']:.0f}, {led['y']:.0f})" + (f" · {led['rot']:.0f}°" if led.get("rot") else "")})
            # 孔位
            for m in res.mounts:
                if m.get("_letter") != li:
                    continue
                mid = m.get("id", "")
                s_m = {"kind": "mount", "id": mid, "letter": li}
                rows.append({"key": f"mount:{mid}", "level": 3, "title": m.get("_name", "孔位"), "icon": "hole", "kind": "mount",
                             "sel": s_m, "selected": sel == s_m, "badge": f"({m.get('x', 0):.0f}, {m.get('y', 0):.0f})",
                             "dimmed": not m.get("enabled", True)})
        return rows

    def _on_row_clicked(self, d: dict):
        if d.get("expandable"):
            k = d["key"]
            if k in self._collapsed:
                self._collapsed.discard(k)
            else:
                self._collapsed.add(k)
            self.refresh()
            return
        sel = d.get("sel")
        if sel is not None:
            self.state.select(sel)

    def _open_color_popup(self, pid: str, gpos: QPoint):
        cur = None
        if self.state.result:
            p = self.state.result.part(pid)
            cur = p.color if p else "#2F7BFF"
        pop = _ColorPopup(cur or "#2F7BFF", self.window())
        pop.colorPicked.connect(lambda c, pid=pid: self.state.set_part_color(pid, c))
        pop.closed.connect(lambda: setattr(self, "_popup", None))
        screen = QApplication.screenAt(gpos) or QApplication.primaryScreen()
        geo = screen.availableGeometry()
        pos = QPoint(gpos.x() - pop.width() + 20, gpos.y())
        pos.setX(max(geo.left() + 4, min(pos.x(), geo.right() - pop.width() - 4)))
        if pos.y() + pop.height() > geo.bottom():
            pos.setY(gpos.y() - pop.height() - 30)
        pop.move(pos)
        pop.show(); pop.raise_()
        self._popup = pop

    def _open_menu(self, d: dict, gpos: QPoint):
        if not d.get("part_id"):
            return
        pid = d["part_id"]
        st = self.state
        menu = QMenu(self)
        t = th.theme()
        menu.setStyleSheet(f"QMenu {{ background: {t.card}; color: {t.text}; border: 1px solid {t.border_strong}; border-radius: 8px; padding: 5px; }} "
                           f"QMenu::item {{ padding: 6px 22px 6px 12px; border-radius: 5px; }} QMenu::item:selected {{ background: {t.card_hover}; }}")
        a_sel = menu.addAction("选择此部件")
        a_color = menu.addAction("设置独立颜色…")
        a_reset = menu.addAction("恢复全局颜色") if pid in (st.params.get("part_colors") or {}) else None
        menu.addSeparator()
        a_eye = menu.addAction("隐藏部件" if pid not in st.hidden else "显示部件")
        a_lock = menu.addAction("锁定部件" if pid not in st.locked else "解锁部件")
        a_iso = menu.addAction("独立显示")
        act = menu.exec(gpos)
        if act is None:
            return
        if act == a_sel:
            st.select_part(pid)
        elif act == a_color:
            self._open_color_popup(pid, gpos)
        elif a_reset is not None and act == a_reset:
            st.clear_part_color(pid)
        elif act == a_eye:
            st.toggle_hidden(pid)
        elif act == a_lock:
            st.toggle_locked(pid)
        elif act == a_iso:
            st.select_part(pid)
            self.isolateRequested.emit(pid)
