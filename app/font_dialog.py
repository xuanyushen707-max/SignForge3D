"""本地字库浏览对话框：读取本机已安装字体（含已验证的系统字体与导入字体），搜索、预览、字符覆盖检测。"""
from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QFrame, QWidget, QApplication)

from . import theme as th
from .widgets import FluentButton, SegmentControl
from core import fonts as cfonts


class LocalFontDialog(QDialog):
    """本地字库对话框：搜索 / 筛选 / 字体预览 / 中英数字符检测 / 应用。"""

    def __init__(self, current_id: str | None = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("本地字库")
        self.setModal(True)
        self.resize(820, 640)
        self._current_id = (current_id or "").lower()
        self._all: list[dict] = []
        self._filtered: list[dict] = []
        self._fam_cache: dict = {}
        self.chosen: dict | None = None
        self._syncing = False
        self._build_ui()
        self.setStyleSheet(self._qss())
        self._load_fonts()

    # ------------------------------------------------------------ UI
    def _qss(self) -> str:
        t = th.theme()
        ed_bg = th.rgba("#FFFFFF", 0.07) if t.dark else th.rgba("#FFFFFF", 0.80)
        ed_bd = th.rgba("#FFFFFF", 0.16) if t.dark else th.rgba("#7E97B8", 0.35)
        lst_bg = th.rgba("#FFFFFF", 0.05) if t.dark else th.rgba("#FFFFFF", 0.55)
        lst_bd = th.rgba("#FFFFFF", 0.14) if t.dark else th.rgba("#FFFFFF", 0.95)
        card_bg = th.rgba(t.card, 0.82) if t.dark else th.rgba("#FFFFFF", 0.68)
        card_bd = th.rgba(t.border_strong, 0.8) if t.dark else th.rgba("#FFFFFF", 0.95)
        return (
            f"QDialog {{ background: {t.bg1}; }} "
            f"QLabel {{ color: {t.text}; background: transparent; }} "
            f"#fdTitle {{ font-size: 18px; font-weight: 700; }} "
            f"#fdSub, #fdMuted {{ color: {t.text_dim}; font-size: 12px; }} "
            f"QLineEdit {{ background: {ed_bg}; color: {t.text}; border: 1px solid {ed_bd}; border-radius: 10px; padding: 7px 10px; font-size: 13px; }} "
            f"QLineEdit:focus {{ border: 1px solid {t.accent}; }} "
            f"QListWidget {{ background: {lst_bg}; border: 1px solid {lst_bd}; border-radius: 14px; padding: 6px; outline: none; color: {t.text}; font-size: 13px; }} "
            f"QListWidget::item {{ padding: 7px 10px; border-radius: 8px; }} "
            f"QListWidget::item:selected {{ background: {th.rgba(t.accent, 0.34)}; color: {t.text}; }} "
            f"QListWidget::item:hover {{ background: {th.rgba(t.accent, 0.16)}; }} "
            f"#fdPreviewCard {{ background: {card_bg}; border: 1px solid {card_bd}; border-radius: 14px; }} "
            f"#fdPreview {{ color: {t.text}; font-size: 40px; font-weight: 600; padding: 6px; }} "
        )

    def _build_ui(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(10)
        title = QLabel("本地字库（系统已安装字体）", self); title.setObjectName("fdTitle"); lay.addWidget(title)
        sub = QLabel("自动读取本机 Windows 已安装字体并逐个做字形提取校验（不可用字体已自动过滤）；商用前请确认字体授权。", self)
        sub.setObjectName("fdSub"); sub.setWordWrap(True); lay.addWidget(sub)
        top = QHBoxLayout(); top.setSpacing(8)
        self.ed_search = QLineEdit(self)
        self.ed_search.setPlaceholderText("搜索字体名称（如 雅黑 / 宋体 / Harmony / Script）…")
        self.ed_search.setClearButtonEnabled(True)
        self.ed_search.textChanged.connect(self._apply_filter)
        top.addWidget(self.ed_search, 1)
        self.seg_filter = SegmentControl([("all", "全部"), ("cn", "中文"), ("en", "英文"), ("art", "内置艺术")], "all", self)
        self.seg_filter.setFixedWidth(320)
        self.seg_filter.changed.connect(lambda _k: self._apply_filter())
        top.addWidget(self.seg_filter)
        lay.addLayout(top)
        body = QHBoxLayout(); body.setSpacing(12)
        self.listw = QListWidget(self)
        self.listw.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self.listw.currentRowChanged.connect(self._on_row_changed)
        self.listw.itemDoubleClicked.connect(lambda _it: self.apply_selected())
        body.addWidget(self.listw, 1)
        card = QFrame(self); card.setObjectName("fdPreviewCard"); card.setFixedWidth(292)
        cl = QVBoxLayout(card); cl.setContentsMargins(12, 12, 12, 12); cl.setSpacing(8)
        cap = QLabel("实时预览", card); cap.setObjectName("fdMuted"); cl.addWidget(cap)
        self.lbl_preview = QLabel("羽电工作室 SignForge", card)
        self.lbl_preview.setObjectName("fdPreview")
        self.lbl_preview.setWordWrap(True)
        self.lbl_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_preview.setMinimumHeight(120)
        cl.addWidget(self.lbl_preview)
        self.ed_preview = QLineEdit("羽电工作室 SignForge", card)
        self.ed_preview.setPlaceholderText("输入预览文字…")
        self.ed_preview.textChanged.connect(self._update_preview_font)
        cl.addWidget(self.ed_preview)
        self.lbl_cov = QLabel("", card); self.lbl_cov.setWordWrap(True); self.lbl_cov.setStyleSheet("font-size: 12px;")
        cl.addWidget(self.lbl_cov)
        self.lbl_info = QLabel("", card); self.lbl_info.setObjectName("fdMuted"); self.lbl_info.setWordWrap(True)
        cl.addWidget(self.lbl_info)
        cl.addStretch(1)
        body.addWidget(card)
        lay.addLayout(body, 1)
        bottom = QHBoxLayout(); bottom.setSpacing(8)
        self.lbl_count = QLabel("", self); self.lbl_count.setObjectName("fdMuted")
        bottom.addWidget(self.lbl_count, 1)
        b_cancel = FluentButton("取消", "secondary", None, self, height=34); b_cancel.clicked.connect(self.reject)
        self.btn_apply = FluentButton("应用所选字体", "primary", "check", self, height=34)
        self.btn_apply.setEnabled(False)
        self.btn_apply.clicked.connect(self.apply_selected)
        bottom.addWidget(b_cancel); bottom.addWidget(self.btn_apply)
        lay.addLayout(bottom)

    # ------------------------------------------------------------ 数据
    def _load_fonts(self):
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            if not cfonts.local_fonts_if_ready():
                cfonts.list_local_fonts()
                cfonts.clear_font_list_cache()
            self._all = list(cfonts.list_fonts(include_local=True))
        finally:
            QApplication.restoreOverrideCursor()
        n_local = sum(1 for f in self._all if f.get("local"))
        self.lbl_count.setText(f"共 {len(self._all)} 款字体（其中本地字库 {n_local} 款）· 均已通过字形提取校验")
        self._apply_filter()
        if self._current_id:
            self.select_font(self._current_id)

    def fonts(self) -> list[dict]:
        return list(self._all)

    def filtered_fonts(self) -> list[dict]:
        return list(self._filtered)

    def set_search(self, text: str):
        self.ed_search.setText(text or "")

    def set_filter(self, key: str):
        self.seg_filter.setCurrent(key, emit=False)
        self._apply_filter()

    def _cat_label(self, f: dict) -> str:
        cat = f.get("category", "")
        if os.path.basename(f.get("path", "")) in cfonts.ART_FONTS:
            return f"内置艺术字体 · {cat.replace('艺术·', '')}"
        if f.get("local"):
            return "本地字库 · 中文" if f.get("cjk") else "本地字库 · 英文"
        if cat == "导入字体":
            return "导入字体"
        return f"系统字体 · {cat}" if cat else "系统字体"

    def _apply_filter(self, *args):
        q = (self.ed_search.text() or "").strip().lower()
        mode = self.seg_filter.current()
        rows = []
        for f in self._all:
            cat = str(f.get("category", ""))
            if mode == "cn" and not f.get("cjk"):
                continue
            if mode == "en" and f.get("cjk"):
                continue
            if mode == "art" and not cat.startswith("艺术"):
                continue
            if q and q not in str(f.get("name", "")).lower() and q not in os.path.basename(f.get("path", "")).lower():
                continue
            rows.append(f)
        self._filtered = rows
        self.listw.blockSignals(True)
        self.listw.clear()
        for f in rows:
            it = QListWidgetItem(f"{f['name']}    ·  {self._cat_label(f)}")
            it.setData(Qt.ItemDataRole.UserRole, f)
            self.listw.addItem(it)
        self.listw.blockSignals(False)
        self.lbl_count.setText(f"当前显示 {len(rows)} / {len(self._all)} 款字体"
                               + ("  ·  搜索:" + q if q else ""))
        if rows:
            self.listw.setCurrentRow(0)
        else:
            self._on_row_changed(-1)

    def select_font(self, fid: str) -> bool:
        fid = (fid or "").lower()
        for i, f in enumerate(self._filtered):
            if f["id"].lower() == fid:
                self.listw.setCurrentRow(i)
                return True
        return False

    def selected_font(self) -> dict | None:
        it = self.listw.currentItem()
        if it is None:
            return None
        return it.data(Qt.ItemDataRole.UserRole)

    # ------------------------------------------------------------ 预览与校验
    def _qt_family(self, f: dict) -> str | None:
        key = (os.path.abspath(f.get("path", "")).lower(), int(f.get("index", 0)))
        if key in self._fam_cache:
            return self._fam_cache[key]
        fam = None
        try:
            fid = QFontDatabase.addApplicationFont(f["path"])
            if fid >= 0:
                fams = QFontDatabase.applicationFontFamilies(fid)
                target = ""
                try:
                    target = cfonts.get_face(f["path"], int(f.get("index", 0))).family_name
                except Exception:
                    pass
                fam = next((x for x in fams if x.lower() == target.lower()), fams[0] if fams else None)
        except Exception:
            fam = None
        self._fam_cache[key] = fam
        return fam

    def _on_row_changed(self, row: int):
        f = self.selected_font()
        self.btn_apply.setEnabled(f is not None)
        if f is None:
            self.lbl_preview.setFont(th.font(22))
            self.lbl_cov.setText("")
            self.lbl_info.setText("")
            return
        self._update_preview_font()
        # 字符覆盖检测（避免缺字 / 豆腐块）
        try:
            face = cfonts.get_face(f["path"], int(f.get("index", 0)))
            has_cn = face.has_char("中")
            has_en = face.has_char("A")
            has_num = face.has_char("5")
        except Exception:
            has_cn = has_en = has_num = False
        def mark(ok, label):
            col = "#3DD68C" if ok else "#FF8A8A"
            return f"<span style='color:{col}'>{'✓' if ok else '✗'} {label}</span>"
        self.lbl_cov.setText("字符检测：" + "  ".join([mark(has_cn, "中文"), mark(has_en, "英文"), mark(has_num, "数字")]))
        idx = int(f.get("index", 0))
        extra = f" · TTC 第 {idx + 1} 个字体" if str(f.get("path", "")).lower().endswith(".ttc") else ""
        self.lbl_info.setText(f"{f['name']}\n{self._cat_label(f)} · {os.path.basename(f['path'])}{extra}")

    def _update_preview_font(self, *args):
        f = self.selected_font()
        if f is None:
            return
        fam = self._qt_family(f)
        text = self.ed_preview.text() or "羽电工作室 SignForge"
        self.lbl_preview.setText(text)
        if fam:
            qf = QFont(fam)
            qf.setPixelSize(40)
            try:
                qf.setWeight(QFont.Weight.DemiBold)
            except Exception:
                pass
            self.lbl_preview.setStyleSheet(f"color: {th.theme().text}; font-size: 40px; padding: 6px;")
            self.lbl_preview.setFont(qf)
        else:
            self.lbl_preview.setFont(th.font(24, 600))

    def apply_selected(self):
        f = self.selected_font()
        if f is None:
            return
        self.chosen = f
        self.accept()
