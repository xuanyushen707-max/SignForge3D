"""三维网格：由二维多边形拉伸生成水密棱柱网格、合并、水密性校验与特征边提取。"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import mapbox_earcut as earcut
from shapely.geometry import Polygon, MultiPolygon

from .geom2d import polygons_list


@dataclass
class Mesh:
    positions: np.ndarray = field(default_factory=lambda: np.zeros((0, 3), dtype=np.float32))
    normals: np.ndarray = field(default_factory=lambda: np.zeros((0, 3), dtype=np.float32))
    indices: np.ndarray = field(default_factory=lambda: np.zeros((0, 3), dtype=np.uint32))

    @property
    def is_empty(self) -> bool:
        return len(self.indices) == 0

    @property
    def tri_count(self) -> int:
        return int(len(self.indices))

    @property
    def vert_count(self) -> int:
        return int(len(self.positions))

    def bounds(self):
        if self.is_empty:
            return (0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
        mn = self.positions.min(axis=0)
        mx = self.positions.max(axis=0)
        return (float(mn[0]), float(mn[1]), float(mn[2]), float(mx[0]), float(mx[1]), float(mx[2]))

    def translated(self, dx: float = 0.0, dy: float = 0.0, dz: float = 0.0) -> "Mesh":
        p = self.positions.copy()
        if dx or dy or dz:
            p[:, 0] += dx
            p[:, 1] += dy
            p[:, 2] += dz
        return Mesh(p, self.normals.copy(), self.indices.copy())


EMPTY_MESH = Mesh()


def _ring_area2(ring: list[tuple[float, float]]) -> float:
    s = 0.0
    n = len(ring)
    for i in range(n):
        x1, y1 = ring[i]
        x2, y2 = ring[(i + 1) % n]
        s += x1 * y2 - x2 * y1
    return s  # >0 表示逆时针


def _clean_ring(coords, ccw: bool) -> list[tuple[float, float]]:
    pts = [(float(x), float(y)) for x, y in coords]
    if len(pts) > 1 and pts[0] == pts[-1]:
        pts = pts[:-1]
    # 去除重复点
    out = []
    for p in pts:
        if not out or abs(p[0] - out[-1][0]) > 1e-7 or abs(p[1] - out[-1][1]) > 1e-7:
            out.append(p)
    if len(out) > 1 and abs(out[0][0] - out[-1][0]) < 1e-7 and abs(out[0][1] - out[-1][1]) < 1e-7:
        out.pop()
    if len(out) < 3:
        return []
    a2 = _ring_area2(out)
    if abs(a2) < 1e-9:
        return []
    if (a2 > 0) != ccw:
        out.reverse()
    return out


def _triangulate_rings(rings: list[list[tuple[float, float]]]) -> np.ndarray:
    """earcut 三角化（外环 + 孔），返回 (K,3) 索引，保证每个三角形在 XY 平面为逆时针。"""
    verts = []
    ends = []
    for r in rings:
        verts.extend(r)
        ends.append(len(verts))
    if len(verts) < 3:
        return np.zeros((0, 3), dtype=np.int32)
    v = np.asarray(verts, dtype=np.float64)
    e = np.asarray(ends, dtype=np.uint32)
    tris = np.asarray(earcut.triangulate_float64(v, e), dtype=np.int32).reshape(-1, 3)
    if len(tris) == 0:
        return tris
    # 统一为逆时针
    p0 = v[tris[:, 0]]
    p1 = v[tris[:, 1]]
    p2 = v[tris[:, 2]]
    cross = (p1[:, 0] - p0[:, 0]) * (p2[:, 1] - p0[:, 1]) - (p1[:, 1] - p0[:, 1]) * (p2[:, 0] - p0[:, 0])
    flip = cross < 0
    if np.any(flip):
        tris[flip] = tris[flip][:, [0, 2, 1]]
    return tris


def _extrude_manifold(poly: Polygon, z0: float, z1: float):
    """使用 manifold3d CrossSection 拉伸，鲁棒处理带孔多边形。失败返回 None。"""
    try:
        import manifold3d
        ext = [(float(x), float(y)) for x, y in poly.exterior.coords[:-1]]
        if _ring_area2(ext) < 0:
            ext.reverse()
        rings = [ext]
        for r in poly.interiors:
            h = [(float(x), float(y)) for x, y in r.coords[:-1]]
            if _ring_area2(h) > 0:
                h.reverse()
            rings.append(h)
        cs = manifold3d.CrossSection(rings)
        if cs.is_empty():
            return EMPTY_MESH
        man = cs.extrude(float(z1 - z0))
        if man.status() != manifold3d.Error.NoError:
            return None
        man = man.translate((0.0, 0.0, float(z0)))
        om = man.to_mesh()
        p = np.asarray(om.vert_properties)[:, :3].astype(np.float32)
        t = np.asarray(om.tri_verts).astype(np.uint32)
        if len(t) == 0:
            return EMPTY_MESH
        out = flatten_mesh(Mesh(p, np.zeros_like(p), t))
        if mesh_signed_volume(out) < 0:
            out.indices = out.indices[:, [0, 2, 1]].copy()
            out.normals = -out.normals
        return out
    except Exception:
        return None


def extrude_polygon(poly: Polygon, z0: float, z1: float) -> Mesh:
    """把带孔多边形拉伸为水密棱柱（[z0, z1]）。优先使用 manifold3d，回退 earcut。"""
    if poly is None or poly.is_empty or z1 <= z0 + 1e-9:
        return EMPTY_MESH
    if not poly.is_valid:
        poly = poly.buffer(0)
    if poly.is_empty:
        return EMPTY_MESH
    if isinstance(poly, MultiPolygon) or poly.geom_type != "Polygon":
        parts = [extrude_polygon(p, z0, z1) for p in polygons_list(poly)]
        return merge_meshes(parts)
    solid = _extrude_manifold(poly, z0, z1)
    if solid is not None:
        return solid
    return _extrude_polygon_earcut(poly, z0, z1)


def _extrude_polygon_earcut(poly: Polygon, z0: float, z1: float) -> Mesh:
    """回退路径：earcut 三角化棱柱。"""
    if poly is None or poly.is_empty or z1 <= z0 + 1e-9:
        return EMPTY_MESH
    if not poly.is_valid:
        poly = poly.buffer(0)
    if poly.is_empty:
        return EMPTY_MESH
    if isinstance(poly, MultiPolygon) or poly.geom_type != "Polygon":
        parts = [extrude_polygon(p, z0, z1) for p in polygons_list(poly)]
        return merge_meshes(parts)
    ext = _clean_ring(list(poly.exterior.coords), ccw=True)
    if not ext:
        return EMPTY_MESH
    holes = []
    for ring in poly.interiors:
        h = _clean_ring(list(ring.coords), ccw=False)
        if h:
            holes.append(h)
    rings = [ext] + holes
    tris = _triangulate_rings(rings)
    pos: list[tuple[float, float, float]] = []
    nor: list[tuple[float, float, float]] = []
    idx: list[tuple[int, int, int]] = []

    # ---- 顶面 (+Z)
    if len(tris):
        base = len(pos)
        all_pts = [p for r in rings for p in r]
        for (x, y) in all_pts:
            pos.append((x, y, z1))
            nor.append((0.0, 0.0, 1.0))
        for a, b, c in tris:
            idx.append((base + int(a), base + int(b), base + int(c)))
        # ---- 底面 (-Z)
        base_b = len(pos)
        for (x, y) in all_pts:
            pos.append((x, y, z0))
            nor.append((0.0, 0.0, -1.0))
        for a, b, c in tris:
            idx.append((base_b + int(a), base_b + int(c), base_b + int(b)))

    # ---- 侧面
    for r_i, ring in enumerate(rings):
        n = len(ring)
        for i in range(n):
            x1, y1 = ring[i]
            x2, y2 = ring[(i + 1) % n]
            dx, dy = x2 - x1, y2 - y1
            L = (dx * dx + dy * dy) ** 0.5
            if L < 1e-9:
                continue
            nx, ny = dy / L, -dx / L
            b = len(pos)
            pos.extend([(x1, y1, z0), (x2, y2, z0), (x2, y2, z1), (x1, y1, z1)])
            nor.extend([(nx, ny, 0.0)] * 4)
            idx.append((b, b + 1, b + 2))
            idx.append((b, b + 2, b + 3))

    if not idx:
        return EMPTY_MESH
    return Mesh(
        np.asarray(pos, dtype=np.float32),
        np.asarray(nor, dtype=np.float32),
        np.asarray(idx, dtype=np.uint32),
    )


def extrude_geom(geom, z0: float, z1: float) -> Mesh:
    """拉伸整个（多）多边形区域；多个面片通过实体内核合并为单一水密实体（相切/相邻面片也能正确融合）。"""
    polys = polygons_list(geom)
    if not polys:
        return EMPTY_MESH
    meshes = [extrude_polygon(p, z0, z1) for p in polys]
    if len(meshes) == 1:
        return meshes[0]
    return union_solids(meshes)


def merge_meshes(meshes: list[Mesh]) -> Mesh:
    meshes = [m for m in meshes if m is not None and not m.is_empty]
    if not meshes:
        return EMPTY_MESH
    if len(meshes) == 1:
        return meshes[0]
    pos, nor, idx = [], [], []
    off = 0
    for m in meshes:
        pos.append(m.positions)
        nor.append(m.normals)
        idx.append(m.indices.astype(np.uint32) + off)
        off += len(m.positions)
    return Mesh(np.concatenate(pos), np.concatenate(nor), np.concatenate(idx))


def weld_mesh(mesh: Mesh, tol: float = 1e-4):
    """按位置焊接顶点，返回 (pos, tri)，供实体内核使用。"""
    key = np.round(mesh.positions.astype(np.float64) / tol).astype(np.int64)
    _, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
    pos = mesh.positions[first].astype(np.float32)
    tri = inv[mesh.indices].astype(np.uint32)
    ok = (tri[:, 0] != tri[:, 1]) & (tri[:, 1] != tri[:, 2]) & (tri[:, 0] != tri[:, 2])
    return pos, tri[ok]


def flatten_mesh(mesh: Mesh) -> Mesh:
    """拆分为每面独立顶点并重算平面法线（CAD 平面着色）。"""
    if mesh.is_empty:
        return EMPTY_MESH
    p = mesh.positions.astype(np.float64)
    t = mesh.indices
    v0, v1, v2 = p[t[:, 0]], p[t[:, 1]], p[t[:, 2]]
    n = np.cross(v1 - v0, v2 - v0)
    ln = np.linalg.norm(n, axis=1, keepdims=True)
    n = np.divide(n, np.where(ln == 0, 1.0, ln))
    pos = np.stack([v0, v1, v2], axis=1).reshape(-1, 3).astype(np.float32)
    nor = np.repeat(n, 3, axis=0).astype(np.float32)
    idx = np.arange(len(pos), dtype=np.uint32).reshape(-1, 3)
    return Mesh(pos, nor, idx)


_manifold_mod = None
_manifold_failed = False


def union_solids(meshes: list[Mesh], tol: float = 1e-4) -> Mesh:
    """使用 manifold3d 实体布尔并集把多个闭合棱柱合并为单一水密实体；失败时回退为网格合并。"""
    global _manifold_mod, _manifold_failed
    meshes = [m for m in meshes if m is not None and not m.is_empty]
    if not meshes:
        return EMPTY_MESH
    if len(meshes) == 1:
        return meshes[0]
    if not _manifold_failed:
        try:
            if _manifold_mod is None:
                import manifold3d as _m
                _manifold_mod = _m
            man_mod = _manifold_mod
            mans = []
            for m in meshes:
                pos, tri = weld_mesh(m, tol)
                if len(tri) == 0:
                    continue
                man = man_mod.Manifold(man_mod.Mesh(vert_properties=pos, tri_verts=tri))
                if man.status() != man_mod.Error.NoError:
                    raise RuntimeError(f"non-manifold input: {man.status()}")
                mans.append(man)
            if not mans:
                return EMPTY_MESH
            u = mans[0]
            for x in mans[1:]:
                u = u + x
            if u.status() != man_mod.Error.NoError:
                raise RuntimeError(f"union failed: {u.status()}")
            om = u.to_mesh()
            p = np.asarray(om.vert_properties)[:, :3].astype(np.float32)
            t = np.asarray(om.tri_verts).astype(np.uint32)
            out = Mesh(p, np.zeros_like(p), t)
            return flatten_mesh(out)
        except Exception:
            _manifold_failed = False  # 允许下次重试
    return merge_meshes(meshes)


def check_watertight_any(mesh: Mesh) -> dict:
    """检查网格水密性；若为多个闭合子实体合并而成，则逐连通分量检查。"""
    res = check_watertight(mesh)
    if res["watertight"] or mesh.is_empty:
        return res
    # 拆分连通分量后逐个检查（合并网格中共享边会被计为非流形）
    if res["open_edges"] != 0:
        return res
    try:
        p = mesh.positions.astype(np.float64)
        t = mesh.indices
        key = np.round(p / 1e-4).astype(np.int64)
        _, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
        wt = inv[t]  # (M,3) welded ids
        nv = int(inv.max()) + 1
        parent = np.arange(nv)

        def find(a):
            while parent[a] != a:
                parent[a] = parent[parent[a]]
                a = parent[a]
            return a

        for a, b, c in wt:
            ra, rb, rc = find(a), find(b), find(c)
            if rb != ra:
                parent[rb] = ra
            rc = find(c)
            if rc != ra:
                parent[rc] = ra
        roots = np.array([find(int(v)) for v in wt[:, 0]])
        total_open = 0
        total_nm = 0
        for r in np.unique(roots):
            sel = roots == r
            sub_pos = mesh.positions
            sub_idx = mesh.indices[sel]
            # 重新映射顶点
            used, new_inv = np.unique(sub_idx, return_inverse=True)
            sub = Mesh(sub_pos[used], np.zeros((len(used), 3), dtype=np.float32), new_inv.astype(np.uint32).reshape(-1, 3))
            sr = check_watertight(sub)
            total_open += sr["open_edges"]
            total_nm += sr["nonmanifold_edges"]
        return {"watertight": total_open == 0 and total_nm == 0, "open_edges": total_open,
                "nonmanifold_edges": total_nm, "triangles": int(len(t))}
    except Exception:
        return res


def mesh_signed_volume(mesh: Mesh) -> float:
    if mesh.is_empty:
        return 0.0
    p = mesh.positions.astype(np.float64)
    t = mesh.indices
    v0, v1, v2 = p[t[:, 0]], p[t[:, 1]], p[t[:, 2]]
    return float(np.sum(np.einsum("ij,ij->i", v0, np.cross(v1, v2))) / 6.0)


def check_watertight(mesh: Mesh, tol: float = 1e-4) -> dict:
    """按位置焊接后检查每条有向边是否恰有反向边。"""
    if mesh.is_empty:
        return {"watertight": False, "open_edges": 0, "nonmanifold_edges": 0, "triangles": 0}
    p = mesh.positions.astype(np.float64) / tol
    key = np.round(p).astype(np.int64)
    _, inv = np.unique(key, axis=0, return_inverse=True)
    t = inv[mesh.indices]
    e = np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]], axis=0)
    # 去除退化边
    valid = e[:, 0] != e[:, 1]
    e = e[valid]
    if len(e) == 0:
        return {"watertight": False, "open_edges": 0, "nonmanifold_edges": 0, "triangles": int(len(mesh.indices))}
    nverts = int(inv.max()) + 1
    fwd = e[:, 0] * nverts + e[:, 1]
    rev = e[:, 1] * nverts + e[:, 0]
    uniq_f, cnt_f = np.unique(fwd, return_counts=True)
    uniq_r, cnt_r = np.unique(rev, return_counts=True)
    map_r = dict(zip(uniq_r.tolist(), cnt_r.tolist()))
    open_edges = 0
    nonmanifold = 0
    for k, c in zip(uniq_f.tolist(), cnt_f.tolist()):
        rc = map_r.get(k, 0)
        if rc == 0:
            open_edges += int(c)
        elif rc != c:
            nonmanifold += abs(int(c) - int(rc))
        if c > 1 and rc == c:
            nonmanifold += int(c) - 1
    return {
        "watertight": open_edges == 0 and nonmanifold == 0,
        "open_edges": open_edges,
        "nonmanifold_edges": nonmanifold,
        "triangles": int(len(mesh.indices)),
    }


def feature_edges(mesh: Mesh, angle_deg: float = 28.0, weld_tol: float = 1e-3) -> np.ndarray:
    """提取特征边（用于 CAD 风格轮廓线显示），返回 (K,2,3) 线段坐标。"""
    if mesh.is_empty:
        return np.zeros((0, 2, 3), dtype=np.float32)
    p = mesh.positions.astype(np.float64)
    key = np.round(p / weld_tol).astype(np.int64)
    _, first_idx, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
    welded = p[first_idx]
    t = inv[mesh.indices]
    # 面法线（面积加权）
    a = welded[t[:, 0]]
    b = welded[t[:, 1]]
    c = welded[t[:, 2]]
    fn = np.cross(b - a, c - a)
    ln = np.linalg.norm(fn, axis=1, keepdims=True)
    ok = ln[:, 0] > 1e-12
    fn_unit = np.divide(fn, np.where(ln == 0, 1, ln))
    edges = np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]], axis=0)
    face_ids = np.concatenate([np.arange(len(t))] * 3)
    good = (edges[:, 0] != edges[:, 1]) & ok[face_ids]
    edges = edges[good]
    face_ids = face_ids[good]
    lo = np.minimum(edges[:, 0], edges[:, 1])
    hi = np.maximum(edges[:, 0], edges[:, 1])
    nverts = len(welded)
    ek = lo.astype(np.int64) * nverts + hi.astype(np.int64)
    order = np.argsort(ek)
    ek_s = ek[order]
    fid_s = face_ids[order]
    uniq, start, counts = np.unique(ek_s, return_index=True, return_counts=True)
    cos_thr = np.cos(np.radians(angle_deg))
    segs = []
    for k, s, cnt in zip(uniq.tolist(), start.tolist(), counts.tolist()):
        if cnt == 1 or cnt > 2:
            v0 = k // nverts
            v1 = k % nverts
            segs.append((welded[v0], welded[v1]))
        elif cnt == 2:
            f1, f2 = fid_s[s], fid_s[s + 1]
            if float(np.dot(fn_unit[f1], fn_unit[f2])) < cos_thr:
                v0 = k // nverts
                v1 = k % nverts
                segs.append((welded[v0], welded[v1]))
    if not segs:
        return np.zeros((0, 2, 3), dtype=np.float32)
    return np.asarray(segs, dtype=np.float32)


def transform_mesh(mesh: Mesh, rot=None, translate=None) -> Mesh:
    """对网格应用刚体/镜像变换：pos' = R·pos + t，法线同样旋转；镜像(det<0)时翻转三角形绕序。"""
    if mesh is None or mesh.is_empty:
        return EMPTY_MESH
    R = np.eye(3) if rot is None else np.asarray(rot, dtype=np.float64)
    p = mesh.positions.astype(np.float64) @ R.T
    n = mesh.normals.astype(np.float64) @ R.T
    if translate is not None:
        p = p + np.asarray(translate, dtype=np.float64)
    idx = mesh.indices.copy()
    if np.linalg.det(R) < 0:
        idx = idx[:, [0, 2, 1]].copy()
    return Mesh(p.astype(np.float32), n.astype(np.float32), idx)


def subtract_cylinders(mesh: Mesh, holes: list[tuple[tuple[float, float, float], tuple[float, float, float], float, float]]) -> tuple[Mesh, bool]:
    """用 manifold3d 在实体上钻圆柱孔。holes: [(point, direction, radius, length)]。
    返回 (结果网格, 是否成功应用)。"""
    if not holes:
        return mesh, True
    try:
        import manifold3d
        pos, tri = weld_mesh(mesh)
        man = manifold3d.Manifold(manifold3d.Mesh(vert_properties=pos, tri_verts=tri))
        if man.status() != manifold3d.Error.NoError:
            return mesh, False
        for (pt, d, radius, length) in holes:
            d = np.asarray(d, dtype=np.float64)
            ln = float(np.linalg.norm(d))
            if ln < 1e-9:
                continue
            d = d / ln
            # 旋转：把 Z 轴对齐到 d
            z = np.array([0.0, 0.0, 1.0])
            v = np.cross(z, d)
            c = float(np.dot(z, d))
            if np.linalg.norm(v) < 1e-9:
                R = np.eye(3) if c > 0 else np.diag([1.0, -1.0, -1.0])
            else:
                vx = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
                R = np.eye(3) + vx + vx @ vx * (1.0 / (1.0 + c))
            cyl = manifold3d.Manifold.cylinder(float(length), float(radius), float(radius), 28)
            # 圆柱默认沿 +Z，底面在 z=0；平移到以孔中心为中点（manifold3d 需要 3x4 矩阵）
            p0 = np.asarray(pt, dtype=np.float64) - d * (length / 2.0)
            mat = np.zeros((3, 4), dtype=np.float64)
            mat[:, :3] = R
            mat[:, 3] = p0
            cyl = cyl.transform(mat.tolist())
            man = man - cyl
            if man.status() != manifold3d.Error.NoError:
                return mesh, False
        om = man.to_mesh()
        p = np.asarray(om.vert_properties)[:, :3].astype(np.float32)
        t = np.asarray(om.tri_verts).astype(np.uint32)
        out = flatten_mesh(Mesh(p, np.zeros_like(p), t))
        if mesh_signed_volume(out) < 0:
            out.indices = out.indices[:, [0, 2, 1]].copy()
            out.normals = -out.normals
        return out, True
    except Exception:
        return mesh, False
