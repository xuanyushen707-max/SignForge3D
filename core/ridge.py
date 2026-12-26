"""尖脊字（广告行业“尖鼓字 / 尖脊字”）几何生成。

笔画正面不是平面：从字形轮廓边缘起，沿向内等距收缩的环逐层抬高，
高度与到轮廓边缘的距离成正比，最终在笔画中心线（中轴）处汇合成一条尖脊，
侧面形成向脊线倾斜的折面（屋脊形）。纯几何、不依赖 Qt，可用于发光字透光面板与立体字。
"""
from __future__ import annotations

import math

import numpy as np
import shapely
from shapely.geometry import Polygon

from .geom2d import polygons_list, polygonal
from .mesh import (Mesh, EMPTY_MESH, _triangulate_rings, extrude_polygon, extrude_geom,
                   merge_meshes, union_solids, check_watertight)

RIDGE_MIN_RADIUS = 0.08      # 剩余内切半径小于该值时收口为尖顶（mm）
RIDGE_STEP_MAX = 1.0         # 常规等距收缩步长（mm）
RIDGE_MIN_PEAK = 0.2
RIDGE_MAX_PEAK = 20.0


def inscribed_radius(poly) -> float:
    """多边形最大内切圆半径（mm）；即最宽笔画半宽 / 最厚部位到边界的最远距离。"""
    try:
        if poly is None or poly.is_empty:
            return 0.0
        if isinstance(poly, Polygon):
            c = shapely.maximum_inscribed_circle(poly)
            return float(c.length) if c is not None and not c.is_empty else 0.0
        return max((inscribed_radius(p) for p in polygons_list(poly)), default=0.0)
    except Exception:
        return 0.0


def _roof_reach_poly(poly, d_start: float) -> float:
    """按与尖脊生成完全一致的递归收缩路径，返回该部件可达到的最大累计收缩距离（决定脊线峰高）。"""
    r = inscribed_radius(poly)
    if r <= RIDGE_MIN_RADIUS:
        return d_start
    step = min(RIDGE_STEP_MAX, max(0.10, r * 0.5))
    inner = None
    for _ in range(6):
        try:
            cand = polygonal(poly.buffer(-step, join_style=2, mitre_limit=2.4))
        except Exception:
            cand = None
        if cand is not None and not cand.is_empty and cand.area > 1e-4:
            inner = cand
            break
        step *= 0.5
        if step < 0.04:
            break
    if inner is None or inner.is_empty:
        return d_start
    mx = d_start
    d_next = d_start + step
    for child in polygons_list(inner):
        mx = max(mx, _roof_reach_poly(child, d_next))
    return mx


def roof_reach(geom) -> float:
    """字形尖脊可达到的最大收缩距离（与生成递归一致；用于校准坡度使最高脊线 = 设定尖脊高度）。"""
    try:
        polys = polygons_list(geom)
    except Exception:
        return 0.0
    return max((_roof_reach_poly(p, 0.0) for p in polys), default=0.0)


def glyph_inscribed_radius(geom) -> float:
    try:
        return max((inscribed_radius(p) for p in polygons_list(geom)), default=0.0)
    except Exception:
        return 0.0


def glyph_effective_radius(geom) -> float:
    """兼容别名：尖脊最高点对应的累计收缩距离。"""
    return roof_reach(geom)


def ridge_slope(geom, peak_height: float) -> float:
    """尖脊坡度 k = tan(坡角)：最宽笔画处峰高为 peak_height，其余笔画按局部宽度等比例降低，保证脊线连续自然。"""
    r = roof_reach(geom)
    if r < 1e-3:
        return 0.0
    h = max(RIDGE_MIN_PEAK, min(RIDGE_MAX_PEAK, float(peak_height or 0.0)))
    return h / r


def ridge_peak_height(geom, peak_height: float) -> float:
    """预览 / 信息用：该字形尖脊最高点高度（最宽笔画处 = peak_height）。"""
    k = ridge_slope(geom, peak_height)
    return k * roof_reach(geom)


def _strip_collinear(pts):
    """去掉轮廓上共线的中间顶点（保留曲率点），避免三角化丢点导致相邻面接缝不闭合。"""
    out = list(pts)
    guard = 0
    while len(out) > 3 and guard < 8:
        guard += 1
        n = len(out)
        keep = []
        removed = False
        for i in range(n):
            ax, ay = out[(i - 1) % n]
            bx, by = out[i]
            cx, cy = out[(i + 1) % n]
            abx, aby = bx - ax, by - ay
            bcx, bcy = cx - bx, cy - by
            lab = math.hypot(abx, aby)
            lbc = math.hypot(bcx, bcy)
            if lab > 1e-12 and lbc > 1e-12:
                cr = abx * bcy - aby * bcx
                if abs(cr) <= 1e-5 * lab * lbc and (abx * bcx + aby * bcy) >= 0.0:
                    removed = True
                    continue
            keep.append(out[i])
        if not removed:
            break
        out = keep
    return out


def _clean_ring(coords, ccw: bool):
    pts = []
    for x, y in coords:
        q = (float(x), float(y))
        if not pts or abs(q[0] - pts[-1][0]) > 1e-9 or abs(q[1] - pts[-1][1]) > 1e-9:
            pts.append(q)
    if len(pts) > 1 and abs(pts[0][0] - pts[-1][0]) < 1e-9 and abs(pts[0][1] - pts[-1][1]) < 1e-9:
        pts.pop()
    if len(pts) < 3:
        return []
    pts = _strip_collinear(pts)
    if len(pts) < 3:
        return []
    area = sum(pts[i][0] * pts[(i + 1) % len(pts)][1] - pts[(i + 1) % len(pts)][0] * pts[i][1] for i in range(len(pts)))
    if (area > 0) != ccw:
        pts.reverse()
    return pts


def _clean_poly(pg: Polygon) -> Polygon:
    """重建多边形：清理重复点与共线点（几何形状不变），确保所有层级使用同一顶点集。"""
    try:
        ext = _strip_collinear(_clean_ring_raw(list(pg.exterior.coords)))
        if len(ext) < 3:
            return pg
        holes = []
        for r in pg.interiors:
            h = _strip_collinear(_clean_ring_raw(list(r.coords)))
            if len(h) >= 3:
                holes.append(h)
        out = Polygon(ext, holes)
        if out.is_valid and not out.is_empty:
            return out
    except Exception:
        pass
    return pg


def _clean_ring_raw(coords):
    pts = []
    for x, y in coords:
        q = (float(x), float(y))
        if not pts or abs(q[0] - pts[-1][0]) > 1e-9 or abs(q[1] - pts[-1][1]) > 1e-9:
            pts.append(q)
    if len(pts) > 1 and abs(pts[0][0] - pts[-1][0]) < 1e-9 and abs(pts[0][1] - pts[-1][1]) < 1e-9:
        pts.pop()
    return pts


def _rings(pg):
    ext = _clean_ring(list(pg.exterior.coords), ccw=True)
    if not ext:
        return []
    out = [ext]
    for r in pg.interiors:
        h = _clean_ring(list(r.coords), ccw=False)
        if h:
            out.append(h)
    return out


def _ring_normals(rings):
    """坐标 -> 水平外法线（角平分），用于斜脊面解析法线。"""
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


class _MeshBuf:
    def __init__(self):
        self.pos: list[np.ndarray] = []
        self.nor: list[np.ndarray] = []
        self.tris: list[np.ndarray] = []
        self.vcount = 0

    def add(self, pts, nrms, tri_idx):
        pts = np.asarray(pts, dtype=np.float64).reshape(-1, 3)
        nrms = np.asarray(nrms, dtype=np.float64).reshape(-1, 3)
        t = np.asarray(tri_idx, dtype=np.uint32).reshape(-1, 3)
        if len(pts) == 0:
            return
        self.pos.append(pts)
        self.nor.append(nrms)
        if len(t):
            self.tris.append(t + self.vcount)
        self.vcount += len(pts)

    def mesh(self) -> Mesh:
        if not self.pos or not self.tris:
            return EMPTY_MESH
        pos = np.vstack(self.pos).astype(np.float32)
        nor = np.vstack(self.nor).astype(np.float32)
        idx = np.vstack(self.tris).astype(np.uint32)
        return Mesh(pos, nor, idx)


def _tri_rings(rings):
    """三角化带孔环组，返回 (顶点列表, CCW 三角形索引)。
    使用 shapely 约束 Delaunay 三角剖分：严格保留全部边界顶点、不跨越孔洞、不插入额外点，
    与相邻环带 / 侧壁逐点吻合，避免 earcut 丢共线点或桥接孔失败造成开放边。"""
    if not rings or len(rings[0]) < 3:
        return [], np.zeros((0, 3), dtype=np.int64)
    try:
        poly = Polygon(rings[0], rings[1:])
        if not poly.is_valid:
            p2 = polygonal(poly.buffer(0))
            if p2.geom_type == "Polygon" and not p2.is_empty:
                poly = p2
        cdt = shapely.constrained_delaunay_triangles(poly)
    except Exception:
        return [], np.zeros((0, 3), dtype=np.int64)
    geoms = getattr(cdt, "geoms", None)
    if geoms is None:
        return [], np.zeros((0, 3), dtype=np.int64)
    idx_map: dict = {}
    flat: list = []
    tris: list = []

    def vid(x, y):
        key = (round(float(x), 6), round(float(y), 6))
        i = idx_map.get(key)
        if i is None:
            i = len(flat)
            idx_map[key] = i
            flat.append((float(x), float(y)))
        return i

    for g in geoms:
        try:
            if g.geom_type != "Polygon" or g.is_empty or g.area <= 1e-12:
                continue
            coords = list(g.exterior.coords)[:-1]
            if len(coords) < 3:
                continue
            pts = coords[:3]
            area2 = sum(pts[i][0] * pts[(i + 1) % 3][1] - pts[(i + 1) % 3][0] * pts[i][1] for i in range(3))
            if abs(area2) < 1e-12:
                continue
            a, b, c = (vid(x, y) for x, y in pts)
            if len({a, b, c}) < 3:
                continue
            tris.append((a, c, b) if area2 < 0 else (a, b, c))
        except Exception:
            continue
    if not tris:
        return [], np.zeros((0, 3), dtype=np.int64)
    return flat, np.asarray(tris, dtype=np.int64).reshape(-1, 3)


def _add_cap(buf: _MeshBuf, pg, z: float, down: bool = False):
    rings = _rings(pg)
    flat, t = _tri_rings(rings)
    if len(t) == 0 or not flat:
        return False
    pts = [[q[0], q[1], z] for q in flat]
    nz = -1.0 if down else 1.0
    if down:
        t = t[:, [0, 2, 1]]
    buf.add(pts, [[0.0, 0.0, nz]] * len(flat), t)
    return True


def _nearest_normal(x, y, ring_pts, ring_nrm):
    best_i, best_d = 0, 1e30
    for i, (qx, qy) in enumerate(ring_pts):
        d = (qx - x) ** 2 + (qy - y) ** 2
        if d < best_d:
            best_d, best_i = d, i
    return ring_nrm[best_i]


def _geometry_rings(geom):
    """任意 Polygon / MultiPolygon 的全部环（外环 CCW、孔 CW）。"""
    out = []
    for p in polygons_list(geom):
        out.extend(_rings(p))
    return out


def _add_band(buf: _MeshBuf, lo, hi, d_lo: float, d_hi: float, z_side_top: float, k: float) -> bool:
    """在收缩环 lo -> hi 之间生成向上倾斜的尖脊侧面（lo/hi 顶点分别位于各自高度），全顶点含解析法线。
    lo 为 Polygon，hi 可为 Polygon 或 MultiPolygon（收缩分裂成多个部件）。"""
    if hi is None or hi.is_empty:
        return False
    lo_r = _geometry_rings(lo) if lo.geom_type != "Polygon" else _rings(lo)
    hi_r = _geometry_rings(hi) if hi.geom_type != "Polygon" else _rings(hi)
    if not lo_r or not hi_r:
        return False
    try:
        band = lo.difference(hi)
    except Exception:
        return False
    if band.is_empty:
        return True
    lo_map = _ring_normals(lo_r)
    hi_map = _ring_normals(hi_r)
    lo_pts = [q for r in lo_r for q in r]
    hi_pts = [q for r in hi_r for q in r]
    lo_nr = [lo_map[(round(q[0], 4), round(q[1], 4))] for q in lo_pts]
    hi_nr = [hi_map[(round(q[0], 4), round(q[1], 4))] for q in hi_pts]
    z_lo = z_side_top + k * d_lo
    z_hi = z_side_top + k * d_hi
    ct = 1.0 / math.sqrt(1.0 + k * k)
    st = k * ct
    try:
        hi_b = hi.boundary
        lo_b = lo.boundary
    except Exception:
        return False
    for comp in polygons_list(band):
        rings_c = _rings(comp)
        if not rings_c:
            return False
        flat, t_idx = _tri_rings(rings_c)
        if len(t_idx) == 0 or not flat:
            return False
        XY = np.asarray(flat, dtype=np.float64)
        try:
            gp = shapely.points(XY)
            d_hi = np.asarray(shapely.distance(gp, hi_b))
            d_lo_ = np.asarray(shapely.distance(gp, lo_b))
        except Exception:
            return False
        upper = d_hi <= d_lo_ + 1e-9
        Z = np.where(upper, z_hi, z_lo)
        pts3 = np.column_stack([XY, Z])
        nr = np.zeros((len(XY), 3), dtype=np.float64)
        for i, (x, y) in enumerate(flat):
            key = (round(float(x), 4), round(float(y), 4))
            if upper[i]:
                nxy = hi_map.get(key)
                if nxy is None:
                    nxy = _nearest_normal(x, y, hi_pts, hi_nr)
            else:
                nxy = lo_map.get(key)
                if nxy is None:
                    nxy = _nearest_normal(x, y, lo_pts, lo_nr)
            nr[i] = (nxy[0] * st, nxy[1] * st, ct)
        buf.add(pts3, nr, t_idx)
    return True


def _append_roof(buf: _MeshBuf, poly, d_start: float, z_side_top: float, k: float, tmp_seen=None) -> bool:
    """递归生成某收缩后部件的尖脊屋面，直到收口。失败返回 False（调用方应回退为平顶）。"""
    r = inscribed_radius(poly)
    z_cur = z_side_top + k * d_start
    if r <= RIDGE_MIN_RADIUS:
        return _add_cap(buf, poly, z_cur)
    step = min(RIDGE_STEP_MAX, max(0.10, r * 0.5))
    inner = None
    for _ in range(6):
        try:
            cand = polygonal(poly.buffer(-step, join_style=2, mitre_limit=2.4))
        except Exception:
            cand = None
        if cand is not None and not cand.is_empty and cand.area > 1e-4:
            inner = cand
            break
        step *= 0.5
        if step < 0.04:
            break
    if inner is None or inner.is_empty:
        return _add_cap(buf, poly, z_cur)
    mark = len(buf.pos)
    vmark = buf.vcount
    tmark = len(buf.tris)
    ok = _add_band(buf, poly, inner, d_start, d_start + step, z_side_top, k)
    if ok:
        d_next = d_start + step
        for child in polygons_list(inner):
            if not _append_roof(buf, child, d_next, z_side_top, k):
                ok = False
                break
    if not ok:
        # 回滚本层已写入的网格再报错
        del buf.pos[mark:]
        del buf.nor[mark:]
        del buf.tris[tmark:]
        buf.vcount = vmark
        return False
    return True


def _ridge_solid_poly(poly: Polygon, z0: float, z1: float, k: float):
    """单个（可带孔）多边形：侧壁拉伸到 z1 + 尖脊屋面；失败回退为普通棱柱。"""
    roof_only = z1 <= z0 + 1e-6
    if roof_only:
        z1 = z0
    if k <= 1e-6:
        return EMPTY_MESH if roof_only else extrude_polygon(poly, z0, z1)
    poly = _clean_poly(poly)
    buf = _MeshBuf()
    rings = _rings(poly)
    fallback = (lambda: EMPTY_MESH) if roof_only else (lambda: extrude_polygon(poly, z0, z1))
    if not rings:
        return fallback()
    if not _add_cap(buf, poly, z0, down=True):
        return fallback()
    nrm = _ring_normals(rings)
    if not roof_only:
        for ring in rings:
            cnt = len(ring)
            for j in range(cnt):
                p1 = ring[j]; p2 = ring[(j + 1) % cnt]
                ex, ey = p2[0] - p1[0], p2[1] - p1[1]
                el = math.hypot(ex, ey) or 1.0
                wnx, wny = ey / el, -ex / el
                pts = [[p1[0], p1[1], z1], [p2[0], p2[1], z1], [p2[0], p2[1], z0], [p1[0], p1[1], z0]]
                buf.add(pts, [[wnx, wny, 0.0]] * 4, [(0, 3, 2), (0, 2, 1)])
    if not _append_roof(buf, poly, 0.0, z1, k):
        return fallback()
    mesh = buf.mesh()
    if mesh.is_empty:
        return fallback()
    # 统一朝外绕序 / 法线（与倒角壳体一致：按有向体积判定）
    p64 = mesh.positions.astype(np.float64)
    v0, v1, v2 = p64[mesh.indices[:, 0]], p64[mesh.indices[:, 1]], p64[mesh.indices[:, 2]]
    vol = float(np.sum(np.einsum("ij,ij->i", v0, np.cross(v1, v2))) / 6.0)
    if vol < 0:
        mesh = Mesh(mesh.positions, -mesh.normals, mesh.indices[:, [0, 2, 1]].copy())
    wt = check_watertight(mesh)
    if not wt.get("watertight"):
        return fallback()
    return mesh


def ridge_mesh(geom, z0: float, z1: float, peak_height: float) -> Mesh:
    """把字形拉伸为带尖脊正面的实体（底 z0、侧壁顶 z1、脊线最高到 z1+peak_height）。

    对 MultiPolygon 逐块生成后布尔合并；若尖脊生成失败自动回退为普通拉伸（不会破坏水密）。
    """
    polys = polygons_list(geom)
    if not polys:
        return EMPTY_MESH
    h_peak = max(RIDGE_MIN_PEAK, min(RIDGE_MAX_PEAK, float(peak_height or 0.0)))
    roof_only = z1 <= z0 + 1e-6
    if roof_only:
        z1 = z0
    r_max = roof_reach(geom)
    if z1 < z0 - 1e-6:
        return EMPTY_MESH
    if r_max < 0.25:
        return EMPTY_MESH if roof_only else extrude_geom(geom, z0, z1)
    k = h_peak / r_max
    meshes = []
    for p in polys:
        try:
            m = _ridge_solid_poly(p, z0, z1, k)
        except Exception:
            m = EMPTY_MESH if roof_only else extrude_polygon(p, z0, z1)
        if m is not None and not m.is_empty:
            meshes.append(m)
    if not meshes:
        return EMPTY_MESH
    if len(meshes) == 1:
        return meshes[0]
    u = union_solids(meshes)
    if u is not None and not u.is_empty and check_watertight_poly(u):
        return u
    return merge_meshes(meshes)


def check_watertight_poly(mesh: Mesh) -> bool:
    try:
        from .mesh import check_watertight_any
        return bool(check_watertight_any(mesh).get("watertight"))
    except Exception:
        return False


def ridge_top_strip_profile(geom, z1: float, peak_height: float, n: int = 12):
    """采样轮廓到脊线的高度剖面（测试 / 信息展示用）：返回 [(d, z)]。"""
    r = glyph_inscribed_radius(geom)
    if r < 1e-3:
        return []
    k = ridge_slope(geom, peak_height)
    return [(r * i / max(1, n), z1 + k * r * i / max(1, n)) for i in range(n + 1)]
