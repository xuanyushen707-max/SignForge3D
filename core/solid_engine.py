"""立体字（实心立体艺术字）参数化建模引擎：不镂空、不发光，支持艺术字体、英文连笔、笔画加粗与连笔桥接。"""
from __future__ import annotations

import math
import os
import time

from shapely import affinity
from shapely.geometry import Polygon, MultiPolygon, LineString, Point
from shapely.ops import unary_union, nearest_points

from .engine import Issue, Part, ModelResult, params_hash, layout_letters
from .fonts import get_face, font_by_id, glyph_entries
from .geom2d import polygonal, safe_buffer, polygons_list, geom_area
from .ridge import ridge_mesh
import numpy as np
import shapely

from .mesh import (extrude_geom, extrude_polygon, union_solids, check_watertight_any, Mesh, EMPTY_MESH,
                   _clean_ring, _ring_area2, _triangulate_rings)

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
        "arc_enabled": False,
        "arc_radius": 300.0,
        "arc_dir": "up",
        "sharp_enabled": False,
        "sharp_length": 5.0,
        "scale": 1.0,
        "use_advance": True,
        "thickness": 14.0,
        "bold": 0.5,
        # ---- 字体倒角（立体字边缘斜切 / 圆弧过渡）
        "bevel_enabled": False,
        "bevel_size": 0.8,
        "bevel_segments": 12,
        "bevel_auto_segments": True,   # 自动平滑分段（按 0.11 mm 弦长自动 6–24 段）
        "bevel_profile": "soft",      # chamfer 直线斜切 | round 圆弧过渡 | soft S 形柔弧（G2 连续，最圆滑）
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
        "import_outline": "", "import_outline_name": "", "import_outline_scale": 1.0,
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


def _manifold_tris3(pg):
    """用 manifold3d 对带孔二维多边形做可靠三角化（拉伸极薄实体取其顶面三角形）。
    返回 [((x0,y0),(x1,y1),(x2,y2)), ...]，每个三角形在 XY 平面为逆时针。"""
    try:
        import manifold3d
        if pg is None or pg.is_empty:
            return []
        if pg.geom_type != "Polygon":
            out_all = []
            for sub in polygons_list(pg):
                out_all.extend(_manifold_tris3(sub))
            return out_all
        ext = _clean_ring(list(pg.exterior.coords), ccw=True)
        if not ext:
            return []
        holes = [h for h in (_clean_ring(list(r.coords), ccw=False) for r in pg.interiors) if h]
        rings = [[(float(x), float(y)) for x, y in r] for r in ([ext] + holes)]
        cs = manifold3d.CrossSection(rings)
        if cs.is_empty():
            return []
        eps = 1e-3
        man = cs.extrude(eps)
        if man.status() != manifold3d.Error.NoError:
            return []
        om = man.to_mesh()
        v = np.asarray(om.vert_properties)[:, :3].astype(np.float64)
        t = np.asarray(om.tri_verts).astype(np.int64)
        out = []
        for tri in t:
            p0, p1, p2 = v[tri[0]], v[tri[1]], v[tri[2]]
            if p0[2] > eps * 0.5 and p1[2] > eps * 0.5 and p2[2] > eps * 0.5:
                cr = (p1[0] - p0[0]) * (p2[1] - p0[1]) - (p1[1] - p0[1]) * (p2[0] - p0[0])
                if abs(cr) < 1e-12:
                    continue
                if cr < 0:
                    p1, p2 = p2, p1
                out.append(((float(p0[0]), float(p0[1])), (float(p1[0]), float(p1[1])), (float(p2[0]), float(p2[1]))))
        return out
    except Exception:
        return []


def bevel_effective_segments(size: float, segments: int = 12, profile: str = "soft", auto: bool = True) -> int:
    """实际使用的倒角分段数：直线斜切恒为 1；自动模式下按曲线弧长以约 0.11 mm 弦长细分（6–24 段）。"""
    if profile == "chamfer":
        return 1
    if auto:
        arc = (math.pi / 2.0) * float(size) if profile == "round" else 1.22 * float(size)
        return int(max(6, min(24, math.ceil(arc / 0.11))))
    return max(1, min(24, int(segments)))


def bevel_recommended_layer(size: float) -> float:
    """按倒角尺寸给出建议打印层高（mm）：曲面圆弧半径≈倒角尺寸，层高越小曲面台阶 / 层纹越不明显。"""
    return round(max(0.06, min(0.16, float(size) * 0.08)), 2)


def _bevel_rings(pg):
    ext = _clean_ring(list(pg.exterior.coords), ccw=True)
    if not ext:
        return []
    rings = [ext]
    for r in pg.interiors:
        h = _clean_ring(list(r.coords), ccw=False)
        if h:
            rings.append(h)
    return rings


def _bevel_ring_normals(rings):
    """坐标(4位小数) -> 水平外法线单位向量（角平分）。"""
    out = {}
    for r in rings:
        P = np.asarray(r, dtype=np.float64)
        n = len(P)
        if n < 3:
            continue
        ep = P - np.roll(P, 1, axis=0)
        en = np.roll(P, -1, axis=0) - P
        lp = np.hypot(ep[:, 0], ep[:, 1]); lp[lp < 1e-12] = 1.0
        ln = np.hypot(en[:, 0], en[:, 1]); ln[ln < 1e-12] = 1.0
        npv = np.stack([-ep[:, 1] / lp, ep[:, 0] / lp], axis=1)
        nnv = np.stack([-en[:, 1] / ln, en[:, 0] / ln], axis=1)
        bis = npv + nnv
        bl = np.hypot(bis[:, 0], bis[:, 1])
        bad = bl < 1e-6
        if np.any(bad):
            bis[bad] = nnv[bad]; bl[bad] = 1.0
        bis = bis / bl[:, None]
        for q, nv in zip(r, bis):
            out[(round(q[0], 4), round(q[1], 4))] = (-float(nv[0]), -float(nv[1]))
    return out


def _bevel_profile_points(profile, n, b):
    ts = np.linspace(0.0, 1.0, n + 1)
    if profile == "chamfer":
        return b * ts, b * ts, np.full(n + 1, math.pi / 4.0)
    if profile == "round":
        th = ts * (math.pi / 2.0)
        return b * (1.0 - np.cos(th)), b * np.sin(th), th
    def th_fn(t):
        return (math.pi / 2.0) * (6.0 * t ** 5 - 15.0 * t ** 4 + 10.0 * t ** 3)
    grid = np.linspace(0.0, 1.0, 2001)
    thg = np.array([th_fn(float(x)) for x in grid])
    si, co = np.sin(thg), np.cos(thg)
    dg = grid[1] - grid[0]
    cs = np.concatenate([[0.0], np.cumsum((si[1:] + si[:-1]) * 0.5 * dg)])
    cc = np.concatenate([[0.0], np.cumsum((co[1:] + co[:-1]) * 0.5 * dg)])
    tot = max(1e-9, float(cc[-1]))
    return b * np.interp(ts, grid, cs) / tot, b * np.interp(ts, grid, cc) / tot, np.array([th_fn(float(t)) for t in ts])


def _bevel_cap_tris(rings):
    """任意带孔多边形端盖三角化：先用可见桥把孔并入外环（自实现），再耳切。
    保证端盖边界逐点使用原环顶点、不跳过共线点，与侧带边界完全吻合（水密）。"""
    if not rings or len(rings[0]) < 3:
        return [], []
    outer = list(rings[0])
    holes = [list(r) for r in rings[1:]]
    all_pts = [q for r in rings for q in r]
    # 以 shapely 校验桥接结果（仅作最终校验，成本低）
    try:
        reg_poly = Polygon(rings[0], rings[1:])
        reg_area = float(reg_poly.area)
    except Exception:
        return [], []

    def isect(a, b, c, d):
        def cr(o, p, q):
            return (p[0] - o[0]) * (q[1] - o[1]) - (p[1] - o[1]) * (q[0] - o[0])
        d1, d2 = cr(a, b, c), cr(a, b, d)
        d3, d4 = cr(c, d, a), cr(c, d, b)
        if ((d1 > 1e-9 and d2 < -1e-9) or (d1 < -1e-9 and d2 > 1e-9)) and ((d3 > 1e-9 and d4 < -1e-9) or (d3 < -1e-9 and d4 > 1e-9)):
            return True
        return False

    def on_seg(a, b, q):
        if abs((b[0] - a[0]) * (q[1] - a[1]) - (b[1] - a[1]) * (q[0] - a[0])) > 1e-7:
            return False
        return min(a[0], b[0]) - 1e-9 <= q[0] <= max(a[0], b[0]) + 1e-9 and min(a[1], b[1]) - 1e-9 <= q[1] <= max(a[1], b[1]) + 1e-9

    def collinear(a, b, c):
        return abs((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])) < 1e-7

    def _shoe_area(pts):
        return abs(sum(pts[i][0] * pts[(i + 1) % len(pts)][1] - pts[(i + 1) % len(pts)][0] * pts[i][1] for i in range(len(pts)))) / 2.0

    cur_area = _shoe_area(outer)
    guard = 0
    while holes and guard < 50:
        guard += 1
        # 选择最靠右的孔优先桥接
        holes.sort(key=lambda hp: -max(q[0] for q in hp))
        hp = holes.pop(0)
        # 孔上最右顶点
        hi = max(range(len(hp)), key=lambda i: (hp[i][0], hp[i][1]))
        h = hp[hi]
        # 候选外环顶点按距离升序
        cand = sorted(range(len(outer)), key=lambda i: (outer[i][0] - h[0]) ** 2 + (outer[i][1] - h[1]) ** 2)
        other_rings = [outer] + holes + [hp]
        edges = []
        for r in other_rings:
            for i in range(len(r)):
                edges.append((r[i], r[(i + 1) % len(r)]))
        other_pts = [q for r in other_rings for q in r]
        chosen = None
        for oi in cand:
            o = outer[oi]
            # 不允许桥与孔/外环在端点处的邻边共线
            if collinear(h, o, hp[(hi - 1) % len(hp)]) or collinear(h, o, hp[(hi + 1) % len(hp)]):
                continue
            if collinear(h, o, outer[(oi - 1) % len(outer)]) or collinear(h, o, outer[(oi + 1) % len(outer)]):
                continue
            ok = True
            for (a, b) in edges:
                if a == h or b == h or a == o or b == o:
                    continue
                if isect(h, o, a, b) or on_seg(h, o, a) or on_seg(h, o, b):
                    ok = False
                    break
            if not ok:
                continue
            # 桥中点须位于多边形材料内部
            mx, my = (h[0] + o[0]) / 2.0, (h[1] + o[1]) / 2.0
            try:
                if not reg_poly.contains(Point(mx, my)):
                    continue
            except Exception:
                continue
            # 桥不得穿过其它顶点
            if any(q != h and q != o and on_seg(h, o, q) for q in other_pts):
                continue
            chosen = oi
            break
        if chosen is None:
            return [], []
        oi = chosen
        merged = outer[:oi + 1] + hp[hi:] + hp[:hi + 1] + outer[oi:]
        # 桥接后为弱简单多边形（桥端点重复），用鞋带面积校验：当前材料面积减去本孔面积
        expect = cur_area - _shoe_area(hp)
        if abs(_shoe_area(merged) - expect) > max(1e-2, reg_area * 2e-3):
            return [], []
        outer = merged
        cur_area = expect

    # 耳切（三角剖分）：保留所有共线边界顶点
    pts = outer
    n = len(pts)
    if n < 3:
        return [], []

    def cross(a, b, c):
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    # 确保逆时针（正面积）
    area2 = sum(pts[i][0] * pts[(i + 1) % n][1] - pts[(i + 1) % n][0] * pts[i][1] for i in range(n))
    if area2 < 0:
        pts.reverse()
    idx = list(range(len(pts)))
    tris = []
    guard = 0
    while len(idx) > 3 and guard < 200000:
        guard += 1
        m = len(idx)
        clipped = False
        for k in range(m):
            ia, ib, ic = idx[(k - 1) % m], idx[k], idx[(k + 1) % m]
            a, b, c = pts[ia], pts[ib], pts[ic]
            cr = cross(a, b, c)
            if cr <= 1e-9:
                continue
            ok = True
            for j in idx:
                if j == ia or j == ib or j == ic:
                    continue
                q = pts[j]
                if q == a or q == b or q == c:
                    continue
                c1, c2, c3 = cross(a, b, q), cross(b, c, q), cross(c, a, q)
                if c1 >= -1e-9 and c2 >= -1e-9 and c3 >= -1e-9:
                    ok = False
                    break
            if ok:
                tris.append((ia, ib, ic))
                idx.pop(k)
                clipped = True
                break
        if not clipped:
            # 去掉共线/重复顶点，避免卡死
            removed = False
            for k in range(len(idx)):
                ia, ib, ic = idx[(k - 1) % len(idx)], idx[k], idx[(k + 1) % len(idx)]
                if abs(cross(pts[ia], pts[ib], pts[ic])) < 1e-7:
                    idx.pop(k)
                    removed = True
                    break
            if not removed:
                # 兜底：切最小凸角
                best = None
                for k in range(len(idx)):
                    ia, ib, ic = idx[(k - 1) % len(idx)], idx[k], idx[(k + 1) % len(idx)]
                    cr = cross(pts[ia], pts[ib], pts[ic])
                    if cr > 1e-12 and (best is None or cr < best[0]):
                        best = (cr, k)
                if best is None:
                    break
                k = best[1]
                ia, ib, ic = idx[(k - 1) % len(idx)], idx[k], idx[(k + 1) % len(idx)]
                tris.append((ia, ib, ic))
                idx.pop(k)
    if len(idx) == 3:
        tris.append((idx[0], idx[1], idx[2]))
    return tris, pts


def _bevel_shell(poly, z0, z1, b, n, profile="chamfer"):
    try:
        if poly is None or poly.is_empty or poly.geom_type != "Polygon":
            return None
        zs = z1 - b
        if b <= 1e-4 or zs < z0 - 1e-6:
            return None
        if profile not in ("chamfer", "round", "soft"):
            profile = "chamfer"
        n = 1 if profile == "chamfer" else max(1, int(n))
        ins, zrel, theta = _bevel_profile_points(profile, n, b)
        L = n + 1
        levels, level_rings, level_nrm = [], [], []
        prev_pg = None
        prev_ins = 0.0
        base_nr = None
        for k in range(L):
            if k == 0:
                pg = poly
                prev_pg = pg; prev_ins = 0.0
            else:
                want = float(ins[k])
                if k < L - 1 and (want - prev_ins) < 3e-3:
                    pg = prev_pg
                else:
                    pg = polygonal(poly.buffer(-want, join_style=2, mitre_limit=2.4))
                    prev_pg = pg; prev_ins = want
            if pg.is_empty or (not pg.is_valid):
                return None
            pl = polygons_list(pg)
            if len(pl) != 1:
                return None
            pg = pl[0]
            if pg.area < 0.2:
                return None
            rings = _bevel_rings(pg)
            if not rings:
                return None
            if k == 0:
                base_nr = len(rings)
            elif len(rings) != base_nr:
                return None
            levels.append(pg)
            level_rings.append(rings)
            level_nrm.append(_bevel_ring_normals(rings))
        pos_np, nor_np, tris = [], [], []
        vcount = 0

        def add_mesh(pts3, nrms, tri_idx):
            nonlocal vcount
            pos_np.append(np.asarray(pts3, dtype=np.float64))
            nor_np.append(np.asarray(nrms, dtype=np.float64))
            t = np.asarray(tri_idx, dtype=np.uint32).reshape(-1, 3)
            if len(t):
                tris.append(t + vcount)
            vcount += len(pts3)

        # 1) 倒角带
        for k in range(n):
            lo, hi = levels[k], levels[k + 1]
            zl, zh = zs + float(zrel[k]), zs + float(zrel[k + 1])
            cth_l, sth_l = math.cos(float(theta[k])), math.sin(float(theta[k]))
            cth_h, sth_h = math.cos(float(theta[k + 1])), math.sin(float(theta[k + 1]))
            band = lo.difference(hi)
            hi_keys = {(round(q[0], 4), round(q[1], 4)) for rr in level_rings[k + 1] for q in rr}
            lo_keys = {(round(q[0], 4), round(q[1], 4)) for rr in level_rings[k] for q in rr}
            if band.is_empty:
                r_lo = level_rings[k]; r_hi = level_rings[k + 1]
                same = len(r_lo) == len(r_hi) and all(
                    len(a) == len(b) and all(abs(a[i][0] - b[i][0]) < 1e-6 and abs(a[i][1] - b[i][1]) < 1e-6 for i in range(len(a)))
                    for a, b in zip(r_lo, r_hi))
                if not same:
                    return None
                for ring in r_lo:
                    cn = len(ring)
                    for j in range(cn):
                        j2 = (j + 1) % cn
                        p1 = ring[j]; p2 = ring[j2]
                        n1 = level_nrm[k].get((round(p1[0], 4), round(p1[1], 4)), (0.0, -1.0))
                        n2 = level_nrm[k].get((round(p2[0], 4), round(p2[1], 4)), (0.0, -1.0))
                        pts = [[p1[0], p1[1], zl], [p2[0], p2[1], zl], [p2[0], p2[1], zh], [p1[0], p1[1], zh]]
                        nr = [[n1[0] * cth_l, n1[1] * cth_l, sth_l], [n2[0] * cth_l, n2[1] * cth_l, sth_l],
                              [n2[0] * cth_h, n2[1] * cth_h, sth_h], [n1[0] * cth_h, n1[1] * cth_h, sth_h]]
                        add_mesh(pts, nr, [(0, 1, 2), (0, 2, 3)])
                continue
            for comp in polygons_list(band):
                rings_c = _bevel_rings(comp)
                if not rings_c:
                    continue
                flat = [p for r in rings_c for p in r]
                t_idx = _triangulate_rings(rings_c)
                if len(t_idx) == 0:
                    return None
                XY = np.asarray(flat, dtype=np.float64)
                gp = shapely.points(XY)
                d_hi = np.asarray(shapely.distance(gp, hi.boundary))
                d_lo = np.asarray(shapely.distance(gp, lo.boundary))
                on_hi = d_hi <= d_lo + 1e-12
                Z = np.where(on_hi, zh, zl)
                pts3 = np.column_stack([XY, Z])
                nr = np.zeros((len(XY), 3))
                for i, (x, y) in enumerate(flat):
                    key = (round(x, 4), round(y, 4))
                    if on_hi[i]:
                        n2 = level_nrm[k + 1].get(key); c_, s_ = cth_h, sth_h
                        if n2 is None:
                            n2 = level_nrm[k].get(key) or (0.0, 0.0)
                    else:
                        n2 = level_nrm[k].get(key); c_, s_ = cth_l, sth_l
                        if n2 is None:
                            n2 = level_nrm[k + 1].get(key) or (0.0, 0.0)
                    nr[i] = (n2[0] * c_, n2[1] * c_, s_)
                add_mesh(pts3, nr, t_idx)
        # 2) 直壁
        for ring in level_rings[0]:
            cnt = len(ring)
            for j in range(cnt):
                p1 = ring[j]; p2 = ring[(j + 1) % cnt]
                ex, ey = p2[0] - p1[0], p2[1] - p1[1]
                el = math.hypot(ex, ey) or 1.0
                wnx, wny = ey / el, -ex / el
                pts = [[p1[0], p1[1], zs], [p2[0], p2[1], zs], [p2[0], p2[1], z0], [p1[0], p1[1], z0]]
                add_mesh(pts, [[wnx, wny, 0.0]] * 4, [(0, 3, 2), (0, 2, 1)])
        # 3) 顶盖（孔桥接 + 耳切，保留所有共线边界顶点，与环带边界逐点吻合）
        rings_top = level_rings[-1]
        t_top, flat_top = _bevel_cap_tris(rings_top)
        if len(t_top) == 0:
            return None
        add_mesh([[q[0], q[1], z1] for q in flat_top], [[0.0, 0.0, 1.0]] * len(flat_top), t_top)
        # 4) 底盖
        rings_bot = level_rings[0]
        t_bot, flat_bot = _bevel_cap_tris(rings_bot)
        if len(t_bot) == 0:
            return None
        t_bot = np.asarray(t_bot, dtype=np.int64)[:, [0, 2, 1]]
        add_mesh([[q[0], q[1], z0] for q in flat_bot], [[0.0, 0.0, -1.0]] * len(flat_bot), t_bot)
        all_pos = np.vstack(pos_np).astype(np.float32)
        all_nor = np.vstack(nor_np).astype(np.float32)
        idx = np.vstack(tris).astype(np.uint32)
        if len(idx) == 0:
            return None
        p64 = all_pos.astype(np.float64)
        v0, v1, v2 = p64[idx[:, 0]], p64[idx[:, 1]], p64[idx[:, 2]]
        vol = float(np.sum(np.einsum("ij,ij->i", v0, np.cross(v1, v2))) / 6.0)
        if vol < 0:
            idx = idx[:, [0, 2, 1]].copy()
            all_nor = -all_nor
        res = Mesh(all_pos, all_nor, idx)
        if not check_watertight_any(res).get("watertight"):
            return None
        return res
    except Exception as e:
                return None




def _mirror_z(mesh: Mesh, z_sum: float) -> Mesh:
    """把网格沿 Z 镜像（z' = z_sum - z），自动翻转三角形绕序与法线。"""
    from .mesh import transform_mesh
    return transform_mesh(mesh, ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, -1.0)), (0.0, 0.0, float(z_sum)))


def _extrude_beveled(geom, z0: float, z1: float, size: float, segments: int, profile: str, where: str):
    """带真实连续倒角的拉伸：顶端 / 底端倒角分别由单一水密壳体 `_bevel_shell` 生成
    （直线斜切为单段连续斜面、圆弧过渡为多段连续曲面，均非阶梯）；双面倒角为两壳体求交。
    过细笔画 / 微小内孔自动缩小该处倒角量或保持直边，并逐级校验水密，保证结果一定是水密实体。"""
    total = z1 - z0
    front = where in ("front", "both")
    back = where in ("back", "both")
    if (not front and not back) or total <= 0.2 or size <= 0.01:
        return extrude_geom(geom, z0, z1)
    b_full = max(0.05, min(float(size), total * (0.45 if (front and back) else 0.9)))
    n = max(1, int(segments))
    if profile == "chamfer":
        n = 1                                  # 直线斜切为连续平面：单段即精确，无需中间层
    polys = polygons_list(geom)
    if not polys:
        return extrude_geom(geom, z0, z1)

    def build(sc_list, maker):
        for sc in sc_list:
            b = b_full * sc
            if b < 0.08:
                break
            m = maker(b)
            if m is not None and not m.is_empty:
                return m
        return None

    def front_shell(poly, b):
        return _bevel_shell(poly, z0, z1, b, n, profile)

    def back_shell(poly, b):
        m = _bevel_shell(poly, 0.0, total, b, n, profile)
        return None if m is None else _mirror_z(m, z1)

    parts = []
    scales = (1.0, 0.75, 0.5, 0.3)
    for poly in polys:
        fa = build(scales, lambda b, p=poly: front_shell(p, b)) if front else None
        ba = build(scales, lambda b, p=poly: back_shell(p, b)) if back else None
        if front and back:
            if fa is None and ba is None:
                parts.append(extrude_polygon(poly, z0, z1))
            elif fa is None:
                parts.append(ba)               # 仅底端倒角（顶端完整）
            elif ba is None:
                parts.append(fa)               # 仅顶端倒角（底端完整）
            else:
                inter = _intersect_solids(fa, ba)
                if inter is not None and not inter.is_empty and check_watertight_any(inter).get("watertight"):
                    parts.append(inter)
                else:
                    # 交集失败：退而求其次只用顶端倒角壳体（仍水密）
                    parts.append(fa)
        elif front:
            parts.append(fa if fa is not None else extrude_polygon(poly, z0, z1))
        elif back:
            parts.append(ba if ba is not None else extrude_polygon(poly, z0, z1))
    meshes = [m for m in parts if m is not None and not m.is_empty]
    if not meshes:
        return extrude_geom(geom, z0, z1)
    if len(meshes) == 1:
        return meshes[0]
    u = union_solids(meshes)
    if u is not None and not u.is_empty and check_watertight_any(u).get("watertight"):
        return u
    from .mesh import merge_meshes
    return merge_meshes(meshes)


def _intersect_solids(a: Mesh, b: Mesh):
    """manifold3d 实体求交（a ^ b），失败返回 None。"""
    try:
        import manifold3d
        from .mesh import weld_mesh, flatten_mesh, mesh_signed_volume
        if a is None or b is None or a.is_empty or b.is_empty:
            return None
        pa, ta = weld_mesh(a)
        pb, tb = weld_mesh(b)
        ma = manifold3d.Manifold(manifold3d.Mesh(vert_properties=pa, tri_verts=ta))
        mb = manifold3d.Manifold(manifold3d.Mesh(vert_properties=pb, tri_verts=tb))
        if ma.status() != manifold3d.Error.NoError or mb.status() != manifold3d.Error.NoError:
            return None
        r = ma ^ mb
        if r.status() != manifold3d.Error.NoError:
            return None
        om = r.to_mesh()
        p = np.asarray(om.vert_properties)[:, :3].astype(np.float32)
        t = np.asarray(om.tri_verts).astype(np.uint32)
        if len(t) == 0:
            return None
        out = flatten_mesh(Mesh(p, np.zeros_like(p), t))
        if mesh_signed_volume(out) < 0:
            out.indices = out.indices[:, [0, 2, 1]].copy()
            out.normals = -out.normals
        return out
    except Exception:
        return None


def build_solid(params: dict, printer: dict | None = None, progress=None, cancel=None) -> ModelResult:
    t0 = time.perf_counter()
    res = ModelResult(engine="solid", params_hash=params_hash(params))

    def tick(p, msg):
        if progress:
            progress(p, msg)

    def cancelled():
        return bool(cancel and cancel())

    tick(0.05, "解析字体与文字…")
    imp_path = str(params.get("import_outline") or "").strip()
    imp_scale = float(params.get("import_outline_scale", 1.0) or 1.0)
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
    bv_segs_manual = max(1, min(24, int(params.get("bevel_segments", 12))))
    bv_auto = bool(params.get("bevel_auto_segments", True))
    bv_profile = params.get("bevel_profile", "soft")
    if bv_profile not in ("chamfer", "round", "soft"):
        bv_profile = "soft"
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
    bv_segs = bevel_effective_segments(eff_b, bv_segs_manual, bv_profile, bv_auto)
    bv_layer = bevel_recommended_layer(eff_b)
    ridge_on = bool(params.get("sharp_enabled", False))
    ridge_h = max(0.5, min(16.0, float(params.get("sharp_length", 5.0) or 5.0)))

    def letter_mesh(geo):
        if ridge_on:
            z_top = letter_z0 + thickness
            if bv_on and bv_where in ("back", "both"):
                body = _extrude_beveled(geo, letter_z0, z_top, eff_b, bv_segs, bv_profile, "back")
                roof = ridge_mesh(geo, z_top, z_top, ridge_h)
                if roof is not None and not roof.is_empty:
                    u = union_solids([body, roof])
                    if u is not None and not u.is_empty and check_watertight_any(u).get("watertight"):
                        return u
            return ridge_mesh(geo, letter_z0, z_top, ridge_h)
        if not bv_on:
            return extrude_geom(geo, letter_z0, letter_z0 + thickness)
        return _extrude_beveled(geo, letter_z0, letter_z0 + thickness, eff_b, bv_segs, bv_profile, bv_where)

    finfo = {"name": "字体"}
    placed = []
    missing = []
    if imp_path:
        # ---- 图纸导入自动生成：读取 DXF 闭合轮廓直接拉伸成立体字
        try:
            from .dxf_import import load_outline_parts
            placed = load_outline_parts(imp_path, scale=imp_scale, spacing_mm=max(2.0, spacing if spacing > 0 else 4.0))
        except Exception as exc:
            res.issues.append(Issue("error", "outline_import_fail", f"DXF 图纸导入失败：{exc}",
                                    hint="请确认文件为有效的 DXF 图纸且包含闭合轮廓（可尝试在 CAD / CorelDRAW 中重新导出 DXF）。"))
            res.ok = False
            res.stats = {"ms": round((time.perf_counter() - t0) * 1000, 1)}
            return res
        res.issues.append(Issue("info", "outline_import",
                                f"已启用图纸导入：{params.get('import_outline_name') or os.path.basename(imp_path)}（{len(placed)} 个图形部件，缩放 {imp_scale:.2f}×，1 DXF 单位 = 1 mm）。"))
    else:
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
    if placed and params.get("arc_enabled") and not imp_path:
        from .geom2d import apply_arc_layout
        placed = apply_arc_layout(placed, float(params.get("arc_radius", 300.0) or 300.0),
                                  params.get("arc_dir", "up"), row_gap=max(2.0, height * 0.12))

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

    if ridge_on:
        res.issues.append(Issue("info", "sharp_style",
                                f"已启用尖脊字（广告尖脊 / 尖鼓字）：笔画正面从轮廓边缘向笔画中心线隆起成尖脊，脊线最高抬高 {ridge_h:.1f} mm"
                                f"（总厚度 {thickness + ridge_h:.1f} mm）；外轮廓尺寸不变，尖脊面自下而上逐层收窄，无需支撑即可打印。"))
        if bv_on and bv_where == "front":
            res.issues.append(Issue("info", "ridge_bevel_note",
                                    "尖脊字模式下正面已由尖脊面替代，原「正面倒角」不再生效；如需边缘倒角，可把倒角位置改为「背面」或「双面」（将作用于背面）。"))
    if bv_on:
        prof_name = {"round": "圆弧过渡（真实 1/4 圆弧曲面）", "soft": "S 形柔弧（曲率连续超柔过渡）"}.get(bv_profile, "直线斜切（单段 45° 连续斜面）")
        where_eff = "back" if (ridge_on and bv_where in ("back", "both")) else bv_where
        where_name = {"front": "正面", "back": ("背面（正面已由尖脊替代）" if ridge_on else "背面"), "both": ("背面（正面已由尖脊替代）" if ridge_on else "双面")}.get(where_eff, "正面")
        _seg_txt = "1 段连续斜面" if bv_profile == "chamfer" else (f"{bv_segs} 段{'（自动平滑分段）' if bv_auto else '（手动分段）'}")
        _msg = f"已启用字体倒角：{prof_name}、尺寸 {eff_b:.1f} mm、{_seg_txt}、位置 {where_name}。"
        if bv_profile != "chamfer":
            _msg += (f" 曲面为连续放样（非逐层阶梯），建议打印层高 ≤ {bv_layer:.2f} mm 并在切片软件开启「可变层高 / 自适应层高」，"
                     f"可基本消除曲面层纹，边缘过渡更圆润、手感更舒服。")
        res.issues.append(Issue("info", "bevel_info", _msg))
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
                 "bevel": {"enabled": bv_on, "size": round(eff_b, 2), "profile": bv_profile, "where": bv_where,
                           "segments": bv_segs, "auto_segments": bv_auto, "recommended_layer_mm": bv_layer} if bv_on else None,
                 "ridge": {"enabled": ridge_on, "height": round(ridge_h, 2)} if ridge_on else None}
    tick(1.0, "完成")
    return res
