"""我的参数预设：按模型类型保存 / 应用 / 删除常用参数组合。

存储位置：%LOCALAPPDATA%/SignForge3D/presets.json（与项目、材料、设置同一数据目录）。
"""
from __future__ import annotations

import copy
import json
import os
import time
import uuid

from . import project as proj

KIND_LABELS = {
    "letters": "发光字",
    "solid": "立体字",
    "sign": "警示牌 / 车牌 / 钥匙牌",
    "classplate": "班级班牌",
    "box": "名片座",
}


def presets_file() -> str:
    return os.path.join(proj.app_data_dir(), "presets.json")


def load_presets() -> list[dict]:
    path = presets_file()
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            data = data.get("presets", [])
        if isinstance(data, list):
            out = []
            for p in data:
                if isinstance(p, dict) and p.get("id") and p.get("kind") and isinstance(p.get("params"), dict):
                    p.setdefault("name", "未命名预设")
                    p.setdefault("created", 0)
                    p.setdefault("updated", p.get("created", 0))
                    out.append(p)
            return out
    except Exception:
        pass
    return []


def save_presets(presets: list[dict]) -> None:
    path = presets_file()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"version": 1, "presets": presets}, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def list_presets(kind: str | None = None) -> list[dict]:
    items = load_presets()
    if kind:
        items = [p for p in items if p.get("kind") == kind]
    items.sort(key=lambda p: -float(p.get("updated", 0) or 0))
    return items


def get_preset(pid: str) -> dict | None:
    for p in load_presets():
        if p.get("id") == pid:
            return copy.deepcopy(p)
    return None


def add_preset(kind: str, name: str, params: dict) -> dict:
    """保存预设；同名 + 同类型则覆盖更新。返回保存后的预设记录。"""
    name = (name or "").strip()[:60] or f"预设 {time.strftime('%m-%d %H:%M')}"
    presets = load_presets()
    now = time.time()
    existing = next((p for p in presets if p.get("kind") == kind and p.get("name") == name), None)
    if existing is not None:
        existing["params"] = copy.deepcopy(params)
        existing["updated"] = now
        rec = existing
    else:
        rec = {"id": "p" + uuid.uuid4().hex[:8], "kind": kind, "name": name,
               "params": copy.deepcopy(params), "created": now, "updated": now}
        presets.append(rec)
    save_presets(presets)
    return copy.deepcopy(rec)


def delete_preset(pid: str) -> bool:
    presets = load_presets()
    n = len(presets)
    presets = [p for p in presets if p.get("id") != pid]
    if len(presets) == n:
        return False
    save_presets(presets)
    return True
