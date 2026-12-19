"""立体字（实心立体艺术字）参数化建模引擎：不镂空、不发光，支持艺术字体、英文连笔、笔画加粗与连笔桥接。"""
from __future__ import annotations

import math
import time

from shapely import affinity
from shapely.geometry import Polygon, MultiPolygon, LineString
from shapely.ops import unary_union, nearest_points

from .engine import Issue, Part, ModelResult, params_hash, layout_letters
from .fonts import get_face, font_by_id, glyph_entries
from .geom2d import polygonal, safe_buffer, polygons_list, geom_area
from .mesh import extrude_geom, union_solids, check_watertight_any, Mesh, EMPTY_MESH

SOLID_DEFAULT_FONT = "greatvibes-regular.ttf#0"


def default_solid_params() -> dict:
    return {
        "kind": "solid",
        "name": "未命名立体字",
        "text": "Dream",
        "font_id": SOLID_DEFAULT_FONT,
        "font_path": "", "font_index": 0,
        "height": 80.0,
        "letter_spacing": 0.0,
        "line_spacing": 1.25,
        "align": "center",
        "scale": 1.0,
        "use_advance": True,
        "thickness": 14.0,
        "bold": 0.5,
        # ---- 字体倒角（立体字边缘斜切 / 圆弧过渡）
        "bevel_enabled": False,
        "bevel_size": 0.8,
        "bevel_segments": 4,
        "bevel_profile": "chamfer",   # chamfer 直线斜切 | round 圆弧过渡
        "bevel_where": "front",       # front 正面 | back 背面 | both 双面
        "bridge": False,
        "bridge_distance": 2.0,
        "combine": False,
        "color": "#2F7BFF",
        # ---- 透明底板（仿 0.6mm 透明底片：文字凸起在透明薄底上，可整体拿取）
        "backing_enabled": False,
        "backing_thickness": 0.6,
        "backing_margin": 3.0,
        "backing_color": "#E8F4FF",
        "translucent_preview": True,
        # ---- 背面深色连接筋（断笔/断字自动补强，位于背面底层，颜色偏深不明显）
        "connectors_enabled": False,
        "connector_thickness": 1.0,
        "connector_width": 2.4,
        "connector_max_gap": 10.0,
        "connector_color": "#1F2328",
        "part_colors": {},
        "printer_id": "bambu_a1",
        "export_layout": "assembly",
        "curve_tol": 0.03,
        "explode": 0.0,
    }


def _layout_uniform(face, text: str, height_mm: float, letter_spacing: float, line_spacing: float,
                    align: str, use_advance: bool, tol_mm: float):
    """统一缩放（按全部字符的最大字形高度）并布局。返回 (glyphs, missing)。
    glyphs: [{char, geom(模型坐标，已按行对齐), w, h, line, index}]"""
    lines_txt = text.replace("\r", "").split("\n")
    chars = [c for c in text.replace("\r", "").replace("\n", "") if c not in (" ", "\u3000", "\t")]
    # 1) 计算统一缩放比例（字体单位 -> mm）
    units_h = 1.0
    for ch in set(chars):
        gd = face.glyph(ch, tolerance=0.4)
        if gd.missing or gd.geom.is_empty:
            continue
        h = gd.bbox[3] - gd.bbox[1]
        units_h = max(units_h, h)
    scale = height_mm / units_h
    tol_units = max(0.05, min(4.0, tol_mm / max(scale, 1e-6)))
    # 2) 每行布局
    missing = []
    line_items: list[list[dict]] = []
    space_adv_units = 0.0
    try:
        sp = face.glyph(" ", tolerance=1.0)
        space_adv_units = float(sp.advance)
    except Exception:
        pass
    for line in lines_txt:
        items = []
        cursor = 0.0
        for ch in line:
            if ch in (" ", "\u3000", "\t"):
                cursor += (space_adv_units if space_adv_units > 0 else units_h * 0.28) * scale + max(0.0, letter_spacing)
                continue
            gd = face.glyph(ch, tolerance=tol_units)
            if gd.missing or gd.geom.is_empty:
                if ch not in missing:
                    missing.append(ch)
                continue
            g = affinity.scale(gd.geom, xfact=scale, yfact=scale, origin=(0, 0))
            g = polygonal(g)
            if g.is_empty:
                continue
            bb = g.bounds
            w = bb[2] - bb[0]
            adv = float(gd.advance) * scale
            if use_advance and adv > 0.5:
                dx = cursor
                cursor += adv + letter_spacing
            else:
                dx = cursor - bb[0]
                cursor += w + letter_spacing
            items.append({"char": ch, "geom": affinity.translate(g, xoff=dx, yoff=0.0), "bbox0": bb})
        line_items.append(items)
    # 3) 行对齐与纵向排布（以基线 0 为第一行基线，向下叠加）
    placed = []
    idx = 0
    ys = []
    cur_top = 0.0
    # 先计算每行实际包围盒
    row_bounds = []
    for items in line_items:
        if not items:
            row_bounds.append(None)
            continue
        g = unary_union([it["geom"] for it in items])
        row_bounds.append(g.bounds if not g.is_empty else None)
    # 自上而下排布：首行顶端 y=0
    y_cursor = 0.0
    pitch_base = height_mm * line_spacing
    for li, items in enumerate(line_items):
        if not items:
            continue
        rb = row_bounds[li]
        # 行放置：基线在 y_cursor - row_height_above? 使用统一基线间距
        baseline_y = -li * pitch_base
        # 水平对齐
        minx, maxx = rb[0], rb[2]
        if align == "left":
            xshift = 0.0
        elif align == "right":
            xshift = -maxx
        else:
            xshift = -(minx + maxx) / 2.0
        for it in items:
            g2 = affinity.translate(it["geom"], xoff=xshift, yoff=baseline_y)
            b = g2.bounds
            placed.append({"char": it["char"], "geom": g2, "w": b[2] - b[0], "h": b[3] - b[1], "line": li, "index": idx})
            idx += 1
    return placed, missing


def _compute_connectors(comps: list, max_gap: float, width: float):
    """在断开的笔画/字母之间生成背面连接筋（胶囊形桥梁）。
    以 Kruskal 最小生成树方式仅连接间距 ≤ max_gap 的断开部件，返回 (连接筋几何, 已连接条数, 未连接部件数)。"""
    n = len(comps)
    if n < 2 or max_gap <= 0:
        return MultiPolygon(), 0, 0
    edges = []
    for i in range(n):
        for j in range(i + 1, n):
            try:
                d = float(comps[i].distance(comps[j]))
            except Exception:
                continue
            if d <= max_gap + 1e-6:
                edges.append((d, i, j))
    if not edges:
        return MultiPolygon(), 0, n
    edges.sort(key=lambda e: e[0])
    parent = list(range(n))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    caps = []
    bridges = 0
    ext_pad = min(1.6, max(0.6, width * 0.45))
    for d, i, j in edges:
        ri, rj = find(i), find(j)
        if ri == rj:
            continue
        parent[ri] = rj
        try:
            a, b = nearest_points(comps[i], comps[j])
        except Exception:
            continue
        dx, dy = b.x - a.x, b.y - a.y
        L = math.hypot(dx, dy)
        if L < 1e-6:
            continue
        ux, uy = dx / L, dy / L
        p0 = (a.x - ux * ext_pad, a.y - uy * ext_pad)
        p1 = (b.x + ux * ext_pad, b.y + uy * ext_pad)
        try:
            cap = LineString([p0, p1]).buffer(width / 2.0, cap_style=1, quad_segs=6)
            if not cap.is_empty:
                caps.append(cap)
                bridges += 1
        except Exception:
            continue
    roots = {find(i) for i in range(n)}
    geo = polygonal(unary_union(caps)) if caps else MultiPolygon()
    return geo, bridges, max(0, len(roots) - 1)


def _bevel_inset(b: float, t: float, profile: str) -> float:
    """倒角轮廓内缩量：t∈(0,1] 为倒角区内位置（0 起坡 → 1 端面）。chamfer 线性(45°)，round 为四分之一圆弧。"""
    if profile == "round":
        return b * (1.0 - math.sqrt(max(0.0, 1.0 - t * t)))
    return b * t


def _extrude_beveled(geom, z0: float, z1: float, size: float, segments: int, profile: str, where: str):
    """带倒角拉伸：逐层内缩切片（每层为真实水密拉伸体）逼近斜切 / 圆弧倒角，可作用于正面、背面或双面。"""
    total = z1 - z0
    front = where in ("front", "both")
    back = where in ("back", "both")
    if (not front and not back) or total <= 0.2 or size <= 0.01:
        return extrude_geom(geom, z0, z1)
    b = max(0.05, min(float(size), total * (0.45 if (front and back) else 0.9)))
    n = max(1, int(segments))
    layers = []
    zb = z0 + (b if back else 0.0)
    zt = z1 - (b if front else 0.0)
    if zt - zb > 1e-4:
        layers.append(extrude_geom(geom, zb, zt))

    def slice_geo(ins: float):
        if ins <= 1e-4:
            return geom
        g2 = safe_buffer(geom, -ins)
        return g2 if (not g2.is_empty and geom_area(g2) > 0.05) else None

    if front:
        for i in range(1, n + 1):
            g2 = slice_geo(_bevel_inset(b, i / n, profile))
            if g2 is None:
                continue
            za = z1 - b + b * (i - 1) / n
            zb2 = z1 - b + b * i / n
            layers.append(extrude_geom(g2, za, zb2))
    if back:
        for i in range(1, n + 1):
            g2 = slice_geo(_bevel_inset(b, i / n, profile))
            if g2 is None:
                continue
            za = z0 + b * (1.0 - i / n)
            zb2 = z0 + b * (1.0 - (i - 1) / n)
            layers.append(extrude_geom(g2, za, zb2))
    meshes = [m for m in layers if not m.is_empty]
    if not meshes:
        return extrude_geom(geom, z0, z1)
    return meshes[0] if len(meshes) == 1 else union_solids(meshes)


def build_solid(params: dict, printer: dict | None = None, progress=None, cancel=None) -> ModelResult:
    t0 = time.perf_counter()
    res = ModelResult(engine="solid", params_hash=params_hash(params))

    def tick(p, msg):
        if progress:
            progress(p, msg)

    def cancelled():
        return bool(cancel and cancel())

    tick(0.05, "解析字体与文字…")
    fid = params.get("font_id") or SOLID_DEFAULT_FONT
    finfo = font_by_id(fid)
    if finfo is None and params.get("font_path"):
        finfo = {"id": fid, "name": fid, "path": params["font_path"], "index": int(params.get("font_index", 0))}
    if finfo is None:
        res.issues.append(Issue("error", "font_missing", f"未找到字体：{fid}", hint="请选择其它字体或导入 TTF/OTF 字体。"))
        res.ok = False
        return res
    try:
        face = get_face(finfo["path"], int(finfo.get("index", 0)))
    except Exception as exc:
        res.issues.append(Issue("error", "font_load", f"字体加载失败：{exc}", hint="请更换字体文件。"))
        res.ok = False
        return res

    text = str(params.get("text", "")).strip()
    if not text:
        res.issues.append(Issue("error", "text_empty", "请输入要建模的文字。", hint="例如英文连笔：Dream、Beauty；中文：欢迎光临。"))
        res.ok = False
        return res

    height = float(params.get("height", 80.0))
    spacing = float(params.get("letter_spacing", 0.0))
    line_spacing = float(params.get("line_spacing", 1.25))
    align = params.get("align", "center")
    use_advance = bool(params.get("use_advance", True))
    thickness = max(0.8, float(params.get("thickness", 14.0)))
    bold = float(params.get("bold", 0.5))
    bridge = bool(params.get("bridge", False))
    bridge_d = max(0.2, float(params.get("bridge_distance", 2.0)))
    combine = bool(params.get("combine", False)) or bridge
    curve_tol = float(params.get("curve_tol", 0.03))
    bv_on = bool(params.get("bevel_enabled", False))
    bv_size = max(0.1, float(params.get("bevel_size", 0.8)))
    bv_segs = max(1, min(8, int(params.get("bevel_segments", 4))))
    bv_profile = params.get("bevel_profile", "chamfer")
    if bv_profile not in ("chamfer", "round"):
        bv_profile = "chamfer"
    bv_where = params.get("bevel_where", "front")
    if bv_where not in ("front", "back", "both"):
        bv_where = "front"
    bv_clamped = False
    eff_b = bv_size
    if bv_on:
        lim = thickness * (0.45 if bv_where == "both" else 0.9)
        if bv_size > lim:
            bv_clamped = True
            eff_b = max(0.1, lim)

    def letter_mesh(geo):
        if not bv_on:
            return extrude_geom(geo, letter_z0, letter_z0 + thickness)
        return _extrude_beveled(geo, letter_z0, letter_z0 + thickness, eff_b, bv_segs, bv_profile, bv_where)

    try:
        placed, missing = _layout_uniform(face, text, height, spacing, line_spacing, align, use_advance, curve_tol)
    except Exception as exc:
        res.issues.append(Issue("error", "glyph_fail", f"字形轮廓解析失败：{exc}", hint="请更换字体或简化文字。"))
        res.ok = False
        return res
    if missing:
        res.issues.append(Issue("warning", "glyph_missing",
                                f"字体“{finfo['name']}”缺少字符：{'、'.join(missing)}，已跳过。",
                                hint="英文花体艺术字体通常只包含拉丁字母；中文请切换“艺术·中文”或中文系统字体。"))
    if not placed:
        res.issues.append(Issue("error", "no_glyphs", "没有可建模的有效字形。", hint="请检查文字内容与字体是否匹配（英文花体需输入英文字母）。"))
        res.ok = False
        res.stats = {"ms": round((time.perf_counter() - t0) * 1000, 1)}
        return res

    if bold > 0.01:
        tick(0.2, "笔画加粗（轮廓外扩）…")
        for g in placed:
            nb = safe_buffer(g["geom"], bold)
            if not nb.is_empty:
                g["geom"] = nb
    # 整体缩放
    s = float(params.get("scale", 1.0))
    if abs(s - 1.0) > 1e-6:
        for g in placed:
            g["geom"] = affinity.scale(g["geom"], xfact=s, yfact=s, origin=(0, 0))

    def clean_geoms(geoms):
        out = []
        for g in geoms:
            g = polygonal(g)
            if g.is_empty or geom_area(g) < 0.05:
                continue
            out.append(g)
        return out

    # ---- 透明底板 / 背面连接筋参数与层叠顺序（自下而上：连接筋 → 透明底板 → 立体字）
    bk_on = bool(params.get("backing_enabled", False))
    bk_t = max(0.2, float(params.get("backing_thickness", 0.6))) if bk_on else 0.0
    bk_m = max(0.5, float(params.get("backing_margin", 3.0)))
    cn_on = bool(params.get("connectors_enabled", False))
    cn_t = max(0.4, float(params.get("connector_thickness", 1.0))) if cn_on else 0.0
    cn_w = max(1.2, float(params.get("connector_width", 2.4)))
    cn_gap = float(params.get("connector_max_gap", 10.0))
    conn_z0 = 0.0
    bk_z0 = conn_z0 + cn_t
    letter_z0 = bk_z0 + bk_t
    conn_color = params.get("connector_color", "#1F2328")
    bk_color = params.get("backing_color", "#E8F4FF")
    total_bridges = 0
    remain_unconnected = 0

    def color_for_solid(pid):
        pc = params.get("part_colors") or {}
        return pc.get(pid, params.get("color", "#2F7BFF"))

    # ---- 透明底板（独立零件，半透明预览）
    if bk_on:
        tick(0.25, "生成透明底板…")
        all_for_backing = clean_geoms([g["geom"] for g in placed])
        if all_for_backing:
            foot = safe_buffer(polygonal(unary_union(all_for_backing)), bk_m)
            if not foot.is_empty:
                bmesh = extrude_geom(foot, bk_z0, bk_z0 + bk_t)
                if not bmesh.is_empty:
                    res.parts.append(Part("S:backing", None, "base", "透明底板", bmesh, bk_color, printable=True,
                                          translucent=True, explode_factor=0.0,
                                          meta={"icon": "face", "color_key": "backing_color", "role": "backing"}))
                    res.issues.append(Issue("info", "backing_info",
                                            f"已添加透明底板：厚 {bk_t:.1f} mm、轮廓外扩 {bk_m:.1f} mm（独立零件，3MF 中可分配透明/浅色耗材；屏幕半透明仅为预览）。"))

    if combine:
        tick(0.3, "合并字形与连笔桥接…")
        geoms = clean_geoms([g["geom"] for g in placed])
        if not geoms:
            res.issues.append(Issue("error", "glyph_degenerate", "字形轮廓退化，无法生成实体。", hint="请减小加粗量或更换字体。"))
            res.ok = False
            return res
        merged = polygonal(unary_union(geoms))
        if bridge:
            merged = safe_buffer(safe_buffer(merged, bridge_d), -bridge_d)
            if merged.is_empty:
                merged = polygonal(unary_union(geoms))
        merged = polygonal(merged)
        if bridge and not params.get("combine"):
            res.issues.append(Issue("info", "bridge_combined", "已开启“连笔桥接”，相邻笔画已自动连接，按整体单件输出。"))
        if cancelled():
            res.issues.append(Issue("info", "cancelled", "已取消本次计算。"))
            res.ok = False
            return res
        if cn_on:
            conn_geo, nb, rem = _compute_connectors(polygons_list(merged), cn_gap, cn_w)
            total_bridges += nb
            remain_unconnected += rem
            if not conn_geo.is_empty:
                cmesh = extrude_geom(conn_geo, conn_z0, conn_z0 + cn_t)
                if not cmesh.is_empty:
                    res.parts.append(Part("S:conn", None, "base", "背面连接筋", cmesh, conn_color, printable=True,
                                          explode_factor=0.0,
                                          meta={"icon": "spark", "color_key": "connector_color", "role": "connector"}))
        mesh = letter_mesh(merged)
        if mesh.is_empty:
            res.issues.append(Issue("error", "mesh_empty", "立体字网格为空。", hint="请增大字高或减小加粗量。"))
            res.ok = False
            return res
        pid = "S:all"
        part = Part(pid, None, "base", "立体字（整体）", mesh, color_for_solid(pid), printable=True,
                    meta={"char": text.replace("\n", " ")[:8], "icon": "letters"})
        res.parts.append(part)
        for i, g in enumerate(placed):
            res.letters.append({"index": i, "char": g["char"], "x": 0.0, "y": 0.0, "w": g["w"], "h": g["h"], "row": g["line"], "geom": g["geom"]})
    else:
        geoms = clean_geoms([g["geom"] for g in placed])
        n = len(geoms)
        for li, (g, src) in enumerate(zip(geoms, placed)):
            if cancelled():
                res.issues.append(Issue("info", "cancelled", "已取消本次计算。"))
                res.ok = False
                return res
            tick(0.3 + 0.6 * (li / max(1, n)), f"构建第 {li + 1}/{n} 个字：{src['char']}…")
            if cn_on:
                conn_geo, nb, rem = _compute_connectors(polygons_list(g), cn_gap, cn_w)
                total_bridges += nb
                remain_unconnected += rem
                if not conn_geo.is_empty:
                    cmesh = extrude_geom(conn_geo, conn_z0, conn_z0 + cn_t)
                    if not cmesh.is_empty:
                        cid = f"S{li}:conn"
                        pc_ = (params.get("part_colors") or {}).get(cid, conn_color)
                        res.parts.append(Part(cid, li, "base", f"背面连接筋 · {src['char']}", cmesh, pc_, printable=True,
                                              explode_factor=0.0,
                                              meta={"char": src["char"], "icon": "spark", "color_key": "connector_color", "role": "connector"}))
            mesh = letter_mesh(g)
            if mesh.is_empty:
                res.issues.append(Issue("warning", "glyph_degenerate", f"[{src['char']}] 字形轮廓退化，已跳过。", hint="减小笔画加粗量或更换字体。"))
                continue
            pid = f"S{li}:solid"
            res.letters.append({"index": li, "char": src["char"], "x": 0.0, "y": 0.0, "w": src["w"], "h": src["h"], "row": src["line"], "geom": g})
            res.parts.append(Part(pid, li, "base", f"立体字 · {src['char']}", mesh, color_for_solid(pid), printable=True,
                                  meta={"char": src["char"], "icon": "letters"}))

    if cn_on:
        if total_bridges > 0:
            res.issues.append(Issue("info", "connectors_added",
                                    f"已自动生成 {total_bridges} 条背面连接筋（深色、位于背面底层，正面看起来不明显），把断开的笔画/部件连成整体。"))
        if remain_unconnected > 0:
            res.issues.append(Issue("warning", "connector_gap",
                                    f"仍有 {remain_unconnected} 处断开部件间距超过最大连接跨度 {cn_gap:.0f} mm，未添加连接筋。",
                                    hint="增大“最大连接跨度”或减小字间距/换更连贯的字体。"))

    if bv_on:
        prof_name = "圆弧过渡" if bv_profile == "round" else "直线斜切"
        where_name = {"front": "正面", "back": "背面", "both": "双面"}.get(bv_where, "正面")
        res.issues.append(Issue("info", "bevel_info",
                                f"已启用字体倒角：{prof_name}、尺寸 {eff_b:.1f} mm、{bv_segs} 段、位置 {where_name}。"))
        if bv_clamped:
            res.issues.append(Issue("warning", "bevel_clamped",
                                    f"倒角尺寸 {bv_size:.1f} mm 接近/超过立体厚度 {thickness:.1f} mm 的允许范围，已自动限制为 {eff_b:.1f} mm。",
                                    hint="减小倒角尺寸或增大立体厚度。"))
        all_letters = clean_geoms([g["geom"] for g in placed])
        if all_letters:
            merged_chk = polygonal(unary_union(all_letters))
            if safe_buffer(merged_chk, -eff_b).is_empty:
                res.issues.append(Issue("warning", "bevel_too_large",
                                        f"倒角尺寸 {eff_b:.1f} mm 超过部分笔画宽度，倒角端面可能局部消失。",
                                        hint="减小倒角尺寸或增大笔画加粗。"))
    if bold <= 0.01:
        res.issues.append(Issue("info", "thin_strokes", "未开启笔画加粗：花体/草书细笔画可能过细而不易打印，建议设置笔画加粗 0.4–1.2 mm。"))
    elif bold > 3.0:
        res.issues.append(Issue("warning", "bold_large", f"笔画加粗 {bold:.1f} mm 较大，可能导致笔画粘连或内孔闭合。", hint="建议 0.4–1.5 mm。"))

    tick(0.92, "校验网格与打印机平台…")
    all_min = [1e9, 1e9, 1e9]
    all_max = [-1e9, -1e9, -1e9]
    total_tris = 0
    for p in res.parts:
        if p.mesh.is_empty:
            continue
        b = p.mesh.bounds()
        for k in range(3):
            all_min[k] = min(all_min[k], b[k])
            all_max[k] = max(all_max[k], b[k + 3])
        total_tris += p.mesh.tri_count
        wt = check_watertight_any(p.mesh)
        p.watertight = wt["watertight"]
        if not wt["watertight"]:
            res.issues.append(Issue("error", "mesh_not_watertight",
                                    f"零件“{p.name}”网格不水密（开放边 {wt['open_edges']}）。",
                                    letter=p.letter, part_id=p.id, hint="请调整加粗/字高后重试。"))
    if all_max[0] > all_min[0]:
        W, H, Z = all_max[0] - all_min[0], all_max[1] - all_min[1], all_max[2]
        res.bounds = tuple(all_min) + tuple(all_max)
        res.size = (W, H, Z)
        if printer:
            px, py, pz = printer.get("x", 256), printer.get("y", 256), printer.get("z", 256)
            sm = float(printer.get("margin", 0) or 0)
            ax, ay, az = px - 2 * sm, py - 2 * sm, pz - 2 * sm
            if W > ax + 0.01 or H > ay + 0.01:
                res.issues.append(Issue("warning", "printer_xy",
                                        f"立体字整体尺寸 {W:.1f} × {H:.1f} mm 超出 {printer.get('name', '打印机')} 平台可用范围 {ax:.0f} × {ay:.0f} mm。",
                                        hint="减小字高/缩放，或开启“整体合并”以外的分件模式并换用更大平台。"))
            if Z > az + 0.01:
                res.issues.append(Issue("warning", "printer_z", f"立体厚度 {Z:.1f} mm 超出打印机 Z 轴可用高度 {az:.0f} mm。", hint="减小立体厚度。"))
    res.size = tuple(round(v, 2) for v in res.size)
    res.ok = len(res.errors) == 0
    res.stats = {"ms": round((time.perf_counter() - t0) * 1000.0, 1), "triangles": total_tris,
                 "parts": len([p for p in res.parts if p.printable]), "letters": len(res.letters),
                 "leds": 0, "mounts": 0, "mode": "整体合并" if combine else "逐字分件",
                 "backing": bk_on, "connectors": total_bridges,
                 "bevel": {"enabled": bv_on, "size": round(eff_b, 2), "profile": bv_profile, "where": bv_where, "segments": bv_segs} if bv_on else None}
    tick(1.0, "完成")
    return res
