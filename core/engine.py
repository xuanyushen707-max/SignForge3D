"""SignForge 3D 参数化建模引擎（发光字）：字形 -> 底壳 / 透光面板 / LED安装件 / 安装孔位。

所有几何均为真实可打印的三维实体（单位 mm，Z 轴向上，背面位于 Z=0）。
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import time
import uuid
from dataclasses import dataclass, field
from typing import Callable

import numpy as np
from shapely import affinity
from shapely.geometry import Polygon, MultiPolygon, Point, LineString, box
from shapely.ops import unary_union

from .fonts import get_face, font_by_id, glyph_entries
from .geom2d import (polygonal, safe_buffer, polygons_list, circle, rounded_rect,
                     annulus, transform_geom, geom_area)
from .ridge import ridge_mesh
from .mesh import (Mesh, EMPTY_MESH, extrude_polygon, extrude_geom, merge_meshes,
                   union_solids, check_watertight, check_watertight_any, feature_edges, mesh_signed_volume,
                   subtract_cylinders, transform_mesh)

MIN_WALL = 0.8          # 可打印最小壁厚（mm）
DEFAULT_LETTER_COLORS = {
    "base": "#2C8EC4",
    "face": "#D7F3FF",
    "led_seat": "#E9EEF4",
    "led_ref": "#FFD166",
    "post": "#2C8EC4",
}

HOLE_TYPES = {
    "through": "普通圆形通孔",
    "counterbore": "沉头螺丝孔",
    "wire": "走线孔",
    "magnet": "背部磁铁槽",
    "keyhole": "钥匙孔式挂孔",
    "post": "螺丝柱 / 螺丝座",
    "custom": "自定义孔位",
}


# ---------------------------------------------------------------- 数据结构

@dataclass
class Issue:
    level: str            # error | warning | info
    code: str
    message: str
    letter: int | None = None
    part_id: str | None = None
    hint: str = ""

    def to_dict(self):
        return {"level": self.level, "code": self.code, "message": self.message,
                "letter": self.letter, "part_id": self.part_id, "hint": self.hint}


@dataclass
class Part:
    id: str
    letter: int | None
    kind: str             # base | face | led_seat | led_ref | post
    name: str
    mesh: Mesh
    color: str
    printable: bool = True
    translucent: bool = False
    emissive: bool = False
    explode_factor: float = 0.0
    edge_mesh: np.ndarray | None = None
    meta: dict = field(default_factory=dict)
    watertight: bool = True

    def edges(self) -> np.ndarray:
        if self.edge_mesh is None:
            self.edge_mesh = feature_edges(self.mesh) if not self.mesh.is_empty else np.zeros((0, 2, 3), dtype=np.float32)
        return self.edge_mesh


@dataclass
class ModelResult:
    engine: str = "letters"
    parts: list = field(default_factory=list)
    issues: list = field(default_factory=list)
    letters: list = field(default_factory=list)       # {index,char,x,y,w,h,row}
    leds: list = field(default_factory=list)          # {id,letter,x,y,rot,type,w,h,color,auto}
    mounts: list = field(default_factory=list)        # 参数中的孔位 + marker 位置
    size: tuple = (0.0, 0.0, 0.0)                     # W, H, Z(mm)
    bounds: tuple = (0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
    stats: dict = field(default_factory=dict)
    ok: bool = True
    params_hash: str = ""
    stand_info: dict | None = None

    @property
    def errors(self):
        return [i for i in self.issues if i.level == "error"]

    @property
    def warnings(self):
        return [i for i in self.issues if i.level == "warning"]

    def part(self, pid):
        for p in self.parts:
            if p.id == pid:
                return p
        return None


# ---------------------------------------------------------------- 默认参数

def default_letter_params() -> dict:
    return {
        "kind": "letters",
        "name": "未命名发光字",
        "text": "羽电",
        "font_id": "msyhbd.ttc#0",
        "font_path": "", "font_index": 0,
        "height": 120.0,
        "letter_spacing": 8.0,
        "line_spacing": 1.25,
        "align": "center",
        "arc_enabled": False,
        "arc_radius": 300.0,
        "arc_dir": "up",
        "sharp_enabled": False,
        "sharp_length": 5.0,
        "scale": 1.0,
        "depth": 32.0,
        "wall": 2.4,
        "back_thickness": 2.0,
        "structure": "friction",
        "face_thickness": 2.0,
        "face_embed": 1.2,
        "rebate": 1.2,
        "clearance": 0.20,
        "ribs": False,
        "rib_thickness": 1.2,
        "rib_spacing": 18.0,
        "base_color": DEFAULT_LETTER_COLORS["base"],
        "face_color": DEFAULT_LETTER_COLORS["face"],
        "led_seat_color": DEFAULT_LETTER_COLORS["led_seat"],
        "led_ref_color": DEFAULT_LETTER_COLORS["led_ref"],
        "translucent_preview": True,
        "part_colors": {},
        "led": {
            "enabled": True,
            "length": 25.0,           # LED 灯条长度（mm）
            "width": 6.0,             # LED 灯条宽度（mm）
            "height": 3.0,            # LED 灯条高度（mm）
            "tolerance": 0.30,        # 灯条与卡扣之间的安装间隙（单侧 / 顶部）
            "clip_wall": 1.4,         # 卡扣两侧夹壁厚度
            "clip_width": 4.0,        # 卡扣沿灯条长度方向的宽度
            "clip_bridge": 1.4,       # 倒钩高度（卡柱顶部单向倒钩的竖向高度）
            "grip": 0.8,              # 倒钩卡紧量（倒钩伸过灯条侧边的水平距离）
            "clips_per_strip": 2,     # 每根灯条的卡扣数量（1-4）
            "spacing": 8.0,           # 相邻灯条间距（沿字腔长轴）
            "margin": 1.5,            # 灯条/卡扣到内腔壁的安全距离
            "preview_color": "#FFD166",
            "mode": "auto",           # auto | manual
            "layout": {},             # {"0": [{"x":..,"y":..,"rot":0}, ...]}
        },
        "side_holes": [],             # 侧面引线孔：[{"id","letter","x","y","z","nx","ny","diameter","enabled"}]
        "stand": {
            "enabled": False,         # 立牌底座
            "style": "rounded",       # rounded | box | stepped
            "width": 0.0,             # 0 = 自动（文字总宽 + 40 mm）
            "depth": 0.0,             # 0 = 自动（底壳深度 + 16 mm）
            "height": 22.0,
            "radius": 10.0,
            "step_height": 8.0,
            "step_inset": 6.0,
            "color": "#2B3440",
            "wall": 2.4,              # 空心底座侧壁厚度
            "top_thickness": 2.4,     # 空心底座顶板厚度
            "wire_hole_d": 5.0,       # 底座与字连接处接线孔直径
            "wire_hole_enabled": True,
        },
        "mounts": [],
        "printer_id": "bambu_a1",
        "export_layout": "assembly",  # assembly | flat
        "import_outline": "", "import_outline_name": "", "import_outline_scale": 1.0,
        "curve_tol": 0.03,
        "explode": 0.0,
    }


def deep_copy_params(params: dict) -> dict:
    return copy.deepcopy(params)


def params_hash(params: dict) -> str:
    # 忽略仅影响显示的字段
    p = copy.deepcopy(params)
    for k in ("explode", "name"):
        p.pop(k, None)
    blob = json.dumps(p, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.md5(blob.encode("utf-8")).hexdigest()[:16]


# ---------------------------------------------------------------- 布局

def layout_letters(entries: list[dict], spacing: float, line_spacing: float, align: str = "center"):
    """按行排布字形（每个字形局部中心为 0,0）。返回 (placed, row_widths)。"""
    rows: dict[int, list[dict]] = {}
    for e in entries:
        if e.get("space") or e.get("missing"):
            continue
        rows.setdefault(e["line"], []).append(e)
    placed = []
    row_heights = []
    for li in sorted(rows.keys()):
        row = rows[li]
        row_h = max(g["h"] for g in row)
        total_w = sum(g["w"] for g in row) + spacing * (len(row) - 1)
        row_heights.append((row_h, total_w))
    total_h = sum(h for h, _ in row_heights) + spacing * max(0, len(row_heights) - 1)
    y_cursor = total_h / 2.0
    out_rows = []
    for ri, li in enumerate(sorted(rows.keys())):
        row = rows[li]
        row_h, total_w = row_heights[ri]
        if align == "left":
            x_cursor = -max(w for _, w in row_heights) / 2.0
        elif align == "right":
            x_cursor = max(w for _, w in row_heights) / 2.0 - total_w
        else:
            x_cursor = -total_w / 2.0
        y_center = y_cursor - row_h / 2.0
        for g in row:
            cx = x_cursor + g["w"] / 2.0
            placed.append({
                "char": g["char"], "geom": transform_geom(g["geom"], dx=cx, dy=y_center),
                "x": cx, "y": y_center, "w": g["w"], "h": g["h"], "row": ri,
            })
            x_cursor += g["w"] + spacing
        y_cursor -= row_h + spacing
        out_rows.append(total_w)
    return placed, out_rows


# ---------------------------------------------------------------- LED 布局算法

def _point_strip_distance(cx: float, cy: float, rot_deg: float, L: float, W: float, px: float, py: float) -> float:
    """点到旋转矩形（灯条外框）的最短距离。"""
    a = math.radians(-rot_deg)
    dx, dy = px - cx, py - cy
    lx = dx * math.cos(a) - dy * math.sin(a)
    ly = dx * math.sin(a) + dy * math.cos(a)
    qx = max(abs(lx) - L / 2.0, 0.0)
    qy = max(abs(ly) - W / 2.0, 0.0)
    return math.hypot(qx, qy)


def _bar_auto_layout(O_low, L: float, W: float, tol: float, clip_wall: float, spacing: float, margin: float,
                     hole_centers):
    """灯条自动布局：对字腔每个连通区域取最小旋转外接矩形方向，在内缩安全边距的区域内
    网格搜索可完整容纳灯条（含卡扣）的位置，由中心向外贪心放置。返回 (instances, notes)。"""
    notes = []
    insts = []
    need_w = W + 2 * (tol + clip_wall)
    skipped = 0
    for poly in sorted(polygons_list(O_low), key=lambda p: -p.area):
        if poly.area < 25:
            continue
        inner = safe_buffer(poly, -max(margin, 0.01))
        if inner.is_empty:
            skipped += 1
            continue
        try:
            mrr = poly.minimum_rotated_rectangle
            cs = list(mrr.exterior.coords)[:4]
            e1 = (cs[1][0] - cs[0][0], cs[1][1] - cs[0][1])
            e2 = (cs[2][0] - cs[1][0], cs[2][1] - cs[1][1])
            l1 = math.hypot(*e1)
            l2 = math.hypot(*e2)
            long_v = e1 if l1 >= l2 else e2
            ang = math.atan2(long_v[1], long_v[0])
        except Exception:
            ang = 0.0
        rot = math.degrees(ang)
        while rot > 90:
            rot -= 180
        while rot < -90:
            rot += 180
        box_local = box(-L / 2.0, -need_w / 2.0, L / 2.0, need_w / 2.0)
        c0 = poly.centroid
        minx, miny, maxx, maxy = inner.bounds
        step = max(2.0, min(L / 4.0, 4.0))
        nx = max(1, int((maxx - minx) / step) + 1)
        ny = max(1, int((maxy - miny) / step) + 1)
        if nx * ny > 4000:
            step = max(step, math.sqrt((maxx - minx) * (maxy - miny) / 3500.0))
            nx = max(1, int((maxx - minx) / step) + 1)
            ny = max(1, int((maxy - miny) / step) + 1)
        cands = []
        inner_b = inner.buffer(0.02)
        for ix in range(nx):
            px = minx + ix * step
            for iy in range(ny):
                py = miny + iy * step
                if not inner_b.contains(Point(px, py)):
                    continue
                sp = transform_geom(box_local, dx=px, dy=py, rot_deg=rot)
                if inner_b.contains(sp):
                    cands.append((px, py))
        if not cands:
            skipped += 1
            continue
        cands.sort(key=lambda q: (q[0] - c0.x) ** 2 + (q[1] - c0.y) ** 2)
        accepted = []
        min_gap = L + spacing
        for (px, py) in cands:
            if any((px - qx) ** 2 + (py - qy) ** 2 < min_gap * min_gap for qx, qy in accepted):
                continue
            ok = True
            for hx, hy, hr, _ in hole_centers:
                if _point_strip_distance(px, py, rot, L, need_w, hx, hy) < hr + 0.8:
                    ok = False
                    break
            if not ok:
                continue
            accepted.append((px, py))
            if len(accepted) >= 16:
                break
        if not accepted:
            skipped += 1
            continue
        for (px, py) in accepted:
            insts.append({"x": float(px), "y": float(py), "rot": float(rot), "auto": True})
    if skipped and insts:
        notes.append(f"有 {skipped} 处字腔较窄/较短，未放置 {L:.0f}×{W:.0f} mm 灯条（可减小灯条尺寸或手动放置）。")
    return insts, notes


def _bar_clips_mesh(gx: float, gy: float, rot: float, L: float, W: float, H: float, tol: float,
                    clip_w: float, clip_wall: float, barb_h: float, grip: float, n_clips: int, b: float,
                    cavity=None):
    """单边单向锁紧卡扣（悬臂倒钩式）：
    在灯条两侧各立一根卡柱，柱顶带朝向灯条的单向倒钩（斜面导入 + 水平锁紧肩）。
    灯条自上而下压入时被斜面撑开，越过后倒钩回弹扣住灯条顶边 —— 只能下压、不能上拔（单向锁紧）。
    横截面（跨宽 x 高度）以 2D 轮廓建模后沿灯条长度方向拉伸，再变换到灯条位置。"""
    cw = min(clip_w, max(2.0, L - 1.2))
    span = max(0.0, L - cw - 1.6)
    if n_clips <= 1 or span < 1.0:
        xs = [0.0]
    else:
        xs = [-span / 2.0 + span * i / (n_clips - 1) for i in range(n_clips)]
    x0 = W / 2.0 + tol                    # 卡柱内侧面（与灯条侧边留 tol 间隙）
    x1 = x0 + clip_wall                   # 卡柱外侧面
    lip = tol + max(0.15, float(grip))    # 倒钩尖端到灯条中心的距离（伸出灯条侧边 grip）
    y_base = H + tol                      # 倒钩下沿（水平锁紧肩高度，扣在灯条顶边上）
    y_top = y_base + max(0.6, float(barb_h))
    # 右侧卡柱轮廓（x=跨宽方向，y=离底板高度）：底 → 外柱 → 顶部单斜倒钩 → 锁紧肩 → 内柱
    right = Polygon([(x0, 0.0), (x1, 0.0), (x1, y_top), (x0 - lip, y_base), (x0, y_base)])
    left = affinity.scale(right, xfact=-1.0, yfact=1.0, origin=(0, 0))
    if not right.is_valid:
        right = right.buffer(0)
    if not left.is_valid:
        left = left.buffer(0)
    # 轮廓拉伸方向 = 灯条长度方向：local (x_l=跨宽, y_l=高度, z_l=沿长度)
    # 映射到灯条局部坐标：X_s = z_l + (cx - cw/2)，Y_s = x_l，Z_s = y_l + b
    R_c = ((0.0, 0.0, 1.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0))
    parts = []
    for cx in xs:
        for poly in (right, left):
            pm = extrude_polygon(poly, 0.0, cw)
            if pm.is_empty:
                continue
            parts.append(transform_mesh(pm, R_c, (cx - cw / 2.0, 0.0, b)))
    if not parts:
        return EMPTY_MESH, 0
    local_clip = union_solids(parts) if len(parts) > 1 else parts[0]
    if local_clip.is_empty:
        return EMPTY_MESH, 0
    # 旋转 + 平移到灯条位置
    a = math.radians(rot)
    ca, sa = math.cos(a), math.sin(a)
    R = ((ca, -sa, 0.0), (sa, ca, 0.0), (0.0, 0.0, 1.0))
    return transform_mesh(local_clip, R, (gx, gy, 0.0)), len(xs) * 2


def _pick_joint_drill(F, w: float):
    """为立牌底座与字的连接处选择接线孔位置：沿竖直方向线找到字形最下方笔画区间，
    返回 (cx, y_center, stroke_len) 或 None。"""
    if F.is_empty:
        return None
    xmin, ymin, xmax, ymax = F.bounds
    cands = [F.centroid.x] + [xmin + (xmax - xmin) * k for k in (0.5, 0.35, 0.65, 0.25, 0.75, 0.15, 0.85)]
    best = None
    for cx in cands:
        try:
            inter = F.intersection(LineString([(cx, ymin - 1.0), (cx, ymax + 1.0)]))
        except Exception:
            continue
        geoms = list(inter.geoms) if hasattr(inter, "geoms") else [inter]
        segs = []
        for g in geoms:
            if g.geom_type == "LineString" and g.length > 0.5:
                ys = [p[1] for p in g.coords]
                segs.append((min(ys), max(ys)))
        if not segs:
            continue
        segs.sort(key=lambda q: q[0])
        s0, s1 = segs[0]
        # 优先选择最下方“笔画区间”与底部贴合的候选
        if abs(s0 - ymin) > 1.5 and best is not None:
            continue
        best = (float(cx), (s0 + s1) / 2.0, float(s1 - s0), float(s0), float(s1))
        if abs(s0 - ymin) <= 1.5 and (s1 - s0) >= w - 0.2:
            break
    return best


# ---------------------------------------------------------------- 主构建

def build_letters(params: dict, printer: dict | None = None,
                  progress: Callable[[float, str], None] | None = None,
                  cancel: Callable[[], bool] | None = None) -> ModelResult:
    t0 = time.perf_counter()
    res = ModelResult(engine="letters", params_hash=params_hash(params))

    def tick(p, msg):
        if progress:
            progress(p, msg)

    def cancelled():
        return bool(cancel and cancel())

    tick(0.02, "解析字体与文字…")
    imp_path = str(params.get("import_outline") or "").strip()
    imp_scale = float(params.get("import_outline_scale", 1.0) or 1.0)
    height = float(params.get("height", 100.0))
    spacing = float(params.get("letter_spacing", 10.0))
    line_spacing = float(params.get("line_spacing", 1.25))
    align = params.get("align", "center")
    curve_tol = float(params.get("curve_tol", 0.03))
    placed = []
    missing = []
    finfo = {"name": "图纸"}
    face = None
    if imp_path:
        # ---- 图纸导入自动生成：读取 DXF 闭合轮廓作为字形部件
        try:
            from .dxf_import import load_outline_parts
            placed = load_outline_parts(imp_path, scale=imp_scale, single=True)
        except Exception as exc:
            res.issues.append(Issue("error", "outline_import_fail", f"DXF 图纸导入失败：{exc}",
                                    hint="请确认文件为有效的 DXF 图纸且包含闭合轮廓（可尝试在 CAD / CorelDRAW 中重新导出 DXF）。"))
            res.ok = False
            res.stats = {"ms": (time.perf_counter() - t0) * 1000}
            return res
        if not placed:
            res.issues.append(Issue("error", "outline_empty", "DXF 图纸中没有有效轮廓。", hint="请检查图纸中是否包含闭合曲线。"))
            res.ok = False
            res.stats = {"ms": (time.perf_counter() - t0) * 1000}
            return res
        res.issues.append(Issue("info", "outline_import",
                                f"已启用图纸导入：{params.get('import_outline_name') or os.path.basename(imp_path)}（整张图纸轮廓作为整体生成，缩放 {imp_scale:.2f}×，1 DXF 单位 = 1 mm）。"))
    else:
        # ---- 字体
        fid = params.get("font_id") or "msyh.ttc#0"
        finfo = font_by_id(fid)
        if finfo is None and params.get("font_path"):
            finfo = {"id": fid, "name": fid, "path": params["font_path"], "index": int(params.get("font_index", 0))}
        if finfo is None:
            res.issues.append(Issue("error", "font_missing", f"未找到字体：{fid}", hint="请在“文字字体”卡片中选择其它字体或导入 TTF/OTF 字体。"))
            res.ok = False
            res.stats = {"ms": (time.perf_counter() - t0) * 1000}
            return res
        try:
            face = get_face(finfo["path"], int(finfo.get("index", 0)))
        except Exception as exc:
            res.issues.append(Issue("error", "font_load", f"字体加载失败：{exc}", hint="请更换字体文件。"))
            res.ok = False
            return res

        text = str(params.get("text", "")).strip()
        if not text:
            res.issues.append(Issue("error", "text_empty", "请输入要建模的文字。", hint="在“文字字体”卡片中输入文字，例如：羽电、OPEN、欢迎光临。"))
            res.ok = False
            res.stats = {"ms": (time.perf_counter() - t0) * 1000}
            return res

        try:
            entries, missing = glyph_entries(face, text, height, curve_tol)
        except Exception as exc:
            res.issues.append(Issue("error", "glyph_fail", f"字形轮廓解析失败：{exc}", hint="请更换字体或简化文字。"))
            res.ok = False
            return res
        if missing:
            res.issues.append(Issue("warning", "glyph_missing",
                                    f"字体“{finfo['name']}”缺少字符：{'、'.join(missing)}，已跳过。",
                                    hint="请更换包含这些字符的字体（推荐微软雅黑 / 黑体）。"))
        placed, _rows = layout_letters(entries, spacing, line_spacing, align)

    if placed and params.get("arc_enabled") and not imp_path:
        from .geom2d import apply_arc_layout
        placed = apply_arc_layout(placed, float(params.get("arc_radius", 300.0) or 300.0),
                                  params.get("arc_dir", "up"), row_gap=spacing * 1.5)

    if params.get("scale", 1.0) != 1.0:
        from shapely import affinity
        s = float(params["scale"])
        for pl in placed:
            pl["geom"] = affinity.scale(pl["geom"], xfact=s, yfact=s, origin=(0, 0))
            pl["x"] *= s; pl["y"] *= s; pl["w"] *= s; pl["h"] *= s

    ridge_on = bool(params.get("sharp_enabled", False))
    ridge_h = max(0.5, min(16.0, float(params.get("sharp_length", 5.0) or 5.0)))

    if not placed:
        res.issues.append(Issue("error", "no_glyphs", "没有可建模的有效字形。", hint="请检查文字内容与字体是否支持。"))
        res.ok = False
        res.stats = {"ms": (time.perf_counter() - t0) * 1000}
        return res

    # ---- 结构参数
    D = float(params.get("depth", 32.0))
    w = float(params.get("wall", 2.4))
    b = float(params.get("back_thickness", 2.0))
    t_face = float(params.get("face_thickness", 2.0))
    embed = float(params.get("face_embed", 1.2))
    rebate = float(params.get("rebate", 1.2))
    clearance = float(params.get("clearance", 0.20))
    structure = params.get("structure", "friction")
    if ridge_on:
        res.issues.append(Issue("info", "sharp_style",
                                f"已启用尖脊字（广告尖脊 / 尖鼓字）：透光面板正面从轮廓边缘向笔画中心线隆起成尖脊，脊线最高抬高 {ridge_h:.1f} mm"
                                f"（面板外表面随之上凸，底壳与 LED 腔体不变；外轮廓尺寸不变，尖脊面自下而上逐层收窄，无需支撑即可打印）。"))

    if w < MIN_WALL:
        res.issues.append(Issue("warning", "thin_wall", f"侧壁厚度 {w:.2f} mm 低于建议最小值 {MIN_WALL} mm。", hint="建议侧壁厚度 ≥ 1.2 mm（FDM 0.4 喷嘴）。"))
    if b < MIN_WALL:
        res.issues.append(Issue("warning", "thin_back", f"背板厚度 {b:.2f} mm 低于建议最小值 {MIN_WALL} mm。", hint="建议背板厚度 ≥ 1.2 mm。"))
    if clearance < 0.05:
        res.issues.append(Issue("warning", "clearance_small", f"单侧装配间隙 {clearance:.2f} mm 过小，可能导致面板无法装入。", hint="FDM 工艺建议 0.15–0.30 mm。"))
    if clearance > 0.6:
        res.issues.append(Issue("info", "clearance_large", f"单侧装配间隙 {clearance:.2f} mm 偏大，面板可能松动。", hint="建议 0.15–0.30 mm。"))
    if structure == "snap":
        res.issues.append(Issue("info", "snap_experimental", "弹性卡扣式为实验性方案：当前按嵌入式摩擦配合几何生成，卡扣结构将在后续版本提供。", hint="正式打印推荐“嵌入式摩擦配合”。"))
        structure_eff = "friction"
    else:
        structure_eff = structure

    if structure_eff == "flat":
        r_eff = 0.0
        e_eff = 0.0
        if rebate > 0:
            res.issues.append(Issue("info", "flat_structure", "平盖胶粘式：面板直接置于底壳顶缘，不使用卡槽。"))
    else:
        r_eff = max(0.0, rebate)
        e_eff = min(max(0.0, embed), max(0.0, t_face))
        max_rebate = max(0.0, w - MIN_WALL)
        if r_eff > max_rebate + 1e-9:
            res.issues.append(Issue("warning", "rebate_clamped",
                                    f"卡槽宽度 {r_eff:.2f} mm 过大，顶部剩余壁厚不足 {MIN_WALL} mm，已自动限制为 {max_rebate:.2f} mm。",
                                    hint="减小卡槽宽度或增大侧壁厚度。"))
            r_eff = max_rebate
        if embed > t_face + 1e-9:
            res.issues.append(Issue("warning", "embed_clamped",
                                    f"面板嵌入深度 {embed:.2f} mm 大于面板厚度 {t_face:.2f} mm，已按面板厚度嵌入。"))
    z_panel0 = D - e_eff
    top_edge = max(0.0, t_face - e_eff)
    if z_panel0 < b - 1e-6:
        res.issues.append(Issue("error", "embed_deep", f"面板嵌入深度 {e_eff:.2f} mm 超过腔体高度（总深度 − 背板厚度 = {D - b:.2f} mm），面板与背板冲突。",
                                hint="减小嵌入深度或增大底壳总深度。"))
        z_panel0 = b
    if structure_eff == "flat":
        z_panel0 = D
        top_edge = t_face

    # 腔体可用高度
    cavity_h = z_panel0 - b
    if cavity_h < 4.0:
        res.issues.append(Issue("warning", "cavity_low", f"腔体净高仅 {cavity_h:.1f} mm，LED 与面板可能冲突。", hint="建议腔体净高 ≥ 8 mm。"))

    led = params.get("led", {})
    led_enabled = bool(led.get("enabled", True))
    mounts = params.get("mounts", [])
    part_colors = params.get("part_colors", {})

    def color_for(pid, default):
        c = part_colors.get(pid)
        return c if isinstance(c, str) and len(c) == 7 and c.startswith("#") else default

    tick(0.08, "计算字形轮廓与内腔…")

    all_min = [1e9, 1e9, 1e9]
    all_max = [-1e9, -1e9, -1e9]

    def expand_bounds(mesh: Mesh):
        if mesh.is_empty:
            return
        mn = mesh.positions.min(axis=0)
        mx = mesh.positions.max(axis=0)
        for k in range(3):
            all_min[k] = min(all_min[k], float(mn[k]))
            all_max[k] = max(all_max[k], float(mx[k]))

    n_letters = len(placed)
    stand_cfg = params.get("stand") or {}
    stand_on = bool(stand_cfg.get("enabled"))
    joint_holes = []          # 世界/装配坐标下的底座顶板接线孔 [(wx, wy, r)]（立起后）
    for li, pl in enumerate(placed):
        if cancelled():
            res.issues.append(Issue("info", "cancelled", "已取消本次计算。"))
            res.ok = False
            return res
        tick(0.08 + 0.8 * (li / max(1, n_letters)), f"构建第 {li + 1}/{n_letters} 个字：{pl['char']}…")
        ch = pl["char"]
        F = polygonal(pl["geom"])
        res.letters.append({"index": li, "char": ch, "x": pl["x"], "y": pl["y"], "w": pl["w"], "h": pl["h"], "row": pl["row"], "geom": F})

        def add_issue(level, code, msg, hint="", pid=None):
            res.issues.append(Issue(level, code, f"[{ch}] {msg}", letter=li, part_id=pid, hint=hint))

        if F.is_empty or geom_area(F) < 0.5:
            add_issue("error", "glyph_degenerate", "字形轮廓退化，无法生成实体。", "请更换字体或增大字高。")
            continue

        # ---- 轮廓缓冲
        O_low = safe_buffer(F, -w)
        O_pocket = safe_buffer(F, -(w - r_eff)) if r_eff > 0 else O_low
        P = safe_buffer(O_pocket, -clearance) if structure_eff != "flat" else safe_buffer(F, -clearance)
        if O_low.is_empty or geom_area(O_low) < 0.2:
            add_issue("error", "cavity_empty", f"字腔消失：笔画宽度不足以容纳 {w:.2f} mm 侧壁。", "减小侧壁厚度或增大字高。")
        if P.is_empty or geom_area(P) < 0.2:
            add_issue("error", "panel_empty", "透光面板轮廓消失（壁厚/卡槽/间隙过大）。", "减小壁厚、卡槽宽度或装配间隙。")

        # ---- 安装孔位（按字过滤）
        l_mounts = [m for m in mounts if int(m.get("letter", -1)) == li and m.get("enabled", True)]
        full_holes = []          # 贯穿背板的孔
        pockets = []             # (geom, depth) 背板内侧凹槽
        posts = []               # (geom, height, meta)
        hole_centers = []        # (x, y, r, name)
        for mi, m in enumerate(l_mounts):
            mtype = m.get("type", "through")
            mx, my = float(m.get("x", 0.0)), float(m.get("y", 0.0))
            dia = float(m.get("diameter", 3.4))
            r = max(dia / 2.0, 0.3)
            mname = m.get("label") or f"{HOLE_TYPES.get(mtype, mtype)} #{mi + 1}"
            cg = circle(mx, my, r)
            if mtype in ("through", "wire", "custom"):
                full_holes.append(cg)
                hole_centers.append((mx, my, r, mname))
            elif mtype == "counterbore":
                full_holes.append(cg)
                cbr = max(float(m.get("cb_diameter", dia * 1.8)) / 2.0, r + 0.2)
                cb_d = float(m.get("cb_depth", 1.2))
                pockets.append((circle(mx, my, cbr), cb_d))
                hole_centers.append((mx, my, cbr, mname))
            elif mtype == "magnet":
                md = float(m.get("depth", 1.2))
                pockets.append((circle(mx, my, r), md))
                hole_centers.append((mx, my, r, mname))
            elif mtype == "keyhole":
                sw = max(1.2, dia * 0.62)
                slot_len = max(dia * 1.4, float(m.get("depth", dia * 1.6)))
                slot = box(mx - sw / 2, my, mx + sw / 2, my + slot_len * 0.62)
                kg = unary_union([cg, slot])
                full_holes.append(kg)
                hole_centers.append((mx, my, r, mname))
            elif mtype == "post":
                outer_d = max(dia, float(m.get("cb_diameter", 1.8)) + 1.2)
                inner_d = float(m.get("cb_diameter", 1.8))
                ph = max(1.0, float(m.get("depth", 6.0)))
                ring = annulus(mx, my, outer_d / 2.0, inner_d / 2.0)
                posts.append((ring, ph, {"id": f"L{li}:post:{m.get('id', mi)}", "name": f"螺丝柱 Ø{outer_d:g}/Ø{inner_d:g}", "mount_id": m.get("id")}))
                hole_centers.append((mx, my, outer_d / 2.0, mname))
            # 孔位边界检查（仅对底壳材料区域）
            try:
                if F.is_empty or not F.contains(cg):
                    add_issue("warning", "hole_outside", f"{mname} 超出字形轮廓范围（{mx:.1f}, {my:.1f}）。",
                              "将孔位移入字形背板材料区域内。", None)
                else:
                    dist_edge = cg.distance(F.boundary)
                    if dist_edge < 0.8:
                        add_issue("warning", "hole_near_edge", f"{mname} 距字形边缘仅 {dist_edge:.2f} mm，剩余壁厚不足。",
                                  "将孔位移向字形内部或减小孔径。", None)
            except Exception:
                pass
            if mtype == "magnet" and float(m.get("depth", 1.2)) >= b - 0.6:
                add_issue("warning", "magnet_deep", f"{mname} 槽深 {float(m.get('depth', 1.2)):.2f} mm 接近/超过背板厚度 {b:.2f} mm。",
                          "减小槽深或增大背板厚度。", None)

        # ---- 背板（分层处理孔与凹槽）
        hole_union = unary_union(full_holes) if full_holes else None
        back_geo = F.difference(hole_union) if hole_union is not None else F
        if geom_area(back_geo) < 0.1:
            add_issue("error", "back_empty", "安装孔位过大导致背板消失。", "减小孔径或数量。")
        back_meshes: list[Mesh] = []
        if pockets:
            pock = [(g, max(0.05, min(float(d), b))) for g, d in pockets]
            zs = sorted(set([0.0, b] + [round(b - d, 4) for _, d in pock]))
            for k in range(len(zs) - 1):
                z0, z1 = zs[k], zs[k + 1]
                if z1 - z0 < 1e-4:
                    continue
                cut = [g for g, d in pock if (b - d) <= z0 + 1e-6]
                geo = back_geo
                if cut:
                    geo = back_geo.difference(unary_union(cut))
                    if geom_area(geo) < 0.1:
                        add_issue("error", "back_empty", "磁铁槽/沉头孔过大导致背板被切穿。", "减小沉头直径或槽深。")
                        geo = back_geo
                back_meshes.append(extrude_geom(geo, z0, z1))
        else:
            back_meshes.append(extrude_geom(back_geo, 0.0, b))
        base_parts_meshes = list(back_meshes)

        # ---- 侧壁（下段 + 顶部卡槽段）
        if not O_low.is_empty and geom_area(O_low) > 0.2:
            W_low = F.difference(O_low)
            if e_eff > 0.05 and (z_panel0 - b) > 0.05:
                base_parts_meshes.append(extrude_geom(W_low, b, z_panel0))
                W_up = F.difference(O_pocket) if not O_pocket.is_empty else W_low
                base_parts_meshes.append(extrude_geom(W_up, z_panel0, D))
            else:
                base_parts_meshes.append(extrude_geom(W_low, b, D))

        # ---- 加强筋
        if params.get("ribs") and not O_low.is_empty:
            th = max(0.8, float(params.get("rib_thickness", 1.2)))
            sp = max(6.0, float(params.get("rib_spacing", 18.0)))
            rib_geos = []
            for poly in polygons_list(O_low):
                bx0, by0, bx1, by1 = poly.bounds
                x = bx0 + sp * 0.5
                while x < bx1:
                    strip = box(x - th / 2, by0 - 1, x + th / 2, by1 + 1)
                    inter = poly.intersection(strip)
                    for ip in polygons_list(inter):
                        if ip.area > th * 1.5:
                            rib_geos.append(ip)
                    x += sp
            if rib_geos and z_panel0 - b > 0.5:
                # 避开 LED 安装区（留出环槽高度）
                rib_mesh = extrude_geom(unary_union(rib_geos), b, z_panel0)
                base_parts_meshes.append(rib_mesh)
        base_mesh = union_solids(base_parts_meshes)

        # ---- 侧面引线孔 + 立牌底座连接处接线孔：对底壳做真实三维布尔减法
        l_side = [sh for sh in params.get("side_holes", []) if int(sh.get("letter", -1)) == li and sh.get("enabled", True)]
        l_joint = []
        if stand_on and stand_cfg.get("wire_hole_enabled", True) and not base_mesh.is_empty:
            wire_d = max(1.5, float(stand_cfg.get("wire_hole_d", 5.0)))
            jd = _pick_joint_drill(F, w)
            if jd is not None:
                jcx, jcy, jlen, js0, js1 = jd
                wr = min(wire_d / 2.0, max(1.0, w * 0.6))
                # 孔轴沿字形本地 Y（立起后为世界 Z，竖直向下通到底座），高度位于腔体底面(z 方向)
                jz = b + wr + 0.0
                l_joint.append({"cx": jcx, "yc": jcy, "len": jlen, "r": wr, "z": jz})
        if (l_side or l_joint) and not base_mesh.is_empty:
            cyls = []
            for j in l_joint:
                cyls.append(((j["cx"], j["yc"], j["z"]), (0.0, 1.0, 0.0), j["r"], j["len"] + 6.0))
            for sh in l_side:
                nx, ny = float(sh.get("nx", 1.0)), float(sh.get("ny", 0.0))
                ln = math.hypot(nx, ny) or 1.0
                nx, ny = nx / ln, ny / ln
                px, py = float(sh.get("x", 0.0)), float(sh.get("y", 0.0))
                pz = float(sh.get("z", b + 4.0))
                r_hole = max(0.8, float(sh.get("diameter", 5.0)) / 2.0)
                center = (px - nx * (w / 2.0), py - ny * (w / 2.0), pz)
                cyls.append((center, (-nx, -ny, 0.0), r_hole, w + 2.4))
            new_mesh, ok_bool = subtract_cylinders(base_mesh, cyls)
            if ok_bool:
                base_mesh = new_mesh
            else:
                add_issue("warning", "side_hole_failed", "侧面引线孔布尔开孔失败，已忽略。", "请调整孔位后重试。")
            for si, sh in enumerate(l_side):
                mm = {"id": sh.get("id", ""), "type": "side_wire", "x": float(sh.get("x", 0)), "y": float(sh.get("y", 0)),
                      "z": float(sh.get("z", b + 4)), "nx": float(sh.get("nx", 1)), "ny": float(sh.get("ny", 0)),
                      "diameter": float(sh.get("diameter", 5.0)), "_index": si, "_letter": li, "_side": True,
                      "_name": f"侧面引线孔 · {ch}"}
                res.mounts.append(mm)
            for j in l_joint:
                # 世界坐标：立起后世界 X = 本地 x；世界 Y = -本地 z；顶板接线孔位于 (x, -z)
                joint_holes.append((j["cx"], -j["z"], j["r"]))
                res.mounts.append({"id": f"L{li}:joint_wire", "type": "stand_wire", "x": float(j["cx"]),
                                   "y": float(j["yc"]), "z": float(j["z"]), "diameter": 2 * j["r"],
                                   "_index": len(res.mounts), "_letter": li, "_auto": True,
                                   "_name": f"底座接线孔 · {ch}"})
        base_id = f"L{li}:base"
        base_part = Part(base_id, li, "base", f"底壳 · {ch}", base_mesh,
                         color_for(base_id, params.get("base_color", DEFAULT_LETTER_COLORS["base"])),
                         printable=True, explode_factor=0.0,
                         meta={"char": ch, "z_top": D, "height": D})
        res.parts.append(base_part)

        # ---- 透光面板
        if not P.is_empty and geom_area(P) > 0.2:
            if ridge_on:
                pm = ridge_mesh(P, z_panel0, z_panel0 + t_face, ridge_h)
                if pm is None or pm.is_empty:
                    pm = extrude_geom(P, z_panel0, z_panel0 + t_face)
            else:
                pm = extrude_geom(P, z_panel0, z_panel0 + t_face)
            fid_panel = f"L{li}:face"
            face_part = Part(fid_panel, li, "face", f"透光面板 · {ch}", pm,
                             color_for(fid_panel, params.get("face_color", DEFAULT_LETTER_COLORS["face"])),
                             printable=True, translucent=True, explode_factor=1.0,
                             meta={"char": ch, "z0": z_panel0, "thickness": t_face, "top_edge": top_edge,
                                   "ridge": ridge_h if ridge_on else 0.0})
            res.parts.append(face_part)
            expand_bounds(pm)

        # ---- 螺丝柱（真实并集零件）
        for ring, ph, meta in posts:
            pg = F.intersection(ring)
            if geom_area(pg) < 0.2:
                add_issue("warning", "post_outside", f"{meta['name']} 不在字形轮廓范围内，已忽略。", "将螺丝柱移入字形背板区域。")
                continue
            pmesh = extrude_geom(pg, b, min(b + ph, z_panel0))
            pid = meta["id"]
            res.parts.append(Part(pid, li, "post", f"{meta['name']} · {ch}", pmesh,
                                  color_for(pid, params.get("base_color", DEFAULT_LETTER_COLORS["base"])),
                                  printable=True, explode_factor=0.0,
                                  meta={"char": ch, "mount_id": meta.get("mount_id")}))
            expand_bounds(pmesh)

        # ---- LED 灯条与卡扣（自动/手动布局）
        if led_enabled and not O_low.is_empty:
            L = max(8.0, float(led.get("length", 25.0)))
            W = max(3.0, float(led.get("width", 6.0)))
            led_h = max(1.0, float(led.get("height", 3.0)))
            tol = max(0.05, float(led.get("tolerance", 0.3)))
            clip_wall = max(0.8, float(led.get("clip_wall", 1.4)))
            clip_w = max(2.0, float(led.get("clip_width", 4.0)))
            clip_bridge = max(0.6, float(led.get("clip_bridge", 1.4)))
            clip_grip = max(0.15, float(led.get("grip", 0.8)))
            n_clips = max(1, min(4, int(round(float(led.get("clips_per_strip", 2))))))
            l_spacing = max(2.0, float(led.get("spacing", 8.0)))
            margin = max(0.0, float(led.get("margin", 1.5)))
            layout_mode = led.get("mode", "auto")
            insts = []
            manual = (led.get("layout") or {}).get(str(li))
            if layout_mode == "manual":
                for item in (manual or []):
                    insts.append({"x": float(item.get("x", 0)), "y": float(item.get("y", 0)), "rot": float(item.get("rot", 0)), "auto": False})
                if not insts:
                    add_issue("info", "led_manual_empty", "手动布局模式下尚未添加灯条：点击 LED 卡片中的“在字腔中点击添加 LED 灯条”，然后在 3D 视图中单击字腔放置。")
            else:
                insts, auto_notes = _bar_auto_layout(O_low, L, W, tol, clip_wall, l_spacing, margin, hole_centers)
                for note in auto_notes:
                    add_issue("info", "led_auto_note", note)
                if not insts:
                    add_issue("warning", "led_no_space", "字腔空间不足，无法自动布置 LED 灯条。",
                              "减小灯条长度/宽度、卡扣壁厚或安全边距，或切换为手动布局后在 3D 视图中人工添加灯条。")
            need_w = W + 2 * (tol + clip_wall)
            clip_meshes = []
            ref_geos = []
            for k, inst in enumerate(insts):
                gx, gy, rot = inst["x"], inst["y"], inst["rot"]
                lid = f"L{li}:led:{k}"
                res.leds.append({"id": lid, "letter": li, "x": gx, "y": gy, "rot": rot, "type": "bar",
                                 "w": L, "h": W, "height": led_h, "auto": inst.get("auto", False),
                                 "color": led.get("preview_color", "#FFD166")})
                # 参考灯条实体（不导出打印）
                ref = box(-L / 2.0, -W / 2.0, L / 2.0, W / 2.0)
                ref_geos.append(transform_geom(ref, dx=gx, dy=gy, rot_deg=rot))
                # 卡扣（Ω 形：两侧夹壁 + 顶部压桥，含安装间隙）
                cm, n_ok = _bar_clips_mesh(gx, gy, rot, L, W, led_h, tol, clip_w, clip_wall, clip_bridge, clip_grip, n_clips, b, O_low)
                if not cm.is_empty:
                    clip_meshes.append(cm)
                # 灯条是否在字腔内
                strip_poly = transform_geom(box(-L / 2.0, -need_w / 2.0, L / 2.0, need_w / 2.0), dx=gx, dy=gy, rot_deg=rot)
                if not O_low.buffer(0.05).contains(strip_poly):
                    add_issue("warning", "led_out_of_cavity", f"灯条 #{k + 1} 超出字腔范围，可能与侧壁/加强筋干涉。",
                              "移动或旋转灯条，或减小灯条长度/宽度。")
                for hx, hy, hr, hname in hole_centers:
                    if _point_strip_distance(gx, gy, rot, L, need_w, hx, hy) < hr + 0.4:
                        add_issue("warning", "led_hole_conflict", f"灯条 #{k + 1} 与 {hname} 距离过近，可能发生干涉。",
                                  "移动灯条或孔位后重新生成。", None)
            if clip_meshes:
                clip_all = union_solids(clip_meshes) if len(clip_meshes) > 1 else clip_meshes[0]
                if not clip_all.is_empty:
                    seat_id = f"L{li}:led_seat"
                    res.parts.append(Part(seat_id, li, "led_seat", f"LED灯条卡扣 · {ch}（{len(insts)} 根灯条）", clip_all,
                                          color_for(seat_id, params.get("led_seat_color", DEFAULT_LETTER_COLORS["led_seat"])),
                                          printable=True, explode_factor=0.0,
                                          meta={"char": ch, "count": len(insts)}))
                    expand_bounds(clip_all)
            if ref_geos:
                ref_mesh = extrude_geom(unary_union(ref_geos), b, b + led_h)
                ref_id = f"L{li}:led_ref"
                if not ref_mesh.is_empty:
                    res.parts.append(Part(ref_id, li, "led_ref", f"LED灯条 · {ch}（参考，{len(insts)} 根）", ref_mesh,
                                          color_for(ref_id, led.get("preview_color", "#FFD166")),
                                          printable=False, emissive=True, explode_factor=0.35,
                                          meta={"char": ch, "count": len(insts)}))
                    expand_bounds(ref_mesh)
            if insts:
                clip_top = led_h + tol + clip_bridge
                if clip_top > cavity_h - 0.1:
                    add_issue("warning", "led_too_tall", f"灯条 + 单向倒钩卡扣总高 {clip_top:.1f} mm 超过腔体净高 {cavity_h:.1f} mm，会与透光面板干涉。",
                              "增大底壳总深度、减小嵌入深度，或降低灯条高度/倒钩高度。")

        # 记录孔位（用于视图标记）
        for mi, m in enumerate(l_mounts):
            mm = dict(m)
            mm["_index"] = mi
            mm["_letter"] = li
            mm["_name"] = m.get("label") or f"{HOLE_TYPES.get(m.get('type', 'through'), m.get('type'))} · {ch}"
            res.mounts.append(mm)
        expand_bounds(base_mesh)

    # ---- 立牌底座（可选：字立起在底座上；底座内部空心、开口在最下方；底座与字连接处有接线孔）
    stand = params.get("stand") or {}
    if stand.get("enabled") and res.parts and all_max[0] > all_min[0]:
        tick(0.9, "生成空心立牌底座…")
        sw = float(stand.get("width", 0.0) or 0.0)
        sd = float(stand.get("depth", 0.0) or 0.0)
        sh = max(8.0, float(stand.get("height", 22.0)))
        sr = max(0.0, float(stand.get("radius", 10.0)))
        sstyle = stand.get("style", "rounded")
        step_h = float(stand.get("step_height", 8.0))
        step_in = float(stand.get("step_inset", 6.0))
        wall_t = max(1.2, float(stand.get("wall", 2.4)))
        top_t = max(1.2, float(stand.get("top_thickness", 2.4)))
        D_total = max(D, all_max[2])
        W_letters = all_max[0] - all_min[0]
        ly_min = all_min[1]
        ly_max = all_max[1]
        H_letters = ly_max - ly_min
        cx_b = (all_min[0] + all_max[0]) / 2.0
        cy_b = -D_total / 2.0
        if sw <= 0:
            sw = W_letters + 40.0
        if sd <= 0:
            sd = D_total + 16.0
        if sw < W_letters - 0.5:
            res.issues.append(Issue("warning", "stand_narrow", f"底座长度 {sw:.0f} mm 小于文字总宽 {W_letters:.0f} mm，文字会悬出底座。",
                                    hint="增大底座长度，或设为 0 使用自动长度（文字总宽 + 40 mm）。"))
            sw = W_letters
        if sd < D_total + 2.0:
            res.issues.append(Issue("warning", "stand_shallow", f"底座深度 {sd:.0f} mm 接近字壳总厚 {D_total:.0f} mm，立牌稳定性不足。",
                                    hint="建议底座深度 ≥ 字壳总厚 + 16 mm。"))
            sd = D_total + 2.0
        if sh < top_t + 6.0:
            sh = top_t + 6.0
        # 1) 把文字/面板/灯条/卡扣整体立起：local (x, y, z) -> world (x, -z, y - ly_min + sh)
        #    正面朝向 -Y（观察者），字形底部落在底座顶面 Z = sh
        R_up = ((1.0, 0.0, 0.0), (0.0, 0.0, -1.0), (0.0, 1.0, 0.0))
        for pp in res.parts:
            if not pp.mesh.is_empty:
                pp.mesh = transform_mesh(pp.mesh, R_up, (0.0, 0.0, sh - ly_min))
                pp.edge_mesh = None
                if pp.kind == "base" and pp.meta.get("z_top") is not None:
                    pp.meta["z_top"] = float(pp.meta["z_top"]) + sh
        # 2) 空心底座：侧壁环 + 顶板，底部完全开口；顶板在接线孔处开圆孔
        def _ring(outer, inset):
            inner = safe_buffer(outer, -inset)
            return outer.difference(inner) if not inner.is_empty else outer

        cut = [circle(wx, wy, r) for wx, wy, r in joint_holes]
        layers = []
        if sstyle == "stepped" and sh > step_h + top_t + 4.0 and sw > 2 * step_in + 10 and sd > 2 * step_in + 6:
            o1 = rounded_rect(cx_b, cy_b, sw, sd, sr)
            o2 = rounded_rect(cx_b, cy_b, sw - 2 * step_in, sd - 2 * step_in, max(0.0, sr - step_in * 0.5))
            layers.append(extrude_geom(_ring(o1, wall_t), 0.0, sh - step_h))
            layers.append(extrude_geom(_ring(o2, wall_t), sh - step_h, sh - top_t))
            top_geo = o2
        else:
            o1 = rounded_rect(cx_b, cy_b, sw, sd, sr if sstyle == "rounded" else 0.0)
            layers.append(extrude_geom(_ring(o1, wall_t), 0.0, sh - top_t))
            top_geo = o1
        if cut:
            top_plate = top_geo.difference(unary_union(cut))
            if geom_area(top_plate) < 1.0:
                top_plate = top_geo
        else:
            top_plate = top_geo
        layers.append(extrude_geom(top_plate, sh - top_t, sh))
        stand_mesh = union_solids(layers)
        if not stand_mesh.is_empty:
            sid = "G:stand"
            res.parts.append(Part(sid, None, "base", "空心立牌底座", stand_mesh, color_for(sid, stand.get("color", "#2B3440")),
                                  printable=True, explode_factor=0.0,
                                  meta={"icon": "bed", "role": "stand", "hollow": True}))
            res.stand_info = {"enabled": True, "height": sh, "ly_min": ly_min, "depth": D_total,
                              "center_x": cx_b, "center_y": cy_b, "wall": wall_t, "top": top_t,
                              "joint_holes": list(joint_holes)}
            all_min[:] = [1e9, 1e9, 1e9]
            all_max[:] = [-1e9, -1e9, -1e9]
            for pp in res.parts:
                if not pp.mesh.is_empty:
                    bb = pp.mesh.bounds()
                    for kk in range(3):
                        all_min[kk] = min(all_min[kk], bb[kk])
                        all_max[kk] = max(all_max[kk], bb[kk + 3])

    tick(0.92, "校验网格与打印机平台…")

    # ---- 统计与校验
    total_tris = sum(p.mesh.tri_count for p in res.parts if p.printable)
    for p in res.parts:
        if p.printable and not p.mesh.is_empty:
            wt = check_watertight_any(p.mesh)
            p.watertight = wt["watertight"]
            if not wt["watertight"]:
                res.issues.append(Issue("error", "mesh_not_watertight",
                                        f"零件“{p.name}”网格不水密（开放边 {wt['open_edges']}，非流形边 {wt['nonmanifold_edges']}）。",
                                        letter=p.letter, part_id=p.id,
                                        hint="请调整尺寸参数后重新生成；若持续出现请反馈该字体与文字。"))
    if all_max[0] > all_min[0]:
        W = all_max[0] - all_min[0]
        H = all_max[1] - all_min[1]
        Zmax = all_max[2]
        res.bounds = (all_min[0], all_min[1], all_min[2], all_max[0], all_max[1], all_max[2])
        res.size = (W, H, Zmax)
        # 打印机平台检查
        if printer:
            px, py, pz = printer.get("x", 256), printer.get("y", 256), printer.get("z", 256)
            sm = float(printer.get("margin", 0) or 0)
            ax, ay, az = px - 2 * sm, py - 2 * sm, pz - 2 * sm
            if W > ax + 0.01 or H > ay + 0.01:
                hint = "可在“打印参数”中切换为平铺打印布局（每个零件独立摆放）或减小整体缩放。"
                if (H <= ax and W <= ay):
                    hint = f"打包尺寸可旋转 90° 后放入平台（{H:.0f} × {W:.0f} mm）。"
                res.issues.append(Issue("warning", "printer_xy",
                                        f"模型打包尺寸 {W:.1f} × {H:.1f} mm 超出 {printer.get('name', '打印机')} 平台可用范围 {ax:.0f} × {ay:.0f} mm。",
                                        hint=hint))
            if Zmax > az + 0.01:
                res.issues.append(Issue("warning", "printer_z",
                                        f"模型高度 {Zmax:.1f} mm 超出打印机 Z 轴可用高度 {az:.0f} mm。",
                                        hint="减小底壳总深度或面板厚度。"))
    res.size = tuple(round(v, 2) for v in res.size)
    res.ok = len(res.errors) == 0

    # 参数一致性提示：面板凸出量
    if top_edge > 0.01 and structure_eff != "flat":
        res.issues.append(Issue("info", "top_edge", f"面板高出底壳顶缘 {top_edge:.2f} mm（嵌入 {e_eff:.2f} mm / 厚度 {t_face:.2f} mm）。"))

    res.stats = {
        "ms": round((time.perf_counter() - t0) * 1000.0, 1),
        "triangles": total_tris,
        "letters": len(res.letters),
        "leds": len(res.leds),
        "mounts": len(res.mounts),
        "parts": len([p for p in res.parts if p.printable]),
        "cavity_h": round(cavity_h, 2),
        "ridge": {"enabled": ridge_on, "height": round(ridge_h, 2)} if ridge_on else None,
    }
    tick(1.0, "完成")
    return res
