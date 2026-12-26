"""项目数据、打印机预设与材料库管理。"""
from __future__ import annotations

import copy
import json
import os
import time

APP_NAME = "SignForge 3D"
APP_VERSION = "1.11.1"
PROJECT_EXT = ".signforge"
PROJECT_VERSION = 1

import sys as _sys
if getattr(_sys, "frozen", False):
    ROOT_DIR = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "SignForge3D")
else:
    ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROFILES_DIR = os.path.join(ROOT_DIR, "profiles")
PRINTERS_FILE = os.path.join(PROFILES_DIR, "printers.json")


def app_data_dir() -> str:
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    d = os.path.join(base, "SignForge3D")
    os.makedirs(d, exist_ok=True)
    return d


def projects_dir() -> str:
    d = os.path.join(app_data_dir(), "projects")
    os.makedirs(d, exist_ok=True)
    return d


def autosave_dir() -> str:
    d = os.path.join(app_data_dir(), "autosave")
    os.makedirs(d, exist_ok=True)
    return d


# ---------------------------------------------------------------- 打印机预设（主流 / 多色 / 多喷头内置库）

from .printer_catalog import DEFAULT_PRINTERS, PRINTERS_VERSION, merge_with_builtin  # noqa: E402


def load_printers() -> list[dict]:
    """读取打印机配置；旧版本文件自动合并内置主流预设（保留用户自定义 / 已修改条目）。"""
    os.makedirs(PROFILES_DIR, exist_ok=True)
    if not os.path.exists(PRINTERS_FILE):
        save_printers(DEFAULT_PRINTERS)
        return copy.deepcopy(DEFAULT_PRINTERS)
    try:
        with open(PRINTERS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        version = PRINTERS_VERSION
        if isinstance(data, dict) and "printers" in data:
            version = int(data.get("version", 1))
            data = data["printers"]
        if isinstance(data, list) and data:
            if version < PRINTERS_VERSION:
                merged = merge_with_builtin(data)
                save_printers(merged)
                return merged
            for p in data:
                if isinstance(p, dict):
                    p.setdefault("toolheads", 1)
                    p.setdefault("multicolor", bool(int(p.get("colors", 1) or 1) > 1))
            return data
    except Exception:
        pass
    return copy.deepcopy(DEFAULT_PRINTERS)


def save_printers(printers: list[dict]) -> None:
    os.makedirs(PROFILES_DIR, exist_ok=True)
    with open(PRINTERS_FILE, "w", encoding="utf-8") as f:
        json.dump({"version": PRINTERS_VERSION, "printers": printers}, f, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------- 软件设置

SETTINGS_FILE = os.path.join(app_data_dir(), "settings.json")


def load_settings() -> dict:
    try:
        with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_settings(settings: dict) -> None:
    try:
        tmp = SETTINGS_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({k: v for k, v in settings.items() if isinstance(v, (str, int, float, bool))}, f, ensure_ascii=False, indent=2)
        os.replace(tmp, SETTINGS_FILE)
    except Exception:
        pass


def get_printer(printers: list[dict], pid: str) -> dict:
    for p in printers:
        if p.get("id") == pid:
            return p
    return printers[0] if printers else DEFAULT_PRINTERS[0]


# ---------------------------------------------------------------- 材料库

MATERIALS_FILE = os.path.join(app_data_dir(), "materials.json")
DEFAULT_MATERIALS = [
    {"id": "pla_black", "name": "PLA 哑光黑", "type": "PLA", "color": "#1F2328", "translucent": False},
    {"id": "pla_white", "name": "PLA 哑光白", "type": "PLA", "color": "#F2F4F7", "translucent": False},
    {"id": "pla_gray", "name": "PLA 银灰", "type": "PLA", "color": "#9AA3AD", "translucent": False},
    {"id": "petg_blue", "name": "PETG 科技蓝", "type": "PETG", "color": "#2C8EC4", "translucent": False},
    {"id": "petg_navy", "name": "PETG 深海蓝", "type": "PETG", "color": "#1E4E79", "translucent": False},
    {"id": "petg_white", "name": "PETG 乳白透光", "type": "PETG", "color": "#E8F4FF", "translucent": True},
    {"id": "petg_clear", "name": "PETG 冰蓝透光", "type": "PETG", "color": "#D7F3FF", "translucent": True},
    {"id": "pla_red", "name": "PLA 警示红", "type": "PLA", "color": "#D64545", "translucent": False},
    {"id": "pla_yellow", "name": "PLA 警示黄", "type": "PLA", "color": "#F2C94C", "translucent": False},
    {"id": "pla_orange", "name": "PLA 活力橙", "type": "PLA", "color": "#F2994A", "translucent": False},
    {"id": "petg_green", "name": "PETG 安全绿", "type": "PETG", "color": "#3FA66A", "translucent": False},
]


def load_materials() -> list[dict]:
    if not os.path.exists(MATERIALS_FILE):
        save_materials(DEFAULT_MATERIALS)
        return copy.deepcopy(DEFAULT_MATERIALS)
    try:
        with open(MATERIALS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, list) and data:
            return data
    except Exception:
        pass
    return copy.deepcopy(DEFAULT_MATERIALS)


def save_materials(mats: list[dict]) -> None:
    with open(MATERIALS_FILE, "w", encoding="utf-8") as f:
        json.dump(mats, f, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------- 项目文件

def new_document(kind: str = "letters", params: dict | None = None, name: str | None = None) -> dict:
    if params is None:
        if kind == "sign":
            from .signs_engine import default_sign_params
            params = default_sign_params()
        elif kind == "box":
            from .box_engine import default_cardbox_params
            params = default_cardbox_params()
        else:
            from .engine import default_letter_params
            params = default_letter_params()
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    return {
        "format": "signforge",
        "version": PROJECT_VERSION,
        "kind": kind,
        "name": name or params.get("name") or "未命名项目",
        "params": params,
        "ui": {"hidden": [], "locked": [], "selected": None},
        "created": now,
        "modified": now,
        "path": "",
    }


def save_project(path: str, doc: dict) -> None:
    if not path.lower().endswith(PROJECT_EXT):
        path += PROJECT_EXT
    doc = dict(doc)
    doc["modified"] = time.strftime("%Y-%m-%d %H:%M:%S")
    doc["version"] = PROJECT_VERSION
    doc.pop("path", None)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def load_project(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        doc = json.load(f)
    if not isinstance(doc, dict) or doc.get("format") != "signforge":
        raise ValueError("不是有效的 SignForge 3D 项目文件（.signforge）。")
    doc = migrate_document(doc)
    doc["path"] = path
    return doc


def migrate_document(doc: dict) -> dict:
    """旧项目迁移入口：按版本补齐缺失字段。"""
    ver = int(doc.get("version", 1))
    kind = doc.get("kind", "letters")
    if kind == "sign":
        from .signs_engine import default_sign_params
        base = default_sign_params()
    elif kind == "solid":
        from .solid_engine import default_solid_params
        base = default_solid_params()
    elif kind == "classplate":
        from .classplate_engine import default_classplate_params
        base = default_classplate_params()
    elif kind == "box":
        from .box_engine import default_cardbox_params
        base = default_cardbox_params()
    else:
        from .engine import default_letter_params
        base = default_letter_params()
    params = doc.get("params") or {}

    def merge(defaults, cur):
        out = copy.deepcopy(defaults)
        for k, v in cur.items():
            if isinstance(v, dict) and isinstance(out.get(k), dict) and k not in ("layout", "part_colors"):
                out[k] = merge(out[k], v)
            else:
                out[k] = v
        return out

    doc["params"] = merge(base, params)
    doc.setdefault("ui", {"hidden": [], "locked": [], "selected": None})
    doc.setdefault("kind", kind)
    doc["version"] = PROJECT_VERSION
    if ver < PROJECT_VERSION:
        doc["migrated_from"] = ver
    return doc


def autosave(doc: dict) -> str:
    path = os.path.join(autosave_dir(), "autosave.signforge")
    try:
        save_project(path, doc)
    except Exception:
        pass
    return path


def list_projects() -> list[dict]:
    """列出用户项目目录与自动保存中的项目文件。"""
    items = []
    for d, is_auto in ((projects_dir(), False), (autosave_dir(), True)):
        try:
            names = os.listdir(d)
        except OSError:
            continue
        for fn in names:
            if not fn.lower().endswith(PROJECT_EXT):
                continue
            p = os.path.join(d, fn)
            try:
                st = os.stat(p)
                name = os.path.splitext(fn)[0]
                kind = "letters"
                try:
                    with open(p, "r", encoding="utf-8") as f:
                        j = json.load(f)
                    name = j.get("name") or name
                    kind = j.get("kind", "letters")
                except Exception:
                    pass
                items.append({"path": p, "name": name, "kind": kind, "size": st.st_size,
                              "mtime": st.st_mtime, "autosave": is_auto})
            except OSError:
                continue
    items.sort(key=lambda x: -x["mtime"])
    return items
