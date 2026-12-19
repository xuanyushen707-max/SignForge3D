"""班级班牌（侧向贴墙安装的立体班牌）参数化建模引擎。

结构：板面底板 + 凸起边框 + 班级文字 + 学校/班训文字 + 装饰星标（可双面浮雕）
      + 贴墙安装板（含沉头安装孔） + 连接臂。输出为真实可打印的三维零件（已按装配姿态摆放）。
"""
from __future__ import annotations

import math
import time

from shapely.geometry import Polygon, MultiPolygon, Point, box
from shapely.ops import unary_union
from shapely import affinity

from .engine import Issue, Part, ModelResult, params_hash, layout_letters
from .fonts import get_face, font_by_id, glyph_entries
from .geom2d import polygonal, safe_buffer, polygons_list, circle, rounded_rect, annulus, transform_geom, geom_area
from .mesh import extrude_geom, merge_meshes, union_solids, check_watertight_any, transform_mesh, EMPTY_MESH

CLASSPLATE_STYLES = {
    "classic_blue": {"name": "经典蓝金", "board_color": "#1E4E79", "border_color": "#C9A86A", "text_color": "#F2F4F7",
                     "sub_color": "#C9D6E8", "wall_color": "#2B3440", "arm_color": "#2B3440"},
    "ink_green": {"name": "书香墨绿", "board_color": "#1F4D3E", "border_color": "#D9C7A0", "text_color": "#F5EEDC",
                  "sub_color": "#BFD8C9", "wall_color": "#26302B", "arm_color": "#26302B"},
    "sunshine": {"name": "活力橙蓝", "board_color": "#1F6FEB", "border_color": "#F5A524", "text_color": "#FFFFFF",
                 "sub_color": "#D6E6FF", "wall_color": "#2B3440", "arm_color": "#2B3440"},
    "crimson": {"name": "典雅酒红", "board_color": "#7A2230", "border_color": "#E8C77B", "text_color": "#FFF4E0",
                "sub_color": "#F0C9CF", "wall_color": "#2E2426", "arm_color": "#2E2426"},
}


def default_classplate_params(style: str = "classic_blue") -> dict:
    st = CLASSPLATE_STYLES.get(style, CLASSPLATE_STYLES["classic_blue"])
    p = {
        "kind": "classplate",
        "name": "高二（3）班",
        "style": style,
        "class_text": "高二（3）班",
        "school_text": "实验中学",
        "motto_text": "团结 · 勤奋 · 求实 · 创新",
        "font_id": "msyhbd.ttc#0",
        "font_path": "", "font_index": 0,
        "board_w": 210.0, "board_h": 124.0, "board_thickness": 6.0, "corner_radius": 12.0,
        "border_enabled": True, "border_width": 5.0, "border_height": 1.6, "border_inset": 5.0,
        "double_sided": True, "relief": 1.6, "deco_stars": True,
        "class_text_height": 29.0, "school_text_height": 14.0, "motto_text_height": 10.0,
        "letter_spacing": 1.5,
        "wall_plate_enabled": True, "wall_w": 64.0, "wall_h": 152.0, "wall_thickness": 8.0,
        "arm_len": 22.0, "arm_w": 24.0, "arm_h": 10.0, "arm_count": 2,
        "mount_holes": 4, "hole_d": 4.2, "hole_cb": 8.0, "hole_cb_depth": 2.4,
        "printer_id": "bambu_a1", "export_layout": "assembly", "curve_tol": 0.03, "explode": 0.0,
        "part_colors": {},
    }
    p.update({k: st[k] for k in ("board_color", "border_color", "text_color", "sub_color", "wall_color", "arm_color")})
    return p


def apply_classplate_style(params: dict, style: str) -> dict:
    st = CLASSPLATE_STYLES.get(style)
    if not st:
        return params
    p = dict(params)
    for k in ("board_color", "border_color", "text_color", "sub_color", "wall_color", "arm_color"):
        p[k] = st[k]
    p["style"] = style
    return p


def _star_geom(cx: float, cy: float, r: float):
    pts = []
    for i in range(10):
        ang = math.pi / 2 + i * math.pi / 5
        rr = r if i % 2 == 0 else r * 0.42
        pts.append((cx + rr * math.cos(ang), cy + rr * math.sin(ang)))
    return safe_buffer(safe_buffer(Polygon(pts), -r * 0.04), r * 0.04)


def _line_geo(face, text: str, height_mm: float, letter_spacing: float, tol: float, cx: float, cy: float):
    """返回居中放置在 (cx, cy) 的整行文字几何（不可用时为空 MultiPolygon）与缺字列表。"""
    if not text.strip():
        return MultiPolygon(), []
    entries, missing = glyph_entries(face, text, height_mm, tol)
    placed, _ = layout_letters(entries, letter_spacing, 1.3, "center")
    if not placed:
        return MultiPolygon(), missing
    g = unary_union([p["geom"] for p in placed])
    b = g.bounds
    g = affinity.translate(g, xoff=cx - (b[0] + b[2]) / 2.0, yoff=cy - (b[1] + b[3]) / 2.0)
    return polygonal(g), missing


def build_classplate(params: dict, printer: dict | None = None, progress=None, cancel=None) -> ModelResult:
    t0 = time.perf_counter()
    res = ModelResult(engine="classplate", params_hash=params_hash(params))

    def tick(p, msg):
        if progress:
            progress(p, msg)

    def cancelled():
        return bool(cancel and cancel())

    tick(0.05, "解析字体与版式…")
    finfo = font_by_id(params.get("font_id") or "msyhbd.ttc#0") or {"path": "", "index": 0, "name": "msyhbd"}
    try:
        face = get_face(finfo["path"], int(finfo.get("index", 0)))
    except Exception as exc:
        res.issues.append(Issue("error", "font_load", f"字体加载失败：{exc}", hint="请更换字体。"))
        res.ok = False
        return res

    Wb = float(params.get("board_w", 240.0))
    Hb = float(params.get("board_h", 130.0))
    T = float(params.get("board_thickness", 6.0))
    cr = float(params.get("corner_radius", 12.0))
    relief = max(0.4, float(params.get("relief", 1.6)))
    inset = float(params.get("border_inset", 5.0))
    bw = float(params.get("border_width", 5.0))
    bh = float(params.get("border_height", 1.6))
    double_sided = bool(params.get("double_sided", True))
    tol = float(params.get("curve_tol", 0.03))
    ls = float(params.get("letter_spacing", 1.5))
    wall_t = float(params.get("wall_thickness", 8.0))
    arm_len = float(params.get("arm_len", 26.0))
    arm_w = float(params.get("arm_w", 24.0))
    arm_h = float(params.get("arm_h", 10.0))
    arm_count = 2 if int(params.get("arm_count", 2)) >= 2 else 1
    wp_w = float(params.get("wall_w", 64.0))
    wp_h = float(params.get("wall_h", 164.0))
    wp_enabled = bool(params.get("wall_plate_enabled", True))
    if not wp_enabled:
        arm_len = 0.0
        wall_t = 0.0

    def color_for(key, pid):
        pc = (params.get("part_colors") or {}).get(pid)
        return pc if isinstance(pc, str) and len(pc) == 7 else params.get(key, "#2B3440")

    # ---------- 1) 板面局部几何（XY 平面：x∈[0,Wb], y∈[0,Hb]，z 为厚度方向）
    cx, cy = Wb / 2.0, Hb / 2.0
    board_geo = rounded_rect(cx, cy, Wb, Hb, cr)
    if board_geo.is_empty:
        res.issues.append(Issue("error", "board_empty", "班牌尺寸无效。", hint="请增大板面长度/宽度。"))
        res.ok = False
        return res
    content = safe_buffer(board_geo, -inset)
    border_geo = MultiPolygon()
    if params.get("border_enabled", True) and bw > 0.2:
        inner = safe_buffer(content, -bw)
        if not inner.is_empty:
            border_geo = polygonal(content.difference(inner))
            content = inner
    # 文字布局（自上而下：学校名 / 班级名 / 班训）
    missing_all = []
    school_txt = str(params.get("school_text", "")).strip()
    class_txt = str(params.get("class_text", "")).strip()
    motto_txt = str(params.get("motto_text", "")).strip()
    y_school = Hb * 0.80
    y_class = Hb * 0.50
    y_motto = Hb * 0.18
    g_school, m1 = _line_geo(face, school_txt, float(params.get("school_text_height", 15.0)), ls * 2.0, tol, cx, y_school)
    g_class, m2 = _line_geo(face, class_txt, float(params.get("class_text_height", 34.0)), ls, tol, cx, y_class)
    g_motto, m3 = _line_geo(face, motto_txt, float(params.get("motto_text_height", 10.5)), ls * 0.8, tol, cx, y_motto)
    for m in (m1, m2, m3):
        for ch in m:
            if ch not in missing_all:
                missing_all.append(ch)
    if missing_all:
        res.issues.append(Issue("warning", "glyph_missing", f"字体缺少字符：{'、'.join(missing_all)}，已跳过。",
                                hint="请更换包含这些字符的中文字体（推荐微软雅黑 / 黑体）。"))
    # 装饰星标（班级文字两侧）
    deco_geo = MultiPolygon()
    if params.get("deco_stars", True) and not g_class.is_empty:
        cb = g_class.bounds
        star_r = max(5.0, float(params.get("class_text_height", 34.0)) * 0.22)
        gap = star_r + 6.0
        ly = y_class
        lx = cb[0] - gap
        rx = cb[2] + gap
        avail_b = content.bounds if not content.is_empty else (0, 0, Wb, Hb)
        stars = []
        if lx - star_r > avail_b[0] + 1.5:
            stars.append(_star_geom(lx, ly, star_r))
        if rx + star_r < avail_b[2] - 1.5:
            stars.append(_star_geom(rx, ly, star_r))
        if stars:
            deco_geo = polygonal(unary_union(stars))
    # 主文字与副文字裁剪到内容区域并检查是否溢出
    def clip_content(g, name):
        if g.is_empty:
            return g
        if content.is_empty or content.contains(g):
            return g
        c = g.intersection(content)
        if geom_area(c) < geom_area(g) * 0.75:
            res.issues.append(Issue("warning", "text_overflow", f"{name}超出班牌边框范围，部分笔画被裁剪。",
                                    hint="减小文字高度/字数，或增大班牌宽度。"))
        return polygonal(c)

    g_class = clip_content(g_class, "班级名称")
    g_school = clip_content(g_school, "学校名称")
    g_motto = clip_content(g_motto, "班训/格言")
    if g_class.is_empty and class_txt:
        res.issues.append(Issue("warning", "class_empty", "班级名称无法放入版心，已跳过。", hint="减小班级文字高度或增大班牌尺寸。"))

    # ---------- 2) 生成局部拉伸网格
    tick(0.3, "构建板面与文字几何…")
    local_meshes = []   # (pid, name, mesh_local, color_key, icon, relief_top)
    local_meshes.append(("board", "班牌底板", extrude_geom(board_geo, 0.0, T), "board_color", "box"))
    if not border_geo.is_empty and geom_area(border_geo) > 0.3:
        local_meshes.append(("border", "凸起边框", extrude_geom(border_geo, T, T + bh), "border_color", "face"))
    if not g_class.is_empty:
        local_meshes.append(("text_main", "班级名称", extrude_geom(g_class, T, T + relief), "text_color", "letters"))
    sub_geos = [g for g in (g_school, g_motto) if not g.is_empty]
    if sub_geos:
        local_meshes.append(("text_sub", "学校名称 / 班训", extrude_geom(unary_union(sub_geos), T, T + relief * 0.85), "sub_color", "letters"))
    if not deco_geo.is_empty:
        local_meshes.append(("deco", "装饰星标", extrude_geom(deco_geo, T, T + relief * 0.85), "border_color", "spark"))

    # ---------- 3) 变换到装配姿态
    # 板面：local (x,y,z) -> world (x + x0, -z, y)，正面(z+)朝向 -Y
    x0 = (wall_t - 1.5 if wp_enabled else 0.0) + arm_len
    R_front = ((1.0, 0.0, 0.0), (0.0, 0.0, -1.0), (0.0, 1.0, 0.0))
    # 背面（双面浮雕）：local (x,y,z) -> world (x0 + Wb - x, z - T, y)，正面(z+)朝向 +Y
    R_back = ((-1.0, 0.0, 0.0), (0.0, 0.0, 1.0), (0.0, 1.0, 0.0))
    t_back = (x0 + Wb, -T, 0.0)

    def add_part(pid, name, mesh, color_key, icon, letter=None):
        res.parts.append(Part(pid, letter, "base", name, mesh, color_for(color_key, pid), printable=True,
                              meta={"icon": icon, "color_key": color_key}))

    for key, name, mesh_local, ckey, icon in local_meshes:
        if mesh_local.is_empty:
            continue
        add_part(f"S:{key}", name, transform_mesh(mesh_local, R_front, (x0, 0.0, 0.0)), ckey, icon)
        if double_sided:
            add_part(f"S:{key}_back", name + "（背面）", transform_mesh(mesh_local, R_back, t_back), ckey, icon)

    # ---------- 4) 贴墙安装板（含真实沉头安装孔）
    tick(0.6, "构建贴墙安装板与连接臂…")
    if wp_enabled:
        z0w = (Hb - wp_h) / 2.0   # 墙板在 Z 方向的起点（局部 y 坐标）
        if wp_h < Hb * 0.5:
            res.issues.append(Issue("info", "wall_short", "贴墙板高度较小，建议不小于班牌高度的一半以保证粘贴/固定强度。"))
        hole_n = 4 if int(params.get("mount_holes", 4)) >= 4 else 2
        hd = max(1.5, float(params.get("hole_d", 4.2)))
        hcb = max(hd + 1.0, float(params.get("hole_cb", 8.0)))
        hcbd = max(0.5, float(params.get("hole_cb_depth", 2.4)))
        wplate_local = rounded_rect(0.0, z0w + wp_h / 2.0, wp_w, wp_h, 4.0)  # local x -> world Y, local y -> world Z
        holes_full, holes_cb = [], []
        if hole_n == 2:
            hy = [z0w + wp_h * 0.5]
            hx = [0.0]
        else:
            hy = [z0w + wp_h * 0.14, z0w + wp_h * 0.86]
            hx = [-wp_w * 0.26, wp_w * 0.26]
        for xx in hx:
            for yy in hy:
                holes_full.append(circle(xx, yy, hd / 2.0))
                holes_cb.append(circle(xx, yy, hcb / 2.0))
        cut_full = unary_union(holes_full) if holes_full else None
        # 沉头在朝外一面（local z 顶层 -> world X 外层）
        zs = sorted(set([0.0, max(0.0, wall_t - hcbd), wall_t]))
        wparts = []
        for i in range(len(zs) - 1):
            za, zb = zs[i], zs[i + 1]
            if zb - za < 1e-4:
                continue
            geo_l = wplate_local
            if cut_full is not None:
                geo_l = geo_l.difference(cut_full)
            if za >= wall_t - hcbd - 1e-6 and holes_cb:
                geo_l = geo_l.difference(unary_union(holes_cb))
            if geom_area(geo_l) > 0.5:
                wparts.append(extrude_geom(geo_l, za, zb))
        wp_mesh_local = union_solids(wparts) if len(wparts) > 1 else (wparts[0] if wparts else EMPTY_MESH)
        # local (x,y,z) -> world (z, x, y)：板贴墙于 X∈[0, wall_t]
        R_wall = ((0.0, 0.0, 1.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0))
        wp_mesh = transform_mesh(wp_mesh_local, R_wall, (0.0, 0.0, 0.0))
        add_part("S:wall", "贴墙安装板（含沉头孔）", wp_mesh, "wall_color", "hole")
        # ---------- 5) 连接臂
        azs = [Hb * 0.5] if arm_count == 1 else [Hb * 0.26, Hb * 0.74]
        arm_geos = []
        for az in azs:
            ax0 = wall_t - 2.5
            ax1 = x0 + 2.5
            arm_geos.append(box(ax0, -arm_w / 2.0 - T / 2.0, ax1, arm_w / 2.0 - T / 2.0))
        for k, az in enumerate(azs):
            # 每个臂单独位于自己的 Z 高度，避免互相重叠：拆分成单臂独立零件
            g = arm_geos[k]
            am = extrude_geom(g, az - arm_h / 2.0, az + arm_h / 2.0)
            if not am.is_empty:
                add_part(f"S:arm{k + 1}", f"连接臂 #{k + 1}", am, "arm_color", "box")
        if arm_len < 6.0:
            res.issues.append(Issue("info", "arm_short", "连接臂长度很短：班牌几乎贴墙安装。"))

    tick(0.9, "校验网格与打印机平台…")
    # ---------- 6) 校验与统计
    all_min = [1e9, 1e9, 1e9]
    all_max = [-1e9, -1e9, -1e9]
    total_tris = 0
    for pp in res.parts:
        if pp.mesh.is_empty:
            continue
        b = pp.mesh.bounds()
        for k in range(3):
            all_min[k] = min(all_min[k], b[k])
            all_max[k] = max(all_max[k], b[k + 3])
        total_tris += pp.mesh.tri_count
        wt = check_watertight_any(pp.mesh)
        pp.watertight = wt["watertight"]
        if not wt["watertight"]:
            res.issues.append(Issue("error", "mesh_not_watertight",
                                    f"零件“{pp.name}”网格不水密（开放边 {wt['open_edges']}）。",
                                    part_id=pp.id, hint="请调整尺寸或文字后重试。"))
    if all_max[0] > all_min[0]:
        res.bounds = tuple(all_min) + tuple(all_max)
        res.size = (all_max[0] - all_min[0], all_max[1] - all_min[1], all_max[2] - all_min[2])
        res.letters = [{"index": 0, "char": params.get("class_text", "班牌"), "x": 0, "y": 0, "w": Wb, "h": Hb, "row": 0}]
        if printer:
            px, py, pz = printer.get("x", 256), printer.get("y", 256), printer.get("z", 256)
            sm = float(printer.get("margin", 0) or 0)
            if res.size[0] > px - 2 * sm + 0.01 or res.size[1] > py - 2 * sm + 0.01 or res.size[2] > pz - 2 * sm + 0.01:
                res.issues.append(Issue("warning", "printer_xy",
                                        f"班牌装配尺寸 {res.size[0]:.0f} × {res.size[1]:.0f} × {res.size[2]:.0f} mm 超出 {printer.get('name', '打印机')} 平台范围。",
                                        hint="可导出“平铺打印布局”或减小板面尺寸/连接臂长度。"))
    res.size = tuple(round(v, 2) for v in res.size)
    res.ok = len(res.errors) == 0
    res.stats = {"ms": round((time.perf_counter() - t0) * 1000.0, 1), "triangles": total_tris,
                 "parts": len([pp for pp in res.parts if pp.printable]), "letters": 1, "leds": 0, "mounts": int(params.get("mount_holes", 4)) if wp_enabled else 0}
    tick(1.0, "完成")
    return res
