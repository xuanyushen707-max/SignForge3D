"""应用状态与控制器：文档、撤销/重做、后台几何重建（防抖/取消/缓存）、选择、导出。"""
from __future__ import annotations

import copy
import os
import threading
import time
import uuid

from PySide6.QtCore import QObject, Signal, QTimer, QThread

from . import theme as th
from core import project as proj
from core.engine import (build_letters, default_letter_params, params_hash, HOLE_TYPES, deep_copy_params)
from core.signs_engine import build_sign, default_sign_params, apply_template, SIGN_TEMPLATES, PLATE_TEMPLATES, KEY_TEMPLATES
from core.solid_engine import build_solid, default_solid_params
from core.classplate_engine import build_classplate, default_classplate_params, apply_classplate_style, CLASSPLATE_STYLES
from core.box_engine import build_cardbox, default_cardbox_params, apply_box_template, CARDBOX_TEMPLATES, SLOT_DEFAULTS
from core.export3mf import export_all, validate_3mf, write_3mf, write_binary_stl, write_manifest, make_zip_bundle


class _BuildBridge(QObject):
    progress = Signal(str, float, str)
    done = Signal(str, object, dict, str, str)   # token, result, params_copy, kind, error


class _FontsBridge(QObject):
    done = Signal()


class AppState(QObject):
    documentChanged = Signal()
    paramsChanged = Signal(str)                  # 参数路径
    modelStarted = Signal(str)
    modelProgress = Signal(float, str)
    modelReady = Signal(object, object)          # result, params_snapshot
    modelFailed = Signal(str)
    selectionChanged = Signal(object)
    visibilityChanged = Signal()
    issuesChanged = Signal()
    statusMessage = Signal(str)
    undoStateChanged = Signal()
    themeChanged = Signal()
    printersChanged = Signal()
    materialsChanged = Signal()
    projectsChanged = Signal()
    settingsChanged = Signal()
    presetsChanged = Signal()
    fontsChanged = Signal()

    DEBOUNCE_MS = 240

    def __init__(self, parent=None):
        super().__init__(parent)
        self.printers: list[dict] = proj.load_printers()
        self.materials: list[dict] = proj.load_materials()
        self.settings = {"autosave": True, "curve_tol": 0.03, "theme": "dark", "show_bounds": True, "bambu_studio_path": "",
                         "auto_update_check": True, "update_manifest_url": ""}
        try:
            _saved = proj.load_settings()
            for _k in list(self.settings.keys()):
                if _k in _saved and isinstance(_saved[_k], type(self.settings[_k])):
                    self.settings[_k] = _saved[_k]
        except Exception:
            pass
        self.doc: dict = proj.new_document("letters")
        self.result = None
        self.result_kind = None
        self.hidden: set[str] = set()
        self.locked: set[str] = set()
        self.selection: dict | None = None
        self.dirty = False
        self._undo: list[tuple[str, dict, str]] = []   # (label, params_before, path)
        self._redo: list[tuple[str, dict, str]] = []
        self._last_undo_time = 0.0
        self._token = 0
        self._cancel: threading.Event | None = None
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.timeout.connect(self._start_build_now)
        self._autosave_timer = QTimer(self)
        self._autosave_timer.setInterval(45000)
        self._autosave_timer.timeout.connect(self._autosave_tick)
        self._autosave_timer.start()
        self._building = False
        self._bridge = _BuildBridge(self)
        self._bridge.progress.connect(self._on_worker_progress)
        self._bridge.done.connect(self._on_worker_done)
        # 后台预热本地字库：延迟到主界面首帧显示后再开始，避免首次启动（无字体缓存）时抢占 CPU/GIL 拖慢打开速度
        self._fonts_bridge = _FontsBridge(self)
        self._fonts_bridge.done.connect(self._on_local_fonts_ready)
        self._font_warm_started = False
        QTimer.singleShot(2600, self._start_font_warm)
        self._pending_theme = th.theme_mode()
        self.mount_editor = {"type": "through", "diameter": 3.4, "depth": 1.2, "cb_diameter": 6.2, "cb_depth": 1.2}
        self.side_hole_editor = {"diameter": 5.0}

    def _start_font_warm(self):
        if self._font_warm_started:
            return
        self._font_warm_started = True
        try:
            from core import fonts as _fonts
            _fonts.warm_local_fonts_async(lambda: self._fonts_bridge.done.emit())
        except Exception:
            pass

    def _on_local_fonts_ready(self):
        try:
            from core import fonts as _fonts
            _fonts.clear_font_list_cache()
        except Exception:
            pass
        self.fontsChanged.emit()

    # ------------------------------------------------------------ 访问器
    @property
    def kind(self) -> str:
        return self.doc.get("kind", "letters")

    @property
    def params(self) -> dict:
        return self.doc["params"]

    @property
    def is_building(self) -> bool:
        return self._building

    def printer(self) -> dict:
        return proj.get_printer(self.printers, self.params.get("printer_id", "bambu_a1"))

    def can_undo(self) -> bool:
        return len(self._undo) > 0

    def can_redo(self) -> bool:
        return len(self._redo) > 0

    def undo_label(self) -> str:
        return self._undo[-1][0] if self._undo else ""

    def redo_label(self) -> str:
        return self._redo[-1][0] if self._redo else ""

    # ------------------------------------------------------------ 文档
    def new_document(self, kind: str = "letters", template: str | None = None, name: str | None = None, silent: bool = False):
        if kind == "sign":
            params = default_sign_params(template or "no_smoking")
            if template:
                params = apply_template(params, template)
                if template in PLATE_TEMPLATES or template in KEY_TEMPLATES:
                    params["mounts"] = self._plate_default_holes(template, params)
        elif kind == "solid":
            params = default_solid_params()
            params["curve_tol"] = self.settings.get("curve_tol", 0.03)
        elif kind == "classplate":
            params = default_classplate_params(template or "classic_blue")
            params["curve_tol"] = self.settings.get("curve_tol", 0.03)
        elif kind == "box":
            params = default_cardbox_params(template or "holder_1")
            params["curve_tol"] = self.settings.get("curve_tol", 0.03)
        else:
            params = default_letter_params()
            params["curve_tol"] = self.settings.get("curve_tol", 0.03)
        self.doc = proj.new_document(kind, params, name)
        self.hidden.clear(); self.locked.clear()
        self.selection = None
        self._undo.clear(); self._redo.clear()
        self.result = None
        self.dirty = False
        self._debounce.stop()
        self._cancel_current()
        self.documentChanged.emit()
        self.undoStateChanged.emit()
        self.selectionChanged.emit(None)
        self.start_build(silent=silent)

    def load_document(self, doc: dict):
        self.doc = doc
        self.hidden = set(doc.get("ui", {}).get("hidden", []))
        self.locked = set(doc.get("ui", {}).get("locked", []))
        self.selection = None
        self._undo.clear(); self._redo.clear()
        self.result = None
        self.dirty = False
        self._debounce.stop()
        self._cancel_current()
        self.documentChanged.emit()
        self.undoStateChanged.emit()
        self.selectionChanged.emit(None)
        self.start_build()

    def open_project(self, path: str) -> bool:
        try:
            doc = proj.load_project(path)
        except Exception as exc:
            self.statusMessage.emit(f"打开失败：{exc}")
            return False
        self.load_document(doc)
        self.statusMessage.emit(f"已打开项目：{os.path.basename(path)}")
        return True

    def save_project(self, path: str | None = None) -> str | None:
        path = path or self.doc.get("path") or ""
        if not path:
            base = "".join(c if c not in '\\/:*?"<>|' else "_" for c in (self.doc.get("name") or "未命名项目"))
            folder = proj.projects_dir()
            os.makedirs(folder, exist_ok=True)
            path = os.path.join(folder, f"{base}_{time.strftime('%Y%m%d_%H%M%S')}{proj.PROJECT_EXT}")
        self.doc["ui"] = {"hidden": sorted(self.hidden), "locked": sorted(self.locked), "selected": self.selection}
        try:
            proj.save_project(path, self.doc)
        except Exception as exc:
            self.statusMessage.emit(f"保存失败：{exc}")
            return None
        self.doc["path"] = path if path.lower().endswith(proj.PROJECT_EXT) else path + proj.PROJECT_EXT
        self.dirty = False
        self.documentChanged.emit()
        self.projectsChanged.emit()
        self.statusMessage.emit(f"已保存：{os.path.basename(self.doc['path'])}")
        return self.doc["path"]

    def _autosave_tick(self):
        if self.settings.get("autosave") and self.dirty and self.result is not None:
            self.doc["ui"] = {"hidden": sorted(self.hidden), "locked": sorted(self.locked), "selected": self.selection}
            path = proj.autosave(self.doc)
            self.statusMessage.emit(f"已自动保存 · {time.strftime('%H:%M:%S')}")

    # ------------------------------------------------------------ 参数修改与撤销/重做
    def _get_path(self, path: str):
        obj = self.params
        parts = path.split(".")
        for k in parts[:-1]:
            obj = obj[int(k)] if isinstance(obj, list) else obj[k]
        return obj, (int(parts[-1]) if isinstance(obj, list) else parts[-1])

    def get_param(self, path: str, default=None):
        try:
            obj, key = self._get_path(path)
            return obj[key]
        except Exception:
            return default

    def set_param(self, path: str, value, label: str = "", rebuild: bool = True, undo: bool = True, debounce: int | None = None):
        try:
            obj, key = self._get_path(path)
        except Exception:
            return
        if obj[key] == value and type(obj[key]) is type(value):
            return
        # 先留旧参数快照，再改值，最后才发 undoStateChanged —— 避免面板同步在改值前把开关/控件状态重置回旧值
        _snap = deep_copy_params(self.params) if undo else None
        obj[key] = value
        if undo:
            self._push_undo(label or f"修改 {path}", path, _snapshot=_snap)
        self.dirty = True
        self.paramsChanged.emit(path)
        if rebuild:
            self.schedule_build(debounce)
        else:
            self.documentChanged.emit()

    def set_params_batch(self, updates: dict, label: str = "", rebuild: bool = True, debounce: int | None = None):
        """一次修改多个参数（支持点号路径，如 led.enabled），合并为一条撤销记录并只触发一次重建。"""
        changed = []
        for path, value in (updates or {}).items():
            try:
                obj, key = self._get_path(path)
                cur = obj[key]
            except Exception:
                continue
            if cur == value and type(cur) is type(value):
                continue
            changed.append((path, value))
        if not changed:
            return
        snap = deep_copy_params(self.params)
        for path, value in changed:
            try:
                obj, key = self._get_path(path)
                obj[key] = value
            except Exception:
                pass
        self._push_undo(label or f"修改 {changed[0][0]}", changed[0][0], _snapshot=snap)
        self.dirty = True
        for path, _value in changed:
            self.paramsChanged.emit(path)
        if rebuild:
            self.schedule_build(debounce)
        else:
            self.documentChanged.emit()

    def _push_undo(self, label: str, path: str = "", _snapshot=None):
        now = time.time()
        # 合并同一控件的连续拖动
        if path and self._undo and self._undo[-1][2] == path and (now - self._last_undo_time) < 1.5:
            self._last_undo_time = now
            self._redo.clear()
            self.undoStateChanged.emit()
            return
        self._undo.append((label, _snapshot if _snapshot is not None else deep_copy_params(self.params), path))
        if len(self._undo) > 80:
            self._undo.pop(0)
        self._redo.clear()
        self._last_undo_time = now
        self.undoStateChanged.emit()

    def undo(self):
        if not self._undo:
            return
        label, params, _ = self._undo.pop()
        self._redo.append((label, deep_copy_params(self.params), ""))
        self.doc["params"] = deep_copy_params(params)
        self._after_history_jump(label, True)

    def redo(self):
        if not self._redo:
            return
        label, params, _ = self._redo.pop()
        self._undo.append((label, deep_copy_params(self.params), ""))
        self.doc["params"] = deep_copy_params(params)
        self._after_history_jump(label, False)

    def _after_history_jump(self, label: str, was_undo: bool = True):
        self._last_undo_time = 0.0
        if self.selection and self.selection.get("kind") in ("led", "mount"):
            self.selection = None
            self.selectionChanged.emit(None)
        self.dirty = True
        self.documentChanged.emit()
        self.undoStateChanged.emit()
        self.statusMessage.emit(f"已{'撤销' if was_undo else '重做'}：{label}")
        self.start_build()

    def reset_all_params(self):
        self._push_undo("重置全部参数", "")
        if self.kind == "sign":
            tpl = self.params.get("template", "no_smoking")
            newp = apply_template(default_sign_params(tpl), tpl)
            newp["mounts"] = self._plate_default_holes(tpl, newp) if (tpl in PLATE_TEMPLATES or tpl in KEY_TEMPLATES) else []
        elif self.kind == "solid":
            newp = default_solid_params()
            newp["text"] = self.params.get("text", "Dream")
            newp["curve_tol"] = self.settings.get("curve_tol", 0.03)
        elif self.kind == "classplate":
            newp = default_classplate_params(self.params.get("style", "classic_blue"))
            newp["curve_tol"] = self.settings.get("curve_tol", 0.03)
        elif self.kind == "box":
            newp = default_cardbox_params(self.params.get("template", "holder_1"))
            newp["text"] = self.params.get("text", "名片")
            newp["curve_tol"] = self.settings.get("curve_tol", 0.03)
        else:
            newp = default_letter_params()
            newp["text"] = self.params.get("text", "羽电")
            newp["curve_tol"] = self.settings.get("curve_tol", 0.03)
        newp["printer_id"] = self.params.get("printer_id", "bambu_a1")
        self.doc["params"] = newp
        self.dirty = True
        self.documentChanged.emit()
        self.start_build()

    # ------------------------------------------------------------ 后台重建
    def schedule_build(self, debounce_ms: int | None = None):
        ms = self.DEBOUNCE_MS if debounce_ms is None else debounce_ms
        self.modelStarted.emit("准备计算…")
        self._debounce.start(max(0, int(ms)))

    def start_build(self, silent: bool = False):
        self._debounce.stop()
        self._start_build_now()

    def _cancel_current(self):
        if self._cancel is not None:
            self._cancel.set()
            self._cancel = None

    def _start_build_now(self):
        self._cancel_current()
        self._token += 1
        token = str(self._token)
        self._cancel = threading.Event()
        params_copy = deep_copy_params(self.params)
        kind = self.kind
        printer = dict(self.printer())
        cancel = self._cancel
        self._building = True
        self.modelStarted.emit("正在计算几何…")
        bridge = self._bridge

        def progress(p, msg):
            if not cancel.is_set():
                bridge.progress.emit(token, float(p), str(msg))

        def run():
            try:
                if kind == "sign":
                    res = build_sign(params_copy, printer, progress, cancel.is_set)
                elif kind == "solid":
                    res = build_solid(params_copy, printer, progress, cancel.is_set)
                elif kind == "classplate":
                    res = build_classplate(params_copy, printer, progress, cancel.is_set)
                elif kind == "box":
                    res = build_cardbox(params_copy, printer, progress, cancel.is_set)
                else:
                    res = build_letters(params_copy, printer, progress, cancel.is_set)
                if cancel.is_set():
                    return
                bridge.done.emit(token, res, params_copy, kind, "")
            except Exception as exc:
                import traceback
                try:
                    traceback.print_exc()
                except Exception:
                    pass
                bridge.done.emit(token, None, params_copy, kind, f"{type(exc).__name__}: {exc}")

        threading.Thread(target=run, daemon=True, name=f"signforge-build-{token}").start()

    def _on_worker_progress(self, token: str, p: float, msg: str):
        if token != str(self._token):
            return
        self.modelProgress.emit(p, msg)

    def _on_worker_done(self, token: str, result, params_copy: dict, kind: str, error: str):
        if token != str(self._token):
            return
        self._building = False
        self._cancel = None
        if error or result is None:
            self.modelFailed.emit(error or "几何计算失败")
            self.statusMessage.emit(f"计算失败：{error}")
            return
        self.result = result
        self.result_kind = kind
        # 清理失效的选择
        if self.selection:
            s = self.selection
            valid = True
            if s.get("kind") == "part":
                valid = result.part(s.get("id")) is not None
            elif s.get("kind") == "led":
                valid = any(l.get("id") == s.get("id") for l in result.leds)
            elif s.get("kind") == "mount":
                valid = any(m.get("id") == s.get("id") for m in result.mounts)
            if not valid:
                self.selection = None
                self.selectionChanged.emit(None)
        self.modelReady.emit(result, params_copy)
        self.issuesChanged.emit()
        n_err, n_warn = len(result.errors), len(result.warnings)
        if result.issues:
            first = result.issues[0]
            self.statusMessage.emit(f"几何计算完成 · {result.stats.get('ms', 0):.0f} ms · {n_err} 错误 / {n_warn} 警告")
        else:
            self.statusMessage.emit(f"几何计算完成 · {result.stats.get('ms', 0):.0f} ms")

    # ------------------------------------------------------------ 选择
    def select(self, sel: dict | None, push_to_viewport=True):
        if sel == self.selection:
            return
        self.selection = sel
        self.selectionChanged.emit(sel)

    def select_part(self, pid: str | None):
        if pid is None:
            self.select(None)
            return
        part = self.result.part(pid) if self.result else None
        if part is None:
            return
        if part.id in self.hidden or part.id in self.locked:
            if part.id in self.hidden:
                return
        self.select({"kind": "part", "id": part.id, "letter": part.letter, "part_kind": part.kind})

    def select_led(self, lid: str):
        led = next((l for l in (self.result.leds if self.result else []) if l["id"] == lid), None)
        if led:
            self.select({"kind": "led", "id": lid, "letter": led["letter"]})

    def select_mount(self, mid: str):
        m = next((m for m in (self.result.mounts if self.result else []) if m.get("id") == mid), None)
        if m:
            self.select({"kind": "mount", "id": mid, "letter": m.get("_letter", 0)})

    # ------------------------------------------------------------ 可见性 / 锁定
    def toggle_hidden(self, pid: str):
        if pid in self.hidden:
            self.hidden.discard(pid)
        else:
            self.hidden.add(pid)
            if self.selection and self.selection.get("kind") == "part" and self.selection.get("id") == pid:
                self.select(None)
        self.visibilityChanged.emit()

    def toggle_locked(self, pid: str):
        if pid in self.locked:
            self.locked.discard(pid)
        else:
            self.locked.add(pid)
        self.visibilityChanged.emit()

    def set_visible_ids(self, pids, visible: bool):
        for pid in pids:
            if visible:
                self.hidden.discard(pid)
            else:
                self.hidden.add(pid)
        self.visibilityChanged.emit()

    # ------------------------------------------------------------ 颜色
    def set_color_global(self, key: str, hex_color: str, label: str = "修改颜色"):
        """修改颜色参数（支持点路径，如 led.preview_color / stand.color）。"""
        hex_color = th.normalize_hex(hex_color)
        self._push_undo(label, key)
        if "." in key:
            obj, k = self._get_path(key)
            obj[k] = hex_color
        else:
            self.params[key] = hex_color
        pc = self.params.get("part_colors", {})
        if self.kind == "letters":
            for pid, col in list(pc.items()):
                pk = pid.split(":")[-1]
                if pid == "G:stand":
                    if key == "stand.color":
                        pc.pop(pid, None)
                    continue
                if (key == "base_color" and pk == "base") or (key == "face_color" and pk == "face") or \
                   (key == "led_seat_color" and pk == "led_seat") or (key == "led_ref_color" and pk == "led_ref"):
                    pc.pop(pid, None)
        elif self.kind == "solid":
            if key == "color":
                pc.clear()
            elif key == "backing_color":
                pc.pop("S:backing", None)
            elif key == "connector_color":
                for k_ in [k2 for k2 in pc if k2.endswith(":conn")]:
                    pc.pop(k_, None)
        elif self.kind == "sign" and key == "stand.color":
            pc.pop("S:stand", None)
        elif self.kind == "box":
            pc.clear()
        self.dirty = True
        if "." in key:
            self.paramsChanged.emit("$colors")
        else:
            self.paramsChanged.emit(key)
        self._apply_colors_live()

    def set_part_color(self, part_id: str, hex_color: str):
        """为单个部件设置独立颜色（对象树色块 / 右键）。"""
        hex_color = th.normalize_hex(hex_color)
        self._push_undo("修改部件颜色", f"part_colors.{part_id}")
        if self.kind == "letters":
            self.params.setdefault("part_colors", {})[part_id] = hex_color
        elif self.kind == "solid":
            self.params.setdefault("part_colors", {})[part_id] = hex_color
        elif self.kind == "classplate":
            self.params.setdefault("part_colors", {})[part_id] = hex_color
        elif self.kind == "box":
            self.params.setdefault("part_colors", {})[part_id] = hex_color
        else:
            kind = part_id.split(":")[-1]
            keymap = {"plate": "plate_color", "border": "border_color", "border2": "border_color",
                      "icon": "icon_color", "icon2": "icon_color", "text": "text_color", "stand": "stand.color"}
            if kind in keymap:
                k = keymap[kind]
                if "." in k:
                    obj, kk = self._get_path(k)
                    obj[kk] = hex_color
                else:
                    self.params[k] = hex_color
        self.dirty = True
        self._apply_colors_live()

    def clear_part_color(self, part_id: str):
        if part_id in self.params.get("part_colors", {}):
            self._push_undo("恢复全局颜色", f"part_colors.{part_id}")
            self.params["part_colors"].pop(part_id, None)
            self.dirty = True
            self._apply_colors_live()

    def _apply_colors_live(self):
        """颜色修改无需重建几何：直接刷新结果中的颜色并通知视图。"""
        res = self.result
        if res is None:
            return
        p = self.params
        pc = p.get("part_colors", {}) or {}
        for part in res.parts:
            if self.kind == "letters":
                if part.id in pc:
                    part.color = pc[part.id]
                elif part.kind == "base" and part.id == "G:stand":
                    part.color = p.get("stand", {}).get("color", part.color)
                elif part.meta.get("role") == "stand":
                    part.color = p.get("stand", {}).get("color", part.color)
                elif part.kind == "base":
                    part.color = p.get("base_color", part.color)
                elif part.kind == "face":
                    part.color = p.get("face_color", part.color)
                elif part.kind == "led_seat":
                    part.color = p.get("led_seat_color", part.color)
                elif part.kind == "led_ref":
                    part.color = p.get("led_ref_color", p.get("led", {}).get("preview_color", part.color))
                elif part.kind == "post":
                    part.color = p.get("base_color", part.color)
            elif self.kind == "solid":
                ck = part.meta.get("color_key")
                if part.id in pc:
                    part.color = pc[part.id]
                elif ck and p.get(ck):
                    part.color = p.get(ck)
                else:
                    part.color = p.get("color", part.color)
            elif self.kind == "classplate" or self.kind == "box":
                ck = part.meta.get("color_key")
                part.color = pc.get(part.id, p.get(ck, part.color) if ck else part.color)
            else:
                if part.id == "S:stand":
                    part.color = pc.get(part.id, p.get("stand", {}).get("color", part.color))
                elif part.meta.get("icon") == "face":
                    part.color = p.get("border_color", part.color)
                elif part.meta.get("icon") == "spark":
                    part.color = p.get("icon_color", part.color)
                elif part.id == "S:text":
                    part.color = p.get("text_color", part.color)
                elif part.id == "S:plate":
                    part.color = p.get("plate_color", part.color)
        self.paramsChanged.emit("$colors")
        self.modelReady.emit(res, deep_copy_params(self.params))

    # ------------------------------------------------------------ 安装孔位操作
    def add_mount(self, letter: int, x: float, y: float, mtype: str | None = None, overrides: dict | None = None) -> str | None:
        if self.result is None:
            return None
        ed = self.mount_editor
        mt = mtype or ed.get("type", "through")
        mid = "h" + uuid.uuid4().hex[:6]
        m = {"id": mid, "letter": int(letter), "type": mt, "x": round(float(x), 2), "y": round(float(y), 2),
             "diameter": float(ed.get("diameter", 3.4)), "depth": float(ed.get("depth", 1.2)),
             "cb_diameter": float(ed.get("cb_diameter", 6.2)), "cb_depth": float(ed.get("cb_depth", 1.2)),
             "enabled": True}
        if overrides:
            m.update(overrides)
        if mt == "post":
            m["diameter"] = 7.0
            m["cb_diameter"] = 2.2
            m["depth"] = 6.0
        self._push_undo(f"添加{HOLE_TYPES.get(mt, '孔位')}", "")
        self.params.setdefault("mounts", []).append(m)
        self.dirty = True
        self.documentChanged.emit()
        self.select({"kind": "mount", "id": mid, "letter": int(letter)})
        self.schedule_build(10)
        return mid

    def update_mount(self, mid: str, field: str, value, rebuild: bool = True):
        if any(sh.get("id") == mid for sh in self.params.get("side_holes", [])):
            self.update_side_hole(mid, field, value)
            return
        for i, m in enumerate(self.params.get("mounts", [])):
            if m.get("id") == mid:
                self.set_param(f"mounts.{i}.{field}", value, label="修改孔位", rebuild=rebuild, debounce=120)
                return

    def remove_mount(self, mid: str):
        if any(sh.get("id") == mid for sh in self.params.get("side_holes", [])):
            self.remove_side_hole(mid)
            return
        ms = self.params.get("mounts", [])
        for i, m in enumerate(ms):
            if m.get("id") == mid:
                self._push_undo("删除孔位", "")
                ms.pop(i)
                self.dirty = True
                if self.selection and self.selection.get("kind") == "mount" and self.selection.get("id") == mid:
                    self.select(None)
                self.documentChanged.emit()
                self.schedule_build(10)
                return

    def duplicate_mount(self, mid: str):
        # 侧面引线孔
        for sh in list(self.params.get("side_holes", [])):
            if sh.get("id") == mid:
                nm = copy.deepcopy(sh)
                nm["id"] = "w" + uuid.uuid4().hex[:6]
                nm["x"] = round(float(sh.get("x", 0)) + 6.0, 2)
                self._push_undo("复制引线孔", "")
                self.params.setdefault("side_holes", []).append(nm)
                self.dirty = True
                self.documentChanged.emit()
                self.select({"kind": "mount", "id": nm["id"], "letter": nm.get("letter", 0)})
                self.schedule_build(10)
                return
        ms = self.params.get("mounts", [])
        for m in list(ms):
            if m.get("id") == mid:
                nm = copy.deepcopy(m)
                nm["id"] = "h" + uuid.uuid4().hex[:6]
                nm["x"] = round(float(m.get("x", 0)) + 12.0, 2)
                ms.append(nm)
                self._push_undo("复制孔位", "")
                self.dirty = True
                self.documentChanged.emit()
                self.select({"kind": "mount", "id": nm["id"], "letter": m.get("letter", 0)})
                self.schedule_build(10)
                return

    # ------------------------------------------------------------ 侧面引线孔（三维布尔开孔）
    def add_side_hole(self, letter: int, x: float, y: float, z: float, nx: float, ny: float) -> str | None:
        if self.result is None:
            return None
        sid = "w" + uuid.uuid4().hex[:6]
        sh = {"id": sid, "letter": int(letter), "x": round(float(x), 2), "y": round(float(y), 2), "z": round(float(z), 2),
              "nx": round(float(nx), 4), "ny": round(float(ny), 4), "diameter": float(self.side_hole_editor.get("diameter", 5.0)),
              "enabled": True}
        self._push_undo("添加侧面引线孔", "")
        self.params.setdefault("side_holes", []).append(sh)
        self.dirty = True
        self.documentChanged.emit()
        self.select({"kind": "mount", "id": sid, "letter": int(letter)})
        self.schedule_build(10)
        return sid

    def update_side_hole(self, sid: str, field: str, value):
        for i, sh in enumerate(self.params.get("side_holes", [])):
            if sh.get("id") == sid:
                self.set_param(f"side_holes.{i}.{field}", value, label="修改引线孔", debounce=120)
                return

    def remove_side_hole(self, sid: str):
        shs = self.params.get("side_holes", [])
        for i, sh in enumerate(shs):
            if sh.get("id") == sid:
                self._push_undo("删除引线孔", "")
                shs.pop(i)
                self.dirty = True
                if self.selection and self.selection.get("kind") == "mount" and self.selection.get("id") == sid:
                    self.select(None)
                self.documentChanged.emit()
                self.schedule_build(10)
                return

    def mirror_mount(self, mid: str):
        ms = self.params.get("mounts", [])
        for i, m in enumerate(ms):
            if m.get("id") == mid:
                self.set_param(f"mounts.{i}.x", round(-float(m.get("x", 0.0)), 2), label="镜像孔位", debounce=10)
                return

    def array_mounts(self, mid: str, count: int = 2, dx: float = 30.0):
        """以选中孔位为起点水平阵列生成孔位（两孔/四孔阵列）。"""
        ms = self.params.get("mounts", [])
        src = next((m for m in ms if m.get("id") == mid), None)
        if not src:
            return
        self._push_undo(f"{count} 孔阵列", "")
        last_id = mid
        for k in range(1, max(2, count)):
            nm = copy.deepcopy(src)
            nm["id"] = "h" + uuid.uuid4().hex[:6]
            nm["x"] = round(float(src.get("x", 0.0)) + dx * k, 2)
            ms.append(nm)
            last_id = nm["id"]
        self.dirty = True
        self.documentChanged.emit()
        self.select({"kind": "mount", "id": last_id, "letter": src.get("letter", 0)})
        self.schedule_build(10)

    def move_mount(self, mid: str, x: float, y: float):
        if any(sh.get("id") == mid for sh in self.params.get("side_holes", [])):
            return  # 侧面引线孔依附于侧壁，不支持平面拖动
        ms = self.params.get("mounts", [])
        for m in ms:
            if m.get("id") == mid:
                self._push_undo("移动孔位", "mounts")
                m["x"] = round(float(x), 2)
                m["y"] = round(float(y), 2)
                self.dirty = True
                self.schedule_build(10)
                return

    @staticmethod
    def _plate_default_holes(template: str, params: dict) -> list[dict]:
        W, H = float(params.get("width", 440)), float(params.get("height", 140))
        if template in KEY_TEMPLATES:
            if template.startswith("keytag"):
                pts = [(W / 2 - 6.0, 0.0)]
            else:
                pts = [(0.0, H / 2 - 5.0)]
            return [{"id": "h" + uuid.uuid4().hex[:6], "letter": 0, "type": "through", "x": round(x, 2), "y": round(y, 2),
                     "diameter": 4.5, "depth": 1.2, "cb_diameter": 6.2, "cb_depth": 1.2, "enabled": True,
                     "label": "挂环孔"} for x, y in pts]
        if template == "plate_moto":
            pts = [(-(W / 2 - 28), 0.0), (W / 2 - 28, 0.0)]
        else:
            pts = [(-(W / 2 - 28), H / 2 - 22), (W / 2 - 28, H / 2 - 22), (W / 2 - 28, -(H / 2 - 22)), (-(W / 2 - 28), -(H / 2 - 22))]
        out = []
        for i, (x, y) in enumerate(pts):
            out.append({"id": "h" + uuid.uuid4().hex[:6], "letter": 0, "type": "through", "x": round(x, 2), "y": round(y, 2),
                        "diameter": 4.2, "depth": 1.2, "cb_diameter": 6.2, "cb_depth": 1.2, "enabled": True})
        return out

    def apply_sign_template(self, key: str):
        if self.kind != "sign" or key not in SIGN_TEMPLATES:
            return
        self._push_undo(f"应用模板：{SIGN_TEMPLATES[key]['name']}", "")
        cur = self.params
        newp = apply_template(default_sign_params(key), key)
        if key in PLATE_TEMPLATES or key in KEY_TEMPLATES:
            newp["mounts"] = self._plate_default_holes(key, newp)
        else:
            newp["mounts"] = list(cur.get("mounts", []))
        newp["printer_id"] = cur.get("printer_id", "bambu_a1")
        newp["curve_tol"] = cur.get("curve_tol", 0.03)
        self.doc["params"] = newp
        self.doc["name"] = SIGN_TEMPLATES[key]["name"]
        self.dirty = True
        self.documentChanged.emit()
        self.schedule_build(20)

    def apply_sign_overrides(self, overrides: dict, label: str = "从图片生成警示牌"):
        """把外部识别得到的参数（颜色/形状/图案/文字/浮雕方式等）合并到当前警示牌并重建。"""
        if self.kind != "sign" or not isinstance(overrides, dict):
            return
        self._push_undo(label, "")
        cur = self.params
        for k, v in overrides.items():
            if k == "source_image":
                self.doc["ui"] = dict(self.doc.get("ui") or {}, source_image=v)
                continue
            if k in ("width", "height", "corner_radius", "relief", "text_height", "icon_size", "border_width"):
                cur[k] = float(v)
            elif k in ("plate_color", "border_color", "text_color", "icon_color"):
                cur[k] = th.normalize_hex(str(v), cur.get(k, "#2F7BFF"))
            else:
                cur[k] = v
        if overrides.get("shape") in ("rounded_rect", "rect", "circle", "triangle"):
            if overrides["shape"] == "circle":
                cur["corner_radius"] = 0.0
        cur["mounts"] = [m for m in cur.get("mounts", []) if m.get("enabled", True)]
        self.dirty = True
        self.documentChanged.emit()
        self.schedule_build(20)

    def import_outline_file(self, path: str):
        """导入 DXF 图纸作为当前立体字 / 发光字的轮廓来源（复制到数据目录以便项目保存）。"""
        if self.kind not in ("letters", "solid") or not path or not os.path.isfile(path):
            return False
        base = os.path.basename(path)
        dst = path
        try:
            d = os.path.join(proj.app_data_dir(), "outlines")
            os.makedirs(d, exist_ok=True)
            dst = os.path.join(d, f"{int(time.time() * 1000)}_{base}")
            import shutil
            shutil.copyfile(path, dst)
        except Exception:
            dst = path
        self._push_undo(f"导入图纸：{base}", "")
        self.params["import_outline"] = dst
        self.params["import_outline_name"] = base
        self.dirty = True
        self.documentChanged.emit()
        self.schedule_build(20)
        return True

    def clear_outline_file(self):
        if self.kind not in ("letters", "solid") or not self.params.get("import_outline"):
            return
        self._push_undo("清除导入图纸", "")
        self.params["import_outline"] = ""
        self.params["import_outline_name"] = ""
        self.dirty = True
        self.documentChanged.emit()
        self.schedule_build(20)

    def apply_box_template(self, key: str):
        if self.kind != "box" or key not in CARDBOX_TEMPLATES:
            return
        cur = self.params
        self._push_undo(f"应用名片座模板：{CARDBOX_TEMPLATES[key]['name']}", "")
        newp = apply_box_template(default_cardbox_params(key), key)
        newp["printer_id"] = cur.get("printer_id", "bambu_a1")
        newp["curve_tol"] = cur.get("curve_tol", 0.03)
        self.doc["params"] = newp
        self.doc["name"] = CARDBOX_TEMPLATES[key]["name"]
        self.dirty = True
        self.documentChanged.emit()
        self.schedule_build(20)

    def set_box_slots(self, n: int):
        if self.kind != "box":
            return
        n = max(1, min(3, int(n)))
        if int(self.params.get("slots", 1)) == n:
            return
        self._push_undo(f"切换名片座格数：{'单格两格三格'[2 * (n - 1):2 * n]}", "slots")
        rd, bh = SLOT_DEFAULTS[n]
        self.params["slots"] = n
        self.params["row_depth"] = float(rd)
        self.params["back_height"] = float(bh)
        self.dirty = True
        self.paramsChanged.emit("slots")
        self.schedule_build(20)

    def apply_classplate_style(self, key: str):
        if self.kind != "classplate" or key not in CLASSPLATE_STYLES:
            return
        self._push_undo(f"应用班牌样式：{CLASSPLATE_STYLES[key]['name']}", "")
        newp = apply_classplate_style(self.params, key)
        self.doc["params"] = newp
        self.dirty = True
        self.documentChanged.emit()
        self.schedule_build(20)

    # ------------------------------------------------------------ LED 操作
    def _led_manual_layout(self) -> dict:
        led = self.params["led"]
        if led.get("mode") != "manual":
            led["mode"] = "manual"
            lay = led.setdefault("layout", {})
            lay.clear()
            if self.result is not None:
                for l in self.result.leds:
                    lay.setdefault(str(l["letter"]), []).append({"x": round(l["x"], 2), "y": round(l["y"], 2), "rot": l.get("rot", 0.0)})
            self.paramsChanged.emit("led.mode")
        return led.setdefault("layout", {})

    def set_led_mode(self, mode: str):
        led = self.params["led"]
        if led.get("mode") == mode:
            return
        self._push_undo("切换 LED 布局模式", "led.mode")
        if mode == "manual":
            self._led_manual_layout()
        else:
            led["mode"] = "auto"
            led["layout"] = {}
        self.dirty = True
        self.paramsChanged.emit("led.mode")
        self.schedule_build(10)

    def add_led(self, letter: int, x: float, y: float) -> str | None:
        self._push_undo("添加 LED", "")
        lay = self._led_manual_layout()
        arr = lay.setdefault(str(int(letter)), [])
        arr.append({"x": round(float(x), 2), "y": round(float(y), 2), "rot": 0.0})
        new_id = f"L{int(letter)}:led:{len(arr) - 1}"
        self.dirty = True
        self.documentChanged.emit()
        self.select({"kind": "led", "id": new_id, "letter": int(letter)})
        self.schedule_build(10)
        return new_id

    def _led_index(self, lid: str):
        # 形如 "L0:led:4"
        try:
            parts = lid.split(":")
            if len(parts) == 3 and parts[1] == "led":
                return int(parts[0][1:]), int(parts[2])
            if len(parts) == 4 and parts[0] == "L":
                return int(parts[1]), int(parts[3])
            return None, None
        except Exception:
            return None, None

    def move_led(self, lid: str, x: float, y: float, rebuild: bool = True):
        letter, idx = self._led_index(lid)
        if letter is None:
            return
        if rebuild:
            self._push_undo("移动 LED", "led.layout")
        lay = self._led_manual_layout()
        arr = lay.setdefault(str(letter), [])
        if idx < len(arr):
            arr[idx]["x"] = round(float(x), 2)
            arr[idx]["y"] = round(float(y), 2)
            self.dirty = True
            if rebuild:
                self.schedule_build(10)

    def rotate_led(self, lid: str, delta: float = 15.0):
        letter, idx = self._led_index(lid)
        if letter is None:
            return
        self._push_undo("旋转 LED", "led.layout")
        lay = self._led_manual_layout()
        arr = lay.setdefault(str(letter), [])
        if idx < len(arr):
            arr[idx]["rot"] = round((float(arr[idx].get("rot", 0.0)) + delta) % 360.0, 1)
            self.dirty = True
            self.schedule_build(10)

    def remove_led(self, lid: str):
        letter, idx = self._led_index(lid)
        if letter is None:
            return
        self._push_undo("删除 LED", "")
        lay = self._led_manual_layout()
        arr = lay.get(str(letter), [])
        if idx < len(arr):
            arr.pop(idx)
            self.dirty = True
            if self.selection and self.selection.get("kind") == "led":
                self.select(None)
            self.documentChanged.emit()
            self.schedule_build(10)

    # ------------------------------------------------------------ 打印机 / 材料 / 主题 / 设置
    def reload_printers(self):
        self.printers = proj.load_printers()
        self.printersChanged.emit()

    def save_printers(self, printers: list[dict]):
        self.printers = printers
        proj.save_printers(printers)
        self.printersChanged.emit()
        self.schedule_build(10)

    def reload_materials(self):
        self.materials = proj.load_materials()
        self.materialsChanged.emit()

    def save_materials(self, mats: list[dict]):
        self.materials = mats
        proj.save_materials(mats)
        self.materialsChanged.emit()

    def set_theme(self, mode: str):
        mode = "light" if mode == "light" else "dark"
        self.settings["theme"] = mode
        try:
            proj.save_settings(self.settings)
        except Exception:
            pass
        th.set_theme_mode(mode)
        self.themeChanged.emit()
        self.settingsChanged.emit()

    def toggle_theme(self):
        self.set_theme("light" if th.theme_mode() == "dark" else "dark")

    def update_setting(self, key: str, value):
        self.settings[key] = value
        try:
            proj.save_settings(self.settings)
        except Exception:
            pass
        if key == "curve_tol":
            self.params["curve_tol"] = float(value)
            self.schedule_build(50)
        self.settingsChanged.emit()

    # ------------------------------------------------------------ 导出
    def preflight_export(self) -> tuple[bool, str]:
        res = self.result
        if res is None:
            return False, "模型尚未生成完成，无法导出。"
        if res.errors:
            first = res.errors[0]
            return False, f"存在 {len(res.errors)} 个错误阻止导出：{first.message}"
        if not any(p.printable and not p.mesh.is_empty for p in res.parts):
            return False, "没有可导出的打印零件。"
        return True, ""

    def export_document(self, out_dir: str, base_name: str | None = None, options: dict | None = None) -> dict:
        res = self.result
        if res is None:
            return {"ok": False, "files": [], "reports": [], "error": "模型尚未生成"}
        base = base_name or "".join(c if c not in '\\/:*?"<>|' else "_" for c in (self.doc.get("name") or "SignForge"))
        opts = options or {"assembly_3mf": True, "flat_3mf": True, "stl": True, "manifest": True, "dxf": True}
        self.doc["ui"] = {"hidden": sorted(self.hidden), "locked": sorted(self.locked), "selected": self.selection}
        report = export_all(out_dir, base, self.doc, res, self.printer(), opts)
        # ---- 发光字 / 立体字：同时导出 DXF 轮廓图纸（面板 / 底板 / 整体轮廓）
        if opts.get("dxf", True) and self.kind in ("letters", "solid") and res.ok:
            try:
                from core.dxf import export_outlines
                extra = export_outlines(out_dir, base, self.kind, res, self.params)
                report.setdefault("files", []).extend(extra)
            except Exception:
                pass
        # ---- 可选：全部导出文件打包为 ZIP（便于分享 / 发厂打印）
        if opts.get("zip"):
            try:
                zpath = make_zip_bundle(out_dir, base, list(report.get("files", [])))
                report["zip"] = zpath
                report.setdefault("files", []).append(zpath)
                report["ok"] = bool(report.get("ok", True))
            except Exception as exc:
                report["ok"] = False
                report["error"] = f"ZIP 打包失败：{exc}"
        return report

    # ------------------------------------------------------------ 我的参数预设
    def list_presets(self, kind: str | None = None) -> list[dict]:
        from core import presets
        return presets.list_presets(kind or self.kind)

    def save_preset(self, name: str) -> dict:
        from core import presets
        rec = presets.add_preset(self.kind, name, deep_copy_params(self.params))
        self.presetsChanged.emit()
        self.statusMessage.emit(f"已保存参数预设：{rec['name']}")
        return rec

    def apply_preset(self, pid: str) -> bool:
        from core import presets
        rec = presets.get_preset(pid)
        if not rec or rec.get("kind") != self.kind:
            return False
        self._push_undo(f"应用预设：{rec['name']}", "")
        newp = deep_copy_params(rec["params"])

        def deep_merge(base: dict, over: dict) -> dict:
            for k, v in over.items():
                if isinstance(v, dict) and isinstance(base.get(k), dict) and k not in ("part_colors", "layout"):
                    deep_merge(base[k], v)
                else:
                    base[k] = copy.deepcopy(v)
            return base

        merged = deep_merge(copy.deepcopy(self.params), newp)
        merged["printer_id"] = self.params.get("printer_id", merged.get("printer_id", "bambu_a1"))
        merged["curve_tol"] = self.settings.get("curve_tol", merged.get("curve_tol", 0.03))
        merged["explode"] = float(self.params.get("explode", 0.0) or 0.0)
        self.doc["params"] = merged
        self.selection = None
        self.selectionChanged.emit(None)
        self.dirty = True
        self.documentChanged.emit()
        self.statusMessage.emit(f"已应用参数预设：{rec['name']}")
        self.schedule_build(20)
        return True

    def delete_preset(self, pid: str) -> bool:
        from core import presets
        ok = presets.delete_preset(pid)
        if ok:
            self.presetsChanged.emit()
            self.statusMessage.emit("已删除参数预设")
        return ok
