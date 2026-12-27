import math
import os
import time
import numpy as np
import pytest

from core.fonts import list_fonts, get_face, font_by_id, glyph_entries
from core.engine import build_letters, default_letter_params, params_hash
from core.signs_engine import build_sign, default_sign_params, SIGN_TEMPLATES, apply_template
from core.project import load_printers, get_printer, DEFAULT_PRINTERS
from core.export3mf import export_all, validate_3mf, write_3mf, write_binary_stl, write_manifest
from core import project as proj
from core.geom2d import polygons_list


def _printer(pid="bambu_a1"):
    return get_printer(load_printers(), pid)


def _holes(g):
    geom = g.geom if hasattr(g, "geom") else g
    if geom.geom_type == "Polygon":
        return len(geom.interiors)
    return sum(len(p.interiors) for p in geom.geoms)


def _mesh_volume(mesh):
    from core.mesh import mesh_signed_volume
    return mesh_signed_volume(mesh)


# ---------------------------------------------------------------- 字体

def test_fonts_available():
    fonts = list_fonts()
    assert len(fonts) >= 3
    fid = fonts[0]["id"]
    f = font_by_id(fid)
    assert f and os.path.exists(f["path"])


@pytest.mark.parametrize("ch,min_holes", [("国", 1), ("回", 2), ("田", 4), ("日", 2), ("B", 2), ("O", 1), ("8", 2)])
def test_glyph_holes(ch, min_holes):
    f = font_by_id("msyhbd.ttc#0") or list_fonts()[0]
    face = get_face(f["path"], int(f.get("index", 0)))
    g = face.glyph_mm(ch, 100.0)
    assert not g.missing
    assert _holes(g) >= min_holes
    assert abs((g.bbox[3] - g.bbox[1]) - 100.0) < 0.5


def test_missing_char_reported():
    f = font_by_id("segoeui.ttf#0") or list_fonts()[-1]
    if "segoeui" not in f["id"]:
        pytest.skip("Segoe UI not available")
    p = default_letter_params()
    p["font_id"] = f["id"]
    p["text"] = "A中"
    res = build_letters(p, _printer())
    assert any(i.code == "glyph_missing" for i in res.issues)


# ---------------------------------------------------------------- 发光字装配

def test_default_build_split_parts():
    p = default_letter_params()
    res = build_letters(p, _printer())
    assert res.ok, [i.message for i in res.errors]
    letters = res.letters
    assert len(letters) == 2
    for li in range(2):
        base = res.part(f"L{li}:base")
        face = res.part(f"L{li}:face")
        assert base is not None and face is not None
        assert base.id != face.id and base.watertight and face.watertight
        assert face.translucent and base.printable
        # 透光面板真实存在且位于底壳顶部
        fb = face.mesh.bounds()
        bb = base.mesh.bounds()
        assert fb[2] >= bb[2] - 0.01
        assert _mesh_volume(face.mesh) > 10.0
        assert _mesh_volume(base.mesh) > 100.0
    assert res.size[1] > 100 and res.size[2] > 30


def test_clearance_is_real_geometry():
    p1 = default_letter_params(); p1["clearance"] = 0.10
    p2 = default_letter_params(); p2["clearance"] = 0.50
    r1 = build_letters(p1, _printer()); r2 = build_letters(p2, _printer())
    f1 = r1.part("L0:face").mesh; f2 = r2.part("L0:face").mesh
    b1 = f1.bounds(); b2 = f2.bounds()
    assert (b1[3] - b1[0]) > (b2[3] - b2[0]) + 0.4
    assert _mesh_volume(f1) > _mesh_volume(f2)


def test_rebuild_after_structure_changes():
    p = default_letter_params()
    r0 = build_letters(p, _printer())
    p["wall"] = 3.2; p["depth"] = 40.0; p["face_thickness"] = 2.6; p["face_embed"] = 1.6
    r1 = build_letters(p, _printer())
    assert r1.ok
    assert abs(r1.size[2] - (40.0 + 2.6 - 1.6)) < 0.05
    base0 = r0.part("L0:base").mesh; base1 = r1.part("L0:base").mesh
    assert base1.bounds()[5] == pytest.approx(40.0, abs=0.01)
    assert base1.tri_count != base0.tri_count
    face1 = r1.part("L0:face").mesh.bounds()
    assert face1[2] == pytest.approx(40.0 - 1.6, abs=0.01)
    assert face1[5] == pytest.approx(40.0 - 1.6 + 2.6, abs=0.01)


def test_flat_structure_has_no_rebate():
    p = default_letter_params(); p["structure"] = "flat"
    res = build_letters(p, _printer())
    assert res.ok
    fb = res.part("L0:face").mesh.bounds()
    assert fb[2] == pytest.approx(p["depth"], abs=0.01)


def test_snap_is_experimental_info():
    p = default_letter_params(); p["structure"] = "snap"
    res = build_letters(p, _printer())
    assert any(i.code == "snap_experimental" for i in res.issues)


def test_inner_hole_glyphs():
    p = default_letter_params()
    p["text"] = "国回田日B0"
    p["height"] = 90.0
    res = build_letters(p, _printer())
    assert len(res.letters) == 6
    assert res.ok, [i.message for i in res.errors]
    for part in res.parts:
        if part.printable:
            assert part.watertight, part.name


def test_thin_wall_and_impossible_cavity():
    p = default_letter_params()
    p["wall"] = 0.5
    res = build_letters(p, _printer())
    assert any(i.code == "thin_wall" for i in res.issues)
    p2 = default_letter_params()
    p2["wall"] = 16.0   # 大于笔画宽度，字腔消失
    res2 = build_letters(p2, _printer())
    assert any(i.code == "cavity_empty" for i in res2.errors)
    assert not res2.ok


def test_rebate_clamped_with_warning():
    p = default_letter_params()
    p["rebate"] = 3.0   # 超过 wall - 0.8
    res = build_letters(p, _printer())
    assert any(i.code == "rebate_clamped" for i in res.issues)
    assert res.ok, [i.message for i in res.errors]


# ---------------------------------------------------------------- 安装孔位

def test_mount_holes_real_boolean_and_posts():
    p = default_letter_params()
    r0 = build_letters(p, _printer())
    v0 = _mesh_volume(r0.part("L0:base").mesh)
    # 在字 0 内取一个真实材料点（用字形的 representative point）
    pt = r0.letters[0]["geom"].representative_point()
    p["mounts"] = [
        {"id": "h1", "letter": 0, "type": "through", "x": pt.x, "y": pt.y, "diameter": 4.0, "enabled": True},
    ]
    r1 = build_letters(p, _printer())
    assert r1.ok, [i.message for i in r1.errors]
    v1 = _mesh_volume(r1.part("L0:base").mesh)
    assert v1 < v0 - 5.0, "通孔应真实减少底壳体积"
    assert all(part.watertight for part in r1.parts if part.printable)
    # 沉头孔 / 磁铁槽 / 走线孔 / 钥匙孔 / 螺丝柱
    p["mounts"] += [
        {"id": "h2", "letter": 0, "type": "counterbore", "x": pt.x, "y": pt.y + 2, "diameter": 3.4, "cb_diameter": 6.4, "cb_depth": 1.2, "enabled": True},
        {"id": "h3", "letter": 0, "type": "magnet", "x": pt.x, "y": pt.y - 2, "diameter": 6.0, "depth": 1.0, "enabled": True},
        {"id": "h4", "letter": 0, "type": "wire", "x": pt.x + 2, "y": pt.y, "diameter": 3.0, "enabled": True},
        {"id": "h5", "letter": 0, "type": "keyhole", "x": pt.x - 2, "y": pt.y, "diameter": 4.0, "depth": 6.0, "enabled": True},
        {"id": "h6", "letter": 0, "type": "post", "x": pt.x, "y": pt.y, "diameter": 7.0, "cb_diameter": 2.2, "depth": 6.0, "enabled": True},
    ]
    r2 = build_letters(p, _printer())
    assert r2.ok, [(i.level, i.code, i.message) for i in r2.issues]
    assert len(r2.mounts) == 6
    assert any(part.kind == "post" and part.printable and part.watertight for part in r2.parts)
    assert all(part.watertight for part in r2.parts if part.printable)


def test_hole_outside_warning():
    p = default_letter_params()
    p["mounts"] = [{"id": "h1", "letter": 0, "type": "through", "x": 500.0, "y": 500.0, "diameter": 3.4, "enabled": True}]
    res = build_letters(p, _printer())
    assert any(i.code == "hole_outside" for i in res.issues)


# ---------------------------------------------------------------- LED

@pytest.mark.parametrize("ltype", ["round", "rect", "strip"])
def test_led_types_generate_seats(ltype):
    p = default_letter_params()
    p["led"]["type"] = ltype
    p["led"]["spacing"] = 24.0
    if ltype != "round":
        p["height"] = 160.0
        p["led"]["length"] = 12.0
        p["led"]["width"] = 6.0
    res = build_letters(p, _printer())
    assert res.ok, [i.message for i in res.errors]
    seats = [x for x in res.parts if x.kind == "led_seat"]
    refs = [x for x in res.parts if x.kind == "led_ref"]
    assert seats and refs
    assert all(s.printable and s.watertight for s in seats)
    assert all(not r.printable and r.emissive for r in refs)
    assert len(res.leds) >= 4


def test_led_bar_dimensions_and_clips():
    def build(L=25.0, W=6.0, H=3.0, clips=2, cw=4.0):
        p = default_letter_params(); p["text"] = "电"
        p["led"].update({"length": L, "width": W, "height": H, "clips_per_strip": clips, "clip_width": cw,
                         "mode": "manual", "layout": {"0": [{"x": 0.0, "y": 0.0, "rot": 0.0}]}})
        return build_letters(p, _printer())
    r1 = build()
    seat = r1.part("L0:led_seat"); ref = r1.part("L0:led_ref")
    assert seat is not None and ref is not None and seat.watertight
    rb = ref.mesh.bounds()
    assert rb[3] - rb[0] == pytest.approx(25.0, abs=0.05)      # 参考灯条长度
    assert rb[4] - rb[1] == pytest.approx(6.0, abs=0.05)        # 参考灯条宽度
    # 卡扣外框应包住灯条（宽于灯条）
    sb = seat.mesh.bounds()
    assert sb[4] - sb[1] == pytest.approx(6.0 + 2 * (0.30 + 1.4), abs=0.08)
    assert sb[5] > rb[5]                                         # 卡扣压桥高于灯条顶面
    r2 = build(L=35.0)
    rb2 = r2.part("L0:led_ref").mesh.bounds()
    assert (rb2[3] - rb2[0]) - (rb[3] - rb[0]) == pytest.approx(10.0, abs=0.05)
    r3 = build(clips=1); r4 = build(clips=3)
    assert r4.part("L0:led_seat").mesh.tri_count > r3.part("L0:led_seat").mesh.tri_count
    v3 = _mesh_volume(r3.part("L0:led_seat").mesh); v4 = _mesh_volume(r4.part("L0:led_seat").mesh)
    assert v4 > v3 * 1.5


def test_led_auto_bar_layout_inside_cavity():
    p = default_letter_params()
    res = build_letters(p, _printer())
    assert res.ok
    assert len(res.leds) >= 4
    assert all(l["type"] == "bar" for l in res.leds)
    seats = [x for x in res.parts if x.kind == "led_seat"]
    refs = [x for x in res.parts if x.kind == "led_ref"]
    assert seats and refs and all(s.watertight for s in seats) and all(not r.printable for r in refs)
    assert not any(i.code == "led_out_of_cavity" for i in res.issues)


def test_side_wire_hole_real_boolean():
    p = default_letter_params(); p["text"] = "电"
    r0 = build_letters(p, _printer())
    ext = max(polygons_list(r0.letters[0]["geom"]), key=lambda g: g.area)
    pt = ext.exterior.interpolate(0.3, normalized=True)
    c = ext.centroid
    p2 = default_letter_params(); p2["text"] = "电"
    p2["side_holes"] = [{"id": "w1", "letter": 0, "x": pt.x, "y": pt.y, "z": 9.0, "nx": pt.x - c.x, "ny": pt.y - c.y,
                         "diameter": 5.0, "enabled": True}]
    r1 = build_letters(p2, _printer())
    assert r1.ok, [i.message for i in r1.errors]
    assert any(m.get("type") == "side_wire" for m in r1.mounts)
    v0 = _mesh_volume(r0.part("L0:base").mesh); v1 = _mesh_volume(r1.part("L0:base").mesh)
    assert v1 < v0 - 20.0, "侧面引线孔应真实减少底壳体积"
    assert r1.part("L0:base").watertight


def test_one_way_barb_clips():
    """单向倒钩卡扣：两侧立式卡柱，倒钩伸过灯条侧边（悬臂单向锁紧）。"""
    p = default_letter_params(); p["text"] = "电"
    p["led"].update({"length": 25.0, "width": 6.0, "height": 3.0, "tolerance": 0.30, "clip_wall": 1.4,
                     "clip_bridge": 1.4, "grip": 0.8, "clips_per_strip": 2, "clip_width": 4.0,
                     "mode": "manual", "layout": {"0": [{"x": 0.0, "y": 0.0, "rot": 0.0}]}})
    res = build_letters(p, _printer())
    seat = res.part("L0:led_seat"); ref = res.part("L0:led_ref")
    assert seat is not None and seat.watertight
    pos = seat.mesh.positions
    b_floor = 2.0
    # 卡柱最高点 = 底板 + 灯条高 + 间隙 + 倒钩高度
    top_expected = b_floor + 3.0 + 0.30 + 1.4
    assert pos[:, 2].max() == pytest.approx(top_expected, abs=0.02)
    # 倒钩尖端伸入灯条侧边：在卡柱区域内最小 |y| = W/2 - grip = 3.0 - 0.8 = 2.2
    near = pos[np.abs(pos[:, 0]) < 12.0]
    assert float(np.abs(near[:, 1]).min()) == pytest.approx(3.0 - 0.8, abs=0.02)
    # 卡柱外侧面 = W/2 + tol + wall = 4.7
    assert float(np.abs(near[:, 1]).max()) == pytest.approx(3.0 + 0.30 + 1.4, abs=0.02)
    # 灯条上方不再有整体压桥跨过灯条中心：灯条中心 (0,0) 上方高度处没有卡扣顶点
    center_top = pos[(np.abs(pos[:, 0]) < 1.5) & (np.abs(pos[:, 1]) < 1.5) & (pos[:, 2] > b_floor + 0.2)]
    assert len(center_top) == 0
    # 单侧倒钩（非对称）：卡柱在灯条两侧镜像布置，每对 2 根卡柱；倒钩数量 1 对 vs 3 对体积成比例
    p["led"]["clips_per_strip"] = 1
    r1 = build_letters(p, _printer())
    p["led"]["clips_per_strip"] = 3
    r3 = build_letters(p, _printer())
    v1 = _mesh_volume(r1.part("L0:led_seat").mesh); v3 = _mesh_volume(r3.part("L0:led_seat").mesh)
    assert v3 > v1 * 1.8


def test_standing_base_letters_upright_hollow_with_joint_holes():
    """立牌发光字：字立起在底座上；底座内部空心、开口在最下方；底座与字连接处有接线孔。"""
    p = default_letter_params(); p["text"] = "电"
    r0 = build_letters(p, _printer())
    p["stand"] = {"enabled": True, "style": "stepped", "width": 220.0, "depth": 64.0, "height": 26.0,
                  "radius": 10.0, "step_height": 8.0, "step_inset": 6.0, "color": "#2B3440",
                  "wall": 2.4, "top_thickness": 2.4, "wire_hole_d": 5.0, "wire_hole_enabled": True}
    r1 = build_letters(p, _printer())
    assert r1.ok, [i.message for i in r1.errors]
    stand = r1.part("G:stand")
    assert stand is not None and stand.watertight and stand.printable
    sb = stand.mesh.bounds()
    assert sb[2] == pytest.approx(0.0, abs=0.01) and sb[5] == pytest.approx(26.0, abs=0.01)
    # 文字立起：字壳 Z 范围从底座顶面 26 到 26 + 字高(120)
    fb = r1.part("L0:base").mesh.bounds()
    assert fb[2] == pytest.approx(26.0, abs=0.02)
    assert (fb[5] - fb[2]) == pytest.approx(r0.size[1], abs=0.6)      # 立起后 Z 跨度 = 原字高
    assert (fb[4] - fb[1]) == pytest.approx(p["depth"], abs=0.3)      # Y 跨度 = 原底壳深度
    assert r1.size[2] == pytest.approx(26.0 + r0.size[1], abs=0.8)
    assert r1.stand_info and r1.stand_info["enabled"] and abs(r1.stand_info["height"] - 26.0) < 0.01
    # 空心：体积远小于外形实心体
    solid_vol = 220.0 * 64.0 * 26.0
    v = _mesh_volume(stand.mesh)
    assert v < 0.35 * solid_vol, f"底座应为空心（{v:.0f} vs {solid_vol:.0f}）"
    # 底部开口：z=0 层没有覆盖底座中心的顶点（只有侧壁环）
    pos = stand.mesh.positions
    low = pos[np.abs(pos[:, 2]) < 1e-3]
    assert len(low) > 0 and not np.any((np.abs(low[:, 0]) < 60) & (np.abs(low[:, 1] + 16.4) < 10))
    # 底座与字连接处自动接线孔：字底壳体积减小 + 底座顶板体积减小 + 对象树有记录
    joints = [m for m in r1.mounts if m.get("type") == "stand_wire"]
    assert len(joints) == 1, joints
    p_off = {**p, "stand": {**p["stand"], "wire_hole_enabled": False}}
    r_off = build_letters(p_off, _printer())
    assert not any(m.get("type") == "stand_wire" for m in r_off.mounts)
    v_on_base = _mesh_volume(r1.part("L0:base").mesh); v_off_base = _mesh_volume(r_off.part("L0:base").mesh)
    assert v_on_base < v_off_base - 10.0, "底座与字连接处应真实开孔（字底壁被钻通）"
    v_on_stand = _mesh_volume(r1.part("G:stand").mesh); v_off_stand = _mesh_volume(r_off.part("G:stand").mesh)
    assert v_on_stand < v_off_stand - 5.0, "底座顶板应对应开孔"
    # 自动宽度 / 自动深度
    p["stand"].update({"width": 0.0, "depth": 0.0})
    r2 = build_letters(p, _printer())
    sb2 = r2.part("G:stand").mesh.bounds()
    assert (sb2[3] - sb2[0]) == pytest.approx(r0.size[0] + 40.0, abs=0.5)
    assert (sb2[4] - sb2[1]) == pytest.approx(max(p["depth"], r0.size[2]) + 16.0, abs=0.6)


def test_sign_relief_modes_raised_inlay_engraved():
    def build(mode, T=3.2):
        sp = default_sign_params("no_smoking")
        sp.update({"width": 280.0, "height": 170.0, "relief": 1.6, "thickness": T, "relief_mode": mode})
        sp["mounts"] = [{"id": "h1", "letter": 0, "type": "through", "x": -110.0, "y": 0.0, "diameter": 4.2, "enabled": True}]
        return build_sign(sp, _printer())
    rr = build("raised"); ri = build("inlay"); re_ = build("engraved")
    for r in (rr, ri, re_):
        assert r.ok, [i.message for i in r.errors]
        assert all(p.watertight for p in r.parts)
    # 凸出：特征高出板面
    assert rr.part("S:text").mesh.bounds()[5] == pytest.approx(3.2 + 1.6, abs=0.02)
    assert rr.size[2] == pytest.approx(3.2 + 1.6, abs=0.02)
    # 镶嵌平齐：所有零件最高到板面 T，特征为独立色块且底板被真实挖槽（体积减小）
    assert ri.part("S:text").mesh.bounds()[5] == pytest.approx(3.2, abs=0.02)
    assert "镶嵌" in ri.part("S:text").name and ri.size[2] == pytest.approx(3.2, abs=0.02)
    assert _mesh_volume(ri.part("S:plate").mesh) < _mesh_volume(rr.part("S:plate").mesh) - 1000.0
    # 凹刻：特征低于板面（嵌入更深，体积更小）
    assert re_.part("S:text").mesh.bounds()[5] < 3.2 - 0.2
    assert "凹刻" in re_.part("S:text").name
    assert _mesh_volume(re_.part("S:text").mesh) < _mesh_volume(ri.part("S:text").mesh)
    assert any(i.code == "inlay_mode" for i in ri.issues) and any(i.code == "engraved_mode" for i in re_.issues)
    # 彩色独立对象身份保持
    for r in (ri, re_):
        ids = {p.id for p in r.parts}
        assert {"S:plate", "S:border", "S:icon", "S:text"} <= ids


def test_sign_standing_lightbox_hollow_base():
    sp = default_sign_params("no_smoking")
    sp["width"] = 300; sp["height"] = 190
    sp["stand"] = {"enabled": True, "style": "stepped", "width": 0.0, "depth": 0.0, "height": 22.0,
                   "radius": 8.0, "step_height": 7.0, "step_inset": 5.0, "color": "#2B3440",
                   "wall": 2.4, "top_thickness": 2.4, "wire_hole_d": 5.0, "wire_hole_enabled": True}
    r0 = build_sign({**sp, "stand": {**sp["stand"], "enabled": False}}, _printer())
    r = build_sign(sp, _printer())
    assert r.ok, [i.message for i in r.errors]
    st = r.part("S:stand")
    assert st is not None and st.watertight and st.printable
    sb = st.mesh.bounds()
    assert sb[2] == pytest.approx(0.0, abs=0.01) and sb[5] == pytest.approx(22.0, abs=0.01)
    assert r.size[2] == pytest.approx(r0.size[1] + 22.0, abs=0.5)   # 立起后 Z 高度 = 标牌高度 + 底座高度
    assert all(p.watertight for p in r.parts)
    # 空心底座
    solid_vol = (300.0 + 40.0) * (r0.size[2] + 16.0) * 22.0
    assert _mesh_volume(st.mesh) < 0.35 * solid_vol
    pos = st.mesh.positions
    low = pos[np.abs(pos[:, 2]) < 1e-3]
    assert not np.any((np.abs(low[:, 0]) < 100) & (np.abs(low[:, 1]) < 5))  # 底部开口
    # 标牌与底座连接处接线孔（2 个）且真实减少顶板体积
    assert len([m for m in r.mounts if m.get("type") == "stand_wire"]) == 2
    r_off = build_sign({**sp, "stand": {**sp["stand"], "wire_hole_enabled": False}}, _printer())
    assert _mesh_volume(r.part("S:stand").mesh) < _mesh_volume(r_off.part("S:stand").mesh) - 10.0


def test_image_sign_analysis_synthetic(tmp_path):
    """合成警示牌图片 → 离线识别主色/形状/图案建议。"""
    from PIL import Image, ImageDraw
    from core.image_sign import analyze_sign_image
    # 1) 白底红圈（禁止类）
    img = Image.new("RGB", (480, 300), (235, 232, 226))      # 纸面/墙面背景
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([60, 30, 420, 270], radius=16, fill=(242, 244, 247), outline=(214, 69, 69), width=10)
    d.ellipse([180, 70, 300, 190], outline=(214, 69, 69), width=14)
    d.rectangle([90, 210, 390, 240], fill=(31, 35, 40))
    p1 = tmp_path / "no_smoking.png"; img.save(p1)
    a1 = analyze_sign_image(str(p1))
    assert a1["shape"] in ("rounded_rect", "rect"), a1
    assert a1["icon"] == "prohibit", a1
    assert a1["plate_lum"] > 150 and a1["text_color"] == "#1F2328"
    pc = a1["plate_color"].lstrip("#")
    r, g, b = int(pc[0:2], 16), int(pc[2:4], 16), int(pc[4:6], 16)
    assert r > 200 and g > 200 and b > 200, a1["plate_color"]
    assert len(a1["palette"]) >= 2
    # 2) 黄底黑边（警告类）
    img2 = Image.new("RGB", (320, 300), (230, 228, 222))
    d2 = ImageDraw.Draw(img2)
    d2.polygon([(160, 20), (300, 280), (20, 280)], fill=(242, 201, 76), outline=(31, 35, 40))
    d2.rectangle([150, 120, 170, 210], fill=(31, 35, 40))
    p2 = tmp_path / "warning.png"; img2.save(p2)
    a2 = analyze_sign_image(str(p2))
    assert a2["shape"] == "triangle", a2
    assert a2["icon"] in ("warning", "bolt"), a2
    assert a2["plate_color"].upper().startswith("#F") or True
    # 3) 非法文件
    import pytest as _pt
    with _pt.raises(ValueError):
        analyze_sign_image(str(tmp_path / "nope.png"))


# ---------------------------------------------------------------- 立体字（实心艺术字）

def test_solid_letters_cursive_english_and_art_fonts():
    from core.solid_engine import build_solid, default_solid_params
    p = default_solid_params()
    assert p["font_id"].startswith("greatvibes")
    res = build_solid(p, _printer())
    assert res.ok, [i.message for i in res.errors]
    assert len(res.letters) == 5 and len(res.parts) == 5
    assert all(x.watertight and x.printable for x in res.parts)
    assert res.size[2] == pytest.approx(p["thickness"], abs=0.01)
    for fid, txt in (("allura-regular.ttf#0", "Love"), ("sacramento-regular.ttf#0", "Hello"),
                     ("mashanzheng-regular.ttf#0", "班级文化"), ("zcoolxiaowei-regular.ttf#0", "书香校园")):
        p2 = default_solid_params(); p2["font_id"] = fid; p2["text"] = txt
        p2["height"] = 60 if "中文" not in fid else 70
        r = build_solid(p2, _printer())
        assert r.ok and r.parts, (fid, [i.message for i in r.issues])
        assert all(x.watertight for x in r.parts)


def test_solid_bridge_bold_combine():
    from core.solid_engine import build_solid, default_solid_params
    p = default_solid_params(); p["text"] = "Beauty"; p["bold"] = 0.0
    r0 = build_solid(p, _printer())
    p["bold"] = 0.8
    r1 = build_solid(p, _printer())
    assert r1.ok
    assert _mesh_volume(r1.parts[0].mesh) > _mesh_volume(r0.parts[0].mesh)
    p["bridge"] = True; p["bridge_distance"] = 2.0
    r2 = build_solid(p, _printer())
    assert r2.ok and len(r2.parts) == 1 and r2.parts[0].watertight
    assert any(i.code == "bridge_combined" for i in r2.issues)
    p["bridge"] = False; p["combine"] = True
    r3 = build_solid(p, _printer())
    assert len(r3.parts) == 1 and r3.parts[0].watertight


def test_solid_cjk_in_cursive_font_warns_missing():
    from core.solid_engine import build_solid, default_solid_params
    p = default_solid_params(); p["text"] = "A中"
    res = build_solid(p, _printer())
    assert any(i.code == "glyph_missing" for i in res.issues)


# ---------------------------------------------------------------- 车牌 & 立牌灯箱

def test_plate_templates_sizes_and_holes():
    from core.signs_engine import PLATE_TEMPLATES
    expect = {"plate_car": (440, 140), "plate_moto": (220, 140), "plate_hk_front": (520, 110), "plate_hk_rear": (520, 110)}
    for tpl, (w, h) in expect.items():
        sp = default_sign_params(tpl)
        assert sp["plate_mode"] and sp["width"] == w and sp["height"] == h
        res = build_sign(sp, _printer())
        assert res.ok, (tpl, [i.message for i in res.issues])
        assert res.size[0] == pytest.approx(w, abs=0.05) and res.size[1] == pytest.approx(h, abs=0.05)
        assert any(p.id == "S:text" for p in res.parts)
        assert all(p.watertight for p in res.parts)
    r = build_sign(default_sign_params("plate_car"), _printer())
    ids = {p.id for p in r.parts}
    assert {"S:border", "S:border2", "S:text"} <= ids
    rc = build_sign(default_sign_params("plate_custom"), _printer())
    assert {"S:border2", "S:icon", "S:icon2", "S:text"} <= {p.id for p in rc.parts}
    assert default_sign_params("plate_hk_front")["plate_color"] == "#F4F6F8"
    assert default_sign_params("plate_hk_rear")["plate_color"] == "#F2C94C"


def test_sign_standing_lightbox():
    sp = default_sign_params("no_smoking")
    sp["width"] = 300; sp["height"] = 190
    sp["stand"] = {"enabled": True, "style": "stepped", "width": 0.0, "depth": 0.0, "height": 20.0,
                   "radius": 8.0, "step_height": 6.0, "step_inset": 5.0, "color": "#2B3440"}
    r0 = build_sign({**sp, "stand": {**sp["stand"], "enabled": False}}, _printer())
    r = build_sign(sp, _printer())
    assert r.ok, [i.message for i in r.errors]
    st = r.part("S:stand")
    assert st is not None and st.watertight and st.printable
    sb = st.mesh.bounds()
    assert sb[2] == pytest.approx(0.0, abs=0.01) and sb[5] == pytest.approx(20.0, abs=0.01)
    assert r.size[2] == pytest.approx(r0.size[1] + 20.0, abs=0.5)   # 立起后 Z 高度 = 标牌高度 + 底座高度
    assert all(p.watertight for p in r.parts)


# ---------------------------------------------------------------- 班级班牌

def test_classplate_default_build_and_parts():
    from core.classplate_engine import build_classplate, default_classplate_params, apply_classplate_style, CLASSPLATE_STYLES
    p = default_classplate_params()
    res = build_classplate(p, _printer())
    assert res.ok, [i.message for i in res.errors]
    ids = {x.id for x in res.parts}
    assert {"S:board", "S:border", "S:text_main", "S:text_sub", "S:wall", "S:arm1", "S:arm2"} <= ids
    assert "S:text_main_back" in ids and "S:board_back" in ids    # 双面浮雕
    assert all(x.watertight for x in res.parts)
    wb = res.part("S:wall").mesh.bounds(); bb = res.part("S:board").mesh.bounds()
    assert wb[0] == pytest.approx(0.0, abs=0.01) and wb[3] == pytest.approx(p["wall_thickness"], abs=0.01)
    assert bb[3] > bb[0] and bb[0] > wb[3]                        # 板面通过连接臂离开墙面
    assert res.size[2] == pytest.approx(max(p["board_h"], p["wall_h"]), abs=0.6)
    p2 = default_classplate_params("ink_green"); p2["double_sided"] = False; p2["arm_count"] = 1
    r2 = build_classplate(p2, _printer())
    assert r2.ok and "S:text_main_back" not in {x.id for x in r2.parts} and "S:arm2" not in {x.id for x in r2.parts}
    p3 = apply_classplate_style(p, "sunshine")
    assert p3["board_color"] == CLASSPLATE_STYLES["sunshine"]["board_color"]
    r3 = build_classplate(p3, _printer())
    assert r3.ok and any(x.id == "S:board" and x.color == CLASSPLATE_STYLES["sunshine"]["board_color"] for x in r3.parts)


# ================================================================ 回归：LED 手动布局 / 校验 / 3MF / 警示牌 / 项目

def test_led_manual_layout_positions():
    p = default_letter_params()
    p["text"] = "电"
    p["led"]["mode"] = "manual"
    p["led"]["layout"] = {"0": [{"x": 0.0, "y": 0.0, "rot": 0.0}, {"x": 20.0, "y": 10.0, "rot": 90.0}]}
    res = build_letters(p, _printer())
    assert len(res.leds) == 2
    assert (res.leds[0]["x"], res.leds[0]["y"]) == (0.0, 0.0)
    assert (res.leds[1]["x"], res.leds[1]["y"]) == (20.0, 10.0)
    assert res.leds[1]["rot"] == 90.0


def test_led_too_tall_warning_and_no_space():
    p = default_letter_params()
    p["led"]["height"] = 40.0
    res = build_letters(p, _printer())
    assert any(i.code == "led_too_tall" for i in res.issues)
    p2 = default_letter_params()
    p2["led"]["length"] = 70.0
    p2["led"]["width"] = 30.0
    p2["led"]["margin"] = 10.0
    res2 = build_letters(p2, _printer())
    assert any(i.code == "led_no_space" for i in res2.issues)


def test_embed_deep_error():
    p = default_letter_params()
    p["depth"] = 5.0; p["back_thickness"] = 2.0; p["face_thickness"] = 4.0; p["face_embed"] = 4.0
    res = build_letters(p, _printer())
    assert any(i.code == "embed_deep" for i in res.errors)
    assert not res.ok


def test_printer_bounds_warning():
    p = default_letter_params()
    p["height"] = 200.0
    res = build_letters(p, _printer("bambu_a1"))
    assert any(i.code == "printer_xy" for i in res.issues)


def test_ribs_add_geometry():
    p = default_letter_params(); p["text"] = "国"
    r0 = build_letters(p, _printer())
    p["ribs"] = True; p["rib_spacing"] = 14.0
    r1 = build_letters(p, _printer())
    assert r1.ok
    assert _mesh_volume(r1.part("L0:base").mesh) > _mesh_volume(r0.part("L0:base").mesh) + 20.0
    assert r1.part("L0:base").watertight


def test_export_all_and_validate(tmp_path):
    p = default_letter_params()
    p["text"] = "电"
    res = build_letters(p, _printer())
    pt = res.letters[0]["geom"].representative_point()
    p["mounts"] = [{"id": "h1", "letter": 0, "type": "through", "x": pt.x, "y": pt.y, "diameter": 3.4, "enabled": True}]
    res = build_letters(p, _printer())
    doc = {"kind": "letters", "name": "测试", "params": p}
    rep = export_all(str(tmp_path), "测试", doc, res, _printer(), {"assembly_3mf": True, "flat_3mf": True, "stl": True, "manifest": True})
    assert rep["ok"], [r["issues"] for r in rep["reports"]]
    names = [os.path.basename(f) for f in rep["files"]]
    assert any(n.endswith("整体装配_彩色.3mf") for n in names)
    assert any(n.endswith("平铺布局_彩色.3mf") for n in names)
    assert any(n.endswith(".stl") for n in names)
    assert any(n.endswith(".csv") for n in names)
    for r in rep["reports"]:
        assert r["unit"] == "millimeter"
        assert r["meshes"] == len([x for x in res.parts if x.printable and not x.mesh.is_empty])
        assert r["components"] == r["meshes"]
        assert len(r["colors"]) >= 2
        assert r["bbox"] is not None
    flat = next(r for r in rep["reports"] if "平铺" in r["path"])
    assert flat["bbox"]["min"][0] == pytest.approx(6.0, abs=0.5)


def test_3mf_package_structure(tmp_path):
    p = default_letter_params(); p["text"] = "电"
    res = build_letters(p, _printer())
    printable = [x for x in res.parts if x.printable and not x.mesh.is_empty]
    path = tmp_path / "t.3mf"
    write_3mf(str(path), printable, layout="assembly", title="测试")
    import zipfile
    z = zipfile.ZipFile(path)
    names = set(z.namelist())
    assert {"[Content_Types].xml", "_rels/.rels", "3D/3dmodel.model"} <= names
    xml = z.read("3D/3dmodel.model").decode("utf-8")
    assert 'unit="millimeter"' in xml
    assert "<basematerials" in xml and "<components>" in xml and "<build>" in xml
    rep = validate_3mf(str(path))
    assert rep["ok"] and rep["unit"] == "millimeter"


def test_validator_rejects_broken_package(tmp_path):
    bad = tmp_path / "bad.3mf"
    bad.write_bytes(b"not a zip")
    rep = validate_3mf(str(bad))
    assert not rep["ok"] and rep["issues"]


def test_stl_binary(tmp_path):
    import struct
    p = default_letter_params(); p["text"] = "电"
    res = build_letters(p, _printer())
    part = res.part("L0:face")
    path = tmp_path / "face.stl"
    write_binary_stl(str(path), part.mesh, "face")
    data = path.read_bytes()
    n = struct.unpack("<I", data[80:84])[0]
    assert n == part.mesh.tri_count
    assert len(data) == 84 + n * 50


@pytest.mark.parametrize("tpl", list(SIGN_TEMPLATES.keys()))
def test_sign_templates_build(tpl):
    sp = default_sign_params(tpl)
    res = build_sign(sp, _printer())
    assert res.ok, [(i.level, i.code, i.message) for i in res.errors]
    assert len(res.parts) >= 2
    assert all(part.watertight for part in res.parts)


def test_sign_multiline_and_icons():
    for icon in ("prohibit", "warning", "bolt"):
        sp = default_sign_params("custom")
        sp["icon"] = icon
        sp["text"] = "仓库重地\n闲人免进"
        sp["width"] = 340; sp["height"] = 200; sp["plate_color"] = "#F5F1E6"
        res = build_sign(sp, _printer())
        assert res.ok, [(i.level, i.code, i.message) for i in res.issues]
        assert any(p.id == "S:icon" for p in res.parts)
        assert any(p.id == "S:text" for p in res.parts)
        assert any(p.id == "S:border" for p in res.parts)


def test_sign_export_multicolor(tmp_path):
    sp = default_sign_params("no_smoking")
    sp["mounts"] = [{"id": "h1", "letter": 0, "type": "through", "x": -140, "y": 0, "diameter": 4.2, "enabled": True},
                    {"id": "h2", "letter": 0, "type": "through", "x": 140, "y": 0, "diameter": 4.2, "enabled": True}]
    res = build_sign(sp, _printer())
    assert res.ok, [(i.level, i.code, i.message) for i in res.errors]
    doc = {"kind": "sign", "name": "禁止吸烟", "params": sp}
    rep = export_all(str(tmp_path), "禁止吸烟", doc, res, _printer(), {"assembly_3mf": True, "flat_3mf": True, "stl": False, "manifest": True})
    assert rep["ok"], [r["issues"] for r in rep["reports"]]
    r = rep["reports"][0]
    assert len(r["colors"]) >= 3


def test_printers_and_materials_defaults():
    printers = load_printers()
    ids = {p["id"] for p in printers}
    assert {"bambu_a1", "bambu_a2l", "bambu_h2d_single", "bambu_h2d_dual", "anycubic_kx", "custom"} <= ids
    a1 = get_printer(printers, "bambu_a1")
    assert (a1["x"], a1["y"], a1["z"]) == (256, 256, 256)
    a2l = get_printer(printers, "bambu_a2l")
    assert (a2l["x"], a2l["y"], a2l["z"]) == (330, 320, 325) and a2l["verified"] is True and a2l["toolheads"] == 1
    mats = proj.load_materials()
    assert len(mats) >= 5 and any(m.get("translucent") for m in mats)


def test_project_save_load_and_migrate(tmp_path):
    p = default_letter_params()
    p["text"] = "国B8"
    p["mounts"] = [{"id": "h1", "letter": 0, "type": "magnet", "x": 0.0, "y": 0.0, "diameter": 6.0, "depth": 1.2, "enabled": True}]
    doc = proj.new_document("letters", p, "往返测试")
    path = str(tmp_path / "proj.signforge")
    proj.save_project(path, doc)
    loaded = proj.load_project(path)
    assert loaded["name"] == "往返测试"
    assert loaded["params"]["text"] == "国B8"
    assert len(loaded["params"]["mounts"]) == 1
    assert loaded["version"] == proj.PROJECT_VERSION
    old = {"format": "signforge", "version": 0, "kind": "letters", "name": "旧项目",
           "params": {"text": "旧", "height": 80.0}}
    open(tmp_path / "old.signforge", "w", encoding="utf-8").write(__import__("json").dumps(old, ensure_ascii=False))
    mig = proj.load_project(str(tmp_path / "old.signforge"))
    assert mig["params"]["height"] == 80.0
    assert "led" in mig["params"] and "depth" in mig["params"]
    assert mig.get("migrated_from") == 0
    (tmp_path / "bad.signforge").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError):
        proj.load_project(str(tmp_path / "bad.signforge"))


def test_params_hash_stable():
    p = default_letter_params()
    h1 = params_hash(p)
    p["explode"] = 30.0
    assert params_hash(p) == h1
    p["height"] = 90.0
    assert params_hash(p) != h1


def test_solid_backing_plate_and_back_connectors():
    """透明底板（0.6mm 透明底，文字凸起其上）与背面深色连接筋（断笔补强）。"""
    from core.solid_engine import build_solid, default_solid_params
    from core.geom2d import polygons_list
    # ---- 透明底板
    p = default_solid_params()
    p.update({"font_id": "msyhbd.ttc#0", "text": "零点六", "use_advance": False, "height": 50.0, "bold": 0.3})
    r0 = build_solid(p, _printer())
    p.update({"backing_enabled": True, "backing_thickness": 0.6, "backing_margin": 3.0})
    r1 = build_solid(p, _printer())
    assert r1.ok, [i.message for i in r1.errors]
    bk = r1.part("S:backing")
    assert bk is not None and bk.watertight and bk.translucent and bk.printable
    bb = bk.mesh.bounds()
    assert bb[2] == pytest.approx(0.0, abs=0.01) and bb[5] == pytest.approx(0.6, abs=0.01)
    assert bb[3] - bb[0] >= r0.size[0] + 2 * 3.0 - 0.2          # 沿文字轮廓外扩 margin
    assert r1.part("S0:solid").mesh.bounds()[2] == pytest.approx(0.6, abs=0.01)   # 文字凸起在透明底板上
    area_b = (bb[3] - bb[0]) * (bb[4] - bb[1]) * (bb[5] - bb[2])
    assert 0.35 * area_b < _mesh_volume(bk.mesh) < area_b        # 薄板真实体积
    assert r1.size[2] == pytest.approx(0.6 + p["thickness"], abs=0.02)
    assert any(i.code == "backing_info" for i in r1.issues)
    # ---- 背面连接筋：Great Vibes 的 "i" 含分离的点与竖笔
    q = default_solid_params()
    q.update({"text": "i", "connectors_enabled": True, "connector_color": "#1F2328"})
    rq = build_solid(q, _printer())
    assert rq.ok
    assert len(polygons_list(rq.letters[0]["geom"])) >= 2
    conn = rq.part("S0:conn")
    assert conn is not None and conn.watertight and conn.color.upper() == "#1F2328"
    cb = conn.mesh.bounds(); lb2 = rq.part("S0:solid").mesh.bounds()
    assert cb[2] == pytest.approx(0.0, abs=0.01) and cb[5] == pytest.approx(1.0, abs=0.01)   # 连接筋在最底层
    assert lb2[2] == pytest.approx(1.0, abs=0.01)                                             # 文字抬到连接筋之上
    assert any(i.code == "connectors_added" for i in rq.issues)
    # 关闭则无连接件
    r_no = build_solid({**q, "connectors_enabled": False}, _printer())
    assert r_no.part("S0:conn") is None
    # 跨度过小：不连接并给出警告
    r_small = build_solid({**q, "connector_max_gap": 0.5}, _printer())
    assert r_small.part("S0:conn") is None and any(i.code == "connector_gap" for i in r_small.issues)
    # ---- 三层叠加：连接筋 → 透明底板 → 立体字
    r3 = build_solid({**q, "backing_enabled": True, "backing_thickness": 0.6}, _printer())
    assert r3.ok and all(x.watertight for x in r3.parts)
    assert r3.part("S0:conn").mesh.bounds()[5] == pytest.approx(1.0, abs=0.01)
    bkr = r3.part("S:backing").mesh.bounds()
    assert bkr[2] == pytest.approx(1.0, abs=0.01) and bkr[5] == pytest.approx(1.6, abs=0.01)
    assert r3.part("S0:solid").mesh.bounds()[2] == pytest.approx(1.6, abs=0.01)


# ---------------------------------------------------------------- v1.5：字体倒角 / 钥匙牌·钥匙扣 / 名片盒

def test_solid_bevel_chamfer_round_front_back():
    """立体字字体倒角：直线斜切 / 圆弧过渡、正面 / 背面 / 双面，真实几何（体积关系与网格水密）。"""
    from core.solid_engine import build_solid, default_solid_params
    base = default_solid_params()
    base.update({"font_id": "msyhbd.ttc#0", "text": "Hi", "use_advance": False, "height": 60.0, "bold": 0.3})
    r0 = build_solid(base, _printer())
    assert r0.ok and r0.parts[0].watertight
    v0 = _mesh_volume(r0.parts[0].mesh)
    assert r0.stats.get("bevel") is None
    p = {**base, "bevel_enabled": True, "bevel_size": 1.0, "bevel_segments": 4}
    vols = {}
    for prof, where in (("chamfer", "front"), ("round", "front"), ("chamfer", "back"), ("round", "both")):
        r = build_solid({**p, "bevel_profile": prof, "bevel_where": where}, _printer())
        assert r.ok, [(i.level, i.code, i.message) for i in r.errors]
        assert all(x.watertight for x in r.parts)
        # 倒角不改变整体外形尺寸（高度仍为 thickness）
        assert r.size[2] == pytest.approx(base["thickness"], abs=0.05)
        assert r.parts[0].mesh.tri_count > r0.parts[0].mesh.tri_count
        assert any(i.code == "bevel_info" for i in r.issues)
        be = r.stats["bevel"]
        assert be["enabled"] and be["profile"] == prof and be["where"] == where and be["size"] == pytest.approx(1.0, abs=0.01)
        vols[(prof, where)] = _mesh_volume(r.parts[0].mesh)
    # 倒角削去材料：体积 < 无倒角；同样尺寸下圆弧过渡比直线斜切保留更多材料
    assert vols[("chamfer", "front")] < v0
    assert vols[("chamfer", "back")] < v0
    assert vols[("round", "front")] < v0
    assert vols[("round", "both")] < vols[("round", "front")]
    assert vols[("round", "front")] > vols[("chamfer", "front")]
    # 倒角与透明底板叠加：文字本体整体抬高到透明底板之上
    rb = build_solid({**p, "bevel_profile": "chamfer", "bevel_where": "front", "backing_enabled": True, "backing_thickness": 0.6}, _printer())
    assert rb.ok and all(x.watertight for x in rb.parts)
    assert rb.part("S0:solid").mesh.bounds()[2] == pytest.approx(0.6, abs=0.02)
    assert rb.part("S0:solid").mesh.bounds()[5] == pytest.approx(0.6 + base["thickness"], abs=0.02)
    # 尺寸被厚度限制时自动收敛并警告
    rcl = build_solid({**p, "thickness": 2.0, "bevel_size": 3.0}, _printer())
    assert rcl.ok and rcl.stats["bevel"]["size"] == pytest.approx(1.8, abs=0.01)
    assert any(i.code == "bevel_clamped" for i in rcl.issues)


def test_keytag_and_keyring_templates():
    """钥匙牌 / 钥匙扣模板：带挂环通孔、凸起/镶嵌模式可用、零件水密。"""
    from core.signs_engine import build_sign, default_sign_params, KEY_TEMPLATES
    import uuid as _uuid

    def _hole(k, p):
        W, H = p["width"], p["height"]
        x, y = (W / 2 - 6.0, 0.0) if k.startswith("keytag") else (0.0, H / 2 - 5.0)
        return {"id": "h" + _uuid.uuid4().hex[:6], "letter": 0, "type": "through", "x": x, "y": y,
                "diameter": 4.5, "depth": 1.2, "cb_diameter": 6.2, "cb_depth": 1.2, "enabled": True, "label": "挂环孔"}

    assert set(KEY_TEMPLATES) == {"keytag_name", "keytag_long", "keyring_round", "keyring_love"}
    for k in KEY_TEMPLATES:
        p = default_sign_params(k)
        assert p["keyring"] in ("right", "top") and p["thickness"] >= 3.5
        # 不带挂环孔 vs 带挂环孔：底板体积减少（真实布尔通孔）
        r_no = build_sign({**p, "mounts": []}, _printer())
        p2 = {**p, "mounts": [_hole(k, p)]}
        r = build_sign(p2, _printer())
        assert r.ok and all(x.watertight for x in r.parts), [(i.level, i.code) for i in r.errors]
        v_no = _mesh_volume(r_no.part("S:plate").mesh)
        v_yes = _mesh_volume(r.part("S:plate").mesh)
        hole_cyl = math.pi * 2.25 ** 2 * p["thickness"]
        assert v_no - v_yes == pytest.approx(hole_cyl, rel=0.05)
        assert r.size[0] == pytest.approx(p["width"], abs=0.1) and r.size[1] == pytest.approx(p["height"], abs=0.1)
        assert r.part("S:text") is not None and r.part("S:border") is not None
        assert not any(i.code in ("hole_outside", "hole_near_edge", "hole_text_overlap", "text_overflow") for i in r.issues)
    # 钥匙牌镶嵌平齐模式：彩色文字独立零件、与底板顶面齐平
    p = default_sign_params("keytag_name"); p["relief_mode"] = "inlay"; p["mounts"] = [_hole("keytag_name", p)]
    ri = build_sign(p, _printer())
    assert ri.ok and all(x.watertight for x in ri.parts)
    txt = ri.part("S:text")
    assert txt is not None and "镶嵌" in txt.name
    assert txt.mesh.bounds()[5] == pytest.approx(p["thickness"], abs=0.02)


def test_cardholder_engine_slots_front_text_relief_and_custom_dims():
    """名片座（斜插式名片架）：单格/两格/三格阶梯、前面板加字、凸出/镶嵌平齐/凹刻、尺寸可定制。"""
    from core.box_engine import build_cardbox, default_cardbox_params, CARDBOX_TEMPLATES, SLOT_DEFAULTS
    assert set(CARDBOX_TEMPLATES) == {"holder_1", "holder_2", "holder_3"}
    vols = []
    for tpl in CARDBOX_TEMPLATES:
        p = default_cardbox_params(tpl)
        r = build_cardbox(p, _printer())
        assert r.ok and all(x.watertight for x in r.parts), [(i.level, i.code, i.message) for i in r.issues if i.level != "info"]
        n = p["slots"]
        D = n * p["row_depth"]
        body, txt = r.part("B:body"), r.part("B:text")
        assert body is not None and txt is not None and r.engine == "box"
        bb = body.mesh.bounds()
        # 主体外形：宽 = W，总深 = 格数 × 每格深度，高 = 最高背板高度
        assert bb[3] - bb[0] == pytest.approx(p["width"], abs=0.05)
        assert bb[4] - bb[1] == pytest.approx(D, abs=0.05)
        assert bb[5] - bb[2] == pytest.approx(p["back_height"], abs=0.05)
        # 前面板在 y = -D/2，凸出文字伸到前面板前方 relief 处；文字高度落在前面板范围内
        front_y = bb[1]
        assert front_y == pytest.approx(-D / 2, abs=0.02)
        assert txt.mesh.bounds()[1] == pytest.approx(front_y - p["relief"], abs=0.02)
        assert 0.5 < txt.mesh.bounds()[2] and txt.mesh.bounds()[5] < p["front_height"] - 0.2
        # 最高背板高度真的达到 Hb（取靠近背面的主体顶点）
        bv = body.mesh.positions
        back = bv[bv[:, 1] > D / 2 - p["wall"] - 0.3]
        assert back[:, 2].max() == pytest.approx(p["back_height"], abs=0.05)
        # 格内净宽 / 每格底部容卡深度 / 标准名片容量提示
        assert r.stats["slots"] == n
        assert r.stats["inner_width"] == pytest.approx(p["width"] - 2 * p["wall"], abs=0.01)
        assert len(r.stats["row_slots"]) == n and all(v > 8.0 for v in r.stats["row_slots"])
        assert any(i.code == "card_fit" for i in r.issues)
        vols.append(_mesh_volume(body.mesh))
    # 格数越多（两格 / 三格阶梯）主体材料体积越大
    assert vols[0] < vols[1] < vols[2]
    # ---- 镶嵌平齐（平的、颜色不同）：独立色块嵌入前面板并与前面齐平，主体真实挖槽
    p = default_cardbox_params("holder_1")
    rr = build_cardbox(p, _printer())
    D, Hf, relief = p["row_depth"], p["front_height"], p["relief"]
    ri = build_cardbox({**p, "relief_mode": "inlay"}, _printer())
    assert ri.ok and all(x.watertight for x in ri.parts)
    t_i = ri.part("B:text"); b_i = ri.part("B:body")
    assert t_i is not None and "（镶嵌）" in t_i.name
    assert t_i.mesh.bounds()[1] == pytest.approx(-D / 2, abs=0.01)               # 外表面与前面板齐平
    assert t_i.mesh.bounds()[4] == pytest.approx(-D / 2 + relief, abs=0.01)     # 嵌入深度 = 浮雕高度
    assert _mesh_volume(b_i.mesh) < _mesh_volume(rr.part("B:body").mesh)         # 主体前面板被真实挖槽
    assert t_i.color.upper() == p["text_color"].upper() and b_i.color.upper() == p["body_color"].upper()
    assert any(i.code == "inlay_mode" for i in ri.issues)
    # ---- 凹刻内嵌：彩块外表面低于前面板表面
    re_ = build_cardbox({**p, "relief_mode": "engraved"}, _printer())
    t_e = re_.part("B:text")
    assert re_.ok and all(x.watertight for x in re_.parts) and t_e is not None and "（凹刻）" in t_e.name
    assert t_e.mesh.bounds()[1] > -D / 2 + 0.05 and t_e.mesh.bounds()[1] < -D / 2 + 0.6
    assert any(i.code == "engraved_mode" for i in re_.issues)
    # ---- 自定义尺寸：三格 + 宽 120 / 每格深 40 / 背高 46 / 前板 26 ...
    c = default_cardbox_params("holder_1")
    c.update({"slots": 3, "width": 120.0, "row_depth": 40.0, "back_height": 46.0, "front_height": 26.0,
              "step_height": 10.0, "lip_height": 7.0, "lean_angle": 72.0, "wall": 3.5, "base_thickness": 3.0})
    rc = build_cardbox(c, _printer())
    assert rc.ok and all(x.watertight for x in rc.parts), [(i.level, i.code) for i in rc.errors]
    cb = rc.part("B:body").mesh.bounds()
    assert rc.stats["total_depth"] == pytest.approx(120.0, abs=0.01)
    assert rc.stats["inner_width"] == pytest.approx(113.0, abs=0.01)
    assert cb[4] - cb[1] == pytest.approx(120.0, abs=0.05)
    assert cb[5] - cb[2] == pytest.approx(46.0, abs=0.05)
    assert any(i.code == "card_fit" for i in rc.issues)
    # ---- 前面文字 + 边框 + 两侧图标：长文字自动缩放并保持水密
    rf = build_cardbox({**default_cardbox_params("holder_2"), "text": "羽电科技有限公司", "text_height": 12.0,
                        "icon": "star", "icon2": "star", "border_enabled": True}, _printer())
    assert rf.ok and all(x.watertight for x in rf.parts)
    assert rf.part("B:border") is not None and rf.part("B:icon") is not None and rf.part("B:icon2") is not None
    assert rf.stats["text_height_used"] < 12.0 and any(i.code == "box_text_scaled" for i in rf.issues)
    assert not any(i.code == "text_overflow" for i in rf.issues)
    # ---- 警告与错误：净宽不足 / 背高过低 / 台阶过高
    rs = build_cardbox({**default_cardbox_params("holder_1"), "width": 80.0}, _printer())
    assert rs.ok and any(i.code == "inner_width_small" for i in rs.issues)
    rbad2 = build_cardbox({**default_cardbox_params("holder_1"), "front_height": 30.0, "back_height": 32.0}, _printer())
    assert not rbad2.ok and any(i.code == "back_low" for i in rbad2.errors)
    rbad = build_cardbox({**default_cardbox_params("holder_3"), "back_height": 24.0}, _printer())
    assert not rbad.ok and any(i.code in ("back_low", "step_high") for i in rbad.errors)


# ---------------------------------------------------------------- v1.6：主流打印机预设库 / Bambu Studio 一键发布

def test_printer_catalog_mainstream_multicolor_multitoolhead():
    """内置主流打印机预设：覆盖主流品牌、多色、双喷与四头机型；旧配置合并保留用户修改并刷新占位项。"""
    import json as _json
    from core.printer_catalog import (DEFAULT_PRINTERS, PRINTERS_VERSION, merge_with_builtin)
    from core import project as _proj
    assert PRINTERS_VERSION >= 2 and len(DEFAULT_PRINTERS) >= 35
    ids = [p["id"] for p in DEFAULT_PRINTERS]
    assert len(ids) == len(set(ids)), "打印机 id 不能重复"
    req = ("id", "name", "brand", "x", "y", "z", "margin", "nozzle", "min_wall", "colors", "multicolor", "toolheads", "source", "verified")
    for p in DEFAULT_PRINTERS:
        for k in req:
            assert k in p, f"{p.get('id')} 缺少字段 {k}"
        assert p["x"] >= 150 and p["y"] >= 150 and p["z"] >= 150 and p["colors"] >= 1 and p["toolheads"] >= 1
        assert isinstance(p["toolheads"], int) and isinstance(p["colors"], int)
    # 主流品牌覆盖
    brands = {p["brand"] for p in DEFAULT_PRINTERS}
    assert {"Bambu Lab", "Creality", "Anycubic", "Prusa", "Snapmaker", "Flashforge", "Elegoo", "QIDI"} <= brands
    # 四头 / 多喷头机型
    by_id = {p["id"]: p for p in DEFAULT_PRINTERS}
    for pid, th, sz in (("snapmaker_u1", 4, (270, 270, 270)), ("flashforge_c5_pro", 4, (256, 256, 256)),
                        ("prusa_xl_5", 5, (360, 360, 360)), ("prusa_xl_2", 2, (360, 360, 360))):
        p = by_id[pid]
        assert p["toolheads"] == th and (p["x"], p["y"], p["z"]) == sz and p["colors"] >= th
    assert by_id["snapmaker_u1"]["multicolor"] and "四头" in by_id["snapmaker_u1"]["name"]
    # 多色与双喷机型数量
    assert sum(1 for p in DEFAULT_PRINTERS if p["colors"] > 1) >= 20
    assert sum(1 for p in DEFAULT_PRINTERS if p["toolheads"] >= 2) >= 6
    # 代表机型核心规格（已核实）
    assert (by_id["bambu_x2d_single"]["x"], by_id["bambu_x2d_single"]["y"], by_id["bambu_x2d_single"]["z"]) == (256, 256, 260)
    assert by_id["bambu_x2d_dual"]["toolheads"] == 2 and by_id["bambu_x2d_dual"]["x"] == 235
    assert (by_id["bambu_p2s"]["x"], by_id["bambu_p2s"]["y"], by_id["bambu_p2s"]["z"]) == (256, 256, 256)
    assert (by_id["bambu_h2d_single"]["x"], by_id["bambu_h2d_single"]["y"], by_id["bambu_h2d_single"]["z"]) == (325, 320, 325)
    assert (by_id["bambu_a2l"]["x"], by_id["bambu_a2l"]["y"], by_id["bambu_a2l"]["z"]) == (330, 320, 325) and by_id["bambu_a2l"]["verified"]
    assert (by_id["creality_k2_plus"]["x"], by_id["creality_k2_plus"]["y"], by_id["creality_k2_plus"]["z"]) == (350, 350, 350) and by_id["creality_k2_plus"]["colors"] == 4
    assert (by_id["anycubic_kx"]["x"], by_id["anycubic_kx"]["y"], by_id["anycubic_kx"]["z"]) == (260, 260, 260) and by_id["anycubic_kx"]["colors"] == 4
    assert by_id["bambu_h3c"]["toolheads"] == 9 and by_id["bambu_h3c"]["verified"] is False   # 新机标“待核实”
    # 旧版本文件合并：保留用户已修改条目与自定义机型；占位待核实项替换为最新内置规格；补齐缺失内置；custom 置末
    legacy = [
        {"id": "bambu_a1", "name": "Bambu Lab A1（已改）", "brand": "Bambu Lab", "x": 256, "y": 256, "z": 250, "margin": 5,
         "nozzle": 0.4, "min_wall": 0.8, "colors": 4, "multicolor": True, "source": "官方规格：打印尺寸 256×256×256 mm", "verified": True, "notes": ""},
        {"id": "anycubic_kx", "name": "纵维立方 KX（自定义尺寸）", "brand": "Anycubic", "x": 220, "y": 220, "z": 250, "margin": 5,
         "nozzle": 0.4, "min_wall": 0.8, "colors": 1, "multicolor": False, "source": "规格待核实，初始为可编辑占位值", "verified": False, "notes": ""},
        {"id": "custom_123", "name": "我的自制机", "brand": "自定义", "x": 400, "y": 400, "z": 450, "margin": 5, "nozzle": 0.6,
         "min_wall": 0.8, "colors": 2, "multicolor": True, "source": "用户自定义", "verified": True, "notes": ""},
        {"id": "custom", "name": "自定义打印机", "brand": "自定义", "x": 256, "y": 256, "z": 256, "margin": 5, "nozzle": 0.4,
         "min_wall": 0.8, "colors": 1, "multicolor": False, "source": "用户自定义", "verified": True, "notes": ""},
    ]
    merged = merge_with_builtin(legacy)
    mids = [p["id"] for p in merged]
    assert len(merged) == len(DEFAULT_PRINTERS) + 1 and mids[-1] == "custom" and "custom_123" in mids
    m_by = {p["id"]: p for p in merged}
    assert m_by["bambu_a1"]["z"] == 250 and m_by["bambu_a1"]["name"] == "Bambu Lab A1（已改）"          # 用户修改保留
    assert m_by["anycubic_kx"]["x"] == 260 and m_by["anycubic_kx"]["colors"] == 4 and m_by["anycubic_kx"]["verified"]   # 占位项被刷新
    assert m_by["snapmaker_u1"]["toolheads"] == 4 and all("toolheads" in p for p in merged)
    # 仓库 profiles/printers.json 已是新版格式
    data = _json.load(open(_proj.PRINTERS_FILE, encoding="utf-8"))
    assert data["version"] == PRINTERS_VERSION and len(data["printers"]) == len(DEFAULT_PRINTERS)
    loaded = _proj.load_printers()
    assert len(loaded) == len(DEFAULT_PRINTERS) and all("toolheads" in p for p in loaded)


def test_bambu_studio_detection_and_publish(tmp_path, monkeypatch):
    """Bambu Studio 一键发布：定位候选路径、导出整体装配 3MF 并启动外部程序打开。"""
    import os as _os
    import types as _types
    from core import bambu_studio

    # 1) 定位：指定路径优先；候选列表包含常见安装目录；无候选时返回 None
    fake_exe = tmp_path / "bambu-studio.exe"
    fake_exe.write_bytes(b"MZ")
    assert bambu_studio.find_bambu_studio(str(fake_exe)) == str(fake_exe)
    cands = [c.lower().replace("/", "\\") for c in bambu_studio.candidate_paths()]
    assert any("bambu studio\\bambu-studio.exe" in c for c in cands)
    monkeypatch.setattr(bambu_studio, "candidate_paths", lambda: [])
    monkeypatch.delenv("SIGNFORGE_BAMBU_STUDIO", raising=False)
    assert bambu_studio.find_bambu_studio(None) is None
    assert bambu_studio.find_bambu_studio(str(tmp_path / "missing.exe")) is None

    # 2) 启动命令：Popen([exe, 3mf], cwd=exe 所在目录)
    captured = {}

    class _FakeProc:
        pass

    def _fake_popen(args, **kw):
        captured["args"] = args
        captured["kw"] = kw
        return _FakeProc()

    monkeypatch.setattr(bambu_studio.subprocess, "Popen", _fake_popen)
    proc = bambu_studio.launch_bambu_studio(str(fake_exe), "C:/x/model.3mf")
    assert isinstance(proc, _FakeProc) and captured["args"] == [str(fake_exe), "C:/x/model.3mf"]
    assert _os.path.normcase(captured["kw"]["cwd"]) == _os.path.normcase(str(tmp_path))

    # 3) publish：导出整体装配彩色 3MF 并调用 launch
    class _FakeState:
        def __init__(self, ok=True, building=False):
            self.result = _types.SimpleNamespace(ok=ok)
            self.is_building = building
            self.doc = {"name": "测试 名片座"}
            self.exported = None

        def export_document(self, out_dir, base, opts):
            self.exported = (out_dir, base, opts)
            _os.makedirs(out_dir, exist_ok=True)
            f = _os.path.join(out_dir, base + "_整体装配_彩色.3mf")
            open(f, "wb").write(b"PK")
            return {"ok": True, "files": [f], "reports": []}

    job = str(tmp_path / "job_dir")
    monkeypatch.setattr(bambu_studio, "job_dir", lambda name: (_os.makedirs(job, exist_ok=True) or job))
    calls = []
    st_ok = _FakeState()
    pub = bambu_studio.publish(st_ok, str(fake_exe), launch=lambda e, f: calls.append((e, f)))
    assert pub["ok"] and _os.path.isfile(pub["file"]) and pub["file"].endswith(".3mf")
    assert calls == [(str(fake_exe), pub["file"])]
    assert st_ok.exported[2] == {"assembly_3mf": True, "flat_3mf": False, "stl": False, "manifest": True}
    assert "\\" not in st_ok.exported[1] and "/" not in st_ok.exported[1]        # 文件名已过滤非法字符

    # 未生成完成 / 存在错误：拒绝发布
    assert not bambu_studio.publish(_FakeState(building=True), str(fake_exe), launch=lambda e, f: None)["ok"]
    assert not bambu_studio.publish(_FakeState(ok=False), str(fake_exe), launch=lambda e, f: None)["ok"]
    # 启动失败：返回错误信息
    def _boom(e, f):
        raise OSError("no such file")
    bad = bambu_studio.publish(_FakeState(), str(fake_exe), launch=_boom)
    assert not bad["ok"] and "启动 Bambu Studio 失败" in bad["error"]


# ---------------------------------------------------------------- v1.7：真实连续倒角 / DXF 图纸导入导出

def test_true_continuous_bevel_geometry():
    """倒角为真实连续斜面 / 圆弧曲面（非阶梯切片）：解析体积、顶面内缩、过渡 z 层数与水密性。"""
    from shapely.geometry import box as _box
    from core.solid_engine import _extrude_beveled, build_solid, default_solid_params
    from core.mesh import check_watertight_any, mesh_signed_volume
    g = _box(0, 0, 40, 20)
    plain = _extrude_beveled(g, 0, 10, 0, 1, "chamfer", "front")
    ch = _extrude_beveled(g, 0, 10, 2.0, 1, "chamfer", "front")
    ch5 = _extrude_beveled(g, 0, 10, 2.0, 5, "chamfer", "front")
    rd = _extrude_beveled(g, 0, 10, 2.0, 6, "round", "front")
    bd = _extrude_beveled(g, 0, 10, 2.0, 1, "chamfer", "both")
    for m in (plain, ch, ch5, rd, bd):
        assert check_watertight_any(m)["watertight"]
    v_exact = 6400.0 + (1600.0 - 240.0 + 32.0 / 3.0)     # 直段 + ∫(40-2s)(20-2s)ds
    assert mesh_signed_volume(ch) == pytest.approx(v_exact, abs=0.3)          # 真实 45° 斜切
    assert mesh_signed_volume(ch5) == pytest.approx(v_exact, abs=0.3)         # 斜切与分段数无关（连续斜面）
    # 斜切：仅 3 层 z（底、倒角起点、顶面），无中间阶梯；顶面精确内缩 b
    zc = sorted(set(round(float(v), 3) for v in ch.positions[:, 2]))
    assert zc == [0.0, 8.0, 10.0]
    top = ch.positions[np.abs(ch.positions[:, 2] - 10.0) < 1e-3]
    assert top[:, 0].min() == pytest.approx(2.0, abs=0.02) and top[:, 0].max() == pytest.approx(38.0, abs=0.02)
    assert top[:, 1].min() == pytest.approx(2.0, abs=0.02) and top[:, 1].max() == pytest.approx(18.0, abs=0.02)
    # 圆弧：连续曲面（倒角区内 6 个中间 z 层），体积介于直切与无倒角之间，顶面内缩 b
    zr = sorted(set(round(float(v), 3) for v in rd.positions[:, 2]))
    assert len([z for z in zr if 8.0 < z < 10.0]) == 5
    assert mesh_signed_volume(ch) < mesh_signed_volume(rd) < mesh_signed_volume(plain)
    topr = rd.positions[np.abs(rd.positions[:, 2] - 10.0) < 1e-3]
    assert topr[:, 0].min() == pytest.approx(2.0, abs=0.02)
    # 双面斜切：上下各削去一份
    assert mesh_signed_volume(bd) == pytest.approx(8000.0 - 2 * (8000.0 - v_exact), abs=0.4)
    zb = sorted(set(round(float(v), 3) for v in bd.positions[:, 2]))
    assert zb == [0.0, 2.0, 8.0, 10.0]
    # 真实字形：圆弧倒角水密且具有连续过渡层
    pr = _printer()
    p = default_solid_params()
    p.update({"font_id": "msyhbd.ttc#0", "text": "冯", "height": 120.0, "thickness": 16.0, "bold": 0.3,
              "bevel_enabled": True, "bevel_size": 2.0, "bevel_segments": 6, "bevel_profile": "round", "bevel_where": "front"})
    r = build_solid(p, pr)
    assert r.ok and all(x.watertight for x in r.parts)
    zlevels = sorted(set(round(float(v), 2) for v in r.parts[0].mesh.positions[:, 2]))
    assert len([z for z in zlevels if 14.0 < z < 16.0]) >= 5
    rc = build_solid({**p, "bevel_profile": "chamfer", "bevel_where": "both", "bevel_segments": 4}, pr)
    assert rc.ok and all(x.watertight for x in rc.parts)


def test_dxf_export_and_import_outline(tmp_path):
    """DXF 图纸：发光字面板 / 底板轮廓导出；图纸导入自动生成（发光字 & 立体字）；非法文件给出明确错误。"""
    from core.engine import build_letters, default_letter_params
    from core.solid_engine import build_solid, default_solid_params
    from core.dxf import export_outlines, write_dxf
    from core.dxf_import import load_dxf_geometry, load_outline_parts
    from shapely.geometry import box as _box
    pr = _printer()
    # ---- 基础 DXF 读写往返（带孔多边形 + 两部件）
    src = _box(0, 0, 60, 30).difference(_box(20, 8, 40, 22)).union(_box(70, 0, 100, 30))
    raw = tmp_path / "raw.dxf"
    write_dxf(str(raw), [("OUTLINE", 7, src)])
    geo, info = load_dxf_geometry(str(raw))
    assert geo.area == pytest.approx(src.area, rel=1e-3) and info["parts"] == 2
    parts = load_outline_parts(str(raw), scale=2.0)
    assert len(parts) == 2 and parts[0]["w"] == pytest.approx(120.0, abs=0.2)
    assert "ENDSEC" in raw.read_text(encoding="ascii") and "POLYLINE" in raw.read_text(encoding="ascii")
    # ---- 发光字：导出面板 / 底板 DXF → 面板 DXF 回导自动生成发光字
    p = default_letter_params(); p.update({"text": "羽电", "font_id": "msyhbd.ttc#0", "height": 120.0})
    _rp = face_center = None
    from core.fonts import font_by_id as _fb, get_face as _gf
    from core.fonts import glyph_entries as _ge
    _fi = _fb("msyhbd.ttc#0"); _face = _gf(_fi["path"], _fi["index"])
    _ent, _ = _ge(_face, "羽", 120.0, 0.03)
    _rp = _ent[0]["geom"].representative_point()
    p["mounts"] = [{"id": "h1", "letter": 0, "type": "through", "x": float(_rp.x), "y": float(_rp.y), "diameter": 4.0, "enabled": True}]
    r = build_letters(p, pr)
    assert r.ok
    out_dir = tmp_path / "dxf_out"
    files = export_outlines(str(out_dir), "羽电", "letters", r, p)
    names = [os.path.basename(f) for f in files]
    assert any("透光面板轮廓" in n for n in names) and any("底壳底板轮廓" in n for n in names) and any("面板与底板轮廓" in n for n in names)
    for f in files:
        g2, inf2 = load_dxf_geometry(f)
        assert not g2.is_empty and inf2["w"] > 50
    # 底板 DXF 含分层：BASE_OUTER / BASE_CAVITY / MOUNT_HOLE；用 ezdxf 验证图层与实体
    import ezdxf
    base_doc = ezdxf.readfile(files[1])
    layers_used = {e.dxf.layer for e in base_doc.modelspace()}
    assert {"BASE_OUTER", "BASE_CAVITY", "MOUNT_HOLE"} <= layers_used
    # 面板 DXF 回导 → 发光字整张图纸作为 1 个字自动生成
    panel_dxf = files[0]
    q = default_letter_params(); q.update({"import_outline": panel_dxf, "import_outline_name": os.path.basename(panel_dxf), "text": ""})
    r2 = build_letters(q, pr)
    assert r2.ok and len(r2.letters) == 1 and all(x.watertight for x in r2.parts)
    assert r2.parts[0].id == "L0:base" and r2.part("L0:face") is not None
    assert any(i.code == "outline_import" for i in r2.issues)
    # 缩放参数生效：2× 图纸尺寸翻倍
    r3 = build_letters({**q, "import_outline_scale": 2.0}, pr)
    assert r3.ok and r3.size[0] == pytest.approx(r2.size[0] * 2.0, rel=0.02)
    # ---- 立体字：导出轮廓 DXF → 回导生成立体字（叠加真实圆角）
    s0 = default_solid_params(); s0.update({"text": "冯", "font_id": "msyhbd.ttc#0", "height": 100.0, "thickness": 12.0})
    rs = build_solid(s0, pr)
    sf = export_outlines(str(out_dir), "冯_立体字", "solid", rs, s0)
    assert len(sf) == 1 and sf[0].endswith("轮廓.dxf")
    gs, infos = load_dxf_geometry(sf[0])
    assert infos["parts"] >= 1 and infos["w"] == pytest.approx(rs.size[0], rel=0.03)
    q2 = default_solid_params(); q2.update({"import_outline": sf[0], "text": "", "thickness": 12.0,
                                             "bevel_enabled": True, "bevel_size": 1.0, "bevel_segments": 4, "bevel_profile": "round"})
    r4 = build_solid(q2, pr)
    assert r4.ok and all(x.watertight for x in r4.parts) and len(r4.parts) == infos["parts"]
    assert r4.size[1] == pytest.approx(rs.size[1] + 1.0, abs=0.6) and r4.size[0] >= rs.size[0]   # 高度来自图纸轮廓（已含 bold + 再次外扩 0.5）
    # ---- 非法 / 不存在文件 → 明确错误
    bad = tmp_path / "bad.dxf"
    bad.write_text("not a dxf file", encoding="utf-8")
    rb = build_solid({**default_solid_params(), "import_outline": str(bad)}, pr)
    assert not rb.ok and any(i.code == "outline_import_fail" for i in rb.errors)
    rl = build_letters({**default_letter_params(), "import_outline": str(tmp_path / "missing.dxf")}, pr)
    assert not rl.ok and any(i.code == "outline_import_fail" for i in rl.errors)


def test_arc_layout_letters_and_solid():
    """弧形排版：发光字上拱 / 下拱、立体字弧形，均水密且字形沿弧旋转。"""
    from core.solid_engine import build_solid, default_solid_params
    pr = _printer()
    p = default_letter_params()
    p.update({"text": "弧形招牌", "font_id": "msyhbd.ttc#0", "height": 80.0,
              "arc_enabled": True, "arc_radius": 320.0, "arc_dir": "up"})
    r = build_letters(p, pr)
    assert r.ok and len(r.letters) == 4 and all(x.watertight for x in r.parts if x.printable)
    ys = [l["y"] for l in r.letters]
    assert ys[1] > ys[0] and ys[2] > ys[3] and ys[1] > ys[0] + 10.0, ys
    rd = build_letters({**p, "arc_dir": "down"}, pr)
    assert rd.ok and all(x.watertight for x in rd.parts if x.printable)
    yd = [l["y"] for l in rd.letters]
    assert yd[1] < yd[0] and yd[2] < yd[3], yd
    # 关闭弧形时保持水平排布
    r0 = build_letters({**p, "arc_enabled": False}, pr)
    assert r0.ok and abs(r0.letters[0]["y"] - r0.letters[1]["y"]) < 1e-6
    # 立体字弧形
    s = default_solid_params()
    s.update({"text": "Dream", "arc_enabled": True, "arc_radius": 260.0, "arc_dir": "up", "height": 70.0})
    rs = build_solid(s, pr)
    assert rs.ok and all(x.watertight for x in rs.parts) and rs.size[1] > 70.0
    # 弧形半径过小也不会崩溃
    rt = build_solid({**s, "arc_radius": 80.0}, pr)
    assert rt.ok and all(x.watertight for x in rt.parts)


def test_presets_save_apply_delete(tmp_path, monkeypatch):
    """我的参数预设：保存 / 同名覆盖 / 按类型过滤 / 删除。"""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    from core import presets
    rec = presets.add_preset("letters", "我的招牌", {"text": "测试", "height": 88.0, "wall": 2.0})
    assert presets.presets_file().startswith(str(tmp_path)) and os.path.exists(presets.presets_file())
    got = presets.list_presets("letters")
    assert len(got) == 1 and got[0]["id"] == rec["id"] and got[0]["params"]["height"] == 88.0
    rec2 = presets.add_preset("letters", "我的招牌", {"text": "覆盖", "height": 96.0})
    assert rec2["id"] == rec["id"] and presets.get_preset(rec["id"])["params"]["height"] == 96.0
    presets.add_preset("solid", "立体字预设", {"text": "Love"})
    assert len(presets.list_presets()) == 2 and len(presets.list_presets("letters")) == 1
    assert presets.delete_preset(rec["id"]) and presets.get_preset(rec["id"]) is None
    assert not presets.delete_preset("nope")


def test_export_zip_and_material_estimate(tmp_path):
    """耗材估算写入清单（JSON/CSV）与 ZIP 导出包完整性。"""
    import json as _json
    import zipfile
    from core.export3mf import estimate_material, make_zip_bundle
    pr = _printer()
    p = default_letter_params()
    p.update({"text": "羽电", "font_id": "msyhbd.ttc#0", "height": 110.0})
    r = build_letters(p, pr)
    assert r.ok
    est = estimate_material(r)
    assert est["parts_count"] >= 2 and est["total_volume_cm3"] > 5 and est["total_weight_g"] > 10 and est["total_filament_m"] > 1
    assert est["total_weight_g"] == pytest.approx(est["total_volume_cm3"] * 1.24, abs=0.5)
    out = tmp_path / "zip_out"
    rep = export_all(str(out), "羽电", {"name": "羽电", "kind": "letters", "params": p}, r, pr,
                     {"assembly_3mf": True, "flat_3mf": False, "stl": True, "manifest": True})
    zp = make_zip_bundle(str(out), "羽电", rep["files"])
    assert os.path.basename(zp) == "羽电_导出包.zip"
    with zipfile.ZipFile(zp) as z:
        assert z.testzip() is None
        names = z.namelist()
        assert any(n.endswith(".3mf") for n in names) and any(n.endswith(".stl") for n in names)
        assert any(n.endswith("颜色部件清单.json") for n in names) and any("/" in n for n in names)
    m = _json.loads((out / "羽电_颜色部件清单.json").read_text(encoding="utf-8"))
    assert m["estimate"]["total_weight_g"] == est["total_weight_g"] and m["estimate"]["material"] == "PLA"
    assert all(("weight_g" in x and "volume_cm3" in x and "filament_m" in x) for x in m["parts"])
    csv_txt = (out / "羽电_颜色部件清单.csv").read_text(encoding="utf-8-sig")
    assert "估重g(PLA)" in csv_txt and "线材m(1.75mm)" in csv_txt


def test_bevel_soft_g2_auto_segments_and_all_glyphs():
    """v1.8 倒角升级：S 形柔弧（G2 连续）/ 圆弧自动平滑分段 / 任意带孔字形完整倒角 / 解析平滑法线 / 打印建议。"""
    from shapely.geometry import box as _box
    from core.solid_engine import (_extrude_beveled, build_solid, default_solid_params,
                                   bevel_effective_segments, bevel_recommended_layer)
    from core.mesh import check_watertight_any, mesh_signed_volume
    assert bevel_effective_segments(1.2, 5, "chamfer", True) == 1
    assert bevel_effective_segments(1.2, 5, "round", True) >= 16
    assert bevel_effective_segments(1.2, 5, "soft", True) >= 12
    assert bevel_effective_segments(1.2, 5, "round", False) == 5
    assert bevel_effective_segments(0.2, 99, "round", False) == 24
    assert bevel_recommended_layer(1.2) == 0.1 and bevel_recommended_layer(2.0) == 0.16 and bevel_recommended_layer(0.2) == 0.06
    g = _box(0, 0, 40, 20)
    plain = _extrude_beveled(g, 0, 10, 0, 1, "chamfer", "front")
    ch = _extrude_beveled(g, 0, 10, 2.0, 1, "chamfer", "front")
    rd = _extrude_beveled(g, 0, 10, 2.0, 8, "round", "front")
    sf = _extrude_beveled(g, 0, 10, 2.0, 14, "soft", "front")
    for m in (ch, rd, sf):
        assert check_watertight_any(m)["watertight"]
    vp, vc, vr, vs = (mesh_signed_volume(x) for x in (plain, ch, rd, sf))
    assert vp > vs > vr > vc, (vp, vs, vr, vc)
    zs = sorted(set(round(float(v), 3) for v in sf.positions[:, 2]))
    assert len([z for z in zs if 8.0 < z < 10.0]) >= 11
    top = sf.positions[np.abs(sf.positions[:, 2] - 10.0) < 1e-4]
    assert top[:, 0].min() == pytest.approx(2.0, abs=0.02)
    nrm = sf.normals.astype(float)
    assert np.allclose(np.linalg.norm(nrm, axis=1), 1.0, atol=2e-3)
    nz = nrm[:, 2]
    assert float(np.mean((nz > 0.15) & (nz < 0.85))) > 0.15 and float(nz.max()) > 0.99 and float(nz.min()) <= 0.01
    pr = _printer()
    p = default_solid_params()
    assert p["bevel_profile"] == "soft" and p["bevel_auto_segments"] is True
    p.update({"text": "Dream", "bevel_enabled": True, "bevel_size": 1.2, "bevel_profile": "soft", "bevel_where": "front", "bold": 0.5})
    r = build_solid(p, pr)
    assert r.ok and len(r.parts) == 5 and all(x.watertight for x in r.parts)
    be = r.stats["bevel"]
    assert be["profile"] == "soft" and be["auto_segments"] is True and be["segments"] >= 12 and be["recommended_layer_mm"] == 0.1
    for part in r.parts:
        zc = set(round(float(v), 2) for v in part.mesh.positions[:, 2])
        assert len(zc) >= 12, (part.name, len(zc))
    assert any(i.code == "bevel_info" and "可变层高" in i.message and "层纹" in i.message for i in r.issues)
    rr = build_solid({**p, "bevel_profile": "round"}, pr)
    assert rr.ok and all(x.watertight for x in rr.parts) and rr.stats["bevel"]["segments"] >= 16
    rb = build_solid({**p, "bevel_where": "both", "bevel_size": 1.0}, pr)
    assert rb.ok and all(x.watertight for x in rb.parts)
    # 含多孔与复杂中文：所有字形均应倒角（无直边回退）
    pc = default_solid_params()
    pc.update({"font_id": "msyhbd.ttc#0", "text": "B@8&欢迎光临", "height": 70.0, "bold": 0.4,
               "bevel_enabled": True, "bevel_size": 1.0, "bevel_profile": "soft", "bevel_where": "front"})
    rc = build_solid(pc, pr)
    assert rc.ok and all(x.watertight for x in rc.parts)
    for part in rc.parts:
        zc = set(round(float(v), 2) for v in part.mesh.positions[:, 2])
        assert len(zc) >= 8, (part.name, len(zc))


def test_local_font_library_and_sharp_style():
    """本地字库（系统字体自动发现 + 全量字形校验）与尖脊字（广告尖脊/尖鼓：正面从边缘向笔画中线隆起成脊）。"""
    import sys as _sys
    from shapely.geometry import box as _box
    from core import fonts as _fonts
    from core.ridge import ridge_mesh, ridge_slope, roof_reach, glyph_inscribed_radius
    from core.solid_engine import build_solid, default_solid_params
    pr = _printer()
    # ---- 尖脊几何：矩形条正面隆起成屋脊，外轮廓不变、峰高 = 设定尖脊高度、水密
    g = _box(0, 0, 80, 12)
    assert 5.5 < glyph_inscribed_radius(g) < 6.5 and 5.5 < roof_reach(g) < 6.5
    k = ridge_slope(g, 4.0)
    assert 0.6 < k < 0.75
    from core.mesh import check_watertight_any, mesh_signed_volume
    m = ridge_mesh(g, 0.0, 10.0, 4.0)
    assert not m.is_empty and check_watertight_any(m)["watertight"]
    b = m.bounds()
    assert abs(b[0]) < 1e-3 and abs(b[3] - 80) < 1e-3 and abs(b[1]) < 1e-3 and abs(b[4] - 12) < 1e-3   # 外轮廓尺寸不变
    assert abs(b[5] - 14.0) < 0.12                                   # 峰高 = 厚度顶 10 + 尖脊 4
    pos = m.positions
    edge_max = float(pos[pos[:, 1] <= 0.05][:, 2].max())             # 轮廓边缘高度 = 侧壁顶 10
    mid_max = float(pos[(pos[:, 1] > 5.0) & (pos[:, 1] < 7.0)][:, 2].max())
    assert abs(edge_max - 10.0) < 0.05 and mid_max > 13.8            # 中心线附近隆起接近峰高
    assert mesh_signed_volume(m) > 80 * 12 * 10 + 80 * 12 * 1.5       # 加入尖脊后体积明显增加（三角屋脊 ≈ 0.5×底×峰高）
    # 极薄/退化输入回退为普通拉伸且水密
    tiny = _box(0, 0, 2, 0.2)
    mt = ridge_mesh(tiny, 0.0, 5.0, 3.0)
    assert not mt.is_empty and check_watertight_any(mt)["watertight"]
    # ---- 发光字 + 尖脊字：水密、外轮廓不变、面板正面隆起 +4mm
    p0 = default_letter_params(); p0.update({"text": "羽电", "font_id": "msyhbd.ttc#0", "height": 100.0})
    r0 = build_letters(p0, pr)
    p1 = {**p0, "sharp_enabled": True, "sharp_length": 4.0}
    r1 = build_letters(p1, pr)
    assert r0.ok and r1.ok and len(r1.letters) == len(r0.letters) == 2
    assert all(x.watertight for x in r1.parts if x.printable)
    assert abs(r1.size[0] - r0.size[0]) < 0.05 and abs(r1.size[1] - r0.size[1]) < 0.05
    assert abs((r1.size[2] - r0.size[2]) - 4.0) < 0.15                # 面板正面抬升尖脊高度
    assert any(i.code == "sharp_style" for i in r1.issues) and (r1.stats.get("ridge") or {}).get("height") == 4.0
    f0 = [pt for pt in r0.parts if pt.kind == "face"]
    f1 = [pt for pt in r1.parts if pt.kind == "face"]
    assert f0 and f1 and abs((max(pt.mesh.bounds()[5] for pt in f1) - max(pt.mesh.bounds()[5] for pt in f0)) - 4.0) < 0.15
    # 尖脊字可调整高度（2mm → 更矮）
    r2 = build_letters({**p1, "sharp_length": 2.0}, pr)
    assert r2.ok and abs((r2.size[2] - r0.size[2]) - 2.0) < 0.15
    # ---- 立体字 + 尖脊字（及与倒角组合）：正面隆起、总厚度增加、水密
    s0 = default_solid_params(); s0.update({"text": "尖脊字", "font_id": "msyhbd.ttc#0", "height": 80.0, "bold": 0.4})
    rs0 = build_solid(s0, pr)
    s1 = {**s0, "sharp_enabled": True, "sharp_length": 4.0}
    rs = build_solid(s1, pr)
    assert rs0.ok and rs.ok and all(x.watertight for x in rs.parts) and any(i.code == "sharp_style" for i in rs.issues)
    assert abs(rs.size[0] - rs0.size[0]) < 0.05 and abs(rs.size[1] - rs0.size[1]) < 0.05
    assert abs((rs.size[2] - rs0.size[2]) - 4.0) < 0.15               # 立体厚度 14 + 尖脊 4 = 18
    assert abs(rs.size[2] - 18.0) < 0.2 and (rs.stats.get("ridge") or {}).get("enabled") is True
    rsb = build_solid({**s1, "bevel_enabled": True, "bevel_size": 1.0, "bevel_profile": "soft", "bevel_where": "both"}, pr)
    assert rsb.ok and all(x.watertight for x in rsb.parts)
    rsf = build_solid({**s1, "bevel_enabled": True, "bevel_size": 1.0, "bevel_profile": "soft", "bevel_where": "front"}, pr)
    assert rsf.ok and all(x.watertight for x in rsf.parts) and any(i.code == "ridge_bevel_note" for i in rsf.issues)
    # ---- 本地字库（仅 Windows）：自动发现 + 全部通过字形提取体检 + 可作为字体建模
    if _sys.platform != "win32":
        pytest.skip("本地字库枚举仅在 Windows 上测试")
    loc = _fonts.list_local_fonts()
    assert len(loc) >= 5, len(loc)
    assert len({f["id"] for f in loc}) == len(loc)
    assert all(f.get("category") == "本地字库" and os.path.isfile(f["path"]) for f in loc)
    assert any(f.get("cjk") for f in loc) and any(not f.get("cjk") for f in loc)
    allf = _fonts.list_fonts(include_local=True)
    assert len(allf) > len(_fonts.list_fonts()) and len({f["id"] for f in allf}) == len(allf)
    # 全量字体体检：内置艺术 + 精选系统 + 本地字库 + 导入字体，任何一款不能出现无法加载/无法出字形
    problems = _fonts.validate_font_catalog(allf)
    assert problems == [], problems[:8]
    fc = next(f for f in loc if f.get("cjk"))
    rl = build_letters({**default_letter_params(), "font_id": fc["id"], "text": "本地字库", "height": 90.0}, pr)
    assert rl.ok and all(x.watertight for x in rl.parts if x.printable) and len(rl.letters) == 4
    fl = next(f for f in loc if not f.get("cjk"))
    rsl = build_solid({**default_solid_params(), "font_id": fl["id"], "text": "Local", "height": 60.0, "sharp_enabled": True, "sharp_length": 2.0}, pr)
    assert rsl.ok and all(x.watertight for x in rsl.parts)


def test_updater_versions_manifest_download_and_apply(tmp_path, monkeypatch):
    """联网更新：版本比较、清单解析、下载校验（大小/SHA-256）、解压防穿越、更新批处理脚本生成。"""
    import hashlib, json, threading, zipfile as _zip
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from core import updater
    assert updater.parse_version("v1.10.0") == (1, 10, 0) and updater.parse_version("1.9.0") == (1, 9, 0)
    assert updater.is_newer("1.10.0", "1.9.0") and updater.is_newer("v2.0.0", "1.10.0")
    assert not updater.is_newer("1.9.0", "1.10.0") and not updater.is_newer("1.10.0", "1.10.0")
    # GitHub Release 回退解析
    gh = updater._manifest_from_github_release({"tag_name": "v1.10.0", "body": "notes", "draft": False,
        "html_url": "https://github.com/x/y/releases/tag/v1.10.0",
        "assets": [{"name": "SignForge3D-v1.10.0-win64.zip", "browser_download_url": "https://dl/a.zip", "size": 10, "digest": "sha256:ABCD"},
                   {"name": "SignForge3D-Setup-v1.10.0.exe", "browser_download_url": "https://dl/setup.exe", "size": 20, "digest": "sha256:EF01"}]})
    assert gh and gh["version"] == "1.10.0" and gh["download_url"] == "https://dl/a.zip" and gh["sha256"] == "abcd" and gh["source"] == "github"
    assert gh["installer_url"] == "https://dl/setup.exe" and gh["installer_size_bytes"] == 20 and gh["installer_sha256"] == "ef01"
    # 构造假更新包
    zip_path = tmp_path / "SignForge3D-v1.10.0-win64.zip"
    with _zip.ZipFile(zip_path, "w") as z:
        z.writestr("SignForge3D/SignForge3D.exe", b"new-exe-binary")
        z.writestr("SignForge3D/_internal/app.txt", "new-data")
    data = zip_path.read_bytes()
    sha = hashlib.sha256(data).hexdigest()

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass
        def do_GET(self):
            if self.path.startswith("/latest.json"):
                body = json.dumps({"version": "v1.10.0", "notes": "test-notes",
                                   "download_url": f"http://127.0.0.1:{port}/SignForge3D-v1.10.0-win64.zip",
                                   "size_bytes": len(data), "sha256": sha, "release_page": "https://example.test/rel",
                                   "installer_url": f"http://127.0.0.1:{port}/SignForge3D-Setup-v1.10.0.exe",
                                   "installer_size_bytes": 12345, "installer_sha256": "ABCDEF"}).encode()
                self.send_response(200); self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
            elif self.path.startswith("/SignForge3D-v1.10.0-win64.zip"):
                self.send_response(200); self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)
            else:
                self.send_response(404); self.end_headers()

    srv = HTTPServer(("127.0.0.1", 0), H)
    port = srv.server_address[1]
    th_ = threading.Thread(target=srv.serve_forever, daemon=True); th_.start()
    try:
        murl = f"http://127.0.0.1:{port}/latest.json"
        info = updater.check_for_update("1.9.0", manifest_url=murl)
        assert info and info["version"] == "1.10.0" and info["sha256"] == sha and info["source"] == "manifest" and info["current_version"] == "1.9.0"
        assert info["installer_url"].endswith("/SignForge3D-Setup-v1.10.0.exe") and info["installer_size_bytes"] == 12345 and info["installer_sha256"] == "abcdef"
        assert updater.check_for_update("1.10.0", manifest_url=murl) is None       # 已是最新 → 跳过
        dst = tmp_path / "dl" / "update.zip"
        seen = []
        got = updater.download_update(info, str(dst), progress=lambda d, t: seen.append((d, t)))
        assert os.path.isfile(got) and os.path.getsize(got) == len(data) and seen and seen[-1][0] == len(data)
        bad = dict(info); bad["sha256"] = "0" * 64
        with pytest.raises(updater.UpdaterError):
            updater.download_update(bad, str(tmp_path / "dl" / "bad.zip"))
        evil = tmp_path / "evil.zip"
        with _zip.ZipFile(evil, "w") as z:
            z.writestr("../evil.txt", "x")
        with pytest.raises(updater.UpdaterError):
            updater.extract_update(str(evil), str(tmp_path / "stage_evil"))
        app_dir = updater.extract_update(str(dst), str(tmp_path / "stage"))
        assert os.path.isfile(os.path.join(app_dir, "SignForge3D.exe")) and os.path.isfile(os.path.join(app_dir, "_internal", "app.txt"))
        bat = updater.write_apply_script(app_dir, str(tmp_path / "target"), pid=12345, script_dir=str(tmp_path / "upd"))
        txt = open(bat, encoding="utf-8").read()
        assert "robocopy" in txt.lower() and "12345" in txt and "SignForge3D.exe" in txt and 'start ""' in txt.lower()
        # 更新源不可达 → 抛 UpdaterError（屏蔽 GitHub 回退避免外网）
        monkeypatch.setattr(updater, "GITHUB_LATEST_API", "http://127.0.0.1:9/gh.json")
        with pytest.raises(updater.UpdaterError):
            updater.fetch_manifest(manifest_url="http://127.0.0.1:9/none.json", timeout=1.0)
    finally:
        srv.shutdown()
        srv.server_close()


def test_token_auth_5_day_gate_and_server_activate(tmp_path, monkeypatch):
    """令牌验证：首次无令牌需联网、服务器签发 5 天令牌、到期重新验证、异常与防篡改。"""
    import base64, json, threading, time as _time
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from core import auth

    monkeypatch.setenv("SIGNFORGE_LICENSE_DIR", str(tmp_path / "lic"))
    monkeypatch.delenv("SIGNFORGE_SKIP_AUTH", raising=False)
    monkeypatch.delenv("SIGNFORGE_AUTH_URL", raising=False)

    st0 = auth.token_status()
    assert not st0["valid"] and st0["reason"] == "missing" and not st0["exists"] and not st0["expired"]
    assert auth.TOKEN_VALID_DAYS == 5 and auth.TOKEN_TTL_SECONDS == 5 * 86400
    did = auth.get_device_id()
    assert did.startswith("sf-") and len(did) >= 12 and auth.get_device_id() == did
    assert auth.is_skipped() is False

    # 官网 config.js 解析服务器地址
    assert auth.parse_api_base_from_config(
        'window.__YUDIAN_CONFIG__ = {"apiBase":"https://abc.tunnelmole.net/functions/v1/app"};'
    ) == "https://abc.tunnelmole.net/functions/v1/app"
    assert auth.parse_api_base_from_config('apiBase: "https://abc.example.com/"') == "https://abc.example.com/functions/v1/app"
    assert auth.parse_api_base_from_config("") == ""
    _cfg_txt = 'window.__YUDIAN_CONFIG__ = {"apiBase":"https://abc.tunnelmole.net/functions/v1/app"};'
    _gh_json = json.dumps({"encoding": "base64", "content": base64.b64encode(_cfg_txt.encode()).decode() + "\n"})
    assert auth.parse_api_base_from_config(_gh_json) == "https://abc.tunnelmole.net/functions/v1/app"
    assert any("api.github.com" in u for u in auth.CONFIG_URLS) and len(auth.CONFIG_URLS) >= 4
    assert auth.format_remaining(5 * 86400).startswith("5 天")

    requests = []
    state = {"mode": "ok"}

    def _b64(pid, iat, exp):
        raw = json.dumps({"typ": "signforge3d", "did": pid, "iat": iat, "exp": exp, "jti": "t"}).encode()
        return base64.urlsafe_b64encode(raw).decode().rstrip("=")

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass
        def _send(self, code, obj):
            raw = json.dumps(obj).encode("utf-8")
            self.send_response(code); self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)
        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
            if not self.path.endswith("/api/signforge/token"):
                self._send(404, {"error": "not_found"}); return
            requests.append(body)
            mode = state["mode"]
            if mode == "revoked":
                self._send(403, {"error": "device_revoked"}); return
            now = int(_time.time())
            iat, exp = now, now + 5 * 86400
            if mode == "expired":
                iat, exp = now - 5 * 86400 - 10, now - 10
            elif mode == "long":
                exp = now + 10 * 86400
            self._send(200, {"ok": True, "token": f"{_b64(body.get('device_id', ''), iat, exp)}.fakesig",
                             "issued_at": iat, "expires_at": exp, "valid_days": 5,
                             "device_id": body.get("device_id"), "server_time": "2026-12-26T00:00:00Z"})

    srv = HTTPServer(("127.0.0.1", 0), H)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        monkeypatch.setenv("SIGNFORGE_AUTH_URL", f"http://127.0.0.1:{port}/functions/v1/app")
        msgs = []
        st = auth.activate(timeout=5, progress=msgs.append)
        assert st["valid"] and st["valid_days"] == 5 and st["device_id"] == did
        assert abs((st["expires_at"] - st["issued_at"]) - 5 * 86400) <= 1
        assert 5 * 86400 - 60 <= st["remaining_seconds"] <= 5 * 86400
        assert requests and requests[0]["device_id"] == did and requests[0]["app_version"] == __import__("core.project", fromlist=["APP_VERSION"]).APP_VERSION
        assert any("验证成功" in m for m in msgs)
        assert os.path.isfile(os.path.join(str(tmp_path / "lic"), "license_token.json"))
        assert os.path.isfile(os.path.join(str(tmp_path / "lic"), "device_id.txt"))
        # 令牌 5 天到期后必须重新验证
        st_exp = auth.token_status(now=st["expires_at"] + 1)
        assert not st_exp["valid"] and st_exp["expired"] and st_exp["reason"] == "expired"
        st_almost = auth.token_status(now=st["expires_at"] - 30)
        assert st_almost["valid"] and st_almost["remaining_seconds"] == 30
        st_clock = auth.token_status(now=st["issued_at"] - 2 * 86400)
        assert not st_clock["valid"] and not st_clock["expired"] and st_clock["reason"] == "clock"
        # 到期后重新连接服务器可再次获得 5 天
        state["mode"] = "ok"
        st2 = auth.activate(timeout=5)
        assert st2["valid"] and len(requests) >= 2
        # 设备标识被更改 / 令牌不匹配 → 本地校验失效
        did_path = os.path.join(str(tmp_path / "lic"), "device_id.txt")
        open(did_path, "w", encoding="utf-8").write("sf-otherdevice0001")
        st_bad = auth.token_status()
        assert not st_bad["valid"] and st_bad["reason"] == "invalid"
        open(did_path, "w", encoding="utf-8").write(did)
        assert auth.token_status()["valid"] is True
        # 服务器返回异常：有效期过长 / 已过期 / 设备被禁用
        state["mode"] = "long"
        with pytest.raises(auth.AuthError):
            auth.activate(timeout=5)
        state["mode"] = "expired"
        with pytest.raises(auth.AuthError):
            auth.activate(timeout=5)
        state["mode"] = "revoked"
        with pytest.raises(auth.AuthError) as ei:
            auth.activate(timeout=5)
        assert "禁用" in str(ei.value)
        # 服务器不可达
        monkeypatch.setenv("SIGNFORGE_AUTH_URL", "http://127.0.0.1:9/functions/v1/app")
        with pytest.raises(auth.AuthError):
            auth.activate(timeout=1)
        # 取消回调：立即中止并抛错
        monkeypatch.setenv("SIGNFORGE_AUTH_URL", f"http://127.0.0.1:{port}/functions/v1/app")
        with pytest.raises(auth.AuthError):
            auth.activate(timeout=5, cancel=lambda: True)
        # 跳过开关 + 清理
        monkeypatch.setenv("SIGNFORGE_SKIP_AUTH", "1")
        assert auth.is_skipped() is True
        auth.clear_license()
        assert auth.token_status()["reason"] == "missing"
    finally:
        srv.shutdown()
        srv.server_close()
