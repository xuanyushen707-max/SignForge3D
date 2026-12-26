"""字体目录与字形轮廓提取（fontTools + skia-pathops -> shapely 多边形）。

所有长度单位最终转换为毫米。字形坐标 y 轴向上，与 3D 世界坐标一致。
"""
from __future__ import annotations

import json
import logging
import math
import os
import sys
import threading
import time
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Iterable, Callable

try:
    logging.getLogger("fontTools").setLevel(logging.ERROR)
    logging.getLogger("fontTools.ttLib").setLevel(logging.ERROR)
except Exception:
    pass

import pathops
from fontTools.pens.basePen import BasePen
from fontTools.ttLib import TTFont, TTCollection
from shapely.geometry import Polygon, MultiPolygon
from shapely.ops import unary_union

# ---------------------------------------------------------------- 字体目录

_CURATED = [
    # (显示名, 文件名, ttc 索引, 是否中文, 分类)
    ("微软雅黑", "msyh.ttc", 0, True, "中文"),
    ("微软雅黑 粗体", "msyhbd.ttc", 0, True, "中文"),
    ("微软雅黑 UI", "msyh.ttc", 1, True, "中文"),
    ("等线", "Deng.ttf", 0, True, "中文"),
    ("等线 粗体", "Dengb.ttf", 0, True, "中文"),
    ("黑体 SimHei", "simhei.ttf", 0, True, "中文"),
    ("宋体 SimSun", "simsun.ttc", 0, True, "中文"),
    ("楷体 KaiTi（书法）", "simkai.ttf", 0, True, "中文"),
    ("Segoe UI", "segoeui.ttf", 0, False, "英文"),
    ("Segoe UI Semibold", "seguisb.ttf", 0, False, "英文"),
    ("Bahnschrift", "bahnschrift.ttf", 0, False, "英文"),
    ("Georgia（典雅衬线）", "georgia.ttf", 0, False, "艺术·英文装饰"),
    ("Cambria（衬线）", "cambria.ttc", 0, False, "艺术·英文装饰"),
    ("Gabriola（古典花体）", "Gabriola.ttf", 0, False, "艺术·英文花体"),
    ("Ink Free（手写体）", "Inkfree.ttf", 0, False, "艺术·英文花体"),
]

# 项目内置 OFL 开源艺术字体（assets/fonts）：(显示名, 分类, 是否中文)
ART_FONTS = {
    "GreatVibes-Regular.ttf": ("Great Vibes · 典雅花体", "艺术·英文花体", False),
    "Allura-Regular.ttf": ("Allura · 连笔花体", "艺术·英文花体", False),
    "Sacramento-Regular.ttf": ("Sacramento · 手写连笔", "艺术·英文花体", False),
    "Parisienne-Regular.ttf": ("Parisienne · 法式连笔", "艺术·英文花体", False),
    "PinyonScript-Regular.ttf": ("Pinyon Script · 古典花体", "艺术·英文花体", False),
    "AlexBrush-Regular.ttf": ("Alex Brush · 毛笔花体", "艺术·英文花体", False),
    "DancingScript.ttf": ("Dancing Script · 活泼连笔", "艺术·英文花体", False),
    "PlayfairDisplay.ttf": ("Playfair Display · 典雅衬线", "艺术·英文装饰", False),
    "CinzelDecorative-Bold.ttf": ("Cinzel Decorative · 装饰大写", "艺术·英文装饰", False),
    "Lobster-Regular.ttf": ("Lobster · 复古粗体", "艺术·英文装饰", False),
    "MaShanZheng-Regular.ttf": ("马善政毛笔楷书", "艺术·中文", True),
    "ZCOOLXiaoWei-Regular.ttf": ("站酷小薇体", "艺术·中文", True),
    "ZCOOLQingKeHuangYou-Regular.ttf": ("站酷庆科黄油体", "艺术·中文", True),
    "LiuJianMaoCao-Regular.ttf": ("刘建毛草", "艺术·中文", True),
    "LongCang-Regular.ttf": ("龙藏体", "艺术·中文", True),
}

_EXTRA_DIRS = []


def _windows_fonts_dir() -> str:
    windir = os.environ.get("WINDIR", r"C:\Windows")
    return os.path.join(windir, "Fonts")


def extra_font_dirs() -> list[str]:
    dirs = list(_EXTRA_DIRS)
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    cands = [os.path.join(root, "assets", "fonts")]
    meipass = getattr(sys, "_MEIPASS", "")
    if meipass:
        cands.append(os.path.join(meipass, "assets", "fonts"))
    cands.append(os.path.join(os.environ.get("LOCALAPPDATA", ""), "SignForge3D", "fonts"))
    for cand in cands:
        if cand and os.path.isdir(cand) and cand not in dirs:
            dirs.append(cand)
    return dirs


# ---------------------------------------------------------------- 本地字库（系统已安装字体）

_USER_SYSTEM_FONTS_DIR = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "Windows", "Fonts")
_LOCAL_SKIP_WORDS = ("wingding", "webding", "marlett", "mdl2", "holomd", "segmdl2", "seguiemj", "segoe ui emoji",
                     "seguisym", "segoe ui symbol", "symbol", "emoji", "icon", "icons", "awesome", "material")


def _local_cache_path() -> str:
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    d = os.path.join(base, "SignForge3D")
    try:
        os.makedirs(d, exist_ok=True)
    except OSError:
        pass
    return os.path.join(d, "fonts_cache.json")


_local_lock = threading.Lock()
_local_mem: list[dict] | None = None
_local_loading = False
_local_thread: threading.Thread | None = None


def _system_font_files() -> list[str]:
    files = []
    dirs = [_windows_fonts_dir(), _USER_SYSTEM_FONTS_DIR]
    skip_dirs = {os.path.abspath(d).lower() for d in extra_font_dirs()}
    for d in dirs:
        if not d or not os.path.isdir(d):
            continue
        ad = os.path.abspath(d).lower()
        try:
            names = sorted(os.listdir(d))
        except OSError:
            continue
        for fn in names:
            low = fn.lower()
            if not low.endswith((".ttf", ".otf", ".ttc")):
                continue
            p = os.path.join(d, fn)
            if os.path.abspath(p).lower() in skip_dirs:
                continue
            if os.path.isfile(p):
                files.append(p)
    return files


def _parse_font_file(path: str) -> list[dict]:
    """解析单一字体文件：读取 家族/子样式/是否中文/是否可正常提取字形（无效字体返回空）。"""
    out = []
    base = os.path.basename(path)
    try:
        if path.lower().endswith(".ttc"):
            col = TTCollection(path, lazy=True)
            try:
                n = len(col.fonts)
            except Exception:
                n = 0
            faces = [(i, col.fonts[i]) for i in range(min(n, 8))]
        else:
            faces = [(0, TTFont(path, lazy=True))]
    except Exception:
        return out
    seen_names = set()
    for idx, font in faces:
        try:
            nm = font["name"]
            fam = (nm.getDebugName(16) or nm.getDebugName(1) or "").strip()
            sub = (nm.getDebugName(17) or nm.getDebugName(2) or "").strip()
            if not fam:
                continue
            low_all = (fam + " " + sub).lower()
            if any(w in low_all for w in _LOCAL_SKIP_WORDS):
                continue
            try:
                cmap = font.getBestCmap() or {}
            except Exception:
                cmap = {}
            has_latin = any(c in cmap for c in (65, 97, 48))
            cjk = 0x4E2D in cmap
            if not (has_latin or cjk):
                continue
            # 实测字形轮廓提取，过滤损坏 / 仅点阵 / 无法建模的字体
            face = FontFace(path, idx, _font=font)
            ch = "中" if cjk else "A"
            try:
                gd = face.glyph(ch, tolerance=0.6)
                if gd.missing or gd.geom.is_empty or (gd.bbox[2] - gd.bbox[0]) <= 0 or (gd.bbox[3] - gd.bbox[1]) <= 0:
                    continue
            except Exception:
                continue
            key = (fam.lower(), sub.lower())
            if key in seen_names:
                continue
            seen_names.add(key)
            raw = (fam + " " + sub).strip() if (sub and sub.lower() not in ("regular", "normal", "book", "roman")) else fam
            if sub and sub.lower() not in ("regular", "normal", "book", "roman") and sub.lower() not in fam.lower():
                raw = f"{fam} {sub}"
            out.append({"index": idx, "name": raw, "family": fam, "sub": sub, "cjk": bool(cjk)})
        except Exception:
            continue
    return out


def _scan_local_fonts(force: bool = False) -> list[dict]:
    """扫描本机已安装字体（带磁盘缓存，按文件 mtime/size 增量更新）。"""
    cache_path = _local_cache_path()
    files = _system_font_files()
    cache_files: dict = {}
    if not force:
        try:
            with open(cache_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and isinstance(data.get("files"), dict):
                cache_files = data["files"]
        except Exception:
            cache_files = {}
    new_cache = {}
    file_faces = {}
    changed = force or (not cache_files)
    for p in files:
        key = os.path.abspath(p).lower()
        try:
            st = os.stat(p)
            mtime, size = int(st.st_mtime), int(st.st_size)
        except OSError:
            changed = True
            continue
        ent = cache_files.get(key)
        if (not force) and isinstance(ent, dict) and ent.get("mtime") == mtime and ent.get("size") == size and isinstance(ent.get("faces"), list):
            faces = ent["faces"]
        else:
            faces = _parse_font_file(p)
            changed = True
            try:
                time.sleep(0.002)  # 让出 GIL，避免首次扫描字库时拖慢界面主线程
            except Exception:
                pass
        new_cache[key] = {"mtime": mtime, "size": size, "faces": faces}
        if faces:
            file_faces[p] = faces
    if changed:
        try:
            tmp = cache_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"version": 1, "files": new_cache}, f, ensure_ascii=False)
            os.replace(tmp, cache_path)
        except Exception:
            pass
    # 组装字体条目（排除已由内置/精选/导入字体覆盖的 (路径, 索引) 与重名 ID）
    base_ids = set()
    for f in _base_fonts():
        base_ids.add(f["id"])
    result = []
    for p, faces in file_faces.items():
        for fc in faces:
            fid = f"{os.path.basename(p)}#{int(fc['index'])}".lower()
            if fid in base_ids or any(r["id"] == fid for r in result):
                continue
            result.append({
                "id": fid, "name": fc["name"], "path": p, "index": int(fc["index"]),
                "cjk": bool(fc.get("cjk")), "category": "本地字库", "local": True,
            })
    result.sort(key=lambda f: (0 if f.get("cjk") else 1, f["name"].lower()))
    return result


def list_local_fonts(force: bool = False) -> list[dict]:
    """同步获取本机已安装字库（首次扫描约数秒，之后读缓存；结果已验证字形可提取）。"""
    global _local_mem
    with _local_lock:
        if _local_mem is not None and not force:
            return list(_local_mem)
        _local_mem = _scan_local_fonts(force=force)
        try:
            list_fonts.cache_clear()   # 本地字库就绪后清掉此前不含本地字库的列表缓存
        except Exception:
            pass
        return list(_local_mem)


def local_fonts_if_ready() -> list[dict]:
    """后台预热完成后返回本地字库；未就绪时返回空列表（不阻塞界面）。"""
    if _local_mem is None:
        return []
    return list(_local_mem)


def preload_local_fonts(callback: Callable[[], None] | None = None) -> list[dict]:
    """后台线程预热本地字库缓存（不阻塞界面启动）；完成后回调 callback。"""
    global _local_loading, _local_thread
    try:
        list_local_fonts()
    except Exception:
        pass
    if callback is not None:
        try:
            callback()
        except Exception:
            pass
    return list(_local_mem or [])


def warm_local_fonts_async(callback: Callable[[], None] | None = None) -> None:
    global _local_loading, _local_thread
    with _local_lock:
        if _local_mem is not None:
            ready = True
        else:
            ready = False
        if not ready and _local_loading:
            return
        if not ready:
            _local_loading = True
    if ready:
        if callback is not None:
            try:
                callback()
            except Exception:
                pass
        return
    def _run():
        global _local_loading
        try:
            list_local_fonts()
        except Exception:
            pass
        finally:
            _local_loading = False
        if callback is not None:
            try:
                callback()
            except Exception:
                pass
    t = threading.Thread(target=_run, name="SignForgeLocalFonts", daemon=True)
    _local_thread = t
    t.start()


def validate_font_catalog(fonts: list[dict] | None = None, height_mm: float = 40.0) -> list[tuple[str, str]]:
    """字体体检：检查路径存在、字体可加载、且能真正提取出非空字形轮廓（中文取样「中」、英文取样「A」）。"""
    fonts = list_fonts(include_local=True) if fonts is None else fonts
    problems = []
    for f in fonts:
        name = f.get("name") or f.get("id") or "?"
        try:
            path = f.get("path", "")
            if not path or not os.path.isfile(path):
                problems.append((name, "文件不存在"))
                continue
            face = _load_face(path, int(f.get("index", 0)))
            if not face.family_name:
                problems.append((name, "缺少字体名称"))
            ch = "中" if f.get("cjk") else "A"
            gd = face.glyph_mm(ch, height_mm, 0.03)
            if gd.missing or gd.geom.is_empty or (gd.bbox[2] - gd.bbox[0]) <= 0.01 or (gd.bbox[3] - gd.bbox[1]) <= 0.01:
                problems.append((name, f"测试字符「{ch}」无法生成轮廓"))
        except Exception as exc:
            problems.append((name, f"加载失败：{type(exc).__name__}: {exc}"))
    return problems


def _base_fonts() -> list[dict]:
    """内置艺术字体 + 精选系统字体 + 用户导入字体（不含本地字库全量扫描）。"""
    return list_fonts(include_local=False)


@lru_cache(maxsize=4)
def list_fonts(include_local: bool = False) -> list[dict]:
    """返回可用字体列表：id, name, path, index, cjk, category。
    include_local=True 时附带「本地字库」（系统已安装字体；需已通过后台预热或缓存加载，不阻塞）。"""
    result = []
    seen = set()
    fdir = _windows_fonts_dir()
    # 1) 内置艺术字体（项目 assets/fonts 优先展示）
    for d in extra_font_dirs():
        try:
            entries = sorted(os.listdir(d))
        except OSError:
            continue
        for fn in entries:
            if fn in ART_FONTS:
                path = os.path.join(d, fn)
                if not os.path.exists(path):
                    continue
                label, cat, cjk = ART_FONTS[fn]
                fid = f"{fn}#0".lower()
                if fid in seen:
                    continue
                seen.add(fid)
                result.append({"id": fid, "name": label, "path": path, "index": 0, "cjk": cjk, "category": cat})
    # 2) 系统字体
    for name, fname, index, cjk, cat in _CURATED:
        path = os.path.join(fdir, fname)
        if os.path.exists(path):
            fid = f"{fname}#{index}".lower()
            if fid in seen:
                continue
            result.append({"id": fid, "name": name, "path": path, "index": index, "cjk": cjk, "category": cat})
            seen.add(fid)
    # 3) 用户导入字体
    for d in extra_font_dirs():
        if os.path.abspath(d) == os.path.abspath(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "fonts")):
            continue
        try:
            entries = sorted(os.listdir(d))
        except OSError:
            continue
        for fn in entries:
            low = fn.lower()
            if not low.endswith((".ttf", ".otf", ".ttc")) or fn in ART_FONTS:
                continue
            path = os.path.join(d, fn)
            fid = f"{fn}#0".lower()
            if fid in seen:
                continue
            label = os.path.splitext(fn)[0]
            try:
                face = _load_face(path, 0)
                label = face.family_name or label
            except Exception:
                pass
            result.append({"id": fid, "name": label + "（导入）", "path": path, "index": 0, "cjk": True, "category": "导入字体"})
            seen.add(fid)
    # 4) 本地字库（后台预热完成后自动加入；不阻塞界面启动）
    if include_local:
        base_paths = {(os.path.abspath(f["path"]).lower(), int(f.get("index", 0))) for f in result}
        for f in local_fonts_if_ready():
            key = (os.path.abspath(f["path"]).lower(), int(f.get("index", 0)))
            if key in base_paths or f["id"] in seen:
                continue
            seen.add(f["id"])
            result.append(f)
    return result


def art_fonts() -> list[dict]:
    """艺术字体列表（英文花体 / 装饰字体 / 中文艺术字）。"""
    return [f for f in list_fonts() if str(f.get("category", "")).startswith("艺术")]


def font_by_id(fid: str) -> dict | None:
    fonts = list_fonts(include_local=True)
    for f in fonts:
        if f["id"] == fid:
            return f
    # 本地字库尚未预热完成时，按需同步加载一次（打开含本地字体的项目不丢字体）
    if fid and "#" in fid and not os.path.exists(fid):
        try:
            list_local_fonts()
            refresh_fonts()
            for f in list_fonts(include_local=True):
                if f["id"] == fid:
                    return f
        except Exception:
            pass
    # 允许直接传入路径
    if fid and os.path.exists(fid):
        return {"id": fid, "name": os.path.splitext(os.path.basename(fid))[0], "path": fid, "index": 0, "cjk": True}
    # 系统缺少默认中文字体（如英文版 Windows 未安装微软雅黑 / 宋体）时，回退到随软件附带的中文字体，保证默认模板仍可正常建模
    low = (fid or "").lower()
    if low.startswith(("msyh", "deng", "simhei", "simsun", "simkai", "simfang")):
        bundled = list_fonts(include_local=False)
        for alt in ("zcoolqingkehuangyou-regular.ttf#0", "zcoolxiaowei-regular.ttf#0",
                    "longcang-regular.ttf#0", "liujianmaocao-regular.ttf#0", "mashanzheng-regular.ttf#0"):
            for f in bundled:
                if f["id"] == alt:
                    return f
    return None


def refresh_fonts() -> None:
    list_fonts.cache_clear()
    _face_cache.clear()


def refresh_local_fonts() -> None:
    """强制重新扫描本机字库并刷新字体列表缓存。"""
    list_local_fonts(force=True)
    refresh_fonts()


def clear_font_list_cache() -> None:
    """本地字库预热完成后仅清字体列表缓存（保留已加载字体面缓存）。"""
    list_fonts.cache_clear()


# ---------------------------------------------------------------- 轮廓展平

class _FlattenPen(BasePen):
    """把字形轮廓（含二次/三次贝塞尔）按容差展平为折线轮廓列表。"""

    def __init__(self, glyphSet, tolerance: float):
        super().__init__(glyphSet)
        self.tol = max(0.02, float(tolerance))
        self.contours: list[list[tuple[float, float]]] = []
        self._cur: list[tuple[float, float]] = []

    def _moveTo(self, p):
        if len(self._cur) >= 3:
            self.contours.append(self._cur)
        self._cur = [(float(p[0]), float(p[1]))]

    def _lineTo(self, p):
        pt = (float(p[0]), float(p[1]))
        if not self._cur or abs(self._cur[-1][0] - pt[0]) > 1e-9 or abs(self._cur[-1][1] - pt[1]) > 1e-9:
            self._cur.append(pt)

    def _qCurveToOne(self, p1, p2):
        p0 = self._cur[-1] if self._cur else (0.0, 0.0)
        self._flatten_quad(p0, (float(p1[0]), float(p1[1])), (float(p2[0]), float(p2[1])), 0)

    def _flatten_quad(self, p0, p1, p2, depth):
        # 中点到控制点弦距离
        mx, my = (p0[0] + 2 * p1[0] + p2[0]) / 4.0, (p0[1] + 2 * p1[1] + p2[1]) / 4.0
        dx, dy = p2[0] - p0[0], p2[1] - p0[1]
        L = math.hypot(dx, dy)
        if L < 1e-9:
            dist = math.hypot(mx - p0[0], my - p0[1])
        else:
            dist = abs(dx * (p0[1] - my) - (p0[0] - mx) * dy) / L
        if depth >= 10 or dist <= self.tol * 0.5:
            self._cur.append(p2)
            return
        a = ((p0[0] + p1[0]) / 2, (p0[1] + p1[1]) / 2)
        b = ((p1[0] + p2[0]) / 2, (p1[1] + p2[1]) / 2)
        c = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        self._flatten_quad(p0, a, c, depth + 1)
        self._flatten_quad(c, b, p2, depth + 1)

    def _curveToOne(self, p1, p2, p3):
        p0 = self._cur[-1] if self._cur else (0.0, 0.0)
        self._flatten_cubic(p0, (float(p1[0]), float(p1[1])), (float(p2[0]), float(p2[1])),
                            (float(p3[0]), float(p3[1])), 0)

    def _flatten_cubic(self, p0, p1, p2, p3, depth):
        dx, dy = p3[0] - p0[0], p3[1] - p0[1]
        L = math.hypot(dx, dy)
        d1 = abs((p1[0] - p3[0]) * dy - (p1[1] - p3[1]) * dx)
        d2 = abs((p2[0] - p3[0]) * dy - (p2[1] - p3[1]) * dx)
        dmax = max(d1, d2) / max(L, 1e-9)
        if depth >= 10 or dmax <= self.tol:
            self._cur.append(p3)
            return
        a = ((p0[0] + p1[0]) / 2, (p0[1] + p1[1]) / 2)
        b = ((p1[0] + p2[0]) / 2, (p1[1] + p2[1]) / 2)
        c = ((p2[0] + p3[0]) / 2, (p2[1] + p3[1]) / 2)
        d = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        e = ((b[0] + c[0]) / 2, (b[1] + c[1]) / 2)
        m = ((d[0] + e[0]) / 2, (d[1] + e[1]) / 2)
        self._flatten_cubic(p0, a, d, m, depth + 1)
        self._flatten_cubic(m, e, c, p3, depth + 1)

    def _closePath(self):
        if len(self._cur) >= 3:
            self.contours.append(self._cur)
        self._cur = []

    def _endPath(self):
        self._closePath()


# ---------------------------------------------------------------- 字体面

@dataclass
class GlyphData:
    char: str
    geom: object          # shapely (Multi)Polygon，字体单位，y 向上
    bbox: tuple[float, float, float, float]  # minx, miny, maxx, maxy
    advance: float        # 字体单位
    missing: bool = False


class FontFace:
    def __init__(self, path: str, index: int = 0, _font=None):
        self.path = path
        self.index = index
        self._font: TTFont | None = None
        self._preloaded = _font
        self._glyph_set = None
        self._cmap: dict | None = None
        self.units_per_em = 1000
        self.family_name = ""
        self.ascent = 800
        self.descent = -200
        self._glyph_cache: dict[tuple[str, float], GlyphData] = {}

    def _ensure(self):
        if self._font is not None:
            return
        if self._preloaded is not None:
            self._font = self._preloaded
            self._preloaded = None
            self._init_tables()
            return
        low = self.path.lower()
        if low.endswith(".ttc"):
            # 仅按需懒加载当前字形用到的表（不再一次性 ensureDecompiled 整个字体，冷启动快 8-10 倍）
            self._font = TTFont(self.path, fontNumber=min(self.index, 64), lazy=True)
        else:
            self._font = TTFont(self.path, lazy=True)
        self._init_tables()

    def _init_tables(self):
        self._glyph_set = self._font.getGlyphSet()
        self.units_per_em = int(self._font["head"].unitsPerEm) or 1000
        self._cmap = self._font.getBestCmap() or {}
        try:
            self.family_name = self._font["name"].getDebugName(1) or os.path.basename(self.path)
        except Exception:
            self.family_name = os.path.basename(self.path)
        hhea = self._font["hhea"] if "hhea" in self._font else None
        if hhea is not None:
            self.ascent = int(hhea.ascent)
            self.descent = int(hhea.descent)
        else:
            self.ascent = int(self.units_per_em * 0.88)
            self.descent = -int(self.units_per_em * 0.12)

    def has_char(self, ch: str) -> bool:
        self._ensure()
        return ord(ch) in self._cmap

    def glyph_name(self, ch: str) -> str | None:
        self._ensure()
        return self._cmap.get(ord(ch))

    def glyph(self, ch: str, tolerance: float = 0.35) -> GlyphData:
        """提取字形（字体单位）。tolerance 为字体单位下的曲线展平容差。"""
        key = (ch, round(tolerance, 3))
        if key in self._glyph_cache:
            return self._glyph_cache[key]
        self._ensure()
        gname = self._cmap.get(ord(ch))
        missing = False
        hmtx = self._font["hmtx"]
        if gname is None:
            # 缺字：回退到 .notdef 或返回空
            gname = ".notdef"
            missing = True
        advance = float(hmtx[gname][0]) if gname in hmtx.metrics else self.units_per_em * 0.5
        if missing or gname == ".notdef" and ch not in ("\uFFFD",):
            data = GlyphData(ch, MultiPolygon(), (0, 0, 0, 0), advance, True)
            self._glyph_cache[key] = data
            return data
        pen = _FlattenPen(self._glyph_set, tolerance)
        try:
            self._glyph_set[gname].draw(pen)
        except Exception:
            data = GlyphData(ch, MultiPolygon(), (0, 0, 0, 0), advance, True)
            self._glyph_cache[key] = data
            return data
        contours = pen.contours + ([pen._cur] if len(pen._cur) >= 3 else [])
        geom = contours_to_geometry(contours)
        if geom.is_empty:
            data = GlyphData(ch, MultiPolygon(), (0, 0, 0, 0), advance, missing)
            self._glyph_cache[key] = data
            return data
        geom = _clean_geometry(geom)
        b = geom.bounds
        data = GlyphData(ch, geom, b, advance, missing)
        self._glyph_cache[key] = data
        return data

    def glyph_mm(self, ch: str, height_mm: float, tol_mm: float = 0.03) -> GlyphData:
        """返回按目标字高缩放到毫米、以字形外接框中心为原点的字形。"""
        # 先取字体单位轮廓，再用毫米容差重新展平
        raw = self.glyph(ch, tolerance=0.35)
        if raw.missing or raw.geom.is_empty:
            return GlyphData(ch, MultiPolygon(), (0, 0, 0, 0), 0.0, True)
        b = raw.bbox
        h = b[3] - b[1]
        if h <= 0:
            return GlyphData(ch, MultiPolygon(), (0, 0, 0, 0), 0.0, True)
        scale = height_mm / h
        # 字体单位容差 = 毫米容差 / scale
        tol_units = max(0.05, tol_mm / max(scale, 1e-6))
        gd = self.glyph(ch, tolerance=min(tol_units, 4.0))
        from shapely import affinity
        g = affinity.scale(gd.geom, xfact=scale, yfact=scale, origin=(0, 0))
        g = affinity.translate(g, xoff=-(b[0] + b[2]) / 2 * scale, yoff=-(b[1] + b[3]) / 2 * scale)
        g = _clean_geometry(g)
        bb = g.bounds if not g.is_empty else (0, 0, 0, 0)
        return GlyphData(ch, g, bb, gd.advance * scale, False)

    def glyph_mm_origin(self, ch: str, height_mm: float, tol_mm: float = 0.03) -> GlyphData:
        """返回按目标字高缩放、保持字体原点坐标系（基线 y=0、笔位 x=0）的字形（毫米）。
        用于连笔花体按字体步进(advance)布局。"""
        raw = self.glyph(ch, tolerance=0.35)
        if raw.missing or raw.geom.is_empty:
            return GlyphData(ch, MultiPolygon(), (0, 0, 0, 0), 0.0, True)
        b = raw.bbox
        h = b[3] - b[1]
        if h <= 0:
            return GlyphData(ch, MultiPolygon(), (0, 0, 0, 0), 0.0, True)
        scale = height_mm / h
        tol_units = max(0.05, tol_mm / max(scale, 1e-6))
        gd = self.glyph(ch, tolerance=min(tol_units, 4.0))
        from shapely import affinity
        g = affinity.scale(gd.geom, xfact=scale, yfact=scale, origin=(0, 0))
        g = _clean_geometry(g)
        bb = g.bounds if not g.is_empty else (0, 0, 0, 0)
        return GlyphData(ch, g, bb, gd.advance * scale, False)

    def glyph_height_units(self, ch: str) -> float:
        raw = self.glyph(ch, tolerance=0.35)
        if raw.missing or raw.geom.is_empty:
            return 0.0
        b = raw.bbox
        return float(b[3] - b[1])


_face_cache: dict[tuple[str, int], FontFace] = {}


def _load_face(path: str, index: int = 0) -> FontFace:
    key = (os.path.abspath(path).lower(), index)
    face = _face_cache.get(key)
    if face is None:
        face = FontFace(path, index)
        face._ensure()
        _face_cache[key] = face
    return face


def get_face(path: str, index: int = 0) -> FontFace:
    return _load_face(path, index)


# ---------------------------------------------------------------- 2D 轮廓 -> shapely

def contours_to_geometry(contours: Iterable[list[tuple[float, float]]]) -> object:
    """使用 skia-pathops 以非零环绕规则清理自交/重叠轮廓，输出 shapely 多边形。"""
    path = pathops.Path()
    pen = path.getPen()
    n = 0
    for c in contours:
        if len(c) < 3:
            continue
        pen.moveTo((float(c[0][0]), float(c[0][1])))
        for p in c[1:]:
            pen.lineTo((float(p[0]), float(p[1])))
        pen.closePath()
        n += 1
    if n == 0:
        return MultiPolygon()
    try:
        path = pathops.simplify(path, fix_winding=True)
    except Exception:
        pass
    rings: list[list[tuple[float, float]]] = []
    cur: list[tuple[float, float]] = []
    for verb, pts in path.segments:
        if verb == "moveTo":
            if len(cur) >= 3:
                rings.append(cur)
            cur = [tuple(pts[0])]
        elif verb == "lineTo":
            cur.append(tuple(pts[0]))
        elif verb == "closePath":
            if len(cur) >= 3:
                rings.append(cur)
            cur = []
        elif verb in ("qCurveTo", "curveTo", "conicTo"):
            if pts:
                cur.append(tuple(pts[-1]))
    if len(cur) >= 3:
        rings.append(cur)
    polys = []
    for r in rings:
        try:
            pg = Polygon(r)
            if not pg.is_valid:
                pg = pg.buffer(0)
            if pg.area > 1e-9:
                polys.append(pg)
        except Exception:
            continue
    if not polys:
        return MultiPolygon()
    if len(polys) == 1:
        return polys[0]
    # pathops 输出轮廓互不重叠且正确嵌套：对称差即得带孔多边形
    acc = polys[0]
    for pg in polys[1:]:
        try:
            acc = acc.symmetric_difference(pg)
        except Exception:
            acc = unary_union([acc, pg])
    return _clean_geometry(acc)


def _clean_geometry(geom):
    if geom is None:
        return MultiPolygon()
    if not geom.is_valid:
        try:
            geom = geom.buffer(0)
        except Exception:
            return MultiPolygon()
    return geom


def glyph_entries(face: FontFace, text: str, height_mm: float, tol_mm: float = 0.03) -> tuple[list[dict], list[str]]:
    """按行拆分文本，返回 [{char, geom, w, h, missing, line, index}]，geom 已按字高缩放并居中。"""
    entries = []
    missing_chars = []
    lines = text.replace("\r", "").split("\n")
    idx = 0
    for li, line in enumerate(lines):
        for ch in line:
            if ch in (" ", "\u3000", "\t"):
                entries.append({"char": ch, "space": True, "line": li, "index": idx, "advance": height_mm * 0.35})
                idx += 1
                continue
            gd = face.glyph_mm(ch, height_mm, tol_mm)
            if gd.missing or gd.geom.is_empty:
                if ch not in missing_chars:
                    missing_chars.append(ch)
                entries.append({"char": ch, "geom": MultiPolygon(), "w": 0.0, "h": 0.0, "missing": True,
                                "line": li, "index": idx, "advance": height_mm * 0.6})
            else:
                w = gd.bbox[2] - gd.bbox[0]
                h = gd.bbox[3] - gd.bbox[1]
                adv = max(w, 0.0) if not gd.advance else max(w, gd.advance)
                entries.append({"char": ch, "geom": gd.geom, "w": w, "h": h, "missing": False,
                                "line": li, "index": idx, "advance": adv})
            idx += 1
    return entries, missing_chars
