"""DXF 图纸导出：发光字透光面板 / 底壳底板轮廓（激光切割、雕刻机、CNC 用）与立体字轮廓。
输出 ASCII DXF（R12 / AC1009，毫米），不同轮廓写入独立图层，可被 CorelDRAW、AutoCAD、Cut2D、激光切割软件等直接打开。"""
from __future__ import annotations

import os

from shapely.geometry import MultiPolygon, Polygon

from .geom2d import polygons_list, polygonal, safe_buffer, circle


def _fmt(v) -> str:
    s = f"{float(v):.4f}".rstrip("0").rstrip(".")
    return "0" if s in ("", "-0") else s


def _emit_polyline(lines: list[str], layer: str, ring) -> None:
    pts = [(float(x), float(y)) for x, y in ring]
    if len(pts) > 1 and abs(pts[0][0] - pts[-1][0]) < 1e-9 and abs(pts[0][1] - pts[-1][1]) < 1e-9:
        pts = pts[:-1]
    if len(pts) < 3:
        return
    lines.extend(["0", "POLYLINE", "8", layer, "66", "1", "70", "1", "10", "0.0", "20", "0.0", "30", "0.0"])
    for x, y in pts:
        lines.extend(["0", "VERTEX", "8", layer, "10", _fmt(x), "20", _fmt(y), "30", "0.0"])
    lines.extend(["0", "SEQEND", "8", layer])


def write_dxf(path: str, layers) -> None:
    """写出 ASCII DXF（R12）。layers = [(图层名, ACI 颜色号, shapely 几何), ...]。"""
    layers = list(layers)
    lines: list[str] = ["0", "SECTION", "2", "HEADER", "9", "$ACADVER", "1", "AC1009", "9", "$INSUNITS", "70", "4", "0", "ENDSEC"]
    lines.extend(["0", "SECTION", "2", "TABLES", "0", "TABLE", "2", "LAYER", "70", str(len(layers))])
    for name, color, _g in layers:
        lines.extend(["0", "LAYER", "2", name, "70", "0", "62", str(int(color)), "6", "CONTINUOUS"])
    lines.extend(["0", "ENDTAB", "0", "ENDSEC", "0", "SECTION", "2", "ENTITIES"])
    for name, _c, geom in layers:
        if geom is None or geom.is_empty:
            continue
        for poly in polygons_list(geom):
            _emit_polyline(lines, name, list(poly.exterior.coords))
            for ring in poly.interiors:
                _emit_polyline(lines, name, list(ring.coords))
    lines.extend(["0", "ENDSEC", "0", "EOF"])
    with open(path, "w", encoding="ascii", errors="replace", newline="\n") as f:
        f.write("\n".join(lines) + "\n")


def mesh_xy_outline(mesh):
    """零件网格在 XY 平面的投影轮廓：仅取朝上的水平面（顶面 / 底板顶面）三角形合并，
    得到干净的轮廓（含真实通孔 / 内腔），避免竖直侧壁三角形投影干扰。"""
    try:
        import numpy as np
        import shapely
        from .mesh import weld_mesh
        if mesh is None or mesh.is_empty:
            return MultiPolygon()
        pos, tri = weld_mesh(mesh)
        tris = []
        for a, b, c in tri:
            p0, p1, p2 = pos[int(a)], pos[int(b)], pos[int(c)]
            ax, ay, az = float(p1[0] - p0[0]), float(p1[1] - p0[1]), float(p1[2] - p0[2])
            bx, by, bz = float(p2[0] - p0[0]), float(p2[1] - p0[1]), float(p2[2] - p0[2])
            cz = ax * by - ay * bx
            if cz <= 1e-9:
                continue
            nx, ny, nz = ay * bz - az * by, az * bx - ax * bz, cz
            ln = (nx * nx + ny * ny + nz * nz) ** 0.5
            if ln < 1e-12 or abs(nz) / ln < 0.95:
                continue
            tris.append(Polygon([(float(p0[0]), float(p0[1])), (float(p1[0]), float(p1[1])), (float(p2[0]), float(p2[1]))]))
        if not tris:
            # 回退：使用全部非退化三角形
            for a, b, c in tri:
                p0, p1, p2 = pos[int(a)], pos[int(b)], pos[int(c)]
                cr = (p1[0] - p0[0]) * (p2[1] - p0[1]) - (p1[1] - p0[1]) * (p2[0] - p0[0])
                if abs(cr) < 1e-10:
                    continue
                tris.append(Polygon([(float(p0[0]), float(p0[1])), (float(p1[0]), float(p1[1])), (float(p2[0]), float(p2[1]))]))
        if not tris:
            return MultiPolygon()
        return polygonal(shapely.union_all(tris))
    except Exception:
        return MultiPolygon()


def export_outlines(out_dir: str, base_name: str, kind: str, result, params: dict) -> list[str]:
    """导出 DXF 图纸文件（由字形 / 图纸轮廓直接计算，精确且无网格投影误差），返回写出的文件路径列表。
    - 发光字：透光面板轮廓（PANEL）、底壳底板轮廓（BASE_OUTER 外轮廓 / BASE_CAVITY 字腔内腔 / MOUNT_HOLE 安装孔），
      分别输出独立文件与合并图层文件；
    - 立体字：整体外轮廓 OUTLINE。"""
    import shapely
    from .engine import MIN_WALL
    files: list[str] = []
    os.makedirs(out_dir, exist_ok=True)
    letters_F = []
    for l in getattr(result, "letters", []) or []:
        g = l.get("geom")
        if g is not None and not g.is_empty:
            letters_F.append(polygonal(g))
    if kind == "letters":
        w = float(params.get("wall", 2.4))
        rebate = max(0.0, float(params.get("rebate", 1.2)))
        clearance = max(0.0, float(params.get("clearance", 0.20)))
        structure = params.get("structure", "friction")
        structure_eff = "friction" if structure == "snap" else structure
        if structure_eff == "flat":
            r_eff = 0.0
        else:
            r_eff = min(rebate, max(0.0, w - MIN_WALL))
        outer = polygonal(shapely.union_all(letters_F)) if letters_F else MultiPolygon()
        cav_l, pan_l = [], []
        for F in letters_F:
            O_low = safe_buffer(F, -w)
            if not O_low.is_empty:
                cav_l.append(O_low)
            O_pocket = safe_buffer(F, -(w - r_eff)) if r_eff > 0 else O_low
            P_ = safe_buffer(O_pocket, -clearance) if structure_eff != "flat" else safe_buffer(F, -clearance)
            if not P_.is_empty:
                pan_l.append(P_)
        cavity = polygonal(shapely.union_all(cav_l)) if cav_l else MultiPolygon()
        panel = polygonal(shapely.union_all(pan_l)) if pan_l else cavity
        holes = []
        for m in result.mounts:
            if m.get("_side"):
                continue
            if m.get("type") in ("through", "wire", "custom", "counterbore", "keyhole"):
                r = max(0.3, float(m.get("diameter", 3.4)) / 2.0)
                holes.append(circle(float(m.get("x", 0.0)), float(m.get("y", 0.0)), r))
        hole_geo = polygonal(shapely.union_all(holes)) if holes else MultiPolygon()
        p1 = os.path.join(out_dir, f"{base_name}_透光面板轮廓.dxf")
        write_dxf(p1, [("PANEL", 5, panel)])
        files.append(p1)
        p2 = os.path.join(out_dir, f"{base_name}_底壳底板轮廓.dxf")
        write_dxf(p2, [("BASE_OUTER", 7, outer), ("BASE_CAVITY", 3, cavity), ("MOUNT_HOLE", 1, hole_geo)])
        files.append(p2)
        p3 = os.path.join(out_dir, f"{base_name}_面板与底板轮廓.dxf")
        write_dxf(p3, [("PANEL", 5, panel), ("BASE_OUTER", 7, outer), ("BASE_CAVITY", 3, cavity), ("MOUNT_HOLE", 1, hole_geo)])
        files.append(p3)
    elif kind == "solid":
        outline = polygonal(shapely.union_all(letters_F)) if letters_F else MultiPolygon()
        p = os.path.join(out_dir, f"{base_name}_轮廓.dxf")
        write_dxf(p, [("OUTLINE", 7, outline)])
        files.append(p)
    return files
