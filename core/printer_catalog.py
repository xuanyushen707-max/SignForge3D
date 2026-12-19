"""内置主流 3D 打印机预设库（2026-12 汇总）：单色 / 多色（AMS、CFS、ACE、IFS 等）/ 双喷头 / 四头多色机型。
规格来自厂商官网 / 官方参数页与公开评测；标注 verified=False 的条目为公开资料待官方核实，请在首次使用前核对。"""
from __future__ import annotations

import copy

PRINTERS_VERSION = 2


def _p(pid, name, brand, x, y, z, colors=1, multicolor=False, toolheads=1, margin=6, nozzle=0.4, min_wall=0.8,
       source="", verified=True, notes=""):
    return {"id": pid, "name": name, "brand": brand, "x": int(x), "y": int(y), "z": int(z), "margin": int(margin),
            "nozzle": float(nozzle), "min_wall": float(min_wall), "colors": int(colors), "multicolor": bool(multicolor),
            "toolheads": int(toolheads), "source": source, "verified": bool(verified), "notes": notes}


DEFAULT_PRINTERS: list[dict] = [
    # ============================================================ Bambu Lab 拓竹
    _p("bambu_a1_mini", "Bambu Lab A1 mini", "Bambu Lab", 180, 180, 180, colors=4, multicolor=True,
       source="官方规格：180×180×180 mm；AMS lite 四色", notes="小尺寸入门机，单喷嘴 + AMS lite 四色。"),
    _p("bambu_a1", "Bambu Lab A1", "Bambu Lab", 256, 256, 256, colors=4, multicolor=True,
       source="官方规格：256×256×256 mm；AMS lite 四色", notes="单喷嘴，支持 AMS Lite 四色。"),
    _p("bambu_p1p", "Bambu Lab P1P", "Bambu Lab", 256, 256, 256, colors=4, multicolor=True,
       source="官方规格：256×256×256 mm；可加装 AMS 四色", notes="P1 系列开放框架款，可加装 AMS 四色；后续由 P2S 接棒。"),
    _p("bambu_p1s", "Bambu Lab P1S", "Bambu Lab", 256, 256, 256, colors=4, multicolor=True,
       source="官方规格：256×256×256 mm；AMS 四色", notes="封闭腔 CoreXY，单喷嘴 + AMS 多色。"),
    _p("bambu_p2s", "Bambu Lab P2S", "Bambu Lab", 256, 256, 256, colors=4, multicolor=True,
       source="官方技术参数页（bambulab.cn）：256×256×256 mm；AMS 2 Pro", notes="P1S 升级款（2026），封闭腔单喷嘴，600 mm/s，支持 AMS 2 Pro。"),
    _p("bambu_x1c", "Bambu Lab X1 Carbon", "Bambu Lab", 256, 256, 256, colors=4, multicolor=True,
       source="官方规格：256×256×256 mm；AMS 四色", notes="X1C，封闭腔单喷嘴 + AMS；新款 X2D 已接棒。"),
    _p("bambu_x2d_single", "Bambu Lab X2D（单喷嘴）", "Bambu Lab", 256, 256, 260, colors=4, multicolor=True,
       source="官方技术参数页：主热端单喷嘴 256×256×260 mm", notes="双喷嘴机型，单喷嘴模式（主热端）；支持 AMS 多色。"),
    _p("bambu_x2d_dual", "Bambu Lab X2D（双喷嘴）", "Bambu Lab", 235, 256, 256, colors=4, multicolor=True, toolheads=2,
       source="官方技术参数页：双喷嘴交集 235.5×256×256 mm（并集 256×256×260）", notes="双喷嘴同时工作取交集区域（保守值）；双色可分工打印。"),
    _p("bambu_a2l", "Bambu Lab A2L", "Bambu Lab", 330, 320, 325, colors=4, multicolor=True,
       source="官方/公开报道：330×320×325 mm；AMS 多色", notes="大尺寸开放式机型，单喷嘴 + AMS 多色。"),
    _p("bambu_h2d_single", "Bambu Lab H2D（单喷嘴）", "Bambu Lab", 325, 320, 325, colors=4, multicolor=True,
       source="官方规格：单喷嘴模式 325×320×325 mm", notes="H2D 单喷嘴模式（主喷头），支持 AMS 2 Pro / AMS HT。"),
    _p("bambu_h2d_dual", "Bambu Lab H2D（双喷嘴）", "Bambu Lab", 300, 320, 320, colors=4, multicolor=True, toolheads=2,
       source="官方规格：双喷嘴交集 300×320×320 mm（并集 350×320×320）", notes="双喷嘴同时工作取交集区域（保守值）；双喷嘴可打印双色 / 支撑材料。"),
    _p("bambu_h2s", "Bambu Lab H2S", "Bambu Lab", 340, 320, 340, colors=4, multicolor=True,
       source="官方 H2 系列页：340×320×340 mm；AMS 2 Pro / AMS HT", notes="大尺寸单喷嘴，350℃ 喷嘴，支持 AMS 多色。"),
    _p("bambu_h2c", "Bambu Lab H2C（Vortek 七热端）", "Bambu Lab", 350, 320, 320, colors=7, multicolor=True, toolheads=2,
       source="官方 H2 系列页：至多 7 喷嘴（Vortek 热端切换），约 350×320×320 mm", notes="双喷嘴 + Vortek 7 热端自动换头系统；用户可自行在配置中调整尺寸与颜色数。"),
    _p("bambu_h3c", "Bambu Lab H3C（9 喷头）", "Bambu Lab", 330, 320, 325, colors=9, multicolor=True, toolheads=9,
       verified=False, source="公开报道（2026-11，待官方页核实）：330×320×325 mm；9 独立喷头 + AMS 3H", notes="9 独立喷头旗舰多色机型，新发布；使用前请核对官方规格。"),
    # ============================================================ Creality 创想三维
    _p("creality_ender3_v3_ke", "Creality Ender-3 V3 KE", "Creality", 220, 220, 240,
       source="官方规格：220×220×240 mm", notes="入门高速单色机型。"),
    _p("creality_k1c", "Creality K1C", "Creality", 220, 220, 250,
       source="官方规格：220×220×250 mm", notes="封闭 CoreXY 单色，碳纤维耗材兼容。"),
    _p("creality_k1_max", "Creality K1 Max", "Creality", 300, 300, 300,
       source="官方规格：300×300×300 mm", notes="大尺寸封闭单色单喷嘴。"),
    _p("creality_k2", "Creality K2（CFS 四色）", "Creality", 260, 260, 260, colors=4, multicolor=True,
       source="公开评测/官方：260×260×260 mm；CFS 四色", notes="封闭腔单喷嘴 + CFS 4 色多色系统。"),
    _p("creality_k2_pro", "Creality K2 Pro（CFS 四色）", "Creality", 300, 300, 300, colors=4, multicolor=True,
       source="官方/评测：300×300×300 mm；CFS 4–16 色", notes="主动恒温腔（最高 60℃），单喷嘴 + CFS 多色。"),
    _p("creality_k2_plus", "Creality K2 Plus（CFS 四色）", "Creality", 350, 350, 350, colors=4, multicolor=True,
       source="官方规格：350×350×350 mm；CFS 4–16 色", notes="大尺寸旗舰，CFS 4 色（可 4 台并联至 16 色）。"),
    # ============================================================ Anycubic 纵维立方
    _p("anycubic_kobra_2_pro", "Anycubic Kobra 2 Pro", "Anycubic", 220, 220, 250,
       source="官方规格：220×220×250 mm", notes="入门高速单色。"),
    _p("anycubic_kx", "Anycubic Kobra X（KX 四色）", "Anycubic", 260, 260, 260, colors=4, multicolor=True,
       source="官方/评测：260×260×260 mm；打印头内置 4 路耗材（最高 19 色）", notes="KX / Kobra X：四路耗材集成打印头，换色快废料少；单喷嘴。"),
    _p("anycubic_kobra_3_v2", "Anycubic Kobra 3 V2（ACE Pro 四色）", "Anycubic", 255, 255, 260, colors=4, multicolor=True,
       source="官方/百科：255×255×260 mm；ACE Pro 4 色（最高 8 色）", notes="单喷嘴 + ACE Pro 多色套件。"),
    _p("anycubic_kobra_s1", "Anycubic Kobra S1（ACE Pro 四色）", "Anycubic", 250, 250, 250, colors=4, multicolor=True,
       source="官网：250×250×250 mm；ACE Pro 四色（双盒 8 色）", notes="封闭腔 CoreXY，单喷嘴 + ACE Pro 多色。"),
    _p("anycubic_kobra_s1_max", "Anycubic Kobra S1 Max（ACE 2 Pro）", "Anycubic", 350, 350, 350, colors=4, multicolor=True,
       source="官方预售/公开报道：350×350×350 mm；最高 16 色", notes="大尺寸封闭 CoreXY，ACE 2 Pro 多色（最高 16 色）。"),
    _p("anycubic_kobra_3_max", "Anycubic Kobra 3 Max（ACE Pro 四色）", "Anycubic", 420, 420, 500, colors=4, multicolor=True,
       verified=False, source="公开资料（待核实）：420×420×500 mm；ACE Pro 四色", notes="超大幅面机型，规格请以官方资料为准。"),
    # ============================================================ Prusa
    _p("prusa_mk4s", "Prusa MK4S", "Prusa", 250, 210, 220,
       source="官方规格：250×210×220 mm", notes="单喷嘴；可选 MMU3 多色。"),
    _p("prusa_core_one", "Prusa CORE One", "Prusa", 250, 220, 270,
       source="官方/评测：250×220×270 mm", notes="封闭 CoreXY 单喷嘴；可选 MMU3。"),
    _p("prusa_core_one_l", "Prusa CORE One L", "Prusa", 300, 300, 330,
       source="官方/评测：300×300×330 mm", notes="CORE One 加大款，封闭腔。"),
    _p("prusa_xl_2", "Prusa XL（双喷头）", "Prusa", 360, 360, 360, colors=2, multicolor=True, toolheads=2,
       source="官方规格：360×360×360 mm；2 工具头", notes="独立双工具头，双色 / 双材料。"),
    _p("prusa_xl_5", "Prusa XL（5 喷头）", "Prusa", 360, 360, 360, colors=5, multicolor=True, toolheads=5,
       source="官方规格：360×360×360 mm；5 工具头", notes="5 独立工具头，5 色 / 5 材料。"),
    # ============================================================ Snapmaker 快造
    _p("snapmaker_u1", "Snapmaker U1（四头）", "Snapmaker", 270, 270, 270, colors=4, multicolor=True, toolheads=4,
       source="官方/评测：270×270×270 mm；4 独立工具头 SnapSwap", notes="四头换色几乎零废料，500 mm/s，喷嘴最高 300℃。"),
    _p("snapmaker_j1s", "Snapmaker J1s（双头）", "Snapmaker", 300, 200, 200, colors=2, multicolor=True, toolheads=2,
       source="官方规格：300×200×200 mm；双喷头 IDEX", notes="IDEX 双头，双色 / 双材料。"),
    _p("snapmaker_artisan", "Snapmaker Artisan（双头）", "Snapmaker", 400, 400, 400, colors=2, multicolor=True, toolheads=2,
       source="官方规格：400×400×400 mm；双喷头", notes="大尺寸双喷头。"),
    # ============================================================ Flashforge 闪铸
    _p("flashforge_ad5m", "Flashforge AD5M", "Flashforge", 220, 220, 220,
       source="官方规格：220×220×220 mm", notes="入门 CoreXY 单色。"),
    _p("flashforge_ad5x", "Flashforge AD5X（IFS 四色）", "Flashforge", 220, 220, 220, colors=4, multicolor=True,
       source="官网参数：220×220×220 mm；IFS 四色直出", notes="单喷嘴 + IFS 4 色进料系统，单喷头数量 1。"),
    _p("flashforge_c5_pro", "闪铸 Creator 5 Pro（四头）", "Flashforge", 256, 256, 256, colors=4, multicolor=True, toolheads=4,
       source="公开参数：256×256×256 mm；4 个喷头", notes="Creator 5 系列四独立喷头多色多材料；使用前请核对官方配置。"),
    # ============================================================ Elegoo 爱乐酷
    _p("elegoo_neptune4pro", "Elegoo Neptune 4 Pro", "Elegoo", 225, 225, 265,
       source="官方规格：225×225×265 mm", notes="入门单色。"),
    _p("elegoo_centauri_carbon", "Elegoo Centauri Carbon", "Elegoo", 256, 256, 256,
       source="官方规格：256×256×256 mm", notes="封闭 CoreXY 单色，320℃ 喷嘴。"),
    # ============================================================ QIDI 起迪
    _p("qidi_q1_pro", "起迪 QIDI Q1 Pro", "QIDI", 245, 245, 245,
       source="官方规格：245×245×245 mm", notes="封闭腔单色。"),
    _p("qidi_plus4", "起迪 QIDI Plus4（QIDI Box 四色）", "QIDI", 305, 305, 280, colors=4, multicolor=True,
       source="官方规格：305×305×280 mm；QIDI Box 四色", notes="大尺寸封闭腔，单喷嘴 + QIDI Box 多色。"),
    # ============================================================ 用户自定义
    _p("custom", "自定义打印机", "自定义", 256, 256, 256, margin=5, source="用户自定义", notes="可在“打印机配置”页编辑尺寸、喷头数与颜色槽数。"),
]


def _is_placeholder(p: dict) -> bool:
    """旧版本里的占位 / 待核实内置项（用户未真正编辑过）：合并时用新的内置规格替换。"""
    try:
        if p.get("verified", True):
            return False
        src = str(p.get("source", ""))
        return any(k in src for k in ("待核实", "占位", "清单"))
    except Exception:
        return False


def merge_with_builtin(existing: list[dict]) -> list[dict]:
    """把内置预设库按 id 合并进已有列表：保留用户已有 / 已修改 / 自定义条目，补充缺失的内置预设，
    旧的占位待核实项替换为最新内置规格，“自定义打印机”始终放在末尾。"""
    by_id = {}
    for p in existing or []:
        if isinstance(p, dict) and p.get("id"):
            by_id[p["id"]] = p
    out = []
    for bp in DEFAULT_PRINTERS:
        pid = bp["id"]
        if pid == "custom":
            continue
        cur = by_id.pop(pid, None)
        if cur is None or _is_placeholder(cur):
            out.append(copy.deepcopy(bp))
        else:
            cur = dict(cur)
            cur.setdefault("toolheads", int(bp.get("toolheads", 1)))
            cur.setdefault("multicolor", bool(cur.get("colors", 1) > 1))
            out.append(cur)
    extras = []
    for pid, p in by_id.items():
        if pid == "custom":
            continue
        p = dict(p)
        p.setdefault("toolheads", 1)
        p.setdefault("multicolor", bool(int(p.get("colors", 1) or 1) > 1))
        extras.append(p)
    out.extend(extras)
    custom = dict(by_id.get("custom") or copy.deepcopy(next(bp for bp in DEFAULT_PRINTERS if bp["id"] == "custom")))
    custom.setdefault("toolheads", 1)
    custom.setdefault("multicolor", bool(int(custom.get("colors", 1) or 1) > 1))
    out.append(custom)
    return out
