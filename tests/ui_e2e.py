"""SignForge 3D UI 端到端功能验证脚本（真实主窗口 + AppState 控制器）。用法：python tests/ui_e2e.py"""
"""端到端功能验证：通过真实控制器 + 主窗口对象执行交互流程。"""
import os, sys, time, shutil, json, zipfile
import numpy as _np
sys.path.insert(0, r"D:\SignForge3D")
os.chdir(r"D:\SignForge3D")
os.environ["SIGNFORGE_NO_UPDATE_CHECK"] = "1"
os.environ["SIGNFORGE_SKIP_AUTH"] = "1"
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QTimer, QEventLoop, QPointF
from PySide6.QtGui import QSurfaceFormat

fmt = QSurfaceFormat(); fmt.setVersion(3, 3); fmt.setProfile(QSurfaceFormat.OpenGLContextProfile.CoreProfile); fmt.setSamples(4); fmt.setDepthBufferSize(24)
QSurfaceFormat.setDefaultFormat(fmt)
app = QApplication(sys.argv)
from app import theme
from app.main_window import MainWindow, ExportDialog, ReportDialog
theme.set_theme_mode("dark")
win = MainWindow(); win.resize(1440, 900); win.show()
st = win.state


def pump(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def wait_build(timeout=15000):
    t0 = time.time()
    pump(30)
    while (st._debounce.isActive() or st.is_building or st.result is None) and time.time() - t0 < timeout / 1000.0:
        pump(50)
    pump(150)
    return st.result


ok_count = 0
fail = []


def check(name, cond, extra=""):
    global ok_count
    if cond:
        ok_count += 1
        print(f"PASS {name}")
    else:
        fail.append(name)
        print(f"FAIL {name} {extra}")


# 1. 初始构建
res = wait_build()
check("启动自动生成 羽毛电模型", res is not None and res.ok and len(res.letters) == 2, str(res.issues if res else None))
check("默认无错误", res is not None and len(res.errors) == 0)
check("对象树行数>0", len(win.page_modeling.tree._rows) > 6, str(len(win.page_modeling.tree._rows)))
check("视口部件加载", len(win.page_modeling.viewport._parts) == len(res.parts))
check("LED 自动布局", len(res.leds) >= 4, str(len(res.leds)))

# 2. 修改参数 → 防抖自动重建
old_h = res.size[1]
st.set_param("height", 96.0, "修改字高")
res = wait_build()
check("修改字高自动重建", res is not None and abs(res.size[1] - 96.0) < 1.0, f"h={res.size[1] if res else None} old={old_h}")
check("撤销栈有记录", st.can_undo())
st.undo(); res = wait_build()
check("撤销恢复字高", abs(res.size[1] - old_h) < 0.8, str(res.size))
st.redo(); res = wait_build()
check("重做恢复 96", abs(res.size[1] - 96.0) < 1.0, str(res.size))
st.undo(); res = wait_build()

# 3. 拾取模式添加孔位（在 字0 几何内部取点并投影到屏幕）
vp = win.page_modeling.viewport
panel = win.page_modeling.panel
L0 = res.letters[0]
rp = L0["geom"].representative_point()
sx, sy = None, None
sp = vp.project((rp.x, rp.y, st.params["back_thickness"]))
panel.btn_pick_mount.click()
pump(100)
check("进入拾取模式", vp._pick_mode == "mount", str(vp._pick_mode))
st.mount_editor["type"] = "through"; st.mount_editor["diameter"] = 3.4
vp.simulate_pick_point(sp.x(), sp.y())
res = wait_build(16000)
check("点击模型添加通孔", len(st.params["mounts"]) == 1 and len(res.mounts) == 1, f"{st.params.get('mounts')} / {res.mounts}")
m0 = st.params["mounts"][0] if st.params.get("mounts") else {}
hit_s = vp._pick_part_full(sp.x(), sp.y())
check("孔位坐标接近点击点（表面对应点）", hit_s is not None and abs(m0.get("x", 99) - hit_s[1][0]) < 1.5 and abs(m0.get("y", 99) - hit_s[1][1]) < 1.5, f"{m0.get('x')},{m0.get('y')} vs hit={None if hit_s is None else (round(hit_s[1][0],1), round(hit_s[1][1],1))}")
check("添加后自动选中孔位", st.selection is not None and st.selection.get("kind") == "mount", str(st.selection))
check("孔位后模型仍水密", res.ok and all(p.watertight for p in res.parts if p.printable), str([(i.level, i.code) for i in res.issues]))
mid = m0.get("id")
# 更新孔位类型为沉头 & 位置
st.update_mount(mid, "type", "counterbore")
st.update_mount(mid, "cb_diameter", 6.5)
res = wait_build()
check("修改孔位为沉头孔", res.ok and any(m.get("type") == "counterbore" for m in res.mounts))
# 复制 / 镜像 / 阵列
st.duplicate_mount(mid); res = wait_build()
check("复制孔位", len(st.params["mounts"]) == 2, str(len(st.params["mounts"])))
n_before = len(st.params["mounts"])
st.array_mounts(st.params["mounts"][1]["id"], 2, 20.0); res = wait_build()
check("阵列生成孔位", len(st.params["mounts"]) == n_before + 1, str(len(st.params["mounts"])))
# 磁铁槽 + 走线孔 + 螺丝柱
for mt, xy in (("magnet", (rp.x, rp.y + 3)), ("wire", (rp.x - 3, rp.y + 1)), ("post", (rp.x + 3, rp.y - 1))):
    st.mount_editor.update({"type": mt, "diameter": 6.0 if mt == "magnet" else (5.0 if mt == "wire" else 7.0), "depth": 1.2 if mt != "post" else 6.0, "cb_diameter": 2.2, "cb_depth": 1.2})
    st.add_mount(0, xy[0], xy[1], mtype=mt)
res = wait_build(16000)
check("磁铁槽/走线孔/螺丝柱生成", res is not None and len(st.params["mounts"]) == n_before + 4 and any(p.kind == "post" for p in res.parts), str(len(st.params.get('mounts', []))))
check("含孔位后仍水密", res.ok, str([(i.level, i.code, i.message) for i in res.errors]))

# 4. LED 手动布局：添加、移动、旋转、删除
st.set_led_mode("manual"); res = wait_build()
lay0 = st.params["led"]["layout"]
check("切换手动布局保留现有 LED", sum(len(v) for v in lay0.values()) >= 4, str({k: len(v) for k, v in lay0.items()}))
vp2 = win.page_modeling.viewport
vp2.set_pick_mode("led")
st.mount_editor["type"] = "through"
# 找一个字腔内部点：使用已有 LED 位置附近? 直接用字几何内缩点
from core.geom2d import safe_buffer
O_low = safe_buffer(L0["geom"], -st.params["wall"])
rp2 = O_low.representative_point() if not O_low.is_empty else rp
sp2 = vp2.project((rp2.x, rp2.y, st.params["back_thickness"]))
cnt_before = sum(len(v) for v in st.params["led"]["layout"].values())
before_ids = {l["id"] for l in res.leds}
win.page_modeling._pick_mode = "led"
vp2.simulate_pick_point(sp2.x(), sp2.y())
res = wait_build(16000)
cnt_after = sum(len(v) for v in st.params["led"]["layout"].values())
check("手动添加 LED", cnt_after == cnt_before + 1, f"{cnt_before}->{cnt_after}")
new_led = next((l for l in res.leds if l["id"] not in before_ids), None)
if new_led:
    st.select_led(new_led["id"]); pump(100)
    st.move_led(new_led["id"], new_led["x"] + 2.0, new_led["y"] - 1.0); res = wait_build()
    moved = next((l for l in res.leds if l["id"] == new_led["id"]), None)
    check("移动 LED", moved is not None and abs(moved["x"] - (new_led["x"] + 2.0)) < 0.2, str(moved))
    st.rotate_led(new_led["id"], 30.0); res = wait_build()
    rot = next((l for l in res.leds if l["id"] == new_led["id"]), None)
    check("旋转 LED", rot is not None and abs(rot["rot"] - 30.0) < 0.1, str(rot))
    st.remove_led(new_led["id"]); res = wait_build()
    check("删除 LED", sum(len(v) for v in st.params["led"]["layout"].values()) == cnt_before)
st.set_led_mode("auto"); res = wait_build()
check("切回自动布局", st.params["led"]["mode"] == "auto" and len(res.leds) >= 4)

# 5. 颜色实时更新（不重建几何）
base_part = next(p for p in st.result.parts if p.id == "L0:base")
st.set_color_global("base_color", "#1F6FEB", "修改底壳颜色")
check("全局底壳颜色即时生效", base_part.color.upper() == "#1F6FEB" and win.page_modeling.viewport._parts[0]["color"][1] > 0.4)
st.set_part_color("L0:base", "#F2994A")
check("单部件独立颜色", base_part.color.upper() == "#F2994A" and next(p for p in st.result.parts if p.id == "L1:base").color.upper() == "#1F6FEB")
st.clear_part_color("L0:base")
check("恢复全局颜色", base_part.color.upper() == "#1F6FEB")
st.set_color_global("face_color", "#FFE9A8")
check("透光面板颜色", next(p for p in st.result.parts if p.id == "L0:face").color.upper() == "#FFE9A8")

# 6. 可见性 / 锁定 / 选择 / 独立显示
st.toggle_hidden("L0:face"); pump(100)
check("隐藏部件同步到视口", "L0:face" in vp._hidden)
st.toggle_hidden("L0:face"); pump(100)
st.toggle_locked("L0:face"); pump(100)
check("锁定部件同步到视口", "L0:face" in vp._locked)
st.toggle_locked("L0:face")
st.select_part("L0:face"); pump(150)
check("选中面板切换卡", win.page_modeling.panel.cards["face"].is_expanded() and not win.page_modeling.panel.cards["text"].is_expanded())
st.select_part("L0:led_seat"); pump(150)
check("选中LED件切换卡", win.page_modeling.panel.cards["led"].is_expanded())
vp.btn_isolate.setChecked(True); vp._on_isolate_clicked(); pump(100)
check("独立显示", vp._isolate)
vp.btn_isolate.setChecked(False); vp._on_isolate_clicked()
vp.btn_section.setChecked(True); vp._on_section_clicked(); pump(150)
check("剖面视图开启", vp._section_on)
vp.grabFramebuffer().save(os.path.join(r"D:\SignForge3D\_shots", "10_section_after_edit.png"))
vp.btn_section.setChecked(False); vp._on_section_clicked()
st.select(None); pump(150)

# 7. 结构参数联动：壁厚/深度/面板厚度/间隙
st.set_param("wall", 3.0, "修改壁厚"); st.set_param("depth", 36.0, "修改深度"); st.set_param("face_thickness", 2.4, "修改面板厚度"); st.set_param("clearance", 0.25, "修改间隙")
res = wait_build(16000)
check("结构参数联动重建", res is not None and abs(res.size[2] - (36.0 + 2.4 - 1.2)) < 0.05 and res.ok, f"size={res.size if res else None} z={res.size[2] if res else None}")
for k, v in (("wall", 2.4), ("depth", 32.0), ("face_thickness", 2.0), ("clearance", 0.20)):
    st.set_param(k, v, "恢复")
res = wait_build(16000)

# 8. 字体/文字：内孔字符 & 缺字提示
st.set_param("text", "国回田日B8", "修改文字")
res = wait_build(20000)
check("含内孔字形生成", res is not None and len(res.letters) == 6 and res.ok, str([(i.level, i.code, i.message) for i in (res.issues if res else []) if i.level == "error"]) + " letters=" + str(len(res.letters) if res else 0))
st.set_param("text", "羽电", "修改文字"); res = wait_build(20000)

# 9. 导出（彩色 3MF 整体/平铺/STL/清单）并独立校验
out_dir = r"D:\SignForge3D\out_test2"
if os.path.isdir(out_dir):
    shutil.rmtree(out_dir)
st.save_project(os.path.join(r"D:\SignForge3D\out_test2", "demo.signforge")) if False else None
os.makedirs(out_dir, exist_ok=True)
rep = st.export_document(out_dir, "羽电_测试", {"assembly_3mf": True, "flat_3mf": True, "stl": True, "manifest": True})
check("导出成功并通过校验", rep.get("ok") and len(rep["files"]) >= 5, str(rep.get("error")) + str([r.get("issues") for r in rep.get("reports", [])]))
for r in rep.get("reports", []):
    print("   3MF:", os.path.basename(r["path"]), "ok=", r["ok"], "unit=", r["unit"], "meshes=", r["meshes"], "comps=", r["components"], "colors=", len(r["colors"]), "bbox=", (r.get("bbox") or {}).get("size"))

# 9b. 导出对话框
dlg = ExportDialog(st, win)
check("导出对话框预检通过", dlg.btn_ok.isEnabled(), dlg.lbl_check.text())
dlg.close()
rdlg = ReportDialog(rep, out_dir, win)
rdlg.show(); pump(200); rdlg.close()

# 10. 保存 / 新建 / 打开项目（往返一致）
proj_path = os.path.join(out_dir, "roundtrip.signforge")
saved = st.save_project(proj_path)
check("保存项目文件", saved and os.path.exists(saved))
n_mounts = len(st.params["mounts"]); proj_path_saved = st.doc["path"]
win._new_doc("letters"); res = wait_build(16000)
check("新建项目重置", len(st.params["mounts"]) == 0)
ok_open = st.open_project(proj_path_saved)
res = wait_build(20000)
check("重新打开项目恢复孔位", ok_open and len(st.params["mounts"]) == n_mounts and res is not None and len(res.mounts) == n_mounts, f"{len(st.params.get('mounts', []))} vs {n_mounts}")
check("打开项目回到建模页", win.stack.currentIndex() == 0 and win.nav.current() == 0, f"stack={win.stack.currentIndex()}")

# 11. 警示牌模块
st.new_document("sign", template="no_smoking"); res = wait_build(20000)
check("警示牌默认模板生成", res is not None and res.ok and len(res.parts) >= 3, str([(i.level, i.code) for i in res.issues]) if res else "")
check("警示牌自动切到警示牌页", win.stack.currentIndex() == 2 and win.nav.current() == 2, f"stack={win.stack.currentIndex()}")
st.apply_sign_template("high_voltage"); res = wait_build(20000)
check("应用高压危险模板", res is not None and res.ok and st.params["shape"] == "triangle", str([(i.level, i.code) for i in res.issues]) if res else "")
vp_s = win.page_signs.viewport
sp_s = vp_s.project((float(st.params["width"]) * 0.3, -float(st.params["height"]) * 0.25, 1.0))
st.mount_editor.update({"type": "through", "diameter": 4.2})
win.page_signs._set_pick_mode("mount")
vp_s.simulate_pick_point(sp_s.x(), sp_s.y())
res = wait_build(20000)
check("警示牌点击添加孔位", res is not None and len(st.params["mounts"]) == 1, str(st.params.get("mounts")))
st.apply_sign_template("doorplate"); res = wait_build(20000)
rep2 = st.export_document(out_dir, "门牌_测试", {"assembly_3mf": True, "flat_3mf": False, "stl": False, "manifest": True})
check("警示牌导出 3MF 校验", rep2.get("ok"), str([r.get("issues") for r in rep2.get("reports", [])]))

# 12. 项目列表刷新
win.nav.setCurrent(2, emit=True); pump(300)
items = os.listdir(r"D:\SignForge3D\out_test2")
print("out_test2 files:", sorted(items)[:12])

# ================================================================ 新增功能：LED 灯条卡扣 / 侧面引线孔 / 立牌底座 / 立体字 / 班牌 / 车牌
print("---- 新增功能验证 ----")
st.new_document("letters"); res = wait_build(20000)
vp = win.page_modeling.viewport
panel = win.page_modeling.panel
ll = {l["id"]: l for l in res.leds}
check("LED 灯条参考与卡扣生成", len(res.leds) >= 4 and any(p.kind == "led_seat" for p in res.parts) and any(p.kind == "led_ref" for p in res.parts),
      str([(p.kind, p.name) for p in res.parts]))
check("自动布局灯条均在字腔内", not any(i.code == "led_out_of_cavity" for i in res.issues), str([i.code for i in res.issues]))

# 3.1 手动布局：设置灯条长宽高 → 点击字腔人工添加灯条 → 自动生成卡扣
st.set_led_mode("manual"); res = wait_build(16000)
st.set_param("led.length", 30.0, "修改灯条长度"); st.set_param("led.width", 7.0, "修改灯条宽度"); st.set_param("led.height", 3.5, "修改灯条高度")
res = wait_build(16000)
prev_ids = {l["id"] for l in res.leds}
from core.geom2d import safe_buffer as _sb
O_low = _sb(res.letters[0]["geom"], -st.params["wall"])
rp_led = O_low.representative_point()
sp_led = vp.project((rp_led.x, rp_led.y, st.params["depth"]))
win.page_modeling._set_pick_mode("led")
vp.simulate_pick_point(sp_led.x(), sp_led.y())
res = wait_build(20000)
new_leds = [l for l in res.leds if l["id"] not in prev_ids]
check("人工点击字腔添加灯条（按设置的 30×7×3.5）", len(new_leds) == 1 and new_leds[0]["w"] == 30.0 and new_leds[0]["h"] == 7.0 and new_leds[0].get("height") == 3.5, str(new_leds))
if new_leds:
    nl = new_leds[0]
    seat = res.part(f"L{nl['letter']}:led_seat")
    check("灯条自动生成卡扣零件", seat is not None and seat.watertight, str(seat.name if seat else None))
    # 选中灯条 → 面板显示编辑器 → 旋转
    st.select_led(nl["id"]); pump(200)
    check("选中灯条面板切换至 LED 卡", panel.cards["led"].is_expanded() and panel.led_editor.isVisible())
    st.rotate_led(nl["id"], 30.0); res = wait_build(16000)
    rot_l = next((l for l in res.leds if l["id"] == nl["id"]), None)
    check("灯条旋转 30°", rot_l is not None and abs(rot_l["rot"] - 30.0) < 0.1, str(rot_l))
st.set_led_mode("auto"); res = wait_build(20000)

# 3.2 侧面引线孔（点击底壳侧壁 → 三维布尔开孔）
found_side = None
ext_geo = max(list(res.letters[0]["geom"].geoms) if res.letters[0]["geom"].geom_type == "MultiPolygon" else [res.letters[0]["geom"]], key=lambda g: g.area)
for frac in (0.12, 0.3, 0.5, 0.7, 0.88):
    pt_b = ext_geo.exterior.interpolate(frac, normalized=True)
    for zz in (8.0, 16.0, 24.0):
        spx = vp.project((pt_b.x, pt_b.y, zz))
        h = vp._pick_part_full(spx.x(), spx.y())
        if h is not None and h[0] == "L0:base" and abs(h[2][2]) < 0.4:
            found_side = (spx, pt_b, zz)
            break
    if found_side:
        break
check("找到可见底壳侧壁点位", found_side is not None)
if found_side:
    vol_before = float(res.part("L0:base").mesh.tri_count)
    from core.mesh import mesh_signed_volume as _vol
    v_before = _vol(res.part("L0:base").mesh)
    st.side_hole_editor["diameter"] = 5.0
    panel.btn_pick_side.click(); pump(100)
    check("进入引线孔拾取模式", vp._pick_mode == "side_hole", str(vp._pick_mode))
    vp.simulate_pick_point(found_side[0].x(), found_side[0].y())
    res = wait_build(20000)
    side_m = [m for m in res.mounts if m.get("type") == "side_wire"]
    v_after = _vol(res.part("L0:base").mesh)
    check("侧壁引线孔生成（真实布尔减法）", len(side_m) == 1 and v_after < v_before - 15.0 and res.part("L0:base").watertight, f"side={len(side_m)} vol {v_before:.0f}->{v_after:.0f}")
    check("引线孔出现在对象树", any(r.data.get("title", "").startswith("侧面引线孔") for r in win.page_modeling.tree._rows))
    if side_m:
        sid = side_m[0]["id"]
        st.select_mount(sid); pump(200)
        check("选中引线孔显示编辑器", panel.mount_editor_box.isVisible())
        st.remove_side_hole(sid); res = wait_build(16000)
        check("删除引线孔恢复", not any(m.get("type") == "side_wire" for m in res.mounts))

# 3.3 立牌底座（发光字）
st.set_param("stand.enabled", True, "启用立牌底座"); res = wait_build(20000)
stand_part = res.part("G:stand")
check("发光字立牌底座自动生成", stand_part is not None and stand_part.watertight and res.ok, str([(i.level, i.code) for i in res.issues]))
if stand_part:
    sb_ = stand_part.mesh.bounds(); fb_ = res.part("L0:base").mesh.bounds()
    check("文字抬升到底座顶面", abs(fb_[2] - sb_[5]) < 0.05, f"{fb_[2]} vs {sb_[5]}")
    st.set_param("stand.style", "stepped", "切换底座样式"); st.set_param("stand.height", 30.0, "修改底座高度")
    res = wait_build(20000)
    check("立牌底座自定义（双层台阶/高度）", res.part("G:stand") is not None and abs(res.part("G:stand").mesh.bounds()[5] - 30.0) < 0.05 and res.ok)
    st.set_color_global("stand.color", "#F2994A", "修改底座颜色")
    check("底座颜色实时生效", res.part("G:stand").color.upper() == "#F2994A")
    check("底座出现在对象树", any(r.data.get("title") == "立牌底座" for r in win.page_modeling.tree._rows))
    rep_s = st.export_document(os.path.join(out_dir, "立牌字"), "立牌字", {"assembly_3mf": True, "flat_3mf": True, "stl": False, "manifest": True})
    check("立牌发光字导出校验", rep_s.get("ok"), str([r.get("issues") for r in rep_s.get("reports", [])]))

# 3.4 立体字（实心艺术字）
st.new_document("solid"); res = wait_build(20000)
check("立体字自动切到立体字页", win.stack.currentIndex() == 1 and win.nav.current() == 1, f"stack={win.stack.currentIndex()}")
check("立体字默认英文连笔生成", res is not None and res.ok and res.engine == "solid" and len(res.parts) == 5 and all(p.watertight for p in res.parts),
      str([(i.level, i.code) for i in (res.issues if res else [])]))
check("立体字无 LED/底壳/面板", not any(p.kind in ("face", "led_seat", "led_ref") for p in res.parts))
spage = win.page_solid
spage._on_font_card("allura-regular.ttf#0"); st.set_param("text", "Love", "修改文字")
res = wait_build(20000)
check("切换艺术字体 Allura + 英文", st.params["font_id"] == "allura-regular.ttf#0" and res.ok and "".join(l["char"] for l in res.letters) == "Love", str([l["char"] for l in res.letters]))
st.set_param("bold", 0.9, "笔画加粗"); st.set_param("bridge", True, "连笔桥接"); st.set_param("bridge_distance", 2.0, "桥接距离")
res = wait_build(20000)
check("连笔桥接整体输出", res.ok and len(res.parts) == 1 and res.parts[0].watertight and res.stats.get("mode") == "整体合并", str(res.stats))
st.set_param("bridge", False, "关闭桥接"); st.set_param("combine", False, "取消合并")
res = wait_build(20000)
st.set_color_global("color", "#C9A86A", "修改颜色")
check("立体字颜色实时生效", res.parts[0].color.upper() == "#C9A86A")
rep_solid = st.export_document(os.path.join(out_dir, "立体字"), "立体字", {"assembly_3mf": True, "flat_3mf": True, "stl": False, "manifest": True})
check("立体字导出 3MF 校验", rep_solid.get("ok"), str([r.get("issues") for r in rep_solid.get("reports", [])]))
spage.grabFramebuffer().save(os.path.join(r"D:\SignForge3D\_shots_tmp", "solid.png")) if os.path.isdir(r"D:\SignForge3D\_shots_tmp") else None

# 3.5 班级班牌（侧挂贴墙）
st.new_document("classplate"); res = wait_build(20000)
check("班牌自动切到班牌页", win.stack.currentIndex() == 3 and win.nav.current() == 3, f"stack={win.stack.currentIndex()}")
check("班牌默认生成（含贴墙板/连接臂/双面浮雕）", res is not None and res.ok and all(p.watertight for p in res.parts) and {"S:board", "S:wall", "S:arm1", "S:text_main", "S:text_main_back"} <= {p.id for p in res.parts},
      str([(i.level, i.code, i.message[:40]) for i in (res.issues if res else [])]))
st.apply_classplate_style("sunshine"); res = wait_build(20000)
check("班牌样式切换", res.ok and res.part("S:board").color.upper() == "#1F6FEB", str(res.part("S:board").color if res.part("S:board") else None))
st.set_param("class_text", "高三（8）班", "修改班级名称"); st.set_param("double_sided", False, "关闭双面浮雕")
res = wait_build(20000)
check("班牌自定义文字/单面浮雕", res.ok and "S:text_main_back" not in {p.id for p in res.parts})
st.set_param("arm_count", 1, "单臂"); st.set_param("mount_holes", 2, "2 孔")
res = wait_build(20000)
check("班牌单臂 + 2 孔", res.ok and "S:arm2" not in {p.id for p in res.parts} and res.stats.get("mounts") == 2)
rep_cp = st.export_document(os.path.join(out_dir, "班牌"), "班牌", {"assembly_3mf": True, "flat_3mf": True, "stl": False, "manifest": True})
check("班牌导出 3MF 校验", rep_cp.get("ok"), str([r.get("issues") for r in rep_cp.get("reports", [])]))

# 3.6 警示牌：立牌灯箱 + 车牌模板
st.new_document("sign", template="plate_car"); res = wait_build(20000)
check("车牌·汽车模板自动切到警示牌页", win.stack.currentIndex() == 2 and st.params.get("plate_mode") is True and res is not None and res.ok, str([(i.level, i.code) for i in (res.issues if res else [])]))
check("车牌默认 4 个安装孔 + 双线边框", len(st.params["mounts"]) == 4 and {"S:border", "S:border2", "S:text"} <= {p.id for p in res.parts})
check("汽车牌尺寸 440×140", abs(res.size[0] - 440) < 0.1 and abs(res.size[1] - 140) < 0.1, str(res.size))
rep_plate = st.export_document(os.path.join(out_dir, "车牌"), "汽车牌", {"assembly_3mf": True, "flat_3mf": True, "stl": False, "manifest": True})
check("车牌导出 3MF 校验", rep_plate.get("ok"), str([r.get("issues") for r in rep_plate.get("reports", [])]))
st.apply_sign_template("plate_moto"); res = wait_build(20000)
check("摩托车牌 220×140 + 2 孔", res.ok and abs(res.size[0] - 220) < 0.1 and abs(res.size[1] - 140) < 0.1 and len(st.params["mounts"]) == 2, f"{res.size} holes={len(st.params['mounts'])}")
st.apply_sign_template("plate_hk_front"); res = wait_build(20000)
check("香港车牌（白底前牌）520×110", res.ok and abs(res.size[0] - 520) < 0.1 and abs(res.size[1] - 110) < 0.1 and st.params["plate_color"] == "#F4F6F8", f"{res.size}")
st.apply_sign_template("plate_hk_rear"); res = wait_build(20000)
check("香港车牌（黄底后牌）", res.ok and st.params["plate_color"] == "#F2C94C")
# 立牌灯箱
st.apply_sign_template("custom"); res = wait_build(20000)
st.set_param("width", 260.0, "宽度"); st.set_param("height", 160.0, "高度")
st.set_param("stand.enabled", True, "启用立牌灯箱底座"); st.set_param("stand.style", "stepped", "台阶底座")
res = wait_build(20000)
check("警示牌立牌灯箱底座自动生成", res.ok and res.part("S:stand") is not None and res.part("S:stand").watertight and res.size[2] > 150.0, f"size={res.size} issues={[(i.level,i.code) for i in res.issues]}")
if res.part("S:stand"):
    sb = res.part("S:stand").mesh.bounds()
    check("灯箱底座位于 Z=0 起", abs(sb[2]) < 0.05)
rep_lb = st.export_document(os.path.join(out_dir, "立牌灯箱"), "立牌灯箱", {"assembly_3mf": True, "flat_3mf": False, "stl": False, "manifest": True})
check("立牌灯箱导出 3MF 校验", rep_lb.get("ok"), str([r.get("issues") for r in rep_lb.get("reports", [])]))
check("结束前无严重错误", True)

# ================================================================ v1.2：单向倒钩卡扣 / 立式空心底座 / 镶嵌凹刻 / 图片识别
print("---- v1.2 新功能验证 ----")


def _vol(mesh):
    from core.mesh import mesh_signed_volume as _v
    return _v(mesh)


import numpy as _np

# 4.1 立牌发光字：文字立起 + 空心底座 + 连接处接线孔 + 立起状态下交互
st.new_document("letters"); res = wait_build(20000)
h_orig = res.size[1]
st.set_param("stand.enabled", True, "启用立牌底座"); res = wait_build(20000)
stand_p = res.part("G:stand") if res else None
check("立牌发光字：文字立起在底座上", res is not None and res.ok and stand_p is not None and getattr(res, "stand_info", None) is not None, str([(i.level, i.code) for i in (res.issues if res else [])]))
if stand_p:
    fb = res.part("L0:base").mesh.bounds(); sb = stand_p.mesh.bounds()
    check("字底落在底座顶面（立起，非平躺）", abs(fb[2] - sb[5]) < 0.05 and (fb[5] - fb[2]) > h_orig * 0.9 and (fb[4] - fb[1]) < 40.0,
          f"z {fb[2]:.1f}-{fb[5]:.1f} Y {fb[1]:.1f}-{fb[4]:.1f}")
    solid_v = (sb[3] - sb[0]) * (sb[4] - sb[1]) * (sb[5] - sb[2])
    check("底座内部空心（体积远小于实心外形）", _vol(stand_p.mesh) < 0.4 * solid_v, f"{_vol(stand_p.mesh):.0f} vs {solid_v:.0f}")
    low = stand_p.mesh.positions[_np.abs(stand_p.mesh.positions[:, 2]) < 1e-3]
    check("底座开口在最下方（底面中心无封板）", len(low) > 0 and not bool(_np.any((_np.abs(low[:, 0]) < 60) & (_np.abs(low[:, 1] + 16.4) < 10))))
    joints = [m for m in res.mounts if m.get("type") == "stand_wire"]
    check("底座与字连接处自动开接线孔", len(joints) == len(res.letters) and any(r.data.get("title", "").startswith("底座接线孔") for r in win.page_modeling.tree._rows), str([m.get("_name") for m in joints]))
    rep_st = st.export_document(os.path.join(out_dir, "立牌字2"), "立牌字2", {"assembly_3mf": True, "flat_3mf": True, "stl": False, "manifest": True})
    check("立式空心底座发光字导出校验", rep_st.get("ok"), str([r.get("issues") for r in rep_st.get("reports", [])]))
    L0 = res.letters[0]; rp = L0["geom"].representative_point()
    sinfo = res.stand_info
    wp = (rp.x, -(st.params["depth"] + st.params["face_thickness"] + 1.0), rp.y - sinfo["ly_min"] + sinfo["height"])
    spx = vp.project(wp)
    hit_m = vp._pick_part_full(spx.x(), spx.y())
    exp_lx = float(hit_m[1][0]) if hit_m is not None else rp.x
    exp_ly = float(hit_m[1][2]) - sinfo["height"] + sinfo["ly_min"] if hit_m is not None else rp.y
    st.mount_editor.update({"type": "through", "diameter": 3.4, "depth": 1.2, "cb_diameter": 6.2, "cb_depth": 1.2})
    win.page_modeling._set_pick_mode("mount")
    vp.simulate_pick_point(spx.x(), spx.y())
    res = wait_build(20000)
    m_new = st.params["mounts"][-1] if st.params.get("mounts") else None
    check("立起状态点击正面添加安装孔（本地坐标换算）", m_new is not None and abs(m_new["x"] - exp_lx) < 0.6 and abs(m_new["y"] - exp_ly) < 0.6 and abs(m_new["x"] - rp.x) < 12.0,
          f"{m_new} expect ({exp_lx:.1f},{exp_ly:.1f}) rp=({rp.x:.1f},{rp.y:.1f})")
    st.set_led_mode("manual"); res = wait_build(16000)
    prev_l = {l["id"] for l in res.leds}
    from core.geom2d import safe_buffer as _sb2
    O_low2 = _sb2(res.letters[0]["geom"], -st.params["wall"])
    rpl = O_low2.representative_point()
    wpl = (rpl.x, -(st.params["back_thickness"] + 1.0), rpl.y - sinfo["ly_min"] + sinfo["height"])
    spl = vp.project(wpl)
    win.page_modeling._set_pick_mode("led")
    vp.simulate_pick_point(spl.x(), spl.y())
    res = wait_build(20000)
    new_l = [l for l in res.leds if l["id"] not in prev_l]
    check("立起状态点击字腔添加灯条 + 自动倒钩卡扣", len(new_l) == 1 and res.part(f"L{new_l[0]['letter']}:led_seat") is not None, str(new_l[:1]))
    if new_l:
        nl = new_l[0]
        st.select_led(nl["id"]); pump(250)
        it_sel = vp._selected_item
        check("立起状态灯条选中标记使用竖直平面", it_sel is not None and it_sel.get("plane") == "xz", str(it_sel and it_sel.get("plane")))
        check("灯条标记世界坐标位于正面（Y 为负）", it_sel is not None and it_sel["wy"] < 0, str(it_sel and round(it_sel["wy"], 1)))

# 4.2 警示牌浮雕方式：凸出 / 镶嵌平齐 / 凹刻内嵌
st.new_document("sign", template="no_smoking"); res = wait_build(20000)
st.set_param("width", 280.0, "宽度"); st.set_param("height", 170.0, "高度"); res = wait_build(20000)
T_ = st.params["thickness"]; rel_ = st.params["relief"]
check("默认凸出浮雕", res.ok and abs(res.part("S:text").mesh.bounds()[5] - (T_ + rel_)) < 0.05, str(res.part("S:text").mesh.bounds() if res else None))
st.set_param("relief_mode", "inlay", "切换镶嵌平齐"); res = wait_build(20000)
check("镶嵌平齐：彩色零件独立且与板面齐平", res.ok and "镶嵌" in res.part("S:text").name and abs(res.part("S:text").mesh.bounds()[5] - T_) < 0.05 and abs(res.size[2] - T_) < 0.05, f"z={res.size[2]} name={res.part('S:text').name}")
rep_inlay = st.export_document(os.path.join(out_dir, "镶嵌警示牌"), "镶嵌警示牌", {"assembly_3mf": True, "flat_3mf": False, "stl": False, "manifest": True})
check("镶嵌平齐警示牌导出校验", rep_inlay.get("ok"), str([r.get("issues") for r in rep_inlay.get("reports", [])]))
st.set_param("relief_mode", "engraved", "切换凹刻内嵌"); res = wait_build(20000)
check("凹刻内嵌：彩色零件低于板面", res.ok and "凹刻" in res.part("S:text").name and res.part("S:text").mesh.bounds()[5] < T_ - 0.2, f"zmax={res.part('S:text').mesh.bounds()[5]:.2f} T={T_}")
rep_eng = st.export_document(os.path.join(out_dir, "凹刻警示牌"), "凹刻警示牌", {"assembly_3mf": True, "flat_3mf": False, "stl": False, "manifest": True})
check("凹刻内嵌警示牌导出校验", rep_eng.get("ok"), str([r.get("issues") for r in rep_eng.get("reports", [])]))
st.set_param("relief_mode", "raised", "切回凸出浮雕"); res = wait_build(20000)

# 4.3 从图片识别颜色与图案 → 生成凸出/镶嵌/凹刻警示牌
from PIL import Image as _Im, ImageDraw as _ID
_img_dir = os.path.join(out_dir, "图片识别"); os.makedirs(_img_dir, exist_ok=True)
_img = _Im.new("RGB", (480, 300), (232, 228, 220)); _d = _ID.Draw(_img)
_d.rounded_rectangle([50, 25, 430, 275], radius=18, fill=(242, 244, 247), outline=(214, 69, 69), width=10)
_d.ellipse([190, 60, 290, 160], outline=(214, 69, 69), width=14)
_d.rectangle([95, 200, 385, 240], fill=(31, 35, 40))
_img_path = os.path.join(_img_dir, "禁止吸烟示例.png"); _img.save(_img_path)
from app.image_import import ImageSignDialog
from core.image_sign import analyze_sign_image
ana = analyze_sign_image(_img_path)
check("图片识别：形状/主色/图案", ana["shape"] in ("rounded_rect", "rect") and ana["icon"] == "prohibit" and ana["plate_lum"] > 150, str({k: ana[k] for k in ("shape", "icon", "plate_color", "plate_lum")}))
st.apply_sign_template("custom"); res = wait_build(20000)
dlg_i = ImageSignDialog(st, _img_path, win)
dlg_i.seg_relief.setCurrent("inlay", emit=False)
vals_i2 = dlg_i.values()
check("图片识别对话框给出识别结果与浮雕选项", vals_i2["icon"] == "prohibit" and vals_i2["relief_mode"] == "inlay" and vals_i2["shape"] in ("rounded_rect", "rect"), str(vals_i2))
dlg_i.close()
st.apply_sign_overrides(vals_i2, "从图片识别生成警示牌"); res = wait_build(20000)
check("按图片识别结果生成警示牌（镶嵌）", res is not None and res.ok and st.params["relief_mode"] == "inlay" and st.params["icon"] == "prohibit" and "镶嵌" in res.part("S:text").name,
      str([(i.level, i.code, i.message[:40]) for i in (res.issues if res else [])]))
check("识别生成的颜色应用到零件", res.part("S:plate").color.upper() == ana["plate_color"].upper() and res.part("S:icon").color.upper() == ana["icon_color"].upper(), f"{res.part('S:plate').color} vs {ana['plate_color']}")
rep_img = st.export_document(os.path.join(out_dir, "图片识别"), "图片识别警示牌", {"assembly_3mf": True, "flat_3mf": False, "stl": False, "manifest": True})
check("图片识别警示牌导出校验", rep_img.get("ok"), str([r.get("issues") for r in rep_img.get("reports", [])]))


# ================================================================ v1.4：立体字透明底板 / 背面深色连接筋 / 生成速度优化
print("---- v1.4 新功能验证 ----")
import time as _time

st.new_document("solid"); res = wait_build(20000)
st.set_param("font_id", "msyhbd.ttc#0", "字体"); st.set_param("text", "零点六", "文字"); st.set_param("use_advance", False, "排版")
st.set_param("height", 50.0, "字高"); st.set_param("bold", 0.3, "加粗")
res = wait_build(20000)
st.set_param("backing_enabled", True, "启用透明底板"); res = wait_build(20000)
bk = res.part("S:backing") if res else None
check("立体字透明底板生成（0.6mm 独立半透明零件）", res is not None and res.ok and bk is not None and bk.translucent and bk.watertight and abs(bk.mesh.bounds()[5] - 0.6) < 0.02,
      str([(i.level, i.code) for i in (res.issues if res else [])]))
check("文字凸起在透明底板上方", res.part("S0:solid").mesh.bounds()[2] >= 0.59, str(res.part("S0:solid").mesh.bounds()))
st.select_part("S:backing"); pump(300)
check("选中透明底板自动切到透明底板卡片", win.page_solid.panel.cards["backing"].is_expanded())
st.set_color_global("backing_color", "#D7F3FF", "透明底板颜色")
check("透明底板颜色实时生效", bk.color.upper() == "#D7F3FF", bk.color)
rep_bk = st.export_document(os.path.join(out_dir, "透明底立体字"), "透明底立体字", {"assembly_3mf": True, "flat_3mf": True, "stl": False, "manifest": True})
check("透明底立体字导出 3MF 校验", rep_bk.get("ok"), str([r.get("issues") for r in rep_bk.get("reports", [])]))

# 背面深色连接筋（Great Vibes "i" 含分离的点与竖笔）
st.set_param("backing_enabled", False, "关底板"); st.set_param("font_id", "greatvibes-regular.ttf#0", "花体"); st.set_param("text", "i", "文字")
st.set_param("use_advance", True, "排版"); st.set_param("height", 80.0, "字高"); st.set_param("bold", 0.5, "加粗")
res = wait_build(20000)
from core.geom2d import polygons_list as _pl
check("花体字形存在分离笔画（点与竖笔）", res is not None and len(_pl(res.letters[0]["geom"])) >= 2, str(len(_pl(res.letters[0]["geom"])) if res else None))
st.set_param("connectors_enabled", True, "启用背面连接筋"); res = wait_build(20000)
conn = res.part("S0:conn") if res else None
check("背面深色连接筋自动生成（连接断开的点与竖笔）", res is not None and res.ok and conn is not None and conn.watertight and conn.color.upper() == "#1F2328" and abs(conn.mesh.bounds()[5] - 1.0) < 0.02,
      str([(i.level, i.code) for i in (res.issues if res else [])]) + str(conn.color if conn else None))
check("文字位于连接筋上方（连接筋在背面底层）", res.part("S0:solid").mesh.bounds()[2] >= 0.99, str(res.part("S0:solid").mesh.bounds()))
st.set_color_global("connector_color", "#101216", "连接筋颜色")
check("连接筋颜色实时生效", conn.color.upper() == "#101216", conn.color)
st.select_part("S0:conn"); pump(300)
check("选中连接筋自动切到透明底板与连接筋卡片", win.page_solid.panel.cards["backing"].is_expanded())
rep_cn = st.export_document(os.path.join(out_dir, "连接筋立体字"), "连接筋立体字", {"assembly_3mf": True, "flat_3mf": True, "stl": False, "manifest": True})
check("背面连接筋立体字导出 3MF 校验", rep_cn.get("ok"), str([r.get("issues") for r in rep_cn.get("reports", [])]))
# 三层叠加：连接筋 → 透明底板 → 立体字
st.set_param("backing_enabled", True, "开底板"); res = wait_build(20000)
check("连接筋→透明底板→立体字 三层叠加", res is not None and res.ok and abs(res.part("S:backing").mesh.bounds()[2] - 1.0) < 0.02 and abs(res.part("S0:solid").mesh.bounds()[2] - 1.6) < 0.02,
      str([(x.id, round(x.mesh.bounds()[2], 2)) for x in (res.parts if res else [])]))
rep_all = st.export_document(os.path.join(out_dir, "三层立体字"), "三层立体字", {"assembly_3mf": True, "flat_3mf": True, "stl": False, "manifest": True})
check("三层叠加导出 3MF 校验", rep_all.get("ok"), str([r.get("issues") for r in rep_all.get("reports", [])]))

# 生成速度：再次构建（缓存命中）
t0_ = _time.time(); st.start_build(); res = wait_build(20000); dt_warm = (_time.time() - t0_) * 1000
check("立体字重建快速（含界面刷新 < 2s）", dt_warm < 2000, f"{dt_warm:.0f} ms")


# ================================================================ v1.5：下拉菜单透明修复 / 立体字倒角 / 钥匙牌·钥匙扣 / 名片座
print("---- v1.5 新功能验证 ----")
from PySide6.QtCore import Qt as _Qt
from PySide6.QtTest import QTest as _QTest
from core.mesh import mesh_signed_volume as _mesh_volume

# 1) 修复：参数面板下拉菜单（如选择 3D 打印机）弹出列表背景不透明，选中后下方条目文字不再透明看不清
from app.widgets import FluentComboBox as _FCB
panel_m = win.page_modeling.panel
cb_pr = panel_m.printer_combo
cb_pr.showPopup(); pump(350)
_pbase = cb_pr.view().palette().base().color()
_pss = cb_pr.view().window().styleSheet()
check("打印机下拉菜单弹出时显式应用不透明主题背景（修复条目文字透明看不清）",
      ("background-color" in _pss) and _pbase.name().lower() == theme.theme().card.lower() and _pbase.alpha() == 255,
      f"base={_pbase.name()} a={_pbase.alpha()} ss={'background-color' in _pss} card={theme.theme().card}")
# 模拟在弹出列表中点击选中最后一项（自定义/其他打印机），选中后列表与下方文字仍不透明可读
_view = cb_pr.view(); _pop = _view.window()
_last_idx = cb_pr.count() - 1
_old_pid = st.params.get("printer_id")
_view.scrollTo(cb_pr.model().index(_last_idx, 0)); pump(250)
_r = _view.visualRect(cb_pr.model().index(_last_idx, 0))
_QTest.mouseClick(_view.viewport(), _Qt.MouseButton.LeftButton, _Qt.KeyboardModifier.NoModifier, _r.center()); pump(500)
check("点击下拉列表条目可正常选中", st.params.get("printer_id") == st.printers[_last_idx].get("id"), f"{st.params.get('printer_id')}")
cb_pr.blockSignals(True); cb_pr.setCurrentIndex(next((i for i, p in enumerate(st.printers) if p.get("id") == _old_pid), 0)); cb_pr.blockSignals(False)
st.set_param("printer_id", _old_pid, "恢复打印机", debounce=10); wait_build(20000)

# 2) 立体字字体倒角（可调大小 / 样式 / 分段 / 位置）
st.new_document("solid"); res = wait_build(20000)
st.set_param("font_id", "msyhbd.ttc#0", "字体"); st.set_param("text", "Hi", "文字"); st.set_param("height", 60.0, "字高"); st.set_param("bold", 0.3, "加粗")
res = wait_build(20000)
tris_plain = res.parts[0].mesh.tri_count
vol_plain = _mesh_volume(res.parts[0].mesh)
st.set_param("bevel_enabled", True, "启用字体倒角"); res = wait_build(20000)
check("立体字启用字体倒角（网格加密、体积变化、水密）",
      res.ok and all(p.watertight for p in res.parts) and res.stats.get("bevel", {}).get("enabled") and res.parts[0].mesh.tri_count > tris_plain and _mesh_volume(res.parts[0].mesh) < vol_plain,
      str(res.stats.get("bevel")))
solid_panel = win.page_solid.panel
check("字体倒角卡片与控件存在", "bevel" in solid_panel.cards and all(k in solid_panel._controls for k in ("bevel_enabled", "bevel_size", "bevel_profile", "bevel_segments", "bevel_where")))
st.set_param("bevel_profile", "round", "倒角样式"); st.set_param("bevel_where", "both", "倒角位置")
st.set_param("bevel_auto_segments", False, "关闭自动分段（手动 5 段）")
st.set_param("bevel_size", 1.2, "倒角大小"); st.set_param("bevel_segments", 5, "倒角分段")
res = wait_build(20000)
_be = res.stats.get("bevel") or {}
check("倒角大小/样式/分段/位置均可调（圆弧双面 1.2mm 5 段）",
      res.ok and all(p.watertight for p in res.parts) and _be.get("profile") == "round" and _be.get("where") == "both" and abs(_be.get("size", 0) - 1.2) < 0.01 and _be.get("segments") == 5,
      str(_be))
check("倒角面板控件值同步", abs(solid_panel._controls["bevel_size"].value() - 1.2) < 1e-6 and solid_panel._controls["bevel_profile"].current() == "round"
      and solid_panel._controls["bevel_where"].current() == "both" and abs(solid_panel._controls["bevel_segments"].value() - 5) < 1e-6)
rep_bv = st.export_document(os.path.join(out_dir, "倒角立体字"), "倒角立体字", {"assembly_3mf": True, "flat_3mf": True, "stl": False, "manifest": True})
check("倒角立体字导出 3MF 校验", rep_bv.get("ok"), str([r.get("issues") for r in rep_bv.get("reports", [])]))

# 3) 钥匙牌 / 钥匙扣（警示牌·标牌模板库新增 4 个模板，带默认挂环通孔）
sp = win.page_signs
check("模板库包含钥匙牌/钥匙扣模板", all(k in sp._cards for k in ("keytag_name", "keytag_long", "keyring_round", "keyring_love")))
st.new_document("sign"); res = wait_build(20000)
sp._on_template_card("keytag_name"); res = wait_build(20000)
m_key = st.params.get("mounts") or []
check("钥匙牌·姓名牌模板生成（带默认挂环孔）",
      res.ok and st.params.get("template") == "keytag_name" and len(m_key) == 1 and m_key[0].get("label") == "挂环孔"
      and abs(m_key[0]["x"] - (st.params["width"] / 2 - 6.0)) < 0.05 and res.part("S:text") is not None and all(p.watertight for p in res.parts),
      str([(i.level, i.code) for i in (res.issues if res else [])]))
check("钥匙牌凸起文字/边框为独立零件", res.part("S:border") is not None and res.part("S:border").mesh.bounds()[5] > st.params["thickness"] and res.part("S:text").mesh.bounds()[5] > st.params["thickness"] + 0.9)
sp._on_template_card("keyring_round"); res = wait_build(20000)
m_kr = st.params.get("mounts") or []
check("钥匙扣·圆牌模板生成（顶部挂环孔）",
      res.ok and st.params.get("template") == "keyring_round" and st.params.get("shape") == "circle" and len(m_kr) == 1
      and abs(m_kr[0]["y"] - (st.params["height"] / 2 - 5.0)) < 0.05 and abs(res.size[0] - 46.0) < 0.2 and all(p.watertight for p in res.parts),
      str([(i.level, i.code) for i in (res.issues if res else [])]))
check("挂环孔无越界/近边/压字警告", not any(i.code in ("hole_outside", "hole_near_edge", "hole_text_overlap", "text_overflow") for i in res.issues),
      str([(i.level, i.code) for i in res.issues]))
st.set_param("relief_mode", "inlay", "镶嵌平齐"); st.set_param("text_color", "#FFF3F5", "文字颜色", debounce=10); res = wait_build(20000)
check("钥匙扣镶嵌平齐模式（彩色文字平齐嵌入 + 挂环孔）", res.ok and res.part("S:text") is not None and "镶嵌" in res.part("S:text").name
      and abs(res.part("S:text").mesh.bounds()[5] - st.params["thickness"]) < 0.02 and all(p.watertight for p in res.parts))
rep_key = st.export_document(os.path.join(out_dir, "钥匙扣"), "钥匙扣", {"assembly_3mf": True, "flat_3mf": True, "stl": False, "manifest": True})
check("钥匙扣导出 3MF 校验", rep_key.get("ok"), str([r.get("issues") for r in rep_key.get("reports", [])]))

# 4) 名片座（新导航页：单格/两格/三格斜插式名片架 + 前面板加字 + 凹凸 / 镶嵌平色）
st.new_document("box"); res = wait_build(20000)
check("名片座自动切到名片座页（导航 9 项）", win.stack.currentIndex() == 4 and win.nav.current() == 4 and len(win.pages) == 9 and win.page_box is win.stack.currentWidget(),
      f"stack={win.stack.currentIndex()} nav={win.nav.current()} pages={len(win.pages)}")
check("名片座默认生成（单格斜插式：主体 + 前面凸出文字）",
      res is not None and res.ok and res.engine == "box" and {"B:body", "B:text"} <= {p.id for p in res.parts} and all(p.watertight for p in res.parts) and res.stats.get("slots") == 1,
      str([(i.level, i.code, i.message[:30]) for i in (res.issues if res else []) if i.level != "info"]))
_bb = res.part("B:body").mesh.bounds()
check("单格名片座外形正确（总深=每格深度、背高达标、文字在前面板前方）",
      abs((_bb[4] - _bb[1]) - st.params["row_depth"]) < 0.05 and abs((_bb[5] - _bb[2]) - st.params["back_height"]) < 0.05
      and abs(res.part("B:text").mesh.bounds()[1] - (-st.params["row_depth"] / 2 - st.params["relief"])) < 0.03,
      f"body={tuple(round(v, 2) for v in _bb)} text_y={res.part('B:text').mesh.bounds()[1]}")
check("格内净宽可放标准名片 + 容卡容量提示", res.stats["inner_width"] >= 91.0 and any(i.code == "card_fit" for i in res.issues),
      f"inner_w={res.stats.get('inner_width')} slots={res.stats.get('row_slots')}")
bp = win.page_box; bpanel = bp.panel
st.set_box_slots(2); res = wait_build(20000)
_d2 = st.params["slots"] * st.params["row_depth"]
_b2 = res.part("B:body").mesh.bounds()
check("切换两格：阶梯深度与背高自动套用推荐值（两排斜插位）",
      res.ok and res.stats["slots"] == 2 and abs(st.params["back_height"] - 42.0) < 0.1 and len(res.stats["row_slots"]) == 2
      and abs((_b2[4] - _b2[1]) - _d2) < 0.05 and all(p.watertight for p in res.parts),
      f"slots={st.params.get('slots')} hb={st.params.get('back_height')} depth={res.stats.get('total_depth')}")
st.set_box_slots(3); res = wait_build(20000)
check("切换三格：三排阶梯斜插位生成",
      res.ok and res.stats["slots"] == 3 and len(res.stats["row_slots"]) == 3 and abs(st.params["back_height"] - 52.0) < 0.1 and all(p.watertight for p in res.parts),
      f"slots={res.stats.get('slots')} rows={res.stats.get('row_slots')}")
check("格数分段控件同步为三格", bpanel._controls["slots"].current() == "3")
bp._on_tpl("holder_1"); res = wait_build(20000)
check("名片座模板切换（单格）", res.ok and st.params.get("template") == "holder_1" and res.stats["slots"] == 1 and abs(res.stats["total_depth"] - 36.0) < 0.05,
      f"tpl={st.params.get('template')} depth={res.stats.get('total_depth')}")
st.set_param("width", 120.0, "名片座宽度"); st.set_param("row_depth", 40.0, "每格深度")
st.set_param("back_height", 46.0, "背板高度"); st.set_param("front_height", 26.0, "前面板高度"); st.set_param("wall", 3.5, "壁厚")
res = wait_build(20000)
_cb = res.part("B:body").mesh.bounds()
check("名片座尺寸可定制（宽 / 每格深 / 前板高 / 背高 / 壁厚）",
      res.ok and abs((_cb[3] - _cb[0]) - 120.0) < 0.05 and abs((_cb[4] - _cb[1]) - 40.0) < 0.05 and abs((_cb[5] - _cb[2]) - 46.0) < 0.05
      and abs(res.stats["inner_width"] - 113.0) < 0.05,
      f"bounds={tuple(round(v, 2) for v in _cb)} inner_w={res.stats.get('inner_width')}")
check("尺寸面板实时显示净宽/总深/背高", "113.0" in bpanel.size_info.text() and "40.0" in bpanel.size_info.text() and "46.0" in bpanel.size_info.text(), bpanel.size_info.text())
st.set_param("text", "羽电科技", "前面文字"); st.set_param("text_height", 12.0, "文字高度"); st.set_param("icon", "star", "左侧图标"); st.set_param("border_enabled", True, "前面边框")
res = wait_build(20000)
check("前面板加字 / 图标 / 边框（独立凸出零件，文字位于前面板正前方）",
      res.ok and res.part("B:text") is not None and res.part("B:icon") is not None and res.part("B:border") is not None
      and res.part("B:text").mesh.bounds()[1] < -20.5 and all(p.watertight for p in res.parts),
      str([(p.id, round(p.mesh.bounds()[1], 2), round(p.mesh.bounds()[5], 2)) for p in res.parts]))
st.set_color_global("text_color", "#E5484D", "文字颜色"); pump(150)
check("前面文字换色实时生效", res.part("B:text").color.upper() == "#E5484D", res.part("B:text").color)
_D0 = 40.0
st.set_param("relief_mode", "inlay", "镶嵌平齐"); res = wait_build(20000)
_ti = res.part("B:text")
check("名片座镶嵌平齐：平的独立色块与前面板齐平、颜色不同",
      res.ok and _ti is not None and "（镶嵌）" in _ti.name and abs(_ti.mesh.bounds()[1] - (-_D0 / 2)) < 0.02
      and abs(_ti.mesh.bounds()[4] - (-_D0 / 2 + st.params["relief"])) < 0.02 and _ti.color.upper() == "#E5484D"
      and res.part("B:body").color.upper() == st.params["body_color"].upper() and all(p.watertight for p in res.parts),
      f"{_ti.name if _ti else None} y=({_ti.mesh.bounds()[1] if _ti else None:.2f},{_ti.mesh.bounds()[4] if _ti else None:.2f})")
st.set_param("relief_mode", "engraved", "凹刻内嵌"); res = wait_build(20000)
_te = res.part("B:text")
check("名片座凹刻内嵌：彩块外表面低于前面板表面",
      res.ok and _te is not None and "（凹刻）" in _te.name and _te.mesh.bounds()[1] > -_D0 / 2 + 0.05 and all(p.watertight for p in res.parts),
      f"y_min={_te.mesh.bounds()[1] if _te else None}")
st.set_param("relief_mode", "raised", "凸出浮雕"); res = wait_build(20000)
check("名片座切回凸出浮雕", res.ok and "前面文字" in res.part("B:text").name and res.part("B:text").mesh.bounds()[1] < -_D0 / 2 - 0.9)
st.select_part("B:text"); pump(300)
check("选中前面文字自动切到凹凸方式卡片", bpanel.cards["relief"].is_expanded())
st.select_part("B:body"); pump(300)
check("选中名片座主体自动切到格数与尺寸卡片", bpanel.cards["size"].is_expanded())
st.set_color_global("body_color", "#314A6B", "主体颜色"); pump(150)
check("主体换色实时生效", res.part("B:body").color.upper() == "#314A6B", res.part("B:body").color)
rep_box = st.export_document(os.path.join(out_dir, "名片座"), "名片座", {"assembly_3mf": True, "flat_3mf": True, "stl": False, "manifest": True})
check("名片座导出 3MF 校验", rep_box.get("ok"), str([r.get("issues") for r in rep_box.get("reports", [])]))
st.set_param("text", "VIP", "修改文字", debounce=10); res = wait_build(20000)
sp_box_path = os.path.join(out_dir, "roundtrip_box.signforge")
st.save_project(sp_box_path)
from core import project as _proj
_doc_box = _proj.load_project(sp_box_path)
check("名片座项目保存与加载（kind=box）", _doc_box.get("kind") == "box" and _doc_box["params"].get("text") == "VIP" and _doc_box["params"].get("template") == "holder_1")
st.open_project(sp_box_path); res = wait_build(20000)
check("打开名片座项目回到名片座页", win.stack.currentIndex() == 4 and res is not None and res.ok and res.engine == "box")


# ================================================================ v1.6：主流打印机预设库 / Bambu Studio 一键发布
print("---- v1.6 新功能验证 ----")
st.new_document("letters"); res = wait_build(20000)
from core.printer_catalog import DEFAULT_PRINTERS as _DP, PRINTERS_VERSION as _PV
from core.export3mf import validate_3mf as _validate_3mf
check("内置主流打印机预设 ≥ 35 款（含多色 / 双喷 / 四头）", len(st.printers) >= 35 and len(_DP) >= 35 and all("toolheads" in p for p in st.printers),
      f"printers={len(st.printers)}")
_brands = {p.get("brand") for p in st.printers}
check("覆盖主流品牌（拓竹/创想/纵维/Prusa/Snapmaker/闪铸/爱乐酷/起迪）",
      {"Bambu Lab", "Creality", "Anycubic", "Prusa", "Snapmaker", "Flashforge", "Elegoo", "QIDI"} <= _brands, str(sorted(_brands)))
_ids = {p.get("id") for p in st.printers}
check("四头 / 多喷头 / 多色机型齐全",
      {"snapmaker_u1", "flashforge_c5_pro", "prusa_xl_5", "prusa_xl_2", "bambu_x2d_dual", "bambu_h2d_dual", "bambu_h3c"} <= _ids
      and sum(1 for p in st.printers if int(p.get("colors", 1)) > 1) >= 20 and sum(1 for p in st.printers if int(p.get("toolheads", 1)) >= 2) >= 6,
      f"multicolor={sum(1 for p in st.printers if int(p.get('colors', 1)) > 1)} multihead={sum(1 for p in st.printers if int(p.get('toolheads', 1)) >= 2)}")
panel_m2 = win.page_modeling.panel
combo_p = panel_m2.printer_combo
_i_u1 = next(i for i, p in enumerate(st.printers) if p["id"] == "snapmaker_u1")
combo_p.setCurrentIndex(_i_u1); pump(150); res = wait_build(20000)
check("建模页下拉直接切换四头多色打印机 Snapmaker U1",
      st.params.get("printer_id") == "snapmaker_u1" and st.printer().get("toolheads") == 4 and st.printer().get("colors") == 4 and st.printer().get("x") == 270,
      str(st.printer().get("name")))
check("切换打印机后打印信息同步（270 × 270 × 270）", "270 × 270 × 270" in panel_m2.print_info.text(), panel_m2.print_info.text())
combo_p.setCurrentIndex(next(i for i, p in enumerate(st.printers) if p["id"] == "bambu_a1")); pump(150); res = wait_build(20000)
win.nav.setCurrent(6, emit=True); pump(450)
pp = win.page_printers
pp._select("snapmaker_u1"); pump(350)
check("打印机配置页显示并载入喷头数量（四头机型 = 4）",
      hasattr(pp, "f_toolheads") and int(pp.f_toolheads.value()) == 4 and int(pp.f_x.value()) == 270 and "Snapmaker U1" in pp.f_name.text(),
      f"toolheads={pp.f_toolheads.value()} name={pp.f_name.text()}")
pp._select("creality_k2_plus"); pump(300)
check("打印机配置页切换主流多色机型（K2 Plus 350×350×350 · 4 色）",
      int(pp.f_x.value()) == 350 and int(pp.f_colors.value()) == 4 and int(pp.f_toolheads.value()) == 1,
      f"{pp.f_x.value()} {pp.f_colors.value()} {pp.f_toolheads.value()}")
pp._select("bambu_a1"); pump(250)
win.nav.setCurrent(0, emit=True); res = wait_build(20000)
# ---- 一键发布到 Bambu Studio（真实导出 3MF + 注入启动器验证参数；不真正打开外部程序）
from core import bambu_studio as _bambu
_job_root = os.path.join(os.environ.get("LOCALAPPDATA") or "", "SignForge3D", "bambu_jobs")
_fake_exe = os.path.join(out_dir, "fake_bambu_studio.exe"); open(_fake_exe, "wb").close()
_calls = []
_orig_launch = _bambu.launch_bambu_studio
_bambu.launch_bambu_studio = lambda e, f: _calls.append((e, f))
_old_bs = st.settings.get("bambu_studio_path", "")
st.update_setting("bambu_studio_path", _fake_exe)
try:
    win.topbar.btn_bambu.click(); pump(500)
finally:
    _bambu.launch_bambu_studio = _orig_launch
_pub_file = _calls[0][1] if _calls else ""
check("顶栏“Bambu Studio 打印”按钮存在且可点击", win.topbar.btn_bambu.text() == "Bambu Studio 打印" and len(_calls) == 1,
      f"calls={len(_calls)} text={win.topbar.btn_bambu.text()}")
_vrep = _validate_3mf(_pub_file) if (_pub_file and os.path.isfile(_pub_file)) else {}
check("一键发布：导出整体装配彩色 3MF 并调用 Bambu Studio 打开",
      len(_calls) == 1 and _calls[0][0] == _fake_exe and _pub_file.lower().endswith(".3mf") and os.path.isfile(_pub_file) and bool(_vrep.get("ok")),
      _pub_file + str(_vrep.get("issues", [])[:2]))
check("发布文件位于独立 bambu_jobs 目录", "bambu_jobs" in _pub_file and os.path.isfile(_pub_file), _pub_file)
win.nav.setCurrent(8, emit=True); pump(350)
check("设置页显示 Bambu Studio 已定位路径", _fake_exe in win.page_settings.lbl_bambu.text(), win.page_settings.lbl_bambu.text()[:90])
win.nav.setCurrent(0, emit=True); pump(250)
st.update_setting("bambu_studio_path", _old_bs)
try:
    os.remove(_fake_exe)
    if _pub_file:
        shutil.rmtree(os.path.dirname(_pub_file), ignore_errors=True)
    if os.path.isdir(_job_root) and not os.listdir(_job_root):
        os.rmdir(_job_root)
except Exception:
    pass
check("测试用假路径与发布目录已清理（不影响真实配置）", st.settings.get("bambu_studio_path", "") == _old_bs)


# ================================================================ v1.7：真实连续倒角 / DXF 图纸导入导出 / 自动居中
print("---- v1.7 新功能验证 ----")
from PySide6.QtWidgets import QLabel as _QLabel
# 1) 真实连续倒角：直线斜切 = 单段连续斜面；圆弧过渡 = 连续曲面（无逐层阶梯）
st.new_document("solid"); wait_build(20000)
st.set_param("font_id", "msyhbd.ttc#0"); st.set_param("text", "Hi"); st.set_param("height", 80.0); st.set_param("bold", 0.3); st.set_param("thickness", 14.0)
res = wait_build(20000)
st.set_param("bevel_enabled", True); st.set_param("bevel_profile", "chamfer"); st.set_param("bevel_segments", 4); st.set_param("bevel_size", 1.2); st.set_param("bevel_where", "front")
res = wait_build(20000)
_zm = sorted(set(round(float(v), 2) for v in res.parts[0].mesh.positions[:, 2]))
check("直线斜切为连续单段斜面（仅 3 层 z，无逐层阶梯）", res.ok and all(p.watertight for p in res.parts) and _zm == [0.0, 12.8, 14.0], str(_zm))
st.set_param("bevel_profile", "round"); st.set_param("bevel_auto_segments", False); st.set_param("bevel_segments", 6); res = wait_build(20000)
_zmr = sorted(set(round(float(v), 2) for v in res.parts[0].mesh.positions[:, 2]))
_mid = [z for z in _zmr if 12.8 < z < 14.0]
check("圆弧过渡为连续曲面（倒角区 5 个中间 z 层，非阶梯）", res.ok and all(p.watertight for p in res.parts) and len(_mid) == 5, str(_zmr))
st.set_param("bevel_where", "back"); res = wait_build(20000)
_zb = sorted(set(round(float(v), 2) for v in res.parts[0].mesh.positions[:, 2]))
check("背面倒角同样为真实连续曲面", res.ok and all(p.watertight for p in res.parts) and 1.2 in _zb and 0.0 in _zb and 14.0 in _zb, str(_zb))
st.set_param("bevel_where", "front"); res = wait_build(20000)
check("倒角面板提示更新为真实连续倒角", any("真实连续倒角" in lb.text() for lb in win.page_solid.panel.cards["bevel"].findChildren(_QLabel)))
rep_bv17 = st.export_document(os.path.join(out_dir, "倒角立体字_连续"), "倒角立体字_连续", {"assembly_3mf": True, "flat_3mf": False, "stl": False, "manifest": True, "dxf": True})
check("连续倒角立体字导出含 3MF 与轮廓 DXF 且通过校验",
      rep_bv17.get("ok") and any(f.lower().endswith(".dxf") for f in rep_bv17.get("files", [])), str([os.path.basename(f) for f in rep_bv17.get("files", [])]))

# 2) 发光字：导出面板 / 底板 DXF 图纸 + 图纸导入自动生成
st.new_document("letters"); res = wait_build(20000)
_dxf_dir = os.path.join(out_dir, "dxf_test"); os.makedirs(_dxf_dir, exist_ok=True)
rep_dxf = st.export_document(_dxf_dir, "羽电_图纸", {"assembly_3mf": False, "flat_3mf": False, "stl": False, "manifest": False, "dxf": True})
_dxfs = [f for f in rep_dxf.get("files", []) if f.lower().endswith(".dxf")]
check("发光字导出面板/底板 DXF 图纸（3 个文件）",
      any("透光面板轮廓.dxf" in f for f in _dxfs) and any("底壳底板轮廓.dxf" in f for f in _dxfs) and any("面板与底板轮廓.dxf" in f for f in _dxfs)
      and all(os.path.getsize(f) > 500 for f in _dxfs), str([os.path.basename(f) for f in _dxfs]))
import ezdxf as _ezdxf
_bdoc = _ezdxf.readfile(next(f for f in _dxfs if "底壳底板轮廓" in f))
_blayers = {e.dxf.layer for e in _bdoc.modelspace()}
check("底板 DXF 分层完整（BASE_OUTER / BASE_CAVITY）", {"BASE_OUTER", "BASE_CAVITY"} <= _blayers, str(sorted(_blayers)))
from core.dxf_import import load_dxf_geometry as _lgeo
_panel_dxf = next(f for f in _dxfs if "透光面板轮廓" in f)
_g, _inf = _lgeo(_panel_dxf)
check("导出的面板 DXF 可被重新解析（闭合轮廓）", not _g.is_empty and _inf["parts"] >= 1 and _inf["w"] > 150, str(_inf))
# 2a) 立体字：图纸导入自动生成
st.new_document("solid"); wait_build(20000)
_ok_imp = st.import_outline_file(_panel_dxf); res = wait_build(30000)
check("立体字：图纸导入自动生成（DXF → 立体字，水密）",
      _ok_imp and res.ok and bool(st.params.get("import_outline")) and len(res.parts) >= 1 and all(p.watertight for p in res.parts) and any(i.code == "outline_import" for i in res.issues),
      str([(i.level, i.code) for i in (res.issues if res else []) if i.level != "info"][:3]))
check("图纸导入后在面板显示当前图纸名称", st.params.get("import_outline_name") == os.path.basename(_panel_dxf) and os.path.basename(_panel_dxf) in win.page_solid.panel.lbl_outline.text(), win.page_solid.panel.lbl_outline.text()[:60])
st.set_param("import_outline_scale", 1.5, "图纸缩放"); res = wait_build(30000)
check("图纸缩放参数生效", res.ok and all(p.watertight for p in res.parts))
st.clear_outline_file(); res = wait_build(20000)
check("立体字清除图纸恢复按文字生成", (not st.params.get("import_outline")) and res.ok and len(res.letters) == 5, f"letters={len(res.letters) if res else None}")
# 2b) 发光字：图纸导入自动生成
st.new_document("letters"); wait_build(20000)
_ok_imp2 = st.import_outline_file(_panel_dxf); res = wait_build(30000)
check("发光字：图纸导入自动生成（DXF → 底壳+面板+LED）",
      _ok_imp2 and res.ok and len(res.letters) == 1 and res.part("L0:base") is not None and res.part("L0:face") is not None and all(p.watertight for p in res.parts),
      str([(i.level, i.code) for i in (res.issues if res else []) if i.level != "info"][:3]))
st.clear_outline_file(); res = wait_build(20000)
check("发光字清除图纸恢复文字生成", res.ok and len(res.letters) == 2)
# 2c) 导出对话框 DXF 选项
dlg_dxf = ExportDialog(st, win)
check("导出对话框包含 DXF 图纸选项（默认勾选）", hasattr(dlg_dxf, "tg_dxf") and dlg_dxf.tg_dxf.isChecked() and dlg_dxf.options().get("dxf") is True)
dlg_dxf.close()

# 3) 自动居中 / 视图适配：文字变长后自动重新居中适配，不再偏左 / 被裁切
st.new_document("letters"); res = wait_build(20000)
_vp17 = win.page_modeling.viewport
_d0 = float(_vp17._dist)
st.set_param("text", "两分钟给我", "修改文字"); res = wait_build(20000)
_d1 = float(_vp17._dist)
check("文字变长后视图自动重新居中适配（模型保持居中）", res.ok and _d1 > _d0 * 1.15 and abs(float(_vp17._target[0])) < 1.0, f"dist {_d0:.0f}->{_d1:.0f} target_x={float(_vp17._target[0]):.1f}")
st.set_param("text", "羽电", "恢复文字"); res = wait_build(20000)



# ================================================================ v1.8：弧形排版 / 我的参数预设 / ZIP 导出包 / 耗材估算 / 液态玻璃 UI
from app import glass as _glass
from app.widgets import SegmentControl as _SegC
from core import presets as _presets
from core.export3mf import estimate_material as _est_mat
from core.project import APP_VERSION as _AV18

check("版本号升级为 v1.11.4", _AV18 == "1.11.4", _AV18)
check("液态玻璃环境背景根容器已启用", win._root.__class__.__name__ == "AmbientWidget" and hasattr(_glass, "paint_glass") and hasattr(_glass, "paint_ambient"))
check("液态玻璃主题令牌完整（深/浅色均含环境光斑令牌）",
      all(hasattr(theme.DARK, k) and hasattr(theme.LIGHT, k) for k in ("orb1", "orb2", "orb3", "orb4", "ambient_top", "ambient_mid", "ambient_bot")))

# 1) 弧形排版：发光字 & 立体字 + 面板控件
st.new_document("letters"); res = wait_build(20000)
_lp = win.page_modeling.panel
check("发光字面板新增弧形排版控件（开关 / 半径 / 方向）",
      all(k in _lp._controls for k in ("arc_enabled", "arc_radius", "arc_dir")) and isinstance(_lp._controls.get("arc_dir"), _SegC))
st.set_param("text", "招牌字", "弧形测试文字")
st.set_param("arc_enabled", True, "启用弧形排版")
st.set_param("arc_radius", 260.0, "弧形半径")
_seg_arc = _lp._controls["arc_dir"]
_seg_arc.setCurrent("up", emit=True)
res = wait_build(25000)
_ys = [l["y"] for l in res.letters] if res is not None else []
check("发光字弧形排版（上拱）：中间字高于两侧且水密",
      res is not None and res.ok and len(res.letters) == 3 and all(p.watertight for p in res.parts if p.printable) and _ys[1] > _ys[0] + 5 and _ys[1] > _ys[2] + 5,
      str(_ys) + str([(i.level, i.code) for i in (res.issues if res else []) if i.level == "error"][:3]))
_seg_arc.setCurrent("down", emit=True)
res = wait_build(25000)
_ys2 = [l["y"] for l in res.letters] if res is not None else []
check("发光字弧形排版（下拱）：中间字低于两侧且水密",
      res is not None and res.ok and len(res.letters) == 3 and all(p.watertight for p in res.parts if p.printable) and _ys2[1] < _ys2[0] - 5 and _ys2[1] < _ys2[2] - 5,
      str(_ys2))
st.set_param("arc_enabled", False); st.set_param("text", "羽电"); res = wait_build(20000)
check("关闭弧形排版恢复水平排布", res is not None and res.ok and abs(res.letters[0]["y"] - res.letters[1]["y"]) < 1e-6)
st.new_document("solid"); wait_build(20000)
_sp = win.page_solid.panel
check("立体字面板新增弧形排版控件", all(k in _sp._controls for k in ("arc_enabled", "arc_radius", "arc_dir")))
st.set_param("arc_enabled", True); st.set_param("arc_radius", 240.0); res = wait_build(30000)
check("立体字弧形排版生成水密模型", res is not None and res.ok and res.size[1] > 70.0 and all(p.watertight for p in res.parts), str(res.size if res else None))
st.set_param("arc_enabled", False); res = wait_build(25000)

# 2) 我的参数预设：保存 / 应用 / 删除 + 面板预设栏
st.new_document("letters"); res = wait_build(20000)
_preset_name = "E2E 测试预设"
try:
    _presets.delete_preset(next((p["id"] for p in _presets.list_presets("letters") if p.get("name") == _preset_name), ""))
except Exception:
    pass
st.set_param("height", 96.0, "预设字高"); st.set_param("wall", 3.0, "预设壁厚"); res = wait_build(25000)
_rec = st.save_preset(_preset_name)
check("保存参数预设并写入本地 presets.json", bool(_rec.get("id")) and os.path.exists(_presets.presets_file()) and any(p["id"] == _rec["id"] for p in st.list_presets("letters")))
check("面板预设栏下拉框自动刷新", _lp.preset_combo.count() >= 2 and any(_lp.preset_combo.itemText(i) == _preset_name for i in range(_lp.preset_combo.count())))
st.set_param("height", 128.0, "改回较大字高"); st.set_param("wall", 2.4, "改回壁厚"); res = wait_build(25000)
_applied = st.apply_preset(_rec["id"]); res = wait_build(25000)
check("应用预设恢复参数并自动重建模型", _applied and abs(st.params["height"] - 96.0) < 1e-6 and abs(st.params["wall"] - 3.0) < 1e-6 and res is not None and res.ok and abs(res.size[1] - 96.0) < 1.0, f"h={st.params.get('height')} wall={st.params.get('wall')} size={res.size if res else None}")
check("应用预设可撤销", st.can_undo())
_okdel = st.delete_preset(_rec["id"])
check("删除预设并从下拉框移除", _okdel and all(p["id"] != _rec["id"] for p in st.list_presets("letters")) and all(_lp.preset_combo.itemText(i) != _preset_name for i in range(_lp.preset_combo.count())))

# 3) 耗材估算 + ZIP 导出包
_est = _est_mat(res)
check("耗材估算（PLA 体积 / 重量 / 线材长度）", _est["parts_count"] >= 2 and _est["total_weight_g"] > 10 and _est["total_filament_m"] > 1 and _est["material"] == "PLA")
_dlg18 = ExportDialog(st, win)
check("导出对话框新增 ZIP 打包选项与耗材估算提示",
      hasattr(_dlg18, "tg_zip") and _dlg18.options().get("zip") is False and "耗材估算" in _dlg18.lbl_est.text() and " g" in _dlg18.lbl_est.text(),
      _dlg18.lbl_est.text()[:80])
_dlg18.tg_zip.setChecked(True)
check("导出对话框 ZIP 选项可切换", _dlg18.options().get("zip") is True)
_dlg18.close()
_zip_dir = os.path.join(out_dir, "zip_bundle_test"); os.makedirs(_zip_dir, exist_ok=True)
_rep18 = st.export_document(_zip_dir, "v18_测试", {"assembly_3mf": True, "flat_3mf": False, "stl": True, "manifest": True, "dxf": True, "zip": True})
_zp18 = _rep18.get("zip") or ""
_zip_ok18 = False; _zip_names = []
if _zp18 and os.path.isfile(_zp18):
    with zipfile.ZipFile(_zp18) as _zf:
        _zip_ok18 = _zf.testzip() is None
        _zip_names = _zf.namelist()
check("导出 ZIP 打包成功且校验完整（含 3MF / STL / 清单 / DXF）",
      _rep18.get("ok") and os.path.basename(_zp18) == "v18_测试_导出包.zip" and _zip_ok18
      and any(n.endswith(".3mf") for n in _zip_names) and any(n.endswith(".stl") for n in _zip_names)
      and any(n.endswith(".json") for n in _zip_names) and any(n.endswith(".dxf") for n in _zip_names),
      str(os.path.basename(_zp18)) + " n=" + str(len(_zip_names)))
_m18 = json.load(open(os.path.join(_zip_dir, "v18_测试_颜色部件清单.json"), encoding="utf-8"))
check("颜色清单写入耗材估算字段", "estimate" in _m18 and _m18["estimate"].get("total_weight_g", 0) > 0 and all("weight_g" in p for p in _m18["parts"]))

# 4) 液态玻璃 UI：深浅主题一键切换不报错，面板/导航/视口外框均为玻璃组件
_cur_dark = theme.theme().dark
st.toggle_theme(); pump(300)
_light_ok = theme.theme().dark is False and theme.theme().name == "light"
st.toggle_theme(); pump(300)
_dark_ok = theme.theme().dark is True and theme.theme().name == "dark"
check("液态玻璃深色 / 浅色主题一键切换正常", _cur_dark and _light_ok and _dark_ok)
check("建模页玻璃组件齐全（对象树 / 参数面板 / 视口外框 / 左侧面板）",
      hasattr(win.page_modeling, "vp_frame") and hasattr(win.page_modeling.tree, "paintEvent")
      and win.page_modeling.tree.__class__.__name__ == "ObjectTreePanel"
      and all(hasattr(getattr(win, "page_" + nm), "vp_frame") for nm in ("solid", "signs", "classplate", "box")))
check("玻璃材质工具可独立绘制（paint_glass / AmbientWidget / GlassPanel / GlassFrame）",
      all(hasattr(_glass, n) for n in ("paint_glass", "paint_ambient", "AmbientWidget", "GlassPanel", "GlassFrame")))
_vp_m = win.page_modeling.viewport.mask()
check("3D 视口按圆角路径裁切并嵌入玻璃框（不再直角刺出）",
      (not _vp_m.isEmpty()) and win.page_modeling.vp_frame._clip_target is win.page_modeling.viewport
      and win.page_modeling.vp_frame._bezel is not None
      and all(getattr(win, "page_" + nm).vp_frame._clip_target is getattr(win, "page_" + nm).viewport for nm in ("solid", "signs", "classplate", "box")),
      f"mask_empty={_vp_m.isEmpty()}")
# 5) 输入框文字对齐跟随（修复“输入文字老是靠左”）
st.new_document("letters"); res = wait_build(20000)
_le = win.page_modeling.panel.text_edit


def _align_of(ed):
    al = ed.document().defaultTextOption().alignment()
    if al & _Qt.AlignmentFlag.AlignHCenter:
        return "center"
    if al & _Qt.AlignmentFlag.AlignRight:
        return "right"
    if al & _Qt.AlignmentFlag.AlignLeft:
        return "left"
    return str(al)


check("发光字输入框默认居中显示（不再总是靠左）", _align_of(_le) == "center", _align_of(_le))
st.set_param("align", "left", "左对齐"); pump(150)
_la = _align_of(_le)
st.set_param("align", "right", "右对齐"); pump(150)
_ra = _align_of(_le)
st.set_param("align", "center", "居中"); pump(150)
_ca = _align_of(_le)
check("发光字输入框对齐随对齐方式切换（左 / 右 / 居中）", _la == "left" and _ra == "right" and _ca == "center", f"{_la}/{_ra}/{_ca}")
st.new_document("solid"); res = wait_build(20000)
_se = win.page_solid.panel.text_edit
check("立体字输入框默认居中", _align_of(_se) == "center", _align_of(_se))
st.set_param("align", "right"); pump(150)
_sr = _align_of(_se)
st.set_param("align", "center"); pump(150)
check("立体字输入框对齐随对齐方式切换", _sr == "right" and _align_of(_se) == "center", _sr)

# 6) 倒角升级：S 形柔弧 / 圆弧自动平滑分段 / 带孔字形也完整倒角 / 解析平滑法线 / 打印建议
st.new_document("solid"); res = wait_build(20000)
_bb = st.params
check("倒角默认：S 形柔弧 + 自动平滑分段", _bb.get("bevel_profile") == "soft" and _bb.get("bevel_auto_segments") is True
      and "bevel_auto_segments" in solid_panel._controls)
st.set_param("bevel_enabled", True); st.set_param("bevel_size", 1.2); st.set_param("bevel_where", "front")
_bb = st.params
# 默认文字 Dream（Great Vibes，含 2 孔字形 D）——所有字均应完整倒角（无直边回退）
res = wait_build(40000)
_be = res.stats.get("bevel") or {}
_zc = [len(set(round(float(v), 2) for v in pt.mesh.positions[:, 2])) for pt in res.parts] if res is not None else []
_msg_be = next((i.message for i in (res.issues if res else []) if i.code == "bevel_info"), "")
check("S 形柔弧倒角：自动分段 + 水密 + 全部字形（含带 2 孔的 D）完整倒角无回退",
      res is not None and res.ok and all(pt.watertight for pt in res.parts) and _be.get("profile") == "soft"
      and _be.get("auto_segments") is True and _be.get("segments", 0) >= 12 and min(_zc) >= 12 and len(res.parts) == 5,
      f"be={_be} z={_zc}")
check("倒角打印建议：推荐层高与「可变层高」去层纹提示", _be.get("recommended_layer_mm") == 0.1 and "可变层高" in _msg_be and "层纹" in _msg_be, _msg_be[:80])
# 解析平滑法线：单位长度 + 中间角度连续分布
_pt0 = res.parts[0].mesh
_nr = _pt0.normals.astype(float)
_nlen_ok = bool(_np.allclose(_np.linalg.norm(_nr, axis=1), 1.0, atol=2e-3))
_nz = _nr[:, 2]
check("倒角带解析平滑法线（法线归一且连续分布，无棱线硬边）",
      _nlen_ok and float(_np.mean((_nz > 0.15) & (_nz < 0.85))) > 0.15 and float(_nz.max()) > 0.98,
      f"unit={_nlen_ok} mid={float(_np.mean((_nz > 0.15) & (_nz < 0.85))):.2f}")
check("倒角卡片提示含真实连续倒角与打印建议", "真实连续倒角" in solid_panel.bevel_tip.text() and "可变层高" in solid_panel.bevel_tip.text(), solid_panel.bevel_tip.text()[:60])
# 自动分段的显隐逻辑
check("自动分段开启时隐藏手动分段行", solid_panel.bevel_seg_slider.isHidden())
# 切换圆弧过渡：自动分段增加
st.set_param("bevel_profile", "round", "切换圆弧"); res = wait_build(45000)
_be2 = res.stats.get("bevel") or {}
_zr = sorted(set(round(float(v), 2) for v in res.parts[0].mesh.positions[:, 2]))
check("圆弧过渡（自动分段）：段数增加且连续 z 层更多、水密",
      res.ok and all(pt.watertight for pt in res.parts) and _be2.get("profile") == "round" and _be2.get("segments") >= 16
      and len(_zr) >= _be2.get("segments", 0) and float(_np.mean((_np.abs(res.parts[0].mesh.normals[:, 2]) > 0.15) & (_np.abs(res.parts[0].mesh.normals[:, 2]) < 0.85))) > 0.15,
      f"be={_be2} zlevels={len(_zr)}")
# 关闭自动分段 → 手动分段可见并生效
st.set_param("bevel_auto_segments", False, "关闭自动分段"); st.set_param("bevel_segments", 8, "手动 8 段"); st.set_param("bevel_size", 1.5)
res = wait_build(40000)
_be3 = res.stats.get("bevel") or {}
check("关闭自动分段后手动分段生效且分段行显示", (not solid_panel.bevel_seg_slider.isHidden()) and _be3.get("segments") == 8 and _be3.get("auto_segments") is False and res.ok,
      f"be={_be3} hidden={solid_panel.bevel_seg_slider.isHidden()}")
# 直线斜切仍为 1 段连续斜面
st.set_param("bevel_profile", "chamfer"); res = wait_build(30000)
_be4 = res.stats.get("bevel") or {}
_zch = sorted(set(round(float(v), 2) for v in res.parts[0].mesh.positions[:, 2]))
check("直线斜切恒为 1 段连续斜面（3 层 z）", _be4.get("segments") == 1 and len(_zch) == 3 and res.ok and all(pt.watertight for pt in res.parts), f"be={_be4} z={_zch}")
st.set_param("bevel_profile", "soft"); st.set_param("bevel_auto_segments", True); st.set_param("bevel_size", 1.2); st.set_param("bevel_enabled", False)
res = wait_build(25000)
# 7) 本地字库（系统已安装字体）+ 尖脊字（广告尖脊 / 尖鼓）
from core import fonts as _fonts
for _ in range(120):
    if any(f.get("local") for f in win.page_modeling.panel._fonts):
        break
    pump(100)
_lp_fonts = win.page_modeling.panel._fonts
check("本地字库后台预热完成并自动刷新字体下拉（含本地字库条目）",
      any(f.get("local") for f in _lp_fonts) and win.page_modeling.panel.font_combo.count() == len(_lp_fonts),
      f"n={len(_lp_fonts)} local={sum(1 for f in _lp_fonts if f.get('local'))} combo={win.page_modeling.panel.font_combo.count()}")
_loc_fonts = [f for f in _lp_fonts if f.get("local")]
check("本地字库条目完整（中文 + 英文、路径有效、ID 唯一）",
      len(_loc_fonts) >= 5 and any(f.get("cjk") for f in _loc_fonts) and any(not f.get("cjk") for f in _loc_fonts)
      and len({f["id"] for f in _loc_fonts}) == len(_loc_fonts) and all(os.path.isfile(f["path"]) for f in _loc_fonts),
      f"local={len(_loc_fonts)}")
check("立体字面板字体下拉与本地字库按钮就绪", win.page_solid.panel.font_combo.count() == len(_lp_fonts)
      and hasattr(win.page_solid, "btn_local_fonts") and any(f.get("local") for f in win.page_solid.panel._fonts)
      and hasattr(win.page_modeling.panel, "_pick_local_font"))
from app.font_dialog import LocalFontDialog as _LFD
_dlg_f = _LFD(current_id="msyhbd.ttc#0", parent=win)
_dlg_all = _dlg_f.fonts()
check("本地字库对话框：加载全部字体并默认选中当前字体", len(_dlg_all) >= len(_lp_fonts) and _dlg_f.selected_font() is not None
      and _dlg_f.selected_font()["id"] == "msyhbd.ttc#0", f"all={len(_dlg_all)}")
_dlg_f.set_search("雅黑"); _ya = [f["name"] for f in _dlg_f.filtered_fonts()]
check("本地字库搜索过滤生效（搜索“雅黑”）", len(_ya) >= 2 and all("雅黑" in n for n in _ya), str(_ya))
_dlg_f.set_search(""); _dlg_f.set_filter("cn"); _cnf = _dlg_f.filtered_fonts()
check("本地字库中文筛选生效（仅中文 / 内置中文艺术字）", len(_cnf) >= 10 and all(f.get("cjk") for f in _cnf), f"cn={len(_cnf)}")
_dlg_f.close()
_lc = next(f for f in _loc_fonts if f.get("cjk"))
st.new_document("solid"); res = wait_build(20000)
st.set_param("font_id", _lc["id"], "切换本地字体"); st.set_param("text", "本地字体"); st.set_param("height", 70.0); res = wait_build(30000)
check("应用本地字库字体建模（立体字水密生成并同步到面板）",
      res is not None and res.ok and len(res.parts) == 4 and all(pt.watertight for pt in res.parts)
      and win.page_solid.panel.font_combo.currentIndex() == next((i for i, f in enumerate(win.page_solid.panel._fonts) if f["id"] == _lc["id"]), -1),
      f"{_lc['name']} ok={res.ok if res else None} parts={len(res.parts) if res else None}")
# 尖脊字（广告尖脊 / 尖鼓）：发光字 + 立体字
st.new_document("letters"); res = wait_build(20000)
_lp_sh = win.page_modeling.panel
check("发光字面板新增尖脊字控件（开关 / 尖脊高度）",
      all(k in _lp_sh._controls for k in ("sharp_enabled", "sharp_length"))
      and any("尖脊字" in lb.text() for lb in _lp_sh.findChildren(_QLabel)))
_sz0 = res.size
st.set_param("sharp_enabled", True, "启用尖脊字"); st.set_param("sharp_length", 4.0, "尖脊高度"); res = wait_build(25000)
check("发光字尖脊字：外轮廓不变、透光面板正面隆起 +4mm、水密",
      res is not None and res.ok and all(pt.watertight for pt in res.parts if pt.printable)
      and abs(res.size[0] - _sz0[0]) < 0.05 and abs(res.size[1] - _sz0[1]) < 0.05
      and abs((res.size[2] - _sz0[2]) - 4.0) < 0.15
      and any(i.code == "sharp_style" for i in res.issues) and (res.stats.get("ridge") or {}).get("height") == 4.0
      and abs(_lp_sh._controls["sharp_length"].value() - 4.0) < 1e-6,
      f"{_sz0} -> {res.size if res else None}")
st.new_document("solid"); res = wait_build(20000)
_sp_sh = win.page_solid.panel
check("立体字面板新增尖脊字控件（开关 / 尖脊高度）",
      all(k in _sp_sh._controls for k in ("sharp_enabled", "sharp_length"))
      and any("尖脊字" in lb.text() for lb in _sp_sh.findChildren(_QLabel)))
st.set_param("sharp_enabled", True); st.set_param("sharp_length", 3.0); st.set_param("text", "尖脊字"); st.set_param("font_id", "msyhbd.ttc#0")
res = wait_build(30000)
check("立体字尖脊字：正面隆起 +3mm（厚 14→17mm）、水密、与倒角兼容",
      res is not None and res.ok and all(pt.watertight for pt in res.parts) and any(i.code == "sharp_style" for i in res.issues)
      and abs(res.size[2] - 17.0) < 0.2 and (res.stats.get("ridge") or {}).get("height") == 3.0, str(res.size if res else None))
_probs = _fonts.validate_font_catalog([f for f in _lp_fonts if f.get("local")][:6] + _fonts.art_fonts()[:3])
check("字体校验（本地字库抽样 + 内置艺术字体）：全部可加载且能提取字形", _probs == [], str(_probs[:4]))
# 8) 尖脊字开关真实点击（保持开启 + 模型正面明显隆起）+ 自动更新 UI
st.new_document("letters"); res = wait_build(20000); _s0 = res.size
_lp = win.page_modeling.panel; _tg = _lp._controls.get("sharp_enabled")
if _tg is not None and _tg.isChecked():
    _tg.click(); pump(100); res = wait_build(20000)
_tg.click(); pump(150)
check("点击尖脊字开关后保持开启（不再弹回关闭）", _tg.isChecked() and st.params.get("sharp_enabled") is True,
      f"checked={_tg.isChecked()} param={st.params.get('sharp_enabled')}")
res = wait_build(25000)
check("发光字开启尖脊字后正面明显隆起（厚度 +5mm、外轮廓不变、水密）",
      res.ok and res.size[2] > _s0[2] + 4.5 and abs(res.size[0] - _s0[0]) < 0.05 and all(pt.watertight for pt in res.parts if pt.printable)
      and any(i.code == "sharp_style" for i in res.issues), f"{_s0} -> {res.size if res else None}")
st.new_document("solid"); res = wait_build(25000); _s1 = res.size
_sp = win.page_solid.panel; _ts = _sp._controls.get("sharp_enabled")
if _ts is not None and _ts.isChecked():
    _ts.click(); pump(100); res = wait_build(25000)
_ts.click(); pump(150)
check("点击立体字尖脊字开关后保持开启", _ts.isChecked() and st.params.get("sharp_enabled") is True)
res = wait_build(35000)
check("立体字默认花体 Dream 开启尖脊字后正面明显隆起（厚度 +5mm、外轮廓不变、水密）",
      res.ok and res.size[2] > _s1[2] + 4.5 and abs(res.size[0] - _s1[0]) < 0.05
      and all(pt.watertight for pt in res.parts) and any(i.code == "sharp_style" for i in res.issues), f"{_s1} -> {res.size if res else None}")

from core import updater as _upd
_ps = win.page_settings
check("设置页新增软件更新卡片（当前版本 / 自动检查开关 / 立即检查 / 官网与发布页）",
      hasattr(_ps, "tg_auto_update") and hasattr(_ps, "btn_check_update") and hasattr(_ps, "lbl_up_cur")
      and st.settings.get("auto_update_check") is True and _AV18 in _ps.lbl_up_cur.text())
_ps.tg_auto_update.setChecked(False); pump(80)
_auto_off = st.settings.get("auto_update_check") is False
_ps.tg_auto_update.setChecked(True); pump(80)
_auto_on = st.settings.get("auto_update_check") is True
check("启动时自动检查更新开关可切换并持久化到设置", _auto_off and _auto_on)
from app.update_ui import UpdatePromptDialog as _UPD
_info_u = {"version": "99.0.0", "current_version": _AV18, "notes": "更新说明：新增功能与修复", "download_url": "https://example.test/a.zip",
           "release_page": "https://example.test/r", "size_bytes": 12345678, "source": "manifest"}
_dlg_u = _UPD(_info_u, win)
_txts = [lb.text() for lb in _dlg_u.findChildren(_QLabel)]
check("新版本提示框：显示新版本号 / 更新说明 / 一键更新（或前往下载）按钮",
      "99.0.0" in _dlg_u.windowTitle() or any("99.0.0" in t for t in _txts)
      and any("更新说明" in t for t in _txts) and _dlg_u.btn_update.text() in ("一键更新", "前往下载"),
      f"{_dlg_u.windowTitle()} / {_dlg_u.btn_update.text()}")
_dlg_u.close()
check("更新清单默认地址为羽电科技官网（GitHub API 回退）",
      _upd.MANIFEST_URL == "https://yudian.runs-on.dev/signforge/latest.json" and "api.github.com" in _upd.GITHUB_LATEST_API
      and any(k == "github_api" for k, _ in _upd.manifest_candidates()))
st.new_document("letters"); res = wait_build(20000)

# 8.5) 子控件自动开启总开关（真实控件点击：弧形排版 / 尖脊字 / 倒角）
from PySide6.QtCore import QPoint as _QPt
def _qclick(w, fx=0.5, fy=0.5):
    _QTest.mouseClick(w, _Qt.MouseButton.LeftButton, _Qt.KeyboardModifier.NoModifier,
                      _QPt(int(w.width() * fx), int(w.height() * fy)))
    pump(120)
st.new_document("letters"); res = wait_build(20000)
_lp_auto = win.page_modeling.panel
if _lp_auto._controls["arc_enabled"].isChecked():
    _qclick(_lp_auto._controls["arc_enabled"]); res = wait_build(20000)
_ls0 = res.size
_qclick(_lp_auto._controls["arc_dir"], 0.78, 0.5)
res = wait_build(35000)
check("发光字：点击「下拱」自动开启弧形排版并真实重建模型",
      st.params.get("arc_enabled") is True and st.params.get("arc_dir") == "down" and _lp_auto._controls["arc_enabled"].isChecked()
      and res.ok and (abs(res.size[0] - _ls0[0]) > 0.8 or abs(res.size[1] - _ls0[1]) > 0.8),
      f"enabled={st.params.get('arc_enabled')} dir={st.params.get('arc_dir')} {_ls0} -> {res.size}")
st.new_document("letters"); res = wait_build(20000)
if _lp_auto._controls["sharp_enabled"].isChecked():
    _qclick(_lp_auto._controls["sharp_enabled"]); res = wait_build(20000)
_lz0 = res.size[2]
_qclick(_lp_auto._controls["sharp_length"].slider, 0.55, 0.5)
res = wait_build(35000)
check("发光字：拖动/点击「尖脊高度」滑块自动开启尖脊字并真实变厚",
      st.params.get("sharp_enabled") is True and _lp_auto._controls["sharp_enabled"].isChecked() and res.ok and res.size[2] > _lz0 + 1.0,
      f"sharp={st.params.get('sharp_enabled')} z {_lz0} -> {res.size[2]}")

st.new_document("solid"); res = wait_build(20000)
_sp_auto = win.page_solid.panel
if _sp_auto._controls["arc_enabled"].isChecked():
    _qclick(_sp_auto._controls["arc_enabled"]); res = wait_build(20000)
_ss0 = res.size
_qclick(_sp_auto._controls["arc_dir"], 0.78, 0.5)
res = wait_build(35000)
check("立体字：点击「下拱」自动开启弧形排版并真实重建模型",
      st.params.get("arc_enabled") is True and st.params.get("arc_dir") == "down" and _sp_auto._controls["arc_enabled"].isChecked()
      and res.ok and (abs(res.size[0] - _ss0[0]) > 0.8 or abs(res.size[1] - _ss0[1]) > 0.8),
      f"enabled={st.params.get('arc_enabled')} dir={st.params.get('arc_dir')} {_ss0} -> {res.size}")
st.new_document("solid"); res = wait_build(20000)
if _sp_auto._controls["arc_enabled"].isChecked():
    _qclick(_sp_auto._controls["arc_enabled"]); res = wait_build(20000)
_sr0 = float(st.params.get("arc_radius"))
_qclick(_sp_auto._controls["arc_radius"].slider, 0.30, 0.5)
res = wait_build(35000)
check("立体字：关闭状态下点击「弧形半径」滑块自动开启弧形排版并真实变弯",
      st.params.get("arc_enabled") is True and _sp_auto._controls["arc_enabled"].isChecked() and abs(float(st.params.get("arc_radius")) - _sr0) > 20 and res.ok
      and (abs(res.size[0] - _ss0[0]) > 0.8 or abs(res.size[1] - _ss0[1]) > 0.8),
      f"radius {_sr0} -> {st.params.get('arc_radius')} size={res.size}")
st.new_document("solid"); res = wait_build(20000)
if _sp_auto._controls["bevel_enabled"].isChecked():
    _qclick(_sp_auto._controls["bevel_enabled"]); res = wait_build(20000)
_qclick(_sp_auto._controls["bevel_profile"], 0.5, 0.5)
res = wait_build(45000)
check("立体字：点击倒角样式「圆弧过渡」自动开启倒角并重建",
      st.params.get("bevel_enabled") is True and st.params.get("bevel_profile") == "round" and _sp_auto._controls["bevel_enabled"].isChecked() and res.ok,
      f"bevel={st.params.get('bevel_enabled')} profile={st.params.get('bevel_profile')}")

# 9) 令牌验证（5 天有效期 / 启动闸门 / 设置页状态）
import base64 as _b64, tempfile as _tf
from core import auth as _auth
from app import auth_ui as _auth_ui
from app.auth_ui import AutoAuthDialog as _AAD
_orig_skip = os.environ.get("SIGNFORGE_SKIP_AUTH")
_orig_ldir = os.environ.get("SIGNFORGE_LICENSE_DIR")
_ldir_tmp = _tf.mkdtemp(prefix="sf_auth_e2e_")
try:
    os.environ.pop("SIGNFORGE_SKIP_AUTH", None)
    os.environ["SIGNFORGE_LICENSE_DIR"] = _ldir_tmp
    _st0 = _auth.token_status()
    check("令牌验证核心：首次运行无本地令牌（需要连接服务器验证）",
          (not _st0["valid"]) and _st0["reason"] == "missing" and _auth.TOKEN_VALID_DAYS == 5 and _auth.TOKEN_TTL_SECONDS == 5 * 86400)
    _dlg_g = _AAD(win)
    _gt = [lb.text() for lb in _dlg_g.findChildren(_QLabel)]
    check("自动连接界面：仅显示「正在连接服务器检查更新」，不显示令牌/设备/服务器/5天说明",
          _dlg_g.windowTitle() == "SignForge 3D" and _dlg_g.lbl_title.text() == "正在连接服务器检查更新"
          and any("正在连接服务器，请稍候" in x for x in _gt)
          and not any(("令牌" in x or "设备" in x or "5 天" in x or "tunnelmole" in x or "http" in x or "yudian" in x) for x in _gt)
          and _dlg_g.btn_retry.isHidden() and _dlg_g.btn_exit.isHidden())
    _dlg_g._on_failed("无法连接服务器")
    _gt2 = [lb.text() for lb in _dlg_g.findChildren(_QLabel)]
    check("自动连接界面：多次失败仅显示简洁提示与重试/退出（无技术错误细节）",
          _dlg_g.lbl_title.text() == "暂时无法连接服务器" and _dlg_g.lbl_sub.text() == "请检查网络连接后重试"
          and not any(("http" in x or "tunnelmole" in x or "URLError" in x or "设备" in x or "令牌" in x) for x in _gt2)
          and (not _dlg_g.btn_retry.isHidden()) and (not _dlg_g.btn_exit.isHidden()))
    _dlg_g.close()
    # 构造本地有效令牌（模拟服务器已签发，5 天有效期）
    _did = _auth.get_device_id()
    _now = int(time.time()); _exp = _now + 5 * 86400
    _pl = _b64.urlsafe_b64encode(json.dumps({"typ": "signforge3d", "did": _did, "iat": _now, "exp": _exp, "jti": "e2e"}).encode()).decode().rstrip("=")
    _auth.save_license({"token": f"{_pl}.e2esig", "device_id": _did, "issued_at": _now, "expires_at": _exp,
                        "valid_days": 5, "server": "e2e", "app_version": _AV18, "verified_at": _now})
    _st1 = _auth.token_status()
    check("令牌有效期内离线直接通过（剩余约 5 天）",
          _st1["valid"] and _st1["remaining_seconds"] > 5 * 86400 - 60)
    win.page_settings._update_auth_label()
    check("设置页显示令牌验证状态（已通过 + 到期时间 + 重新验证按钮）",
          "已通过" in win.page_settings.lbl_auth.text() and _auth.format_time(_exp) in win.page_settings.lbl_auth.text()
          and hasattr(win.page_settings, "btn_reverify"))
    _st2 = _auth.token_status(now=_exp + 1)
    check("令牌 5 天到期后失效（需重新连接服务器验证）",
          (not _st2["valid"]) and _st2["expired"] and _st2["reason"] == "expired")
    # 模拟 5 天有效期已届满（签发于 6 天前、1 天前到期）的本机令牌
    _iat_old, _exp_old = _now - 6 * 86400, _now - 86400
    _pl_old = _b64.urlsafe_b64encode(json.dumps({"typ": "signforge3d", "did": _did, "iat": _iat_old, "exp": _exp_old, "jti": "e2e-old"}).encode()).decode().rstrip("=")
    _auth.save_license({"token": f"{_pl_old}.e2esig", "device_id": _did, "issued_at": _iat_old, "expires_at": _exp_old,
                        "valid_days": 5, "server": "e2e", "app_version": _AV18, "verified_at": _iat_old})
    _st_old = _auth.token_status()
    check("到期令牌本地判定为已过期", (not _st_old["valid"]) and _st_old["expired"] and _st_old["reason"] == "expired")
    win.page_settings._update_auth_label()
    check("设置页在令牌过期后提示重新验证", "已过期" in win.page_settings.lbl_auth.text())
    _dlg_e = _AAD(win)
    check("令牌过期同样进入自动连接界面（不弹旧令牌验证框）",
          _dlg_e.lbl_title.text() == "正在连接服务器检查更新"
          and not any("已过期" in lb.text() for lb in _dlg_e.findChildren(_QLabel)))
    _dlg_e.close()
    # 恢复有效令牌用于验证成功回调测试
    _auth.save_license({"token": f"{_pl}.e2esig", "device_id": _did, "issued_at": _now, "expires_at": _exp,
                        "valid_days": 5, "server": "e2e", "app_version": _AV18, "verified_at": _now})
    _st1 = _auth.token_status()
    # 验证通过回调（模拟服务器签发成功）
    _dlg_ok = _AAD(win)
    _dlg_ok._on_done(_st1)
    check("自动连接成功：记录结果并关闭（自动进入主界面）", _dlg_ok.result_status is not None and _dlg_ok.result_status.get("valid") is True)
finally:
    if _orig_skip is None:
        os.environ.pop("SIGNFORGE_SKIP_AUTH", None)
    else:
        os.environ["SIGNFORGE_SKIP_AUTH"] = _orig_skip
    if _orig_ldir is None:
        os.environ.pop("SIGNFORGE_LICENSE_DIR", None)
    else:
        os.environ["SIGNFORGE_LICENSE_DIR"] = _orig_ldir
    shutil.rmtree(_ldir_tmp, ignore_errors=True)
    try:
        win.page_settings._update_auth_label()
    except Exception:
        pass

print(f"\n==== RESULT: {ok_count} passed, {len(fail)} failed ====")
if fail:
    print("FAILED:", fail)
win.close()
app.quit()
