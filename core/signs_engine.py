"""警示牌 / 卡片式标识参数化引擎：底板、凸起文字、边框、图标、安装孔位均为真实几何。"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass

from shapely.geometry import Polygon, MultiPolygon, Point, box
from shapely.ops import unary_union
from shapely import affinity

from .engine import (Issue, Part, ModelResult, params_hash, HOLE_TYPES, MIN_WALL, layout_letters)
from .fonts import get_face, font_by_id, glyph_entries
from .geom2d import (polygonal, safe_buffer, polygons_list, circle, rounded_rect, annulus,
                     transform_geom, geom_area)
from .mesh import extrude_geom, merge_meshes, union_solids, check_watertight, check_watertight_any, transform_mesh, EMPTY_MESH

SIGN_TEMPLATES = {
    "no_smoking": {
        "name": "禁止吸烟", "shape": "rounded_rect", "width": 320, "height": 200, "corner_radius": 14,
        "border_width": 6, "border_height": 1.6, "border_inset": 8,
        "text": "禁止吸烟", "text_height": 42, "relief": 1.6, "icon": "prohibit", "icon_size": 74,
        "plate_color": "#F2F4F7", "border_color": "#D64545", "text_color": "#1F2328", "icon_color": "#D64545",
        "font_id": "msyhbd.ttc#0", "thickness": 3.0,
    },
    "high_voltage": {
        "name": "高压危险", "shape": "triangle", "width": 300, "height": 270, "corner_radius": 12,
        "border_width": 7, "border_height": 1.8, "border_inset": 12,
        "text": "高压危险", "text_height": 36, "relief": 1.8, "icon": "bolt", "icon_size": 84,
        "plate_color": "#F2C94C", "border_color": "#1F2328", "text_color": "#1F2328", "icon_color": "#1F2328",
        "font_id": "msyhbd.ttc#0", "thickness": 3.0,
    },
    "equipment": {
        "name": "设备编号", "shape": "rect", "width": 260, "height": 120, "corner_radius": 4,
        "border_width": 4, "border_height": 1.2, "border_inset": 6,
        "text": "设备编号\nA-01", "text_height": 26, "relief": 1.4, "icon": "none", "icon_size": 40,
        "plate_color": "#1E4E79", "border_color": "#7FB6E8", "text_color": "#F2F4F7", "icon_color": "#F2F4F7",
        "font_id": "msyh.ttc#0", "thickness": 3.0,
    },
    "warehouse": {
        "name": "仓库标识", "shape": "rounded_rect", "width": 340, "height": 180, "corner_radius": 10,
        "border_width": 8, "border_height": 1.6, "border_inset": 10,
        "text": "仓库重地\n闲人免进", "text_height": 36, "relief": 1.6, "icon": "none", "icon_size": 50,
        "plate_color": "#F5F1E6", "border_color": "#F2994A", "text_color": "#1F2328", "icon_color": "#F2994A",
        "font_id": "msyhbd.ttc#0", "thickness": 3.0,
    },
    "doorplate": {
        "name": "门牌", "shape": "rounded_rect", "width": 240, "height": 100, "corner_radius": 12,
        "border_width": 3, "border_height": 1.0, "border_inset": 7,
        "text": "总经理办公室", "text_height": 26, "relief": 1.2, "icon": "none", "icon_size": 36,
        "plate_color": "#22324A", "border_color": "#C9A86A", "text_color": "#F2E6C9", "icon_color": "#C9A86A",
        "font_id": "msyh.ttc#0", "thickness": 3.0,
    },
    "custom": {
        "name": "自定义标牌", "shape": "rounded_rect", "width": 260, "height": 140, "corner_radius": 10,
        "border_width": 4, "border_height": 1.2, "border_inset": 7,
        "text": "标牌文字", "text_height": 30, "relief": 1.4, "icon": "none", "icon_size": 50,
        "plate_color": "#2B3440", "border_color": "#2F7BFF", "text_color": "#F2F4F7", "icon_color": "#2F7BFF",
        "font_id": "msyh.ttc#0", "thickness": 3.0,
    },
    # ---------------- 车牌（装饰性自定义车牌，尺寸为常见规格，仅供参考） ----------------
    "plate_car": {
        "name": "车牌 · 汽车 440×140", "shape": "rounded_rect", "width": 440, "height": 140, "corner_radius": 16,
        "border_width": 6, "border_height": 1.6, "border_inset": 7,
        "border2_enabled": True, "border2_width": 2.0, "border2_inset": 3.0,
        "text": "粤B·D88888", "text_height": 66, "relief": 1.8, "letter_spacing": 3.0,
        "icon": "none", "icon2": "none", "icon_size": 22, "plate_mode": True,
        "plate_color": "#1E4FA3", "border_color": "#F2F4F7", "text_color": "#F2F4F7", "icon_color": "#F2F4F7",
        "font_id": "msyhbd.ttc#0", "thickness": 3.5,
    },
    "plate_moto": {
        "name": "车牌 · 摩托车 220×140", "shape": "rounded_rect", "width": 220, "height": 140, "corner_radius": 10,
        "border_width": 4, "border_height": 1.5, "border_inset": 5,
        "border2_enabled": False, "border2_width": 1.6, "border2_inset": 2.0,
        "text": "B 8888", "text_height": 48, "relief": 1.7, "letter_spacing": 2.0,
        "icon": "none", "icon2": "none", "icon_size": 16, "plate_mode": True,
        "plate_color": "#F2C94C", "border_color": "#1F2328", "text_color": "#1F2328", "icon_color": "#1F2328",
        "font_id": "msyhbd.ttc#0", "thickness": 3.2,
    },
    "plate_hk_front": {
        "name": "香港车牌 · 白底前牌 520×110", "shape": "rounded_rect", "width": 520, "height": 110, "corner_radius": 10,
        "border_width": 5, "border_height": 1.5, "border_inset": 6,
        "border2_enabled": False, "border2_width": 1.6, "border2_inset": 2.0,
        "text": "HK 8888", "text_height": 68, "relief": 1.7, "letter_spacing": 4.0,
        "icon": "none", "icon2": "none", "icon_size": 20, "plate_mode": True,
        "plate_color": "#F4F6F8", "border_color": "#1F2328", "text_color": "#1F2328", "icon_color": "#1F2328",
        "font_id": "msyhbd.ttc#0", "thickness": 3.2,
    },
    "plate_hk_rear": {
        "name": "香港车牌 · 黄底后牌 520×110", "shape": "rounded_rect", "width": 520, "height": 110, "corner_radius": 10,
        "border_width": 5, "border_height": 1.5, "border_inset": 6,
        "border2_enabled": False, "border2_width": 1.6, "border2_inset": 2.0,
        "text": "HK 8888", "text_height": 68, "relief": 1.7, "letter_spacing": 4.0,
        "icon": "none", "icon2": "none", "icon_size": 20, "plate_mode": True,
        "plate_color": "#F2C94C", "border_color": "#1F2328", "text_color": "#1F2328", "icon_color": "#1F2328",
        "font_id": "msyhbd.ttc#0", "thickness": 3.2,
    },
    "plate_custom": {
        "name": "自定义车牌 440×140", "shape": "rounded_rect", "width": 440, "height": 140, "corner_radius": 14,
        "border_width": 6, "border_height": 1.6, "border_inset": 7,
        "border2_enabled": True, "border2_width": 2.0, "border2_inset": 3.0,
        "text": "MY PLATE", "text_height": 72, "relief": 1.8, "letter_spacing": 4.0,
        "icon": "star", "icon2": "heart", "icon_size": 22, "plate_mode": True,
        "plate_color": "#22324A", "border_color": "#2F7BFF", "text_color": "#F2F4F7", "icon_color": "#2F7BFF",
        "font_id": "msyhbd.ttc#0", "thickness": 3.5,
    },
    # ---------------- 钥匙牌 / 钥匙扣（带挂环孔：姓名牌、长条牌、圆形挂件） ----------------
    "keytag_name": {
        "name": "钥匙牌 · 姓名牌", "shape": "rounded_rect", "width": 64, "height": 28, "corner_radius": 6,
        "border_width": 2.0, "border_height": 1.0, "border_inset": 3.0,
        "border2_enabled": False, "border2_width": 1.2, "border2_inset": 1.5,
        "text": "我的钥匙", "text_height": 8.6, "relief": 1.2, "letter_spacing": 1.2,
        "icon": "none", "icon2": "none", "icon_size": 8, "plate_mode": False, "keyring": "right",
        "plate_color": "#22324A", "border_color": "#2F7BFF", "text_color": "#F2F4F7", "icon_color": "#2F7BFF",
        "font_id": "msyhbd.ttc#0", "thickness": 4.0,
    },
    "keytag_long": {
        "name": "钥匙牌 · 长条牌", "shape": "rounded_rect", "width": 76, "height": 28, "corner_radius": 6,
        "border_width": 2.0, "border_height": 1.0, "border_inset": 3.0,
        "border2_enabled": False, "border2_width": 1.2, "border2_inset": 1.5,
        "text": "平安喜乐", "text_height": 8.6, "relief": 1.2, "letter_spacing": 1.2,
        "icon": "none", "icon2": "none", "icon_size": 8, "plate_mode": False, "keyring": "right",
        "plate_color": "#7A2E2E", "border_color": "#F2C94C", "text_color": "#F7E3B0", "icon_color": "#F2C94C",
        "font_id": "msyhbd.ttc#0", "thickness": 4.0,
    },
    "keyring_round": {
        "name": "钥匙扣 · 圆牌 Ø46", "shape": "circle", "width": 46, "height": 46, "corner_radius": 23,
        "border_width": 2.2, "border_height": 1.0, "border_inset": 2.8,
        "border2_enabled": False, "border2_width": 1.2, "border2_inset": 1.5,
        "text": "平安", "text_height": 11.0, "relief": 1.2, "letter_spacing": 1.0,
        "icon": "none", "icon2": "none", "icon_size": 8, "plate_mode": False, "keyring": "top",
        "plate_color": "#1E4E79", "border_color": "#F2C94C", "text_color": "#F2F4F7", "icon_color": "#F2C94C",
        "font_id": "msyhbd.ttc#0", "thickness": 4.0,
    },
    "keyring_love": {
        "name": "钥匙扣 · 爱心圆牌", "shape": "circle", "width": 50, "height": 50, "corner_radius": 25,
        "border_width": 2.2, "border_height": 1.0, "border_inset": 2.6,
        "border2_enabled": False, "border2_width": 1.2, "border2_inset": 1.5,
        "text": "LOVE", "text_height": 10.0, "relief": 1.2, "letter_spacing": 1.5,
        "icon": "none", "icon2": "none", "icon_size": 8, "plate_mode": False, "keyring": "top",
        "plate_color": "#B23A48", "border_color": "#F7E3B0", "text_color": "#FFF3F5", "icon_color": "#F7E3B0",
        "font_id": "msyhbd.ttc#0", "thickness": 4.0,
    },
}

PLATE_TEMPLATES = ("plate_car", "plate_moto", "plate_hk_front", "plate_hk_rear", "plate_custom")
KEY_TEMPLATES = ("keytag_name", "keytag_long", "keyring_round", "keyring_love")

SHAPES = {"rounded_rect": "圆角矩形", "rect": "矩形", "circle": "圆形", "triangle": "三角形"}
ICONS = {"none": "无图标", "star": "五角星", "heart": "爱心", "crown": "皇冠", "prohibit": "禁止符号", "warning": "警告三角", "bolt": "闪电（高压）"}


def default_sign_params(template: str = "no_smoking") -> dict:
    t = SIGN_TEMPLATES.get(template, SIGN_TEMPLATES["no_smoking"])
    p = {
        "kind": "sign",
        "name": t["name"],
        "template": template,
        "shape": t["shape"],
        "width": float(t["width"]), "height": float(t["height"]), "thickness": float(t["thickness"]),
        "corner_radius": float(t["corner_radius"]),
        "border_enabled": True,
        "border_width": float(t["border_width"]), "border_height": float(t["border_height"]),
        "border_inset": float(t["border_inset"]),
        "text": t["text"], "font_id": t["font_id"], "font_path": "", "font_index": 0,
        "text_height": float(t["text_height"]), "relief": float(t["relief"]),
        "line_spacing": 1.3, "letter_spacing": 2.0,
        "icon": t["icon"], "icon_size": float(t["icon_size"]),
        "icon2": t.get("icon2", "none"),
        "border2_enabled": bool(t.get("border2_enabled", False)),
        "border2_width": float(t.get("border2_width", 1.6)),
        "border2_inset": float(t.get("border2_inset", 2.0)),
        "plate_mode": bool(t.get("plate_mode", False)),
        "keyring": t.get("keyring", ""),
        "relief_mode": "raised",      # raised 凸出浮雕 | inlay 镶嵌平齐 | engraved 凹刻内嵌
        "stand": {
            "enabled": False, "style": "rounded", "width": 0.0, "depth": 0.0,
            "height": 18.0, "radius": 8.0, "step_height": 6.0, "step_inset": 5.0, "color": "#2B3440",
            "wall": 2.4, "top_thickness": 2.4, "wire_hole_d": 5.0, "wire_hole_enabled": True,
        },
        "plate_color": t["plate_color"], "border_color": t["border_color"],
        "text_color": t["text_color"], "icon_color": t["icon_color"],
        "structure": "emboss",     # emboss 单体多色浮雕 | separate 嵌件（预留）
        "mounts": [],
        "printer_id": "bambu_a1",
        "export_layout": "assembly",
        "curve_tol": 0.03,
        "explode": 0.0,
    }
    return p


def apply_template(params: dict, template: str) -> dict:
    t = SIGN_TEMPLATES.get(template)
    if not t:
        return params
    p = dict(params)
    for k in ("shape", "width", "height", "thickness", "corner_radius", "border_width", "border_height",
              "border_inset", "text", "text_height", "relief", "icon", "icon_size", "plate_color",
              "border_color", "text_color", "icon_color", "font_id"):
        p[k] = t[k]
    for k, dv in (("icon2", "none"), ("border2_enabled", False), ("border2_width", 1.6),
                  ("border2_inset", 2.0), ("plate_mode", False), ("letter_spacing", 2.0), ("keyring", "")):
        p[k] = t.get(k, dv)
    p["template"] = template
    p["name"] = t["name"]
    return p


def _plate_line(face, text: str, th: float, ls: float, tol: float):
    """车牌专用单行文字布局：逐字等宽排列，空格按字高留白，分隔符“·”以小圆点真实几何生成。
    返回 (geom, missing, width)，几何以基线中点 y=0、左边界 x=0 排布。"""
    missing = []
    geoms = []
    x = 0.0
    for ch in text:
        if ch in (" ", "\u3000", "\t"):
            x += th * 0.30 + max(0.0, ls)
            continue
        if ch == "·":
            r = max(1.2, th * 0.105)
            dot = circle(x + r + th * 0.05, 0.0, r)
            geoms.append(dot)
            x += 2 * r + th * 0.10 + 2 * max(0.0, ls)
            continue
        entries, miss_ch = glyph_entries(face, ch, th, tol)
        for m in miss_ch:
            if m not in missing:
                missing.append(m)
        if not entries:
            continue
        g = entries[0].get("geom")
        if g is None or g.is_empty:
            continue
        b = g.bounds
        g = affinity.translate(g, xoff=x - b[0], yoff=-(b[1] + b[3]) / 2.0)
        geoms.append(g)
        x += (b[2] - b[0]) + max(0.0, ls)
    if not geoms:
        return MultiPolygon(), missing, 0.0
    merged = polygonal(unary_union(geoms))
    b = merged.bounds
    return merged, missing, b[2] - b[0]


# ---------------------------------------------------------------- 形状与图标

def _shape_geom(shape: str, w: float, h: float, r: float):
    if shape == "rect":
        return box(-w / 2, -h / 2, w / 2, h / 2)
    if shape == "rounded_rect":
        return rounded_rect(0, 0, w, h, r)
    if shape == "circle":
        return Point(0, 0).buffer(min(w, h) / 2.0, quad_segs=64)
    if shape == "triangle":
        # 等腰三角形，底边在下，顶点朝上；整体内接于 w×h，带圆角
        pts = [(-w / 2, -h / 2), (w / 2, -h / 2), (0, h / 2)]
        tri = Polygon(pts)
        r = max(0.0, min(r * 0.5, w * 0.1, h * 0.1))
        if r > 0.2:
            tri = safe_buffer(safe_buffer(tri, -r), r)
        return tri
    return rounded_rect(0, 0, w, h, r)


def _icon_geom(icon: str, size: float):
    """返回以 (0,0) 为中心的图标几何（外接框约 size×size）。"""
    s = size
    if icon == "prohibit":
        ring = annulus(0, 0, s * 0.5, s * 0.37)
        bar = box(-s * 0.56, -s * 0.065, s * 0.56, s * 0.065)
        bar = affinity.rotate(bar, -45, origin=(0, 0))
        bar = bar.intersection(circle(0, 0, s * 0.44))
        return unary_union([ring, bar])
    if icon == "warning":
        h = s * 0.92
        w = s * 1.02
        tri = Polygon([(-w / 2, -h / 2), (w / 2, -h / 2), (0, h / 2)])
        tri = safe_buffer(safe_buffer(tri, -s * 0.10), s * 0.02)
        inner = safe_buffer(safe_buffer(tri, -s * 0.055), -s * 0.01)
        outer_ring = tri.difference(inner)
        bar = box(-s * 0.045, -s * 0.16, s * 0.045, s * 0.14)
        bar = bar.intersection(tri)
        dot = circle(0, -s * 0.26, s * 0.055)
        return unary_union([outer_ring, bar, dot])
    if icon == "bolt":
        pts = [(0.08, 0.5), (-0.30, -0.04), (-0.04, -0.04), (-0.16, -0.5), (0.30, 0.08), (0.04, 0.08), (0.20, 0.5)]
        poly = Polygon([(x * s, y * s) for x, y in pts])
        return safe_buffer(safe_buffer(poly, -s * 0.01), s * 0.01)
    if icon == "star":
        pts = []
        for i in range(10):
            ang = math.pi / 2 + i * math.pi / 5
            rr = s * 0.5 if i % 2 == 0 else s * 0.21
            pts.append((rr * math.cos(ang), rr * math.sin(ang)))
        poly = Polygon(pts)
        return safe_buffer(safe_buffer(poly, -s * 0.02), s * 0.04)
    if icon == "heart":
        r = s * 0.26
        l = Point(-r * 0.95, r * 0.55).buffer(r, quad_segs=20)
        rr_ = Point(r * 0.95, r * 0.55).buffer(r, quad_segs=20)
        tri = Polygon([(-r * 1.86, r * 0.25), (r * 1.86, r * 0.25), (0, -s * 0.48)])
        g = unary_union([l, rr_, safe_buffer(tri, -r * 0.25)])
        g = safe_buffer(unary_union([l, rr_, tri]), -s * 0.015)
        return g
    if icon == "crown":
        pts = [(-0.5, -0.32), (0.5, -0.32), (0.56, 0.30), (0.26, 0.02), (0.0, 0.46), (-0.26, 0.02), (-0.56, 0.30)]
        base = Polygon([(x * s, y * s) for x, y in pts])
        bar = box(-s * 0.5, -s * 0.46, s * 0.5, -s * 0.3)
        g = unary_union([base, bar])
        g = safe_buffer(safe_buffer(g, -s * 0.03), s * 0.03)
        return g
    return MultiPolygon()


def build_sign(params: dict, printer: dict | None = None, progress=None, cancel=None) -> ModelResult:
    t0 = time.perf_counter()
    res = ModelResult(engine="sign", params_hash=params_hash(params))

    def tick(p, msg):
        if progress:
            progress(p, msg)

    tick(0.05, "构建标牌底板…")
    W = float(params.get("width", 260))
    H = float(params.get("height", 140))
    T = float(params.get("thickness", 3.0))
    shape = params.get("shape", "rounded_rect")
    cr = float(params.get("corner_radius", 10))
    relief = float(params.get("relief", 1.4))
    plate_geo = _shape_geom(shape, W, H, cr)
    if plate_geo.is_empty or geom_area(plate_geo) < 10:
        res.issues.append(Issue("error", "plate_empty", "标牌底板尺寸无效。", hint="请增大长度/宽度。"))
        res.ok = False
        return res

    # ---- 安装孔位（letter=0）
    mounts = [m for m in params.get("mounts", []) if m.get("enabled", True)]
    full_holes, pockets = [], []
    hole_centers = []
    for mi, m in enumerate(mounts):
        mtype = m.get("type", "through")
        mx, my = float(m.get("x", 0.0)), float(m.get("y", 0.0))
        dia = float(m.get("diameter", 3.4))
        r = max(dia / 2.0, 0.3)
        nm = m.get("label") or f"{HOLE_TYPES.get(mtype, mtype)} #{mi + 1}"
        if mtype in ("through", "wire", "custom", "counterbore", "keyhole"):
            full_holes.append(circle(mx, my, r))
            hole_centers.append((mx, my, r, nm))
            if mtype == "counterbore":
                cbr = max(float(m.get("cb_diameter", dia * 1.8)) / 2.0, r + 0.2)
                pockets.append((circle(mx, my, cbr), float(m.get("cb_depth", 1.2))))
        elif mtype == "magnet":
            pockets.append((circle(mx, my, r), float(m.get("depth", 1.2))))
            hole_centers.append((mx, my, r, nm))
        elif mtype == "post":
            res.issues.append(Issue("warning", "sign_post", "警示牌暂不支持螺丝柱，已忽略该项。"))
        cg = circle(mx, my, r)
        if not plate_geo.contains(cg):
            res.issues.append(Issue("warning", "hole_outside", f"{nm} 超出标牌轮廓范围。", hint="将孔位移至底板内部。"))
        elif cg.distance(plate_geo.boundary) < 0.8:
            res.issues.append(Issue("warning", "hole_near_edge", f"{nm} 距边缘过近，剩余壁厚不足。", hint="将孔位移向内侧。"))

    # ---- 底板开孔准备（底板在特征几何确定后统一生成，支持凸出 / 镶嵌 / 凹刻）
    hole_union = unary_union(full_holes) if full_holes else None
    plate_cut = plate_geo.difference(hole_union) if hole_union is not None else plate_geo

    # ---- 边框（凸起环 / 镶嵌环）+ 可选装饰内边框
    border_ring = MultiPolygon()
    border_height_val = 0.0
    border2_ring = MultiPolygon()
    content = safe_buffer(plate_geo, -max(4.0, min(W, H) * 0.05))
    if params.get("border_enabled", True):
        bw = float(params.get("border_width", 4))
        bh = float(params.get("border_height", 1.2))
        inset = float(params.get("border_inset", 7))
        outer = safe_buffer(plate_geo, -inset)
        inner = safe_buffer(outer, -bw) if bw > 0 else outer
        ring = outer.difference(inner) if not inner.is_empty else outer
        if not ring.is_empty and geom_area(ring) > 0.5:
            border_ring = ring
            border_height_val = bh
            content = inner if not inner.is_empty else safe_buffer(outer, -bw * 0.5)
        else:
            content = safe_buffer(plate_geo, -(inset + bw))
    inner_safe = content
    if params.get("border2_enabled", False):
        b2w = float(params.get("border2_width", 1.6))
        b2i = float(params.get("border2_inset", 2.0))
        o2 = safe_buffer(content, -b2i)
        i2 = safe_buffer(o2, -b2w) if b2w > 0 else o2
        ring2 = o2.difference(i2) if not i2.is_empty else o2
        if not ring2.is_empty and geom_area(ring2) > 0.3:
            border2_ring = ring2
            inner_safe = i2 if not i2.is_empty else safe_buffer(o2, -b2w * 0.5)

    # ---- 图标与文字布局
    icon = params.get("icon", "none")
    icon2 = params.get("icon2", "none")
    icon_size = float(params.get("icon_size", 60))
    icon_geo = _icon_geom(icon, icon_size) if icon != "none" else MultiPolygon()
    icon2_geo = _icon_geom(icon2, icon_size) if icon2 != "none" else MultiPolygon()
    text = str(params.get("text", "")).strip()
    th = float(params.get("text_height", 30))
    finfo = font_by_id(params.get("font_id") or "msyh.ttc#0") or {"path": "", "index": 0}
    face = get_face(finfo["path"], int(finfo.get("index", 0)))
    plate_mode = bool(params.get("plate_mode", False))
    ls_val = float(params.get("letter_spacing", 2.0))
    tol_val = float(params.get("curve_tol", 0.03))
    text_geo = MultiPolygon()
    tb = None
    if text:
        if plate_mode:
            # ---- 车牌排版：逐字排布 + 小圆点分隔符；超出可用宽度时自动等比缩小字号
            avail_all = inner_safe.bounds if not inner_safe.is_empty else (-W / 2.0, -H / 2.0, W / 2.0, H / 2.0)
            reserve_side = (icon_size + 16.0) if icon != "none" else 0.0
            reserve_side2 = (icon_size + 16.0) if icon2 != "none" else 0.0
            avail_w = max(40.0, (avail_all[2] - avail_all[0]) - 2 * 6.0 - reserve_side - reserve_side2)
            th_use = th
            g_txt, missing, tw = _plate_line(face, text, th_use, ls_val, tol_val)
            if tw > avail_w and tw > 0:
                th_use = max(8.0, th_use * avail_w / tw)
                g_txt, missing, tw = _plate_line(face, text, th_use, ls_val, tol_val)
                res.issues.append(Issue("info", "plate_text_scaled", f"车牌文字已自动缩放至 {th_use:.1f} mm 高以适应版心宽度。"))
            text_geo = g_txt
            tb = text_geo.bounds if not text_geo.is_empty else None
        else:
            entries, missing = glyph_entries(face, text, th, tol_val)
            placed, _ = layout_letters(entries, ls_val, float(params.get("line_spacing", 1.3)), "center")
            if placed:
                text_geo = unary_union([p["geom"] for p in placed])
                tb = text_geo.bounds
        if missing:
            res.issues.append(Issue("warning", "glyph_missing", f"字体缺少字符：{'、'.join(missing)}，已跳过。",
                                    hint="请更换字体。"))
    avail = inner_safe.bounds if not inner_safe.is_empty else (-W / 2.0, -H / 2.0, W / 2.0, H / 2.0)
    cy_mid = (avail[1] + avail[3]) / 2.0
    cx_mid = (avail[0] + avail[2]) / 2.0

    if plate_mode:
        # 车牌：主文字居中，左右两侧放置装饰图标（icon / icon2）
        half_tw = 0.0
        if not text_geo.is_empty and tb:
            tw_ = tb[2] - tb[0]
            text_geo = transform_geom(text_geo, dx=cx_mid - (tb[0] + tb[2]) / 2.0, dy=cy_mid - (tb[1] + tb[3]) / 2.0)
            half_tw = tw_ / 2.0
        for tag, g in (("left", icon_geo), ("right", icon2_geo)):
            if g.is_empty:
                continue
            gb = g.bounds
            isz_w = gb[2] - gb[0]
            if tag == "left":
                gx = cx_mid - half_tw - 8.0 - isz_w / 2.0
            else:
                gx = cx_mid + half_tw + 8.0 + isz_w / 2.0
            if gx - isz_w / 2.0 < avail[0] + 2.0:
                gx = avail[0] + 2.0 + isz_w / 2.0
            if gx + isz_w / 2.0 > avail[2] - 2.0:
                gx = avail[2] - 2.0 - isz_w / 2.0
            placed_g = transform_geom(g, dx=gx - (gb[0] + gb[2]) / 2.0, dy=cy_mid - (gb[1] + gb[3]) / 2.0)
            if tag == "left":
                icon_geo = placed_g
            else:
                icon2_geo = placed_g
    else:
        # 标牌排版：图标在上、文字在下，整体在可用区域内居中
        ib = icon_geo.bounds if not icon_geo.is_empty else None
        gap = 10.0 if (ib and tb) else 0.0
        block_h = (ib[3] - ib[1] if ib else 0.0) + gap + (tb[3] - tb[1] if tb else 0.0)
        cy_top = cy_mid + block_h / 2.0
        if shape == "triangle":
            cy_top -= H * 0.09
        y_cursor = cy_top
        if ib:
            icon_geo = transform_geom(icon_geo, dx=0.0, dy=y_cursor - ib[3])
            y_cursor -= (ib[3] - ib[1]) + gap
        if tb:
            text_geo = transform_geom(text_geo, dx=0.0, dy=y_cursor - tb[3])

    # ---- 汇总彩色特征（边框 / 内边框 / 图标 / 文字），按浮雕方式生成
    relief_mode = params.get("relief_mode", "raised")
    border_color = params.get("border_color", "#2F7BFF")
    icon_color = params.get("icon_color", "#2F7BFF")
    text_color = params.get("text_color", "#F2F4F7")
    raised = relief_mode == "raised"
    features = []
    if not border_ring.is_empty and geom_area(border_ring) > 0.5:
        features.append({"id": "S:border", "name": "凸起边框" if raised else "边框", "geo": border_ring,
                         "color": border_color, "height": max(0.6, border_height_val), "icon": "face"})
    if not border2_ring.is_empty and geom_area(border2_ring) > 0.3:
        features.append({"id": "S:border2", "name": "装饰内边框", "geo": border2_ring, "color": border_color,
                         "height": max(0.5, relief * 0.75), "icon": "face"})
    for pid_icon, g_icon, iname in (("S:icon", icon_geo, icon), ("S:icon2", icon2_geo, icon2)):
        if g_icon.is_empty:
            continue
        ig = g_icon
        if not inner_safe.is_empty and not inner_safe.contains(ig):
            clip = ig.intersection(inner_safe)
            if geom_area(clip) > 0.2:
                ig = clip
        if geom_area(ig) > 0.2:
            features.append({"id": pid_icon, "name": f"装饰图标（{ICONS.get(iname, iname)}）", "geo": ig,
                             "color": icon_color, "height": relief * 0.9, "icon": "spark"})
    if not text_geo.is_empty:
        tg = text_geo
        if not inner_safe.is_empty and not inner_safe.contains(tg):
            clip = tg.intersection(inner_safe)
            if geom_area(clip) < geom_area(tg) * 0.6:
                res.issues.append(Issue("warning", "text_overflow",
                                        "文字超出标牌边框/底板范围，部分笔画被裁剪或悬空。",
                                        hint="减小文字高度、减少行数或增大标牌尺寸。"))
            tg_clip = clip
        else:
            tg_clip = tg
        if geom_area(tg_clip) > 0.2:
            features.append({"id": "S:text", "name": "凸起文字" if raised else "文字", "geo": tg_clip,
                             "color": text_color, "height": relief, "icon": "letters"})

    # ---- 底板（带安装孔/凹槽；镶嵌/凹刻模式下把彩色图形从底板顶面真实挖出）
    all_cuts = [(g, max(0.05, min(float(d), T))) for g, d in pockets]
    insert_specs = []
    if not raised:
        max_depth_allowed = max(0.5, T - 1.0)
        ds = []
        for f in features:
            d = max(0.5, min(float(f["height"]), max_depth_allowed))
            f["depth"] = d
            ds.append(d)
        min_d = min(ds) if ds else 1.0
        recess = 0.0 if relief_mode == "inlay" else min(0.45, max(0.1, min_d * 0.4))
        for f in features:
            all_cuts.append((f["geo"], f["depth"]))
            insert_specs.append((f, f["depth"], recess))
        if relief_mode == "engraved":
            res.issues.append(Issue("info", "engraved_mode",
                                    f"已启用凹刻内嵌：彩色图形作为独立零件嵌入底板顶面，表面低于底板 {recess:.2f} mm。"))
        else:
            res.issues.append(Issue("info", "inlay_mode",
                                    "已启用镶嵌平齐：彩色图形作为独立零件嵌入底板顶面，与底板表面齐平（真实布尔挖槽 + 独立色块）。"))
    meshes = []
    if all_cuts:
        zs = sorted(set([0.0, T] + [round(T - d, 4) for _, d in all_cuts]))
        zs = [z for z in zs if 0.0 <= z <= T]
        for k in range(len(zs) - 1):
            z0, z1 = zs[k], zs[k + 1]
            if z1 - z0 < 1e-5:
                continue
            cut = [g for g, d in all_cuts if (T - d) <= z0 + 1e-6]
            geo = plate_cut.difference(unary_union(cut)) if cut else plate_cut
            if geom_area(geo) > 0.1:
                meshes.append(extrude_geom(geo, z0, z1))
    else:
        meshes.append(extrude_geom(plate_cut, 0.0, T))
    plate_mesh = union_solids(meshes) if len(meshes) > 1 else (meshes[0] if meshes else EMPTY_MESH)
    res.parts.append(Part("S:plate", 0, "base", "标牌底板", plate_mesh,
                          params.get("plate_color", "#2B3440"), printable=True,
                          meta={"char": "标牌", "icon": "box"}))
    # ---- 特征零件（凸出 / 镶嵌 / 凹刻）
    if raised:
        for f in features:
            pm = extrude_geom(f["geo"], T, T + float(f["height"]))
            if not pm.is_empty:
                res.parts.append(Part(f["id"], 0, "base", f["name"], pm, f["color"], printable=True,
                                      meta={"char": "标牌", "icon": f["icon"]}))
    else:
        for f, depth, recess in insert_specs:
            z0 = T - depth
            z1 = max(z0 + 0.25, T - recess)
            z1 = min(z1, T)
            pm = extrude_geom(f["geo"], z0, z1)
            if not pm.is_empty:
                suffix = "（镶嵌）" if recess <= 1e-6 else "（凹刻）"
                res.parts.append(Part(f["id"], 0, "base", f["name"] + suffix, pm, f["color"], printable=True,
                                      meta={"char": "标牌", "icon": f["icon"]}))

    # ---- 空心立牌灯箱底座（可选：标牌立起；底座内部空心、开口在最下方；底座与标牌连接处有接线孔）
    stand = params.get("stand") or {}
    if stand.get("enabled") and res.parts:
        sh = max(8.0, float(stand.get("height", 18.0)))
        sw = float(stand.get("width", 0.0) or 0.0)
        sd = float(stand.get("depth", 0.0) or 0.0)
        sr = max(0.0, float(stand.get("radius", 8.0)))
        sstyle = stand.get("style", "rounded")
        step_h = float(stand.get("step_height", 6.0))
        step_in = float(stand.get("step_inset", 5.0))
        wall_t = max(1.2, float(stand.get("wall", 2.4)))
        top_t = max(1.2, float(stand.get("top_thickness", 2.4)))
        tmax = max((pp.mesh.bounds()[5] for pp in res.parts if not pp.mesh.is_empty), default=T)
        if sw <= 0:
            sw = W + 40.0
        if sd <= 0:
            sd = tmax + 16.0
        if sd < tmax + 2.0:
            res.issues.append(Issue("warning", "stand_shallow", f"底座深度 {sd:.0f} mm 接近标牌厚度 {tmax:.0f} mm，立牌稳定性不足。",
                                    hint="建议底座深度 ≥ 标牌厚度 + 16 mm。"))
            sd = tmax + 2.0
        if sh < top_t + 6.0:
            sh = top_t + 6.0
        R = ((1.0, 0.0, 0.0), (0.0, 0.0, -1.0), (0.0, 1.0, 0.0))
        for pp in res.parts:
            if not pp.mesh.is_empty:
                pp.mesh = transform_mesh(pp.mesh, R, (0.0, 0.0, sh + H / 2.0))
                pp.edge_mesh = None
        base_cy = -tmax / 2.0
        cuts = []
        if stand.get("wire_hole_enabled", True):
            wr = max(0.8, float(stand.get("wire_hole_d", 5.0)) / 2.0)
            for k, fx in enumerate((-W * 0.25, W * 0.25)):
                cuts.append(circle(fx, base_cy, wr))
                res.mounts.append({"id": f"S:joint:{k + 1}", "type": "stand_wire", "x": float(fx), "y": float(base_cy),
                                   "diameter": 2 * wr, "_letter": 0, "_auto": True,
                                   "_name": f"灯箱底座接线孔 #{k + 1}"})

        def _ring2(outer, inset):
            inner = safe_buffer(outer, -inset)
            return outer.difference(inner) if not inner.is_empty else outer

        layers = []
        if sstyle == "stepped" and sh > step_h + top_t + 4.0 and sw > 2 * step_in + 10 and sd > 2 * step_in + 6:
            o1 = rounded_rect(0.0, base_cy, sw, sd, sr)
            o2 = rounded_rect(0.0, base_cy, sw - 2 * step_in, sd - 2 * step_in, max(0.0, sr - step_in * 0.5))
            layers.append(extrude_geom(_ring2(o1, wall_t), 0.0, sh - step_h))
            layers.append(extrude_geom(_ring2(o2, wall_t), sh - step_h, sh - top_t))
            top_geo = o2
        else:
            o1 = rounded_rect(0.0, base_cy, sw, sd, sr if sstyle == "rounded" else 0.0)
            layers.append(extrude_geom(_ring2(o1, wall_t), 0.0, sh - top_t))
            top_geo = o1
        top_plate = top_geo.difference(unary_union(cuts)) if cuts else top_geo
        if geom_area(top_plate) < 1.0:
            top_plate = top_geo
        layers.append(extrude_geom(top_plate, sh - top_t, sh))
        st_mesh = union_solids(layers)
        if not st_mesh.is_empty:
            res.parts.append(Part("S:stand", 0, "base", "空心立牌灯箱底座", st_mesh,
                                  stand.get("color", "#2B3440"), printable=True,
                                  meta={"char": "标牌", "icon": "bed", "hollow": True}))

    for mi, m in enumerate(mounts):
        mm = dict(m)
        mm["_index"] = mi
        mm["_letter"] = 0
        mm["_name"] = m.get("label") or f"{HOLE_TYPES.get(m.get('type', 'through'), m.get('type'))} · 标牌"
        res.mounts.append(mm)

    # 螺钉孔/磁铁槽若压在文字或边框上则警告
    for hx, hy, hr, hn in hole_centers:
        if not text_geo.is_empty and text_geo.contains(Point(hx, hy)):
            res.issues.append(Issue("warning", "hole_text_overlap", f"{hn} 与凸起文字位置重叠。",
                                    hint="调整孔位或文字高度/内容。"))
        if not icon_geo.is_empty and icon_geo.contains(Point(hx, hy)):
            res.issues.append(Issue("warning", "hole_icon_overlap", f"{hn} 与图标位置重叠。",
                                    hint="调整孔位或图标大小。"))

    # ---- 校验与统计
    all_min = [1e9, 1e9, 1e9]
    all_max = [-1e9, -1e9, -1e9]
    total_tris = 0
    for p in res.parts:
        if p.mesh.is_empty:
            continue
        b = p.mesh.bounds()
        for k in range(3):
            all_min[k] = min(all_min[k], b[k]); all_max[k] = max(all_max[k], b[k + 3])
        total_tris += p.mesh.tri_count
        wt = check_watertight_any(p.mesh)
        p.watertight = wt["watertight"]
        if not wt["watertight"]:
            res.issues.append(Issue("error", "mesh_not_watertight",
                                    f"零件“{p.name}”网格不水密（开放边 {wt['open_edges']}）。",
                                    part_id=p.id, hint="请调整尺寸后重试。"))
    if all_max[0] > all_min[0]:
        res.bounds = tuple(all_min) + tuple(all_max)
        res.size = (all_max[0] - all_min[0], all_max[1] - all_min[1], all_max[2])
        res.letters = [{"index": 0, "char": params.get("name", "标牌"), "x": 0, "y": 0, "w": W, "h": H, "row": 0, "geom": plate_geo}]
        if printer:
            px, py, pz = printer.get("x", 256), printer.get("y", 256), printer.get("z", 256)
            sm = float(printer.get("margin", 0) or 0)
            if res.size[0] > px - 2 * sm + 0.01 or res.size[1] > py - 2 * sm + 0.01:
                res.issues.append(Issue("warning", "printer_xy",
                                        f"标牌尺寸 {res.size[0]:.0f} × {res.size[1]:.0f} mm 超出 {printer.get('name', '打印机')} 平台可用范围。",
                                        hint="增大底板可在切片软件中分件打印，或换用更大平台。"))
            if res.size[2] > pz - 2 * sm + 0.01:
                res.issues.append(Issue("warning", "printer_z", f"标牌总高 {res.size[2]:.1f} mm 超出打印机 Z 轴范围。"))
    res.size = tuple(round(v, 2) for v in res.size)
    res.ok = len(res.errors) == 0
    res.stats = {"ms": round((time.perf_counter() - t0) * 1000, 1), "triangles": total_tris,
                 "parts": len(res.parts), "letters": 1, "leds": 0, "mounts": len(mounts)}
    tick(1.0, "完成")
    return res
