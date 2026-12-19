"""从警示牌图片离线识别大致配色与图案（Pillow + numpy 启发式分析，不依赖网络/OCR）。"""
from __future__ import annotations

import numpy as np
from PIL import Image, ImageOps


def _hex(rgb) -> str:
    return "#%02X%02X%02X" % tuple(int(max(0, min(255, round(float(c))))) for c in rgb)


def _kmeans(px: np.ndarray, k: int = 5, iters: int = 12):
    n = len(px)
    if n == 0:
        return []
    rng = np.random.default_rng(7)
    # 仅对饱和度/亮度特征确定性的初始中心，避免随机性
    lum = 0.299 * px[:, 0] + 0.587 * px[:, 1] + 0.114 * px[:, 2]
    order = np.argsort(lum)
    centers = [px[order[int(n * (i + 0.5) / k)]] for i in range(k)]
    centers = np.asarray(centers, dtype=np.float64)
    lab = None
    for _ in range(iters):
        d = ((px[:, None, :] - centers[None, :, :]) ** 2).sum(-1)
        lab = d.argmin(1)
        for j in range(len(centers)):
            m = lab == j
            if m.any():
                centers[j] = px[m].mean(0)
    d = ((px[:, None, :] - centers[None, :, :]) ** 2).sum(-1)
    lab = d.argmin(1)
    counts = np.bincount(lab, minlength=len(centers))
    out = [(centers[j], int(counts[j])) for j in range(len(centers)) if counts[j] > 0]
    out.sort(key=lambda t: -t[1])
    return out


def _lum(c) -> float:
    return float(0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2])


def _is_red(c) -> bool:
    return c[0] > 135 and c[0] > 1.4 * c[1] and c[0] > 1.4 * c[2]


def analyze_sign_image(path: str) -> dict:
    """识别图片中警示牌的大致形状、主色、强调色与图案（图标）建议。"""
    try:
        img = Image.open(path)
        img = ImageOps.exif_transpose(img).convert("RGB")
    except Exception as exc:
        raise ValueError(f"无法读取图片：{exc}")
    W0, H0 = img.size
    img_small = img.copy()
    img_small.thumbnail((200, 200))
    arr = np.asarray(img_small, dtype=np.float32)
    h, w, _ = arr.shape
    bw_ = max(1, h // 25)
    bh_ = max(1, w // 25)
    border = np.concatenate([
        arr[:bw_].reshape(-1, 3), arr[-bw_:].reshape(-1, 3),
        arr[:, :bh_].reshape(-1, 3), arr[:, -bh_:].reshape(-1, 3),
    ])
    paper = np.median(border, axis=0)

    # ---- 主体轮廓：梯度屏障 + 从图像边缘洪泛，得到被边框/边缘包围的标牌轮廓
    gx = np.abs(np.diff(arr, axis=1)).sum(-1)
    gy = np.abs(np.diff(arr, axis=0)).sum(-1)
    grad = np.zeros((h, w), dtype=np.float32)
    grad[:, :-1] += gx
    grad[:, 1:] += gx
    grad[:-1, :] += gy
    grad[1:, :] += gy
    barrier = grad > 52.0
    outside = np.zeros((h, w), dtype=bool)
    from collections import deque
    dq = deque()
    for x in range(w):
        for y in (0, h - 1):
            if not barrier[y, x] and not outside[y, x]:
                outside[y, x] = True
                dq.append((y, x))
    for y in range(h):
        for x in (0, w - 1):
            if not barrier[y, x] and not outside[y, x]:
                outside[y, x] = True
                dq.append((y, x))
    while dq:
        y, x = dq.popleft()
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            ny, nx = y + dy, x + dx
            if 0 <= ny < h and 0 <= nx < w and not outside[ny, nx] and not barrier[ny, nx]:
                outside[ny, nx] = True
                dq.append((ny, nx))
    sil = ~outside
    # 取最大连通域作为标牌主体，过滤背景杂物
    best_comp = None
    seen = np.zeros((h, w), dtype=bool)
    ys_s, xs_s = np.nonzero(sil)
    for sy, sx in zip(ys_s.tolist(), xs_s.tolist()):
        if seen[sy, sx]:
            continue
        comp = []
        q = deque([(sy, sx)])
        seen[sy, sx] = True
        while q:
            y, x = q.popleft()
            comp.append((y, x))
            for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                ny, nx = y + dy, x + dx
                if 0 <= ny < h and 0 <= nx < w and sil[ny, nx] and not seen[ny, nx]:
                    seen[ny, nx] = True
                    q.append((ny, nx))
        if best_comp is None or len(comp) > len(best_comp):
            best_comp = comp
    mask = np.zeros((h, w), dtype=bool)
    if best_comp:
        for (y, x) in best_comp:
            mask[y, x] = True
    # 兜底：轮廓法失效（如无边框或与底色接近）时退回色差法
    if mask.mean() < 0.02 or mask.mean() > 0.985:
        diff = np.abs(arr - paper).sum(-1)
        m2 = diff > 60
        if 0.02 <= m2.mean() <= 0.985:
            mask = m2
        else:
            mask = np.ones((h, w), dtype=bool)
    ys, xs = np.nonzero(mask)
    x0, x1, y0, y1 = int(xs.min()), int(xs.max()), int(ys.min()), int(ys.max())
    bw, bh = x1 - x0 + 1, y1 - y0 + 1
    sub = mask[y0:y1 + 1, x0:x1 + 1]
    fill = float(sub.mean()) if sub.size else 0.0
    aspect = float(bw) / max(1.0, float(bh))

    # 形状粗判：矩形≈1，圆≈0.785，三角≈0.5
    if fill >= 0.985:
        shape = "rect"
    elif fill >= 0.88:
        shape = "rounded_rect"
    elif fill >= 0.68:
        shape = "circle"
    else:
        shape = "triangle"

    roi = arr[y0:y1 + 1, x0:x1 + 1]
    roi_mask = sub
    fg = roi[roi_mask] if int(roi_mask.sum()) > 40 else roi.reshape(-1, 3)
    if len(fg) > 8000:
        step = max(1, len(fg) // 8000)
        fg = fg[::step][:8000]
    clusters = _kmeans(fg, k=5)
    total = sum(c for _, c in clusters) or 1
    palette = [(_hex(col), c / total) for col, c in clusters if c / total >= 0.02]
    plate_rgb = clusters[0][0]
    plate_hex = _hex(plate_rgb)
    plate_lum = _lum(plate_rgb)
    plate_red = _is_red(plate_rgb)
    plate_yellow = (plate_rgb[0] > 150 and plate_rgb[1] > 120 and plate_rgb[2] < 135 and (plate_rgb[0] - plate_rgb[2]) > 55)
    has_red = any(_is_red(col) and c / total >= 0.02 for col, c in clusters)
    has_dark = any(_lum(col) < 95 and c / total >= 0.03 for col, c in clusters)
    has_light = any(_lum(col) > 185 and c / total >= 0.03 for col, c in clusters)

    # 强调色：优先取红色系（禁止类标识常见），否则取与底色亮度差最大的主色
    accent = None
    best_dl = -1.0
    for col, c in clusters[1:]:
        if c / total < 0.02:
            continue
        if _is_red(col):
            accent = col
            break
        dl = abs(_lum(col) - plate_lum)
        if dl > best_dl:
            best_dl = dl
            accent = col
    if accent is None:
        accent = np.array([31, 35, 40], dtype=np.float64)

    # 图案（图标）建议
    if plate_red or (has_red and plate_lum > 165):
        icon = "prohibit"
    elif plate_yellow:
        icon = "bolt" if has_dark else "warning"
    elif has_red and has_light:
        icon = "prohibit"
    else:
        icon = "star" if plate_lum < 120 else "none"

    # 颜色角色分配（保证文字与底色对比度）
    if plate_lum > 150:      # 浅底
        border_hex = _hex(accent)
        text_hex = "#1F2328" if (has_dark or plate_lum > 185) else _hex(accent)
        icon_hex = _hex(accent)
    else:                    # 深底
        border_hex = _hex(accent)
        text_hex = "#F2F4F7" if plate_lum < 130 else "#1F2328"
        icon_hex = "#F2F4F7" if _lum(accent) < 120 else _hex(accent)

    # 建议尺寸（宽 300，按宽高比推算高度）
    target_w = 300.0
    target_h = float(max(70.0, min(360.0, round((target_w / max(aspect, 0.25)) / 5.0) * 5.0)))
    return {
        "palette": palette,
        "shape": shape,
        "fill": round(fill, 3),
        "aspect": round(aspect, 3),
        "plate_color": plate_hex,
        "border_color": border_hex,
        "text_color": text_hex,
        "icon_color": icon_hex,
        "icon": icon,
        "suggest_width": target_w,
        "suggest_height": target_h,
        "plate_lum": round(plate_lum, 1),
        "image_size": (W0, H0),
        "note": "离线启发式识别（主色/K-means 聚类 + 形状填充率 + 色彩规则）；文字内容请手动确认或修改。",
    }
