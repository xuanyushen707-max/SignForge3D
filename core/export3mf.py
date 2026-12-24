"""标准彩色 3MF（OPC/ZIP）导出与独立校验，以及 STL / 颜色清单导出。

3MF 核心规范：3MF Core Specification 1.2.3（命名空间 2015/02），毫米单位，basematerials 颜色资源。
"""
from __future__ import annotations

import csv
import io
import json
import os
import struct
import time
import zipfile
import xml.etree.ElementTree as ET

import numpy as np

from .mesh import Mesh, check_watertight, mesh_signed_volume

CORE_NS = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
MODEL_REL_TYPE = "http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"
MODEL_CT = "application/vnd.ms-package.3dmanufacturing-3dmodel+xml"


def _hex_rgba(color: str, alpha: int = 0xFF) -> str:
    c = (color or "#2C8EC4").strip()
    if not c.startswith("#"):
        c = "#" + c
    if len(c) == 7:
        return (c + f"{alpha:02X}").upper()
    if len(c) == 9:
        return c.upper()
    return "#2C8EC4FF"


def _fmt(v: float) -> str:
    s = f"{v:.4f}".rstrip("0").rstrip(".")
    return s if s not in ("-0", "") else "0"


def _matrix_translate(x: float, y: float, z: float) -> str:
    return f"1 0 0 0 1 0 0 0 1 {_fmt(x)} {_fmt(y)} {_fmt(z)}"


def _part_bounds(part):
    return part.mesh.bounds()


def _plan_flat_layout(parts: list, plate: tuple[float, float], margin: float = 6.0, gap: float = 6.0):
    """简单货架排布：把每个打印零件平铺到平台上，返回 {part_id: (dx,dy,dz)} 平移量。"""
    px, py = plate
    x = margin
    y = margin
    row_h = 0.0
    placements = {}
    order = sorted(parts, key=lambda p: -(p.mesh.bounds()[4] - p.mesh.bounds()[1]))
    for p in order:
        x0, y0, z0, x1, y1, z1 = p.mesh.bounds()
        w, h = x1 - x0, y1 - y0
        if x > margin and x + w > px - margin:
            x = margin
            y += row_h + gap
            row_h = 0.0
        placements[p.id] = (x - x0, y - y0, -z0)
        x += w + gap
        row_h = max(row_h, h)
    return placements


def write_3mf(path: str, parts: list, layout: str = "assembly",
              plate: tuple[float, float] = (256.0, 256.0), title: str = "SignForge 3D",
              margin: float = 6.0, gap: float = 6.0) -> dict:
    """写出标准彩色 3MF。parts 为可打印零件列表（需含 id/name/color/mesh）。"""
    printable = [p for p in parts if getattr(p, "printable", True) and p.mesh is not None and not p.mesh.is_empty]
    if not printable:
        raise ValueError("没有可导出的打印零件。")

    # 颜色资源（basematerials）
    colors: list[tuple[str, str]] = []   # (name, rgba)
    color_index: dict[str, int] = {}
    for p in printable:
        rgba = _hex_rgba(p.color)
        if rgba not in color_index:
            color_index[rgba] = len(colors)
            colors.append((p.name.split(" · ")[0], rgba))

    out = io.StringIO()
    out.write('<?xml version="1.0" encoding="UTF-8"?>\n')
    out.write(f'<model unit="millimeter" xml:lang="zh-CN" xmlns="{CORE_NS}">\n')
    out.write(f'  <metadata name="Application">SignForge 3D 1.0.0</metadata>\n')
    out.write(f'  <metadata name="Title">{_xml_escape(title)}</metadata>\n')
    out.write(f'  <metadata name="CreationDate">{time.strftime("%Y-%m-%d")}</metadata>\n')
    out.write('  <resources>\n')
    out.write('    <basematerials id="1">\n')
    for name, rgba in colors:
        out.write(f'      <base name="{_xml_escape(name)}" displaycolor="{rgba}"/>\n')
    out.write('    </basematerials>\n')

    next_id = 2
    object_ids = []
    for p in printable:
        oid = next_id
        next_id += 1
        object_ids.append((p, oid))
        pidx = color_index[_hex_rgba(p.color)]
        out.write(f'    <object id="{oid}" type="model" name="{_xml_escape(p.name)}" pid="1" pindex="{pidx}">\n')
        out.write('      <mesh>\n        <vertices>\n')
        pos = p.mesh.positions
        for vx, vy, vz in pos:
            out.write(f'          <vertex x="{_fmt(float(vx))}" y="{_fmt(float(vy))}" z="{_fmt(float(vz))}"/>\n')
        out.write('        </vertices>\n        <triangles>\n')
        for a, b, c in p.mesh.indices:
            out.write(f'          <triangle v1="{int(a)}" v2="{int(b)}" v3="{int(c)}"/>\n')
        out.write('        </triangles>\n      </mesh>\n    </object>\n')

    if layout == "flat":
        placements = _plan_flat_layout(printable, plate, margin, gap)
        root_id = next_id
        next_id += 1
        out.write(f'    <object id="{root_id}" type="model" name="平铺打印布局">\n      <components>\n')
        for p, oid in object_ids:
            dx, dy, dz = placements[p.id]
            out.write(f'        <component objectid="{oid}" transform="{_matrix_translate(dx, dy, dz)}"/>\n')
        out.write('      </components>\n    </object>\n')
        out.write(f'  </resources>\n  <build>\n    <item objectid="{root_id}"/>\n  </build>\n</model>\n')
    else:
        root_id = next_id
        next_id += 1
        out.write(f'    <object id="{root_id}" type="model" name="整体装配">\n      <components>\n')
        for p, oid in object_ids:
            out.write(f'        <component objectid="{oid}" transform="{_matrix_translate(0, 0, 0)}"/>\n')
        out.write('      </components>\n    </object>\n')
        out.write(f'  </resources>\n  <build>\n    <item objectid="{root_id}"/>\n  </build>\n</model>\n')

    content_types = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<Types xmlns="{CT_NS}">\n'
        '  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>\n'
        f'  <Default Extension="model" ContentType="{MODEL_CT}"/>\n'
        '</Types>\n'
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<Relationships xmlns="{REL_NS}">\n'
        f'  <Relationship Target="/3D/3dmodel.model" Id="rel-1" Type="{MODEL_REL_TYPE}"/>\n'
        '</Relationships>\n'
    )
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", content_types)
        z.writestr("_rels/.rels", rels)
        z.writestr("3D/3dmodel.model", out.getvalue().encode("utf-8"))
    return {"path": path, "parts": len(printable), "colors": len(colors), "layout": layout}


def _xml_escape(s: str) -> str:
    return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


# ---------------------------------------------------------------- 独立校验

def _parse_transform(t: str | None) -> np.ndarray:
    m = np.eye(4)
    if not t:
        return m
    try:
        vals = [float(x) for x in t.split()]
        if len(vals) == 12:
            m[0, :3] = vals[0:3]; m[0, 3] = vals[9]
            m[1, :3] = vals[3:6]; m[1, 3] = vals[10]
            m[2, :3] = vals[6:9]; m[2, 3] = vals[11]
    except Exception:
        pass
    return m


def validate_3mf(path: str) -> dict:
    """独立重新读取并校验 3MF：单位、内容类型、几何水密性、对象/组件/颜色资源、包围盒。"""
    report = {"ok": False, "path": path, "issues": [], "unit": None, "meshes": 0, "objects": 0,
              "components": 0, "colors": [], "build_items": 0, "bbox": None, "layout_ok": False}
    if not os.path.exists(path):
        report["issues"].append("文件不存在")
        return report
    try:
        z = zipfile.ZipFile(path)
    except Exception as exc:
        report["issues"].append(f"不是合法 ZIP/OPC 包：{exc}")
        return report
    names = set(z.namelist())
    if "[Content_Types].xml" not in names:
        report["issues"].append("缺少 [Content_Types].xml")
    if "_rels/.rels" not in names:
        report["issues"].append("缺少 _rels/.rels")
    if "3D/3dmodel.model" not in names:
        report["issues"].append("缺少 3D/3dmodel.model")
        return report
    try:
        ct = ET.fromstring(z.read("[Content_Types].xml"))
        ok_ct = any(e.attrib.get("Extension") == "model" and e.attrib.get("ContentType") == MODEL_CT for e in ct)
        if not ok_ct:
            report["issues"].append("Content_Types 未声明 3dmodel 类型")
        rels = ET.fromstring(z.read("_rels/.rels"))
        ok_rel = any(e.attrib.get("Target", "").lstrip("/") in ("3D/3dmodel.model",) and
                     e.attrib.get("Type") == MODEL_REL_TYPE for e in rels)
        if not ok_rel:
            report["issues"].append(".rels 未指向 3D/3dmodel.model")
    except Exception as exc:
        report["issues"].append(f"包结构 XML 解析失败：{exc}")

    try:
        root = ET.fromstring(z.read("3D/3dmodel.model"))
    except Exception as exc:
        report["issues"].append(f"3dmodel.model 解析失败：{exc}")
        return report
    ns = {"m": CORE_NS}
    report["unit"] = root.attrib.get("unit")
    if report["unit"] != "millimeter":
        report["issues"].append(f"单位不是 millimeter（实际：{report['unit']}）")

    colors = []
    for bm in root.findall(".//m:basematerials", ns):
        for b in bm.findall("m:base", ns):
            colors.append({"name": b.attrib.get("name"), "color": b.attrib.get("displaycolor")})
    report["colors"] = colors

    objs = {}
    for obj in root.findall("./m:resources/m:object", ns):
        oid = obj.attrib.get("id")
        name = obj.attrib.get("name", "")
        mesh_el = obj.find("m:mesh", ns)
        comp_el = obj.find("m:components", ns)
        entry = {"id": oid, "name": name, "pindex": obj.attrib.get("pindex"), "type": None}
        if mesh_el is not None:
            verts = mesh_el.findall("m:vertices/m:vertex", ns)
            tris = mesh_el.findall("m:triangles/m:triangle", ns)
            pos = np.array([[float(v.attrib["x"]), float(v.attrib["y"]), float(v.attrib["z"])] for v in verts], dtype=np.float32)
            idx = np.array([[int(t.attrib["v1"]), int(t.attrib["v2"]), int(t.attrib["v3"])] for t in tris], dtype=np.uint32)
            if len(idx) and (idx.max() >= len(pos) or idx.min() < 0):
                report["issues"].append(f"对象 {oid} 三角形索引越界")
                continue
            wt = check_watertight(Mesh(pos, np.zeros_like(pos), idx))
            entry["mesh"] = {"verts": len(pos), "tris": len(idx), "watertight": wt["watertight"]}
            entry["type"] = "mesh"
            if not wt["watertight"]:
                report["issues"].append(f"对象 {oid}（{name}）网格不水密")
            report["meshes"] += 1
        elif comp_el is not None:
            comps = [{"objectid": c.attrib.get("objectid"), "transform": _parse_transform(c.attrib.get("transform"))}
                     for c in comp_el.findall("m:component", ns)]
            entry["components"] = comps
            entry["type"] = "components"
            report["components"] += len(comps)
        objs[oid] = entry
    report["objects"] = len(objs)

    build = root.find("m:build", ns)
    items = build.findall("m:item", ns) if build is not None else []
    report["build_items"] = len(items)
    if not items:
        report["issues"].append("build 为空")

    # 计算整体包围盒（递归展开组件变换）
    gmin = np.array([1e18, 1e18, 1e18])
    gmax = np.array([-1e18, -1e18, -1e18])

    def visit(oid, mat, depth=0):
        nonlocal gmin, gmax
        if depth > 16 or oid not in objs:
            return
        o = objs[oid]
        if o["type"] == "mesh":
            # 取局部包围盒 8 角点变换
            return o
        if o["type"] == "components":
            for c in o["components"]:
                cm = c["objectid"]
                if cm in objs and "bbox" in objs[cm]:
                    mn, mx = objs[cm]["bbox"]
                    corners = np.array([[x, y, z, 1.0] for x in (mn[0], mx[0]) for y in (mn[1], mx[1]) for z in (mn[2], mx[2])])
                    world = (mat @ c["transform"] @ corners.T).T[:, :3]
                    gmin = np.minimum(gmin, world.min(axis=0))
                    gmax = np.maximum(gmax, world.max(axis=0))
    # 预先保存每个网格的局部包围盒：重新解析顶点（validate 已读取过一次，简化：再次遍历）
    for obj in root.findall("./m:resources/m:object", ns):
        oid = obj.attrib.get("id")
        mesh_el = obj.find("m:mesh", ns)
        if mesh_el is not None and oid in objs and objs[oid].get("type") == "mesh":
            pos = np.array([[float(v.attrib["x"]), float(v.attrib["y"]), float(v.attrib["z"])]
                            for v in mesh_el.findall("m:vertices/m:vertex", ns)], dtype=np.float64)
            if len(pos):
                objs[oid]["bbox"] = (pos.min(axis=0), pos.max(axis=0))
    for it in items:
        oid = it.attrib.get("objectid")
        visit(oid, _parse_transform(it.attrib.get("transform")))
        # build item 的直接网格
        if oid in objs and objs[oid].get("type") == "mesh" and "bbox" in objs[oid]:
            mn, mx = objs[oid]["bbox"]
            gmin = np.minimum(gmin, mn); gmax = np.maximum(gmax, mx)
    if gmax[0] > gmin[0]:
        report["bbox"] = {"min": [round(float(v), 3) for v in gmin], "max": [round(float(v), 3) for v in gmax],
                          "size": [round(float(v), 3) for v in (gmax - gmin)]}
    report["ok"] = len(report["issues"]) == 0 and report["meshes"] > 0 and report["build_items"] > 0
    return report


# ---------------------------------------------------------------- STL / 清单

def write_binary_stl(path: str, mesh: Mesh, name: str = "part") -> None:
    pos = mesh.positions.astype(np.float64)
    t = mesh.indices
    v0, v1, v2 = pos[t[:, 0]], pos[t[:, 1]], pos[t[:, 2]]
    n = np.cross(v1 - v0, v2 - v0)
    ln = np.linalg.norm(n, axis=1, keepdims=True)
    n = np.divide(n, np.where(ln == 0, 1, ln))
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    header = (f"SignForge 3D - {name}".encode("utf-8") + b" " * 80)[:80]
    with open(path, "wb") as f:
        f.write(header)
        f.write(struct.pack("<I", len(t)))
        rec = np.zeros(len(t), dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("attr", "<u2")])
        rec["n"] = n
        rec["v"][:, 0] = v0
        rec["v"][:, 1] = v1
        rec["v"][:, 2] = v2
        f.write(rec.tobytes())


def estimate_material(result, density: float = 1.24, diameter: float = 1.75) -> dict:
    """按模型体积估算打印耗材（默认按 PLA 1.24 g/cm³、1.75 mm 线材；不含支撑、裙边与损耗）。"""
    import math
    area_mm2 = math.pi * (diameter / 2.0) ** 2
    items = []
    tot_v = tot_w = tot_l = 0.0
    for p in result.parts:
        if not p.printable or p.mesh is None or p.mesh.is_empty:
            continue
        vol_mm3 = abs(float(mesh_signed_volume(p.mesh)))
        v_cm3 = vol_mm3 / 1000.0
        w_g = v_cm3 * density
        l_m = (vol_mm3 / area_mm2 / 1000.0) if area_mm2 > 0 else 0.0
        items.append({"id": p.id, "name": p.name, "color": p.color, "volume_cm3": round(v_cm3, 3),
                      "weight_g": round(w_g, 2), "filament_m": round(l_m, 3)})
        tot_v += v_cm3; tot_w += w_g; tot_l += l_m
    return {"material": "PLA", "density_g_cm3": density, "filament_diameter_mm": diameter,
            "parts_count": len(items), "total_volume_cm3": round(tot_v, 3),
            "total_weight_g": round(tot_w, 2), "total_filament_m": round(tot_l, 3), "parts": items}


def make_zip_bundle(out_dir: str, base_name: str, files: list[str]) -> str:
    """把本次导出的全部文件打包为一个 ZIP（相对 out_dir 保留子目录结构），返回 ZIP 路径。"""
    out_abs = os.path.abspath(out_dir)
    zp = os.path.join(out_abs, f"{base_name}_导出包.zip")
    with zipfile.ZipFile(zp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for f in files:
            fa = os.path.abspath(f)
            if not os.path.isfile(fa) or fa == os.path.abspath(zp):
                continue
            try:
                arc = os.path.relpath(fa, out_abs).replace("\\", "/")
            except ValueError:
                arc = os.path.basename(fa)
            if arc.startswith(".."):
                arc = os.path.basename(fa)
            zf.write(fa, arc)
    with zipfile.ZipFile(zp, "r") as zf:
        if zf.testzip() is not None:
            raise IOError("ZIP 校验失败")
    return zp


def write_manifest(path: str, doc: dict, result, fmt: str = "json") -> None:
    est = estimate_material(result)
    est_map = {it["id"]: it for it in est["parts"]}
    parts = []
    for p in result.parts:
        e = est_map.get(p.id, {})
        parts.append({
            "id": p.id, "name": p.name, "kind": p.kind, "letter": p.letter,
            "color": p.color, "printable": bool(p.printable), "reference_only": not bool(p.printable),
            "translucent_preview": bool(p.translucent), "triangles": p.mesh.tri_count,
            "watertight": bool(p.watertight),
            "volume_cm3": e.get("volume_cm3"), "weight_g": e.get("weight_g"), "filament_m": e.get("filament_m"),
        })
    data = {"format": "SignForge 3D manifest", "project": doc.get("name"), "kind": doc.get("kind"),
            "exported": time.strftime("%Y-%m-%d %H:%M:%S"), "unit": "millimeter",
            "size_mm": list(result.size), "parameters": doc.get("params"), "parts": parts,
            "estimate": {k: v for k, v in est.items() if k != "parts"},
            "estimates": est["parts"],
            "issues": [i.to_dict() for i in result.issues]}
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    if fmt == "csv":
        with open(path, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow(["零件ID", "名称", "类别", "所属字", "颜色HEX", "可打印", "参考实体", "三角面数", "水密",
                        "体积cm3", "估重g(PLA)", "线材m(1.75mm)"])
            for p in parts:
                w.writerow([p["id"], p["name"], p["kind"], p["letter"], p["color"],
                            "是" if p["printable"] else "否", "是" if p["reference_only"] else "否",
                            p["triangles"], "是" if p["watertight"] else "否",
                            "" if p["volume_cm3"] is None else p["volume_cm3"],
                            "" if p["weight_g"] is None else p["weight_g"],
                            "" if p["filament_m"] is None else p["filament_m"]])
    else:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)


def export_all(out_dir: str, base_name: str, doc: dict, result, printer: dict,
               options: dict | None = None) -> dict:
    """按选项导出：整体彩色3MF、平铺彩色3MF、分件3MF、STL分件与颜色清单，全部重新校验。"""
    options = options or {"assembly_3mf": True, "flat_3mf": False, "stl": False, "manifest": True}
    os.makedirs(out_dir, exist_ok=True)
    written = []
    reports = []
    printable = [p for p in result.parts if p.printable and not p.mesh.is_empty]
    plate = (float(printer.get("x", 256)), float(printer.get("y", 256)))
    if options.get("assembly_3mf"):
        p = os.path.join(out_dir, f"{base_name}_整体装配_彩色.3mf")
        write_3mf(p, printable, layout="assembly", plate=plate, title=doc.get("name", base_name))
        rep = validate_3mf(p)
        written.append(p); reports.append(rep)
    if options.get("flat_3mf"):
        p = os.path.join(out_dir, f"{base_name}_平铺布局_彩色.3mf")
        write_3mf(p, printable, layout="flat", plate=plate, title=doc.get("name", base_name))
        rep = validate_3mf(p)
        written.append(p); reports.append(rep)
    if options.get("stl"):
        sdir = os.path.join(out_dir, f"{base_name}_STL分件")
        for part in printable:
            safe = "".join(c if c not in '\\/:*?"<>|' else "_" for c in part.name)
            p = os.path.join(sdir, f"{safe}.stl")
            write_binary_stl(p, part.mesh, part.name)
            written.append(p)
    if options.get("manifest"):
        pj = os.path.join(out_dir, f"{base_name}_颜色部件清单.json")
        write_manifest(pj, doc, result, "json"); written.append(pj)
        pc = os.path.join(out_dir, f"{base_name}_颜色部件清单.csv")
        write_manifest(pc, doc, result, "csv"); written.append(pc)
    ok = all(r["ok"] for r in reports)
    return {"ok": ok, "files": written, "reports": reports}
