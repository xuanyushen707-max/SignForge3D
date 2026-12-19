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
