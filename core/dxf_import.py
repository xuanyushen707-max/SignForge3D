"""DXF 图纸导入：读取 DXF 中的闭合轮廓（LWPOLYLINE / POLYLINE / CIRCLE / ARC / ELLIPSE / SPLINE / LINE 闭合链），
自动区分外轮廓与孔洞（奇偶嵌套），居中并可按比例缩放，用于“图纸导入自动生成”（立体字 / 发光字）。"""
from __future__ import annotations

import math
import os

from shapely.geometry import Polygon, MultiPolygon, LineString
from shapely.ops import unary_union, polygonize

from .geom2d import polygonal, polygons_list, geom_area


def _rings_to_geometry(closed_rings, open_lines) -> object:
    """把闭合环与开放线段集合整理为带孔洞的 (Multi)Polygon：
    - 闭合环两两嵌套 → 对称差（奇偶规则）得到外轮廓 + 孔；
    - 开放线段若能围成闭合区域 → polygonize 后并入。"""
    polys = []
    for ring in closed_rings:
        if len(ring) < 3:
            continue
        try:
            pg = Polygon(ring)
            if not pg.is_valid:
                pg = pg.buffer(0)
            for sub in polygons_list(pg):
                if sub.area > 0.02:
                    polys.append(sub)
        except Exception:
            continue
    if open_lines:
        try:
            for sub in polygonize(open_lines):
                if sub.area > 0.02:
                    polys.append(sub)
        except Exception:
            pass
    if not polys:
        return MultiPolygon()
    polys.sort(key=lambda p: -p.area)
    acc = None
    for pg in polys:
        if acc is None:
            acc = pg
        else:
            try:
                acc = acc.symmetric_difference(pg)
            except Exception:
                acc = unary_union([acc, pg])
    return polygonal(acc) if acc is not None else MultiPolygon()


def load_dxf_geometry(path: str, flatten: float = 0.12, scale: float = 1.0):
    """读取 DXF 并返回 (geometry, info)。geometry 为已居中（包围盒中心在原点）的 (Multi)Polygon（毫米）；失败抛出 ValueError。"""
    if not path or not os.path.isfile(path):
        raise ValueError("图纸文件不存在")
    try:
        import ezdxf
        from ezdxf import path as ezpath
    except Exception as exc:
        raise ValueError(f"缺少 DXF 解析组件 ezdxf：{exc}")
    try:
        doc = ezdxf.readfile(path)
    except Exception as exc:
        raise ValueError(f"无法解析 DXF 文件（仅支持 DXF 格式）：{exc}")
    msp = doc.modelspace()
    closed_rings = []
    open_lines = []
    n_ent = 0
    for e in msp:
        t = e.dxftype()
        try:
            if t in ("INSERT",):
                # 块引用：展开其虚拟实体（仅一级）
                for ve in e.virtual_entities():
                    vt = ve.dxftype()
                    if vt in ("LWPOLYLINE", "POLYLINE", "CIRCLE", "ARC", "ELLIPSE", "SPLINE", "LINE"):
                        _collect_entity(ve, vt, ezpath, flatten, closed_rings, open_lines)
                        n_ent += 1
                continue
            if t in ("LWPOLYLINE", "POLYLINE", "CIRCLE", "ARC", "ELLIPSE", "SPLINE", "LINE"):
                if _collect_entity(e, t, ezpath, flatten, closed_rings, open_lines):
                    n_ent += 1
        except Exception:
            continue
    if n_ent == 0:
        raise ValueError("DXF 图纸中未找到可识别的轮廓（支持多段线 / 圆 / 圆弧 / 椭圆 / 样条曲线 / 直线）")
    geom = _rings_to_geometry(closed_rings, open_lines)
    geom = polygonal(geom)
    if geom.is_empty or geom_area(geom) < 0.5:
        raise ValueError("DXF 中未找到有效的闭合轮廓（请确认图形已闭合 / 填充区域由闭合多段线组成）")
    s = float(scale) if scale and scale > 0 else 1.0
    if abs(s - 1.0) > 1e-9:
        from shapely import affinity
        geom = polygonal(affinity.scale(geom, xfact=s, yfact=s, origin=(0, 0)))
    b = geom.bounds
    if abs(s - 1.0) <= 1e-9:
        from shapely import affinity
        geom = polygonal(affinity.translate(geom, xoff=-(b[0] + b[2]) / 2.0, yoff=-(b[1] + b[3]) / 2.0))
        b = geom.bounds
    info = {"w": b[2] - b[0], "h": b[3] - b[1], "parts": len(polygons_list(geom)), "entities": n_ent, "scale": s}
    return geom, info


def _collect_entity(e, t, ezpath, flatten, closed_rings, open_lines) -> bool:
    if t == "LINE":
        s = e.dxf.start
        en = e.dxf.end
        open_lines.append(LineString([(float(s.x), float(s.y)), (float(en.x), float(en.y))]))
        return True
    p = ezpath.make_path(e)
    pts = []
    for v in p.flattening(max(0.02, float(flatten))):
        pts.append((float(v.x), float(v.y)))
    if len(pts) < 2:
        return False
    closed = False
    if t in ("CIRCLE", "ELLIPSE"):
        closed = True
    elif t in ("LWPOLYLINE", "POLYLINE"):
        closed = bool(getattr(e, "closed", False)) or bool(getattr(e.dxf, "flags", 0) & 1)
    elif t == "SPLINE":
        closed = bool(getattr(e, "closed", False))
    if not closed and len(pts) >= 3:
        d = math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1])
        if d < max(0.05, 2.0 * flatten):
            closed = True
    if closed:
        if len(pts) > 1 and abs(pts[0][0] - pts[-1][0]) < 1e-9 and abs(pts[0][1] - pts[-1][1]) < 1e-9:
            pts = pts[:-1]
        if len(pts) >= 3:
            closed_rings.append(pts)
            return True
    else:
        open_lines.append(LineString(pts))
        return True
    return False


def load_outline_parts(path: str, scale: float = 1.0, spacing_mm: float = 4.0, single: bool = False) -> list[dict]:
    """读取 DXF 并排布为“字”部件列表（供发光字 / 立体字引擎直接使用）。
    single=False：每个顶层多边形（可带孔洞）作为一个独立部件，从左到右排成一行、整体居中；
    single=True ：整张图纸轮廓作为一个整体部件（发光字推荐：Logo / 多笔画字形整体生成底壳与面板）。"""
    geom, info = load_dxf_geometry(path, scale=scale)
    if single:
        b = geom.bounds
        if b[2] <= b[0] or b[3] <= b[1]:
            return []
        return [{"char": "图纸", "geom": geom, "x": float((b[0] + b[2]) / 2.0), "y": float((b[1] + b[3]) / 2.0),
                 "w": float(b[2] - b[0]), "h": float(b[3] - b[1]), "row": 0, "line": 0, "index": 0}]
    return layout_outline_parts(geom, spacing_mm, info=info)


def layout_outline_parts(geom, spacing: float = 4.0, info: dict | None = None) -> list[dict]:
    parts = sorted(polygons_list(geom), key=lambda p: p.bounds[0])
    if not parts:
        return []
    spacing = max(0.0, float(spacing))
    widths = [p.bounds[2] - p.bounds[0] for p in parts]
    total_w = sum(widths) + spacing * (len(parts) - 1)
    x_cursor = -total_w / 2.0
    placed = []
    ys = [0.5 * (p.bounds[1] + p.bounds[3]) for p in parts]
    y_mid = sum(ys) / max(1, len(ys))
    for i, (poly, w) in enumerate(zip(parts, widths)):
        from shapely import affinity
        b = poly.bounds
        cx_target = x_cursor + w / 2.0
        g2 = affinity.translate(poly, xoff=cx_target - (b[0] + b[2]) / 2.0, yoff=-y_mid)
        b2 = g2.bounds
        placed.append({"char": f"图{i + 1}", "geom": g2, "x": float((b2[0] + b2[2]) / 2.0), "y": float((b2[1] + b2[3]) / 2.0),
                       "w": float(b2[2] - b2[0]), "h": float(b2[3] - b2[1]), "row": 0, "line": 0, "index": i})
        x_cursor += w + spacing
    return placed
