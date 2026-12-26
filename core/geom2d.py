"""二维几何辅助：多边形提取、缓冲、圆/圆环等基础图元。"""
from __future__ import annotations

from shapely.geometry import Polygon, MultiPolygon, Point, box
from shapely.ops import unary_union
from shapely import affinity
import math


def polygonal(geom):
    """仅保留面状部分并清理。"""
    if geom is None or geom.is_empty:
        return MultiPolygon()
    if not geom.is_valid:
        try:
            geom = geom.buffer(0)
        except Exception:
            return MultiPolygon()
    if isinstance(geom, (Polygon, MultiPolygon)):
        return geom
    polys = []
    for g in getattr(geom, "geoms", []):
        if isinstance(g, Polygon):
            polys.append(g)
        elif isinstance(g, MultiPolygon):
            polys.extend(list(g.geoms))
    if not polys:
        # GeometryCollection 面元素
        polys = [g for g in getattr(geom, "geoms", []) if isinstance(g, Polygon)]
    return unary_union(polys) if polys else MultiPolygon()


def safe_buffer(geom, dist: float):
    try:
        return polygonal(geom.buffer(dist, quad_segs=10, join_style=1))
    except Exception:
        return MultiPolygon()


def polygons_list(geom) -> list[Polygon]:
    geom = polygonal(geom)
    if geom.is_empty:
        return []
    if isinstance(geom, Polygon):
        return [geom]
    return [g for g in geom.geoms if isinstance(g, Polygon) and g.area > 1e-6]


def circle(cx: float, cy: float, r: float) -> Polygon:
    return Point(cx, cy).buffer(max(r, 1e-4), quad_segs=24)


def rounded_rect(cx: float, cy: float, w: float, h: float, r: float) -> Polygon:
    x0, y0, x1, y1 = cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2
    r = max(0.0, min(r, w / 2 - 1e-3, h / 2 - 1e-3))
    if r <= 0.01:
        return box(x0, y0, x1, y1)
    return box(x0 + r, y0 + r, x1 - r, y1 - r).buffer(r, quad_segs=8)


def annulus(cx: float, cy: float, r_out: float, r_in: float) -> Polygon:
    return circle(cx, cy, r_out).difference(circle(cx, cy, r_in))


def transform_geom(geom, dx: float = 0.0, dy: float = 0.0, rot_deg: float = 0.0, scale: float = 1.0):
    if geom.is_empty:
        return geom
    if scale != 1.0:
        geom = affinity.scale(geom, xfact=scale, yfact=scale, origin=(0, 0))
    if rot_deg:
        geom = affinity.rotate(geom, rot_deg, origin=(0, 0))
    if dx or dy:
        geom = affinity.translate(geom, xoff=dx, yoff=dy)
    return geom


def geom_area(geom) -> float:
    try:
        return float(geom.area) if geom is not None else 0.0
    except Exception:
        return 0.0


def apply_arc_layout(placed: list[dict], radius: float, direction: str = "up", row_gap: float | None = None) -> list[dict]:
    """把已排布的字形沿圆弧重新排布（每行独立成弧，旋转字身保持与切线相切）。

    placed: [{"geom", "x"|"w"|"h", "row"|"line", ...}]，字形局部中心为 (0,0)。
    direction: "up" 上拱（中间高、两侧低）| "down" 下拱。
    返回顺序与输入一致，更新 x / y / w / h。
    """
    if not placed:
        return placed
    R = max(20.0, float(radius or 300.0))
    sign = 1.0 if direction != "down" else -1.0
    rows: dict = {}
    for i, g in enumerate(placed):
        key = g.get("row", g.get("line", 0))
        rows.setdefault(key, []).append((i, g))
    out_rows = []
    for key in sorted(rows.keys()):
        row = sorted(rows[key], key=lambda t: float(t[1].get("x", (t[1]["geom"].bounds[0] + t[1]["geom"].bounds[2]) / 2.0)))
        items = []
        for idx, g in row:
            geom0 = g["geom"]
            bb0 = geom0.bounds
            x0 = float(g.get("x", (bb0[0] + bb0[2]) / 2.0))
            phi = max(-math.pi * 0.48, min(math.pi * 0.48, x0 / R))
            nx = R * math.sin(phi)
            ny = sign * (R * math.cos(phi) - R)
            ang = -math.degrees(phi) * sign
            geom = affinity.rotate(geom0, ang, origin=(0, 0)) if abs(ang) > 1e-6 else geom0
            geom = affinity.translate(geom, xoff=nx, yoff=ny)
            poly = polygonal(geom)
            b = poly.bounds if not poly.is_empty else geom.bounds
            ng = dict(g)
            ng.update({"geom": geom, "x": (b[0] + b[2]) / 2.0, "y": (b[1] + b[3]) / 2.0,
                       "w": b[2] - b[0], "h": b[3] - b[1]})
            items.append((idx, ng, b))
        minx = min(b[0] for _, _, b in items); maxx = max(b[2] for _, _, b in items)
        miny = min(b[1] for _, _, b in items); maxy = max(b[3] for _, _, b in items)
        out_rows.append({"items": items, "minx": minx, "maxx": maxx, "miny": miny, "maxy": maxy})
    max_h = max((it[1]["h"] for r in out_rows for it in r["items"]), default=10.0)
    gap = float(row_gap) if row_gap is not None else max(1.0, 0.12 * max_h)
    y_cursor = 0.0
    for r in out_rows:
        dy = y_cursor - r["maxy"]
        for idx, ng, b in r["items"]:
            ng["geom"] = affinity.translate(ng["geom"], xoff=0.0, yoff=dy)
            ng["y"] += dy
        r["miny"] += dy
        r["maxy"] += dy
        y_cursor = r["miny"] - gap
    all_items = [it for r in out_rows for it in r["items"]]
    bbs = [it[1]["geom"].bounds for it in all_items]
    mnx = min(b[0] for b in bbs); mxx = max(b[2] for b in bbs)
    mny = min(b[1] for b in bbs); mxy = max(b[3] for b in bbs)
    cx = (mnx + mxx) / 2.0
    cy = (mny + mxy) / 2.0
    result = []
    for idx, ng, _b in all_items:
        ng["geom"] = affinity.translate(ng["geom"], xoff=-cx, yoff=-cy)
        ng["x"] -= cx
        ng["y"] -= cy
        ng["_idx"] = idx
        result.append(ng)
    result.sort(key=lambda g: g.pop("_idx"))
    return result


def _signed_area2(ring: list[tuple[float, float]]) -> float:
    return sum(ring[i][0] * ring[(i + 1) % len(ring)][1] - ring[(i + 1) % len(ring)][0] * ring[i][1] for i in range(len(ring)))


def _spike_ring(ring: list[tuple[float, float]], length: float, min_turn_deg: float = 32.0):
    """尖角字轮廓处理：先在简化轮廓上识别主要拐角 / 曲率峰值（拐角与花体曲线端点都能识别），
    再在原轮廓最近顶点沿局部外法线向外拉出尖角。返回 (新顶点表, 尖角数量)。"""
    n = len(ring)
    if n < 3:
        return ring, 0
    tol = max(0.6, min(4.0, length * 0.85))
    try:
        sp = Polygon(ring).simplify(tol, preserve_topology=True)
        if sp.geom_type != "Polygon" or sp.is_empty:
            return ring, 0
        coarse = [(float(x), float(y)) for x, y in list(sp.exterior.coords)[:-1]]
    except Exception:
        return ring, 0
    if _signed_area2(coarse) < 0:
        coarse.reverse()
    m = len(coarse)
    if m < 3:
        return ring, 0
    min_turn = math.radians(max(5.0, min_turn_deg))
    targets = []
    used = set()
    for i in range(m):
        px, py = coarse[(i - 1) % m]
        cx, cy = coarse[i]
        nx, ny = coarse[(i + 1) % m]
        e1x, e1y = cx - px, cy - py
        e2x, e2y = nx - cx, ny - cy
        l1, l2 = math.hypot(e1x, e1y), math.hypot(e2x, e2y)
        if l1 < 1e-9 or l2 < 1e-9:
            continue
        u1x, u1y = e1x / l1, e1y / l1
        u2x, u2y = e2x / l2, e2y / l2
        cr = u1x * u2y - u1y * u2x
        dot = max(-1.0, min(1.0, u1x * u2x + u1y * u2y))
        turn = math.atan2(cr, dot)
        if cr <= 0.2 or turn < min_turn:
            continue
        # 最近原轮廓顶点
        best_i, best_d = -1, 1e30
        for j, (qx, qy) in enumerate(ring):
            d = (qx - cx) ** 2 + (qy - cy) ** 2
            if d < best_d:
                best_d, best_i = d, j
        if best_i < 0 or best_i in used:
            continue
        # 抑制相邻过近的尖角
        if any((ring[best_i][0] - ring[k][0]) ** 2 + (ring[best_i][1] - ring[k][1]) ** 2 < (length * 0.6) ** 2 for k, _, _ in targets):
            continue
        qx, qy = ring[best_i]
        ax, ay = ring[(best_i - 1) % n]
        bx, by = ring[(best_i + 1) % n]
        f1x, f1y = qx - ax, qy - ay
        f2x, f2y = bx - qx, by - qy
        ll1 = math.hypot(f1x, f1y) or 1.0
        ll2 = math.hypot(f2x, f2y) or 1.0
        # 逆时针轮廓的右法线即外法线
        o1x, o1y = f1y / ll1, -f1x / ll1
        o2x, o2y = f2y / ll2, -f2x / ll2
        ox, oy = o1x + o2x, o1y + o2y
        ol = math.hypot(ox, oy)
        if ol < 1e-6:
            ox, oy, ol = o1x, o1y, 1.0
        ox /= ol
        oy /= ol
        targets.append((best_i, ox, oy))
        used.add(best_i)
    out = list(ring)
    for idx, ox, oy in targets:
        qx, qy = out[idx]
        out[idx] = (qx + ox * length, qy + oy * length)
    return out, len(targets)


def apply_sharp_corners(geom, length: float, min_turn_deg: float = 32.0):
    """尖角字风格：将字形（Multi）Polygon 外轮廓的主要凸角 / 曲率峰值沿外法线拉出尖角；内孔保持不变。
    通过“简化轮廓识别关键点”同时兼容黑体直角与花体曲线，保证任何字体开启后都有明显尖角变化。"""
    L = float(length or 0.0)
    if geom is None or geom.is_empty or L <= 1e-6:
        return geom
    out = []
    for poly in polygons_list(geom):
        try:
            ext = [(float(x), float(y)) for x, y in list(poly.exterior.coords)[:-1]]
            if _signed_area2(ext) < 0:
                ext.reverse()
            ext2, cnt = _spike_ring(ext, L, min_turn_deg)
            if cnt <= 0:
                out.append(poly)
                continue
            holes = [[(float(x), float(y)) for x, y in list(r.coords)[:-1]] for r in poly.interiors]
            np_ = Polygon(ext2, holes)
            if not np_.is_valid:
                np_ = polygonal(np_.buffer(0))
            if np_.is_empty or np_.area <= poly.area * 0.95:
                out.append(poly)
            else:
                out.append(np_)
        except Exception:
            out.append(poly)
    if not out:
        return geom
    return unary_union(out) if len(out) > 1 else out[0]
