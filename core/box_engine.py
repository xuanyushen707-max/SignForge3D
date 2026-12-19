"""名片座（斜插式名片架）参数化引擎：底板 + 前面板 + 斜口侧板 + 1~3 格阶梯斜靠位（单格/两格/三格）；
前面板可加字与图标（凸出浮雕 / 镶嵌平齐撞色 / 凹刻内嵌），全部为真实可打印几何。"""
from __future__ import annotations

import math
import time

import numpy as np
from shapely.geometry import Polygon, MultiPolygon, box as sbox
from shapely.ops import unary_union

from .engine import Issue, Part, ModelResult, params_hash, layout_letters
from .fonts import get_face, font_by_id, glyph_entries
from .geom2d import polygonal, safe_buffer, rounded_rect, transform_geom, geom_area
from .mesh import (Mesh, extrude_geom, union_solids, check_watertight_any, transform_mesh, weld_mesh,
                   flatten_mesh, mesh_signed_volume, EMPTY_MESH)

CARD_W, CARD_D = 90.0, 54.0   # 标准名片参考尺寸 (mm)
# 各格数推荐的（每格深度, 最高背板高度）
SLOT_DEFAULTS = {1: (36.0, 32.0), 2: (30.0, 42.0), 3: (28.0, 52.0)}


def _tpl(slots: int, name: str, body_color: str, border_color: str, text_color: str, text: str = "名片") -> dict:
    rd, bh = SLOT_DEFAULTS[slots]
    return {
        "name": name, "slots": slots, "width": 98.0, "row_depth": rd, "back_height": bh,
        "front_height": 20.0, "step_height": 12.0, "lip_height": 6.0, "lean_angle": 68.0,
        "wall": 3.0, "base_thickness": 2.6, "corner_radius": 5.0,
        "border_enabled": False, "border_width": 2.0, "border_inset": 3.0,
        "text": text, "text_height": 9.5, "relief": 1.0, "letter_spacing": 1.5,
        "icon": "none", "icon2": "none", "icon_size": 7.0,
        "body_color": body_color, "border_color": border_color, "text_color": text_color, "icon_color": border_color,
        "font_id": "msyhbd.ttc#0",
    }


CARDBOX_TEMPLATES = {
    "holder_1": _tpl(1, "名片座 · 单格 98×36×32", "#22324A", "#2F7BFF", "#F2F4F7"),
    "holder_2": _tpl(2, "名片座 · 两格 98×60×42", "#2B3440", "#C9A86A", "#F2E6C9"),
    "holder_3": _tpl(3, "名片座 · 三格 98×84×52", "#1E4E79", "#7FB6E8", "#F2F4F7"),
}

_FLOAT_KEYS = ("width", "row_depth", "back_height", "front_height", "step_height", "lip_height", "lean_angle",
               "wall", "base_thickness", "corner_radius", "border_width", "border_inset", "text_height", "relief",
               "letter_spacing", "icon_size")
_STYLE_KEYS = ("text", "border_enabled", "icon", "icon2", "body_color", "border_color", "text_color",
               "icon_color", "font_id")


def default_cardbox_params(template: str = "holder_1") -> dict:
    t = CARDBOX_TEMPLATES.get(template, CARDBOX_TEMPLATES["holder_1"])
    p = {
        "kind": "box",
        "name": t["name"],
        "template": template if template in CARDBOX_TEMPLATES else "holder_1",
        "slots": int(t["slots"]),
        "line_spacing": 1.3,
        "relief_mode": "raised",      # raised 凸出浮雕 | inlay 镶嵌平齐（平的、颜色不同）| engraved 凹刻内嵌
        "font_path": "", "font_index": 0,
        "part_colors": {},
        "printer_id": "bambu_a1",
        "export_layout": "assembly",
        "curve_tol": 0.03,
        "explode": 0.0,
    }
    for k in _FLOAT_KEYS:
        p[k] = float(t[k])
    for k in _STYLE_KEYS:
        p[k] = t[k]
    return p


def apply_box_template(params: dict, template: str) -> dict:
    t = CARDBOX_TEMPLATES.get(template)
    if not t:
        return params
    p = dict(params)
    p["slots"] = int(t["slots"])
    for k in _FLOAT_KEYS:
        p[k] = float(t[k])
    for k in _STYLE_KEYS:
        p[k] = t[k]
    p["template"] = template
    p["name"] = t["name"]
    return p


# ---------------------------------------------------------------- 网格辅助

def _to_manifold(mesh: Mesh):
    import manifold3d
    pos, tri = weld_mesh(mesh)
    return manifold3d.Manifold(manifold3d.Mesh(vert_properties=pos, tri_verts=tri))


def _from_manifold(man) -> Mesh:
    om = man.to_mesh()
    p = np.asarray(om.vert_properties)[:, :3].astype(np.float32)
    t = np.asarray(om.tri_verts).astype(np.uint32)
    out = flatten_mesh(Mesh(p, np.zeros_like(p), t))
    if mesh_signed_volume(out) < 0:
        out.indices = out.indices[:, [0, 2, 1]].copy()
        out.normals = -out.normals
    return out


def _boolean(a: Mesh, b: Mesh, op: str) -> Mesh:
    """op: 'sub' a-b | 'int' a∩b。失败时返回 a。"""
    if a is None or a.is_empty or b is None or b.is_empty:
        return a if op == "sub" else EMPTY_MESH
    try:
        import manifold3d
        ma, mb = _to_manifold(a), _to_manifold(b)
        if ma.status() != manifold3d.Error.NoError or mb.status() != manifold3d.Error.NoError:
            return a if op == "sub" else EMPTY_MESH
        r = (ma - mb) if op == "sub" else (ma ^ mb)
        if r.status() != manifold3d.Error.NoError:
            return a if op == "sub" else EMPTY_MESH
        return _from_manifold(r)
    except Exception:
        return a if op == "sub" else EMPTY_MESH


def _yz_extrude(poly_yz, x0: float, x1: float) -> Mesh:
    """把 (y,z) 平面多边形沿 X 从 x0 拉伸到 x1：local (a=y, b=z, t) → world (x0+t, a, b)。"""
    if poly_yz is None or poly_yz.is_empty or x1 - x0 < 1e-5:
        return EMPTY_MESH
    m = extrude_geom(poly_yz, 0.0, x1 - x0)
    return transform_mesh(m, ((0.0, 0.0, 1.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)), (x0, 0.0, 0.0))


# 前面板局部坐标 (u=X, v=Z 居中, t=朝外厚度) → 世界 (u, -D/2 - t, Hf/2 + v)
_R_FRONT = ((1.0, 0.0, 0.0), (0.0, 0.0, -1.0), (0.0, 1.0, 0.0))


def build_cardbox(params: dict, printer: dict | None = None, progress=None, cancel=None) -> ModelResult:
    t0 = time.perf_counter()
    res = ModelResult(engine="box", params_hash=params_hash(params))

    def tick(p, msg):
        if progress:
            progress(p, msg)

    def cancelled():
        return bool(cancel and cancel())

    tick(0.05, "构建名片座主体…")
    W = float(params.get("width", 98.0))
    slots = int(params.get("slots", 1))
    slots = max(1, min(3, slots))
    rd = float(params.get("row_depth", 36.0))          # 每格深度
    Hf = float(params.get("front_height", 20.0))       # 前面板高度
    Hb = float(params.get("back_height", 32.0))        # 最高背板高度
    step_h = float(params.get("step_height", 12.0))    # 每格台阶升高
    lip_h = float(params.get("lip_height", 6.0))       # 每格前挡边高度
    angle = float(params.get("lean_angle", 68.0))      # 斜靠角度（与水平面夹角）
    w = float(params.get("wall", 3.0))                 # 壁厚
    bt = float(params.get("base_thickness", 2.6))      # 底板厚度
    cr = float(params.get("corner_radius", 5.0))       # 底板圆角

    if W < 40 or rd < 14 or Hf < 8 or Hb < 12:
        res.issues.append(Issue("error", "box_size", "名片座尺寸过小。", hint="建议宽度 ≥ 90 mm、每格深度 ≥ 20 mm。"))
        res.ok = False
        return res
    rd = max(14.0, rd)
    w = max(1.2, w)
    bt = max(0.8, bt)
    angle = max(45.0, min(84.0, angle))
    D = slots * rd                       # 总深度
    inner_w = W - 2.0 * w                # 格内净宽
    cr = max(0.0, min(cr, min(W, D) / 2.0 - 1.0))
    if inner_w < 12.0:
        res.issues.append(Issue("error", "box_cavity", f"格内净宽过小（{inner_w:.1f} mm），请增大宽度或减小壁厚。"))
        res.ok = False
        return res
    if Hb <= Hf + 3.0:
        res.issues.append(Issue("error", "back_low", f"最高背板高度（{Hb:.1f}）必须高于前面板高度（{Hf:.1f}）至少 4 mm。",
                                hint="增大“最高背板高度”或减小“前面板高度”。"))
        res.ok = False
        return res
    Z = [bt + i * step_h for i in range(slots)]      # 第 i 格托底高度
    if Z[-1] + 4.0 > Hb:
        res.issues.append(Issue("error", "step_high",
                                f"台阶过高：最后一格托底高度 {Z[-1]:.1f} mm 已接近/超过最高背板高度 {Hb:.1f} mm。",
                                hint="增大“最高背板高度”，或减小“每格台阶升高”/格数。"))
        res.ok = False
        return res
    tan_a = math.tan(math.radians(angle))

    # ---- 1) 底板 + 前面板（沿圆角底板轮廓裁切）
    tick(0.12, "构建底板与前面板…")
    footprint = rounded_rect(0.0, 0.0, W, D, cr)
    base_mesh = extrude_geom(footprint, 0.0, bt)
    front_strip = footprint.intersection(sbox(-W / 2.0 - 1.0, -D / 2.0 - 1.0, W / 2.0 + 1.0, -D / 2.0 + w))
    front_mesh = extrude_geom(front_strip, 0.0, Hf) if not front_strip.is_empty else EMPTY_MESH

    # ---- 2) 两侧斜口侧板（(y,z) 梯形：前高 Hf → 后高 Hb，包住内部阶梯格）
    tick(0.2, "构建斜口侧板…")
    side_prof = Polygon([(-D / 2.0, 0.0), (D / 2.0, 0.0), (D / 2.0, Hb), (-D / 2.0, Hf)])
    side_l = _yz_extrude(side_prof, -W / 2.0, -W / 2.0 + w)
    side_r = _yz_extrude(side_prof, W / 2.0 - w, W / 2.0)

    # ---- 3) 内部阶梯格：每格托底 / 前挡边 / 斜靠楔形靠背（(y,z) 截面沿 X 拉伸到两侧板之间）
    prof_polys = []
    run_over = 0.0
    row_slot = []
    for i in range(slots):
        fy = -D / 2.0 + i * rd
        by = fy + rd
        zi = Z[i]
        T_i = Hb if i == slots - 1 else (Z[i + 1] + lip_h)
        run = (T_i - zi) / tan_a
        max_run = rd - w - 4.0
        if run > max_run:
            run_over = max(run_over, run - max_run)
            run = max(1.0, max_run)
        toe = by - run
        top_i = zi + run * tan_a if i == slots - 1 and run_over > 0 else T_i
        if i == slots - 1:
            top_i = zi + run * tan_a
        wedge = Polygon([(toe, zi), (by, zi), (by, top_i)])
        prof_polys.append(wedge)
        if i >= 1:
            prof_polys.append(sbox(fy, 0.0, by, zi))                    # 台阶实心块（托底以下）
            prof_polys.append(sbox(fy, zi - 0.01, fy + w, zi + lip_h))  # 本格前挡边（高出托底 lip_h）
        row_slot.append(max(0.0, toe - (fy + (w if i == 0 else w))))
    prof = polygonal(unary_union(prof_polys))
    steps_mesh = _yz_extrude(prof, -W / 2.0 + w, W / 2.0 - w)

    body = union_solids([m for m in (base_mesh, front_mesh, side_l, side_r, steps_mesh) if m is not None and not m.is_empty])
    fp_prism = extrude_geom(footprint, 0.0, Hb + 60.0)
    body = _boolean(body, fp_prism, "int") if not body.is_empty else body
    if body is None or body.is_empty:
        res.issues.append(Issue("error", "body_empty", "名片座主体网格为空。", hint="请增大尺寸或壁厚后重试。"))
        res.ok = False
        return res
    if cancelled():
        res.issues.append(Issue("info", "cancelled", "已取消本次计算。"))
        res.ok = False
        return res

    # ---- 4) 前面板文字 / 图标 / 边框（局部 (u,v) 平面：u=X，v=Z-Hf/2）
    tick(0.5, "排布前面文字与图案…")
    relief_mode = params.get("relief_mode", "raised")
    if relief_mode not in ("raised", "inlay", "engraved"):
        relief_mode = "raised"
    raised = relief_mode == "raised"
    relief = max(0.4, float(params.get("relief", 1.0)))
    mx = max(cr + 1.5, 4.0)
    mz = 2.6
    avail_w = max(10.0, W - 2.0 * mx)
    avail_h = max(4.0, Hf - 2.0 * mz)
    border_geo = MultiPolygon()
    content_geo = rounded_rect(0.0, 0.0, avail_w, avail_h, 2.0)
    if params.get("border_enabled", False):
        bi = max(1.0, float(params.get("border_inset", 3.0)))
        bw = max(0.5, float(params.get("border_width", 2.0)))
        outer = rounded_rect(0.0, 0.0, max(6.0, W - 2.0 * bi), max(4.0, Hf - 2.0 * bi), 2.5)
        inner = safe_buffer(outer, -bw)
        ring = outer.difference(inner) if not inner.is_empty else outer
        if not ring.is_empty and geom_area(ring) > 0.4:
            border_geo = ring
            content_geo = inner if not inner.is_empty else safe_buffer(outer, -bw * 0.5)
    if content_geo.is_empty:
        content_geo = rounded_rect(0.0, 0.0, avail_w, avail_h, 2.0)
    avail = content_geo.bounds
    cx_mid = (avail[0] + avail[2]) / 2.0
    cy_mid = (avail[1] + avail[3]) / 2.0
    cav_w = avail[2] - avail[0]
    cav_h = avail[3] - avail[1]

    from .signs_engine import _icon_geom
    icon = params.get("icon", "none")
    icon2 = params.get("icon2", "none")
    isz = float(params.get("icon_size", 7.0))
    icon_geo = _icon_geom(icon, isz) if icon != "none" else MultiPolygon()
    icon2_geo = _icon_geom(icon2, isz) if icon2 != "none" else MultiPolygon()

    text = str(params.get("text", "")).strip()
    ls = float(params.get("letter_spacing", 1.5))
    tol = float(params.get("curve_tol", 0.03))
    line_sp = float(params.get("line_spacing", 1.3))
    finfo = font_by_id(params.get("font_id") or "msyhbd.ttc#0") or {"path": "", "index": 0}
    face = get_face(finfo["path"], int(finfo.get("index", 0)))
    missing: list[str] = []

    def make_text(h_val: float):
        if not text:
            return MultiPolygon(), None
        entries, miss = glyph_entries(face, text, h_val, tol)
        for m in miss:
            if m not in missing:
                missing.append(m)
        placed, _ = layout_letters(entries, ls, line_sp, "center")
        if not placed:
            return MultiPolygon(), None
        g = unary_union([p["geom"] for p in placed])
        if g.is_empty:
            return MultiPolygon(), None
        return g, g.bounds

    gap = 3.0
    th_use = float(params.get("text_height", 9.5))

    def compose(th_val: float):
        g_txt, tb_ = make_text(th_val)
        elems_ = []
        if not icon_geo.is_empty:
            elems_.append(("icon", icon_geo))
        if not g_txt.is_empty:
            elems_.append(("text", g_txt))
        if not icon2_geo.is_empty:
            elems_.append(("icon2", icon2_geo))
        widths_ = [e[1].bounds[2] - e[1].bounds[0] for e in elems_]
        heights_ = [e[1].bounds[3] - e[1].bounds[1] for e in elems_]
        total_ = sum(widths_) + gap * max(0, len(elems_) - 1)
        return elems_, widths_, heights_, total_, g_txt, tb_

    elems, widths, heights, total, text_geo, tb = compose(th_use)
    if elems:
        # 宽度超限：仅缩小文字；高度超限：缩小文字（或整体小图标场景按比例缩文字）
        tgw = sum(w_ for (tag, _), w_ in zip(elems, widths) if tag == "text")
        tg_h = (tb[3] - tb[1]) if tb is not None else 0.0
        igw = sum(w_ for (tag, _), w_ in zip(elems, widths) if tag != "text")
        n_g = gap * max(0, len(elems) - 1)
        new_h = th_use
        room_w = cav_w * 0.98 - igw - n_g
        if tgw > 1.0 and room_w > 3.0 and tgw > room_w:
            new_h = min(new_h, th_use * room_w / tgw)
        if tg_h > 1.0 and tg_h > cav_h * 0.96:
            new_h = min(new_h, th_use * (cav_h * 0.96) / tg_h)
        new_h = max(2.5, new_h)
        if new_h < th_use - 0.05:
            th_use = new_h
            elems, widths, heights, total, text_geo, tb = compose(th_use)
            res.issues.append(Issue("info", "box_text_scaled", f"前面文字已自动缩放至 {th_use:.1f} mm 高以适应前面板范围。"))
    # 一行居中：[图标] 文字 [图标2]
    x_cur = cx_mid - total / 2.0
    for (tag, g_), w_ in zip(elems, widths):
        gb = g_.bounds
        g2 = transform_geom(g_, dx=(x_cur + w_ / 2.0) - (gb[0] + gb[2]) / 2.0, dy=cy_mid - (gb[1] + gb[3]) / 2.0)
        if tag == "icon":
            icon_geo = g2
        elif tag == "icon2":
            icon2_geo = g2
        else:
            text_geo = g2
        x_cur += w_ + gap
    if missing:
        res.issues.append(Issue("warning", "glyph_missing", f"字体缺少字符：{'、'.join(missing)}，已跳过。", hint="请更换字体。"))

    # ---- 汇总彩色特征
    border_color = params.get("border_color", "#2F7BFF")
    icon_color = params.get("icon_color", "#2F7BFF")
    text_color = params.get("text_color", "#F2F4F7")
    features = []
    if not border_geo.is_empty and geom_area(border_geo) > 0.4:
        features.append({"id": "B:border", "name": "前面边框" if raised else "边框", "geo": border_geo,
                         "color": border_color, "height": max(0.5, min(relief * 0.8, 1.6)), "icon": "face",
                         "color_key": "border_color"})
    for pid_icon, g_icon, iname in (("B:icon", icon_geo, icon), ("B:icon2", icon2_geo, icon2)):
        if g_icon.is_empty:
            continue
        ig = g_icon
        if not content_geo.is_empty and not content_geo.contains(ig):
            clip = ig.intersection(content_geo)
            if geom_area(clip) > 0.15:
                ig = clip
        if geom_area(ig) > 0.15:
            features.append({"id": pid_icon, "name": f"前面图标（{iname}）", "geo": ig, "color": icon_color,
                             "height": relief * 0.9, "icon": "spark", "color_key": "icon_color"})
    if not text_geo.is_empty:
        tg = text_geo
        if not content_geo.is_empty and not content_geo.contains(tg):
            clip = tg.intersection(content_geo)
            if geom_area(clip) < geom_area(tg) * 0.6:
                res.issues.append(Issue("warning", "text_overflow", "前面文字超出前面板可用范围，部分笔画被裁剪。",
                                        hint="减小文字高度、减少字数或增大宽度 / 前面板高度。"))
            tg_clip = clip
        else:
            tg_clip = tg
        if geom_area(tg_clip) > 0.15:
            features.append({"id": "B:text", "name": "前面文字" if raised else "文字", "geo": tg_clip,
                             "color": text_color, "height": relief, "icon": "letters", "color_key": "text_color"})

    # ---- 5) 前面凹凸：凸出 / 镶嵌平齐 / 凹刻内嵌（局部 (u,v,t) → 世界前面板）
    tick(0.72, "生成前面文字与凹凸…")
    cut_meshes = []
    insert_specs = []
    if not raised:
        max_d = max(0.4, w - 0.8)
        if relief > max_d + 0.01:
            res.issues.append(Issue("warning", "front_wall_thin",
                                    f"嵌入深度 {relief:.1f} mm 超过前面板壁厚 {w:.1f} mm 的允许值，已限制为 {max_d:.1f} mm。",
                                    hint="减小浮雕高度或增大壁厚。"))
        ds = []
        for f in features:
            d = max(0.4, min(float(f["height"]), max_d))
            f["depth"] = d
            ds.append(d)
        min_d = min(ds) if ds else 1.0
        recess = 0.0 if relief_mode == "inlay" else min(0.45, max(0.1, min_d * 0.4))
        for f in features:
            cut_local = extrude_geom(f["geo"], -f["depth"], 0.02)   # 局部 t∈[-d, 0.02]：从前面板外表面向内挖槽
            cut_meshes.append(transform_mesh(cut_local, _R_FRONT, (0.0, -D / 2.0, Hf / 2.0)))
            insert_specs.append((f, f["depth"], recess))
        if relief_mode == "engraved":
            res.issues.append(Issue("info", "engraved_mode",
                                    f"已启用凹刻内嵌：彩色文字/图案作为独立零件嵌入前面板，表面低于前面板 {recess:.2f} mm。"))
        else:
            res.issues.append(Issue("info", "inlay_mode",
                                    "已启用镶嵌平齐：彩色文字/图案作为独立色块嵌入前面板并与前面齐平（平的、颜色不同；真实布尔挖槽 + 独立色块）。"))
        for cm in cut_meshes:
            body = _boolean(body, cm, "sub")
    body_part_color = (params.get("part_colors") or {}).get("B:body", params.get("body_color", "#22324A"))
    res.parts.append(Part("B:body", 0, "base", "名片座主体", body, body_part_color, printable=True,
                          meta={"char": "名片座", "icon": "box", "color_key": "body_color"}))
    pc = params.get("part_colors") or {}
    if raised:
        for f in features:
            mesh_local = extrude_geom(f["geo"], 0.0, float(f["height"]))
            pm = transform_mesh(mesh_local, _R_FRONT, (0.0, -D / 2.0, Hf / 2.0))
            if not pm.is_empty:
                res.parts.append(Part(f["id"], 0, "base", f["name"], pm, pc.get(f["id"], f["color"]), printable=True,
                                      meta={"char": "前面板", "icon": f["icon"], "color_key": f["color_key"]}))
    else:
        for f, depth, recess in insert_specs:
            t0_l = -depth
            t1_l = -recess
            if t1_l - t0_l < 0.25:
                t1_l = t0_l + 0.25
            mesh_local = extrude_geom(f["geo"], t0_l, t1_l)
            pm = transform_mesh(mesh_local, _R_FRONT, (0.0, -D / 2.0, Hf / 2.0))
            if not pm.is_empty:
                suffix = "（镶嵌）" if recess <= 1e-6 else "（凹刻）"
                res.parts.append(Part(f["id"], 0, "base", f["name"] + suffix, pm, pc.get(f["id"], f["color"]), printable=True,
                                      meta={"char": "前面板", "icon": f["icon"], "color_key": f["color_key"]}))

    # ---- 6) 容量提示
    caps = [round(x, 1) for x in row_slot]
    fit_w = inner_w >= CARD_W + 1.0
    if fit_w:
        res.issues.append(Issue("info", "card_fit",
                                f"格内净宽 {inner_w:.1f} mm，可放标准名片（90×54 mm）；各格底部容卡厚度 {' / '.join(f'{c:.1f}' for c in caps)} mm（约 {int(max(row_slot) / 0.4)} 张，按 0.4 mm/张估算）；斜靠角 {angle:.0f}°。"))
    else:
        res.issues.append(Issue("warning", "inner_width_small",
                                f"格内净宽 {inner_w:.1f} mm 小于标准名片宽度 90 mm，放不下标准名片 90×54 mm。",
                                hint="增大“名片座宽度”至 ≥ 97 mm，或减小壁厚。"))
    if run_over > 0.5:
        res.issues.append(Issue("warning", "row_tight",
                                f"每格深度 {rd:.1f} mm 偏小，斜靠楔形靠背按可用空间自动缩短 {run_over:.1f} mm。",
                                hint="增大“每格深度”，或减小“最高背板高度”/“斜靠角度”。"))

    # ---- 7) 校验与统计
    tick(0.9, "校验网格与打印机平台…")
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
                                    part_id=p.id, hint="请调整尺寸后重试。"))
    if all_max[0] > all_min[0]:
        res.bounds = tuple(all_min) + tuple(all_max)
        res.size = (all_max[0] - all_min[0], all_max[1] - all_min[1], all_max[2])
        res.letters = [{"index": 0, "char": params.get("name", "名片座"), "x": 0, "y": 0, "w": W, "h": D, "row": 0, "geom": footprint}]
        if printer:
            px, py, pz = printer.get("x", 256), printer.get("y", 256), printer.get("z", 256)
            sm = float(printer.get("margin", 0) or 0)
            ax, ay, az = px - 2 * sm, py - 2 * sm, pz - 2 * sm
            if res.size[0] > ax + 0.01 or res.size[1] > ay + 0.01:
                res.issues.append(Issue("warning", "printer_xy",
                                        f"名片座外形 {res.size[0]:.1f} × {res.size[1]:.1f} mm 超出 {printer.get('name', '打印机')} 平台可用范围 {ax:.0f} × {ay:.0f} mm。",
                                        hint="减小宽度 / 每格深度或格数，或换用更大平台。"))
            if res.size[2] > az + 0.01:
                res.issues.append(Issue("warning", "printer_z", f"名片座总高 {res.size[2]:.1f} mm 超出打印机 Z 轴可用高度 {az:.0f} mm。", hint="减小最高背板高度。"))
    res.size = tuple(round(v, 2) for v in res.size)
    res.ok = len(res.errors) == 0
    res.stats = {"ms": round((time.perf_counter() - t0) * 1000.0, 1), "triangles": total_tris,
                 "parts": len([p for p in res.parts if p.printable]), "letters": 1, "leds": 0, "mounts": 0,
                 "relief_mode": relief_mode, "slots": slots,
                 "mode": {"raised": "凸出浮雕", "inlay": "镶嵌平齐", "engraved": "凹刻内嵌"}.get(relief_mode, relief_mode),
                 "inner_width": round(inner_w, 2), "total_depth": round(D, 2), "row_slots": caps,
                 "text_height_used": round(th_use, 2)}
    tick(1.0, "完成")
    return res
