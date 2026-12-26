"""中央 3D 视口（QOpenGLWidget + GLSL 330）：旋转/缩放/平移、部件拾取、独立显示、
爆炸视图、装配预览、打印平台预览、剖面视图、LED/孔位可视化选择与拖动。"""
from __future__ import annotations

import math
import time

import numpy as np
from PySide6.QtCore import Qt, QTimer, Signal, QPointF, QRectF, QPoint, QSize
from PySide6.QtGui import QSurfaceFormat, QMatrix4x4, QVector3D, QVector4D, QColor, QPainter, QPen, QFont, QFontMetrics
from PySide6.QtOpenGL import (QOpenGLShaderProgram, QOpenGLShader, QOpenGLBuffer, QOpenGLVertexArrayObject)
from PySide6.QtOpenGLWidgets import QOpenGLWidget
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel, QApplication

from . import theme as th
from . import icons
from .widgets import IconButton, FluentButton, FluentSlider, NumberBox

GL_FLOAT = 0x1406
GL_UNSIGNED_INT = 0x1405
GL_TRIANGLES = 0x0004
GL_LINES = 0x0001
GL_DEPTH_TEST = 0x0B71
GL_BLEND = 0x0BE2
GL_SRC_ALPHA = 0x0302
GL_ONE_MINUS_SRC_ALPHA = 0x0303
GL_CULL_FACE = 0x0B44
GL_POLYGON_OFFSET_FILL = 0x8037
GL_LEQUAL = 0x0203
GL_LESS = 0x0201
GL_COLOR_BUFFER_BIT = 0x4000
GL_DEPTH_BUFFER_BIT = 0x0100

VS_BG = """#version 330 core
out vec2 vUV;
void main(){
    vec2 p = vec2((gl_VertexID == 1) ? 3.0 : -1.0, (gl_VertexID == 2) ? 3.0 : -1.0);
    vUV = p * 0.5 + 0.5;
    gl_Position = vec4(p, 0.0, 1.0);
}
"""
FS_BG = """#version 330 core
in vec2 vUV;
uniform vec3 uTop; uniform vec3 uBottom;
out vec4 FragColor;
void main(){
    vec3 col = mix(uBottom, uTop, smoothstep(0.0, 1.0, vUV.y));
    vec2 c = (vUV - vec2(0.5, 0.58)) * vec2(1.25, 1.0);
    float vig = smoothstep(0.95, 0.15, length(c));
    col *= mix(0.82, 1.0, vig);
    FragColor = vec4(col, 1.0);
}
"""

VS_MESH = """#version 330 core
layout(location=0) in vec3 aPos;
layout(location=1) in vec3 aNormal;
uniform mat4 uModel; uniform mat4 uView; uniform mat4 uProj;
out vec3 vWorld; out vec3 vNormal;
void main(){
    vec4 w = uModel * vec4(aPos, 1.0);
    vWorld = w.xyz;
    vNormal = mat3(uModel) * aNormal;
    gl_Position = uProj * uView * w;
}
"""
FS_MESH = """#version 330 core
in vec3 vWorld; in vec3 vNormal;
uniform vec4 uBaseColor;
uniform vec3 uCamPos;
uniform vec3 uAccent;
uniform float uSelected;
uniform float uEmissive;
uniform float uClipOn;
uniform float uClipY;
uniform float uAlphaScale;
out vec4 FragColor;
void main(){
    if (uClipOn > 0.5 && vWorld.y < uClipY) discard;
    vec3 N = normalize(vNormal);
    vec3 V = normalize(uCamPos - vWorld);
    vec3 base = uBaseColor.rgb;
    vec3 col;
    if (uEmissive > 0.5) {
        float f = 0.72 + 0.38 * clamp(dot(N, normalize(vec3(0.2, -0.6, 0.75))), 0.0, 1.0);
        float core = 0.85 + 0.15 * clamp(dot(N, V), 0.0, 1.0);
        col = base * f * (0.9 + 0.35 * core);
    } else {
        vec3 L1 = normalize(vec3(-0.45, -0.75, 0.95));
        vec3 L2 = normalize(vec3(0.85, -0.25, 0.35));
        float d1 = max(dot(N, L1), 0.0);
        float d2 = max(dot(N, L2), 0.0);
        float hemi = N.z * 0.5 + 0.5;
        vec3 amb = mix(vec3(0.16, 0.17, 0.20), vec3(0.34, 0.37, 0.42), hemi);
        vec3 H = normalize(L1 + V);
        float spec = pow(max(dot(N, H), 0.0), 56.0) * 0.42;
        float rim = pow(1.0 - max(dot(N, V), 0.0), 3.0) * 0.16;
        col = base * (amb + d1 * 0.78 + d2 * 0.22) + vec3(spec) + vec3(0.75, 0.84, 1.0) * rim;
        if (uSelected > 0.5) {
            float rim2 = pow(1.0 - max(dot(N, V), 0.0), 1.8);
            col = mix(col, uAccent, 0.14) + uAccent * (0.20 + 0.55 * rim2);
        }
        col = pow(col, vec3(0.92));
    }
    float alpha = uBaseColor.a * uAlphaScale;
    FragColor = vec4(col, alpha);
}
"""

VS_LINE = """#version 330 core
layout(location=0) in vec3 aPos;
uniform mat4 uMVP;
void main(){ gl_Position = uMVP * vec4(aPos, 1.0); }
"""
FS_LINE = """#version 330 core
uniform vec4 uColor; uniform float uClipOn; uniform float uClipY; uniform mat4 uModel;
in vec3 vUnused;
out vec4 FragColor;
void main(){ FragColor = uColor; }
"""
VS_LINE2 = """#version 330 core
layout(location=0) in vec3 aPos;
uniform mat4 uModel; uniform mat4 uView; uniform mat4 uProj;
out vec3 vWorld;
void main(){ vec4 w = uModel * vec4(aPos, 1.0); vWorld = w.xyz; gl_Position = uProj * uView * w; }
"""
FS_LINE2 = """#version 330 core
in vec3 vWorld; uniform vec4 uColor; uniform float uClipOn; uniform float uClipY;
out vec4 FragColor;
void main(){ if (uClipOn > 0.5 && vWorld.y < uClipY) discard; FragColor = uColor; }
"""



def _u1(gl, prog, name: str, v):
    loc = prog.uniformLocation(name.encode())
    if loc >= 0:
        gl.glUniform1f(loc, float(v))


def _um(prog, name: str, m: QMatrix4x4):
    loc = prog.uniformLocation(name.encode())
    if loc >= 0:
        prog.setUniformValue(loc, m)


def _u3(gl, prog, name: str, r, g, b):
    loc = prog.uniformLocation(name.encode())
    if loc >= 0:
        gl.glUniform3f(loc, float(r), float(g), float(b))


def _u4(gl, prog, name: str, r, g, b, a):
    loc = prog.uniformLocation(name.encode())
    if loc >= 0:
        gl.glUniform4f(loc, float(r), float(g), float(b), float(a))


def _uc(gl, prog, name: str, c: QColor, alpha: float | None = None):
    _u4(gl, prog, name, c.redF(), c.greenF(), c.blueF(), c.alphaF() if alpha is None else alpha)


def _hex_to_rgb(h: str):
    c = QColor(th.normalize_hex(h, "#2C8EC4"))
    return (c.redF(), c.greenF(), c.blueF())


class _OverlayBar(QWidget):
    """浮动在 3D 视口上方的圆角工具条容器。"""

    def __init__(self, parent=None, spacing: int = 4, margins=(8, 5, 8, 5)):
        super().__init__(parent)
        self._lay = QHBoxLayout(self)
        self._lay.setContentsMargins(*margins)
        self._lay.setSpacing(spacing)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def add(self, w: QWidget):
        self._lay.addWidget(w)
        self.adjustSize()

    def paintEvent(self, e):
        t = th.theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        bg = t.c("overlay", 0.88 if t.dark else 0.94)
        p.setBrush(bg)
        p.setPen(QPen(t.c("border", 0.9), 1.0))
        p.drawRoundedRect(QRectF(0.5, 0.5, self.width() - 1, self.height() - 1), 11, 11)
        p.end()


class _MiniToggle(QWidget):
    """视口叠加层的小型文字开关按钮（如 等轴/前/顶/右）。"""
    clicked = Signal()

    def __init__(self, text: str, tooltip: str = "", checkable: bool = False, parent=None, min_w: int = 0):
        super().__init__(parent)
        self._text = text
        self._checkable = checkable
        self._checked = False
        self._hover = False
        self.setToolTip(tooltip)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        w = QFontMetrics(th.font(12, 500)).horizontalAdvance(text) + 18
        self.setFixedSize(max(min_w, w), 26)

    def setChecked(self, v: bool):
        if self._checked != v:
            self._checked = v
            self.update()

    def isChecked(self) -> bool:
        return self._checked

    def setText(self, text: str):
        self._text = text
        self.update()

    def enterEvent(self, e):
        self._hover = True; self.update()

    def leaveEvent(self, e):
        self._hover = False; self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            if self._checkable:
                self._checked = not self._checked
            self.clicked.emit()
            self.update()

    def paintEvent(self, e):
        t = th.theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        if self._checked:
            p.setBrush(t.c("accent"))
            p.setPen(Qt.PenStyle.NoPen)
            fg = t.c("on_accent")
        elif self._hover:
            p.setBrush(t.c("text", 0.09))
            p.setPen(Qt.PenStyle.NoPen)
            fg = t.c("text")
        else:
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(Qt.PenStyle.NoPen)
            fg = t.c("text_dim")
        if self._checked or self._hover:
            p.drawRoundedRect(r, 6, 6)
        p.setPen(fg)
        p.setFont(th.font(12, 600 if self._checked else 500))
        p.drawText(self.rect(), int(Qt.AlignmentFlag.AlignCenter), self._text)
        p.end()


class Viewport(QOpenGLWidget):
    partClicked = Signal(object)          # part_id | None
    itemClicked = Signal(object)          # dict | None
    pointPicked = Signal(float, float, float)
    surfacePicked = Signal(str, float, float, float, float, float, float)
    itemDragMoved = Signal(str, float, float)
    itemDragFinished = Signal(str, float, float)
    pickModeCancelled = Signal()
    explodeChanged = Signal(float)
    cameraChanged = Signal()

    def __init__(self, parent=None, show_controls: bool = True, compact: bool = False):
        super().__init__(parent)
        self.setMinimumSize(320, 240)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._gl = None
        self._ctx_ready = False
        self._parts: list[dict] = []
        self._gpu = {}
        self._vbo = None
        self._ibo = None
        self._evbo = None
        self._vao = None
        self._edge_vao = None
        self._dyn_vbo = None
        self._dyn_vao = None
        fmt = QSurfaceFormat()
        fmt.setVersion(3, 3)
        fmt.setProfile(QSurfaceFormat.OpenGLContextProfile.CoreProfile)
        fmt.setSamples(4)
        fmt.setDepthBufferSize(24)
        fmt.setSwapBehavior(QSurfaceFormat.SwapBehavior.DoubleBuffer)
        self.setFormat(fmt)
        self._prog_bg = None
        self._prog_mesh = None
        self._prog_line = None
        self._vao_bg = None

        # 场景状态
        self._hidden: set[str] = set()
        self._locked: set[str] = set()
        self._selected_part: str | None = None
        self._items: list[dict] = []
        self._selected_item: dict | None = None
        self._isolate = False
        self._explode_target = 0.0
        self._explode = 0.0
        self._show_bed = False
        self._bed = (256.0, 256.0)
        self._bed_out = False
        self._show_grid = True
        self._section_on = False
        self._section_t = 0.5
        self._ortho = False
        self._pick_mode: str | None = None
        self._back_z = 2.0
        self._floor_z = 2.0
        self._stand_info = None
        self._drag_preview_world = None
        self._translucent_preview = True
        self._bounds = (-50.0, -50.0, 0.0, 50.0, 50.0, 30.0)

        # 相机
        self._yaw = 32.0
        self._pitch = 26.0
        self._dist = 400.0
        self._target = np.array([0.0, 0.0, 15.0], dtype=np.float64)
        self._cam_goal = None
        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(16)
        self._anim_timer.timeout.connect(self._tick)

        # 交互
        self._press_pos: QPointF | None = None
        self._last_pos: QPointF | None = None
        self._button = None
        self._moved = False
        self._drag_item: dict | None = None
        self._drag_preview_xy = None

        self._overlays: list[QWidget] = []
        if show_controls:
            self._build_overlays()

    # ------------------------------------------------------------ 叠加控件
    def _build_overlays(self):
        t = th.theme()
        # 左上：视图预设 + 显示开关
        self.bar_views = _OverlayBar(self)
        for label, tip, key in (("等轴", "等轴测视图", "iso"), ("前", "前视图", "front"), ("顶", "顶视图", "top"), ("右", "右视图", "right")):
            b = _MiniToggle(label, tip)
            b.clicked.connect(lambda k=key: self.set_view_preset(k))
            self.bar_views.add(b)
        sep = QWidget(self.bar_views); sep.setFixedSize(1, 16); sep.setStyleSheet(f"background: {t.border};"); self.bar_views.add(sep)
        self.btn_ortho = _MiniToggle("正交", "切换正交 / 透视投影", checkable=True)
        self.btn_ortho.clicked.connect(lambda: self.set_ortho(self.btn_ortho.isChecked()))
        self.bar_views.add(self.btn_ortho)
        self.btn_grid = _MiniToggle("网格", "显示 / 隐藏平台网格", checkable=True)
        self.btn_grid.setChecked(True)
        self.btn_grid.clicked.connect(lambda: self.set_grid(self.btn_grid.isChecked()))
        self.bar_views.add(self.btn_grid)
        self.btn_bed = _MiniToggle("打印平台", "打印平台预览", checkable=True)
        self.btn_bed.clicked.connect(lambda: self.set_bed_preview(self.btn_bed.isChecked()))
        self.bar_views.add(self.btn_bed)
        self._overlays.append(self.bar_views)

        # 底部：展示控制条
        self.bar_show = _OverlayBar(self, spacing=6, margins=(10, 5, 10, 5))
        self.btn_asm = _MiniToggle("装配预览", "恢复装配状态（爆炸距离归零）", checkable=True)
        self.btn_asm.setChecked(True)
        self.btn_asm.clicked.connect(self._on_asm_clicked)
        self.bar_show.add(self.btn_asm)
        lbl = QLabel("爆炸", self.bar_show); lbl.setFont(th.font(12)); lbl.setStyleSheet(f"color: {t.text_dim}; background: transparent;")
        self.bar_show.add(lbl)
        self.sl_explode = FluentSlider(0, 80, 0, 1, 0, self.bar_show)
        self.sl_explode.setFixedWidth(130)
        self.sl_explode.valueChanged.connect(self._on_explode_slider)
        self.bar_show.add(self.sl_explode)
        self.lbl_explode = QLabel("0 mm", self.bar_show); self.lbl_explode.setFont(th.font(11, 500, mono=True)); self.lbl_explode.setFixedWidth(44)
        self.lbl_explode.setStyleSheet(f"color: {t.text_dim}; background: transparent;")
        self.bar_show.add(self.lbl_explode)
        sep2 = QWidget(self.bar_show); sep2.setFixedSize(1, 16); sep2.setStyleSheet(f"background: {t.border};"); self.bar_show.add(sep2)
        self.btn_section = _MiniToggle("剖面", "剖面视图：移除外侧一半以检查卡槽与腔体", checkable=True)
        self.btn_section.clicked.connect(self._on_section_clicked)
        self.bar_show.add(self.btn_section)
        self.sl_section = FluentSlider(5, 95, 50, 1, 0, self.bar_show)
        self.sl_section.setFixedWidth(82)
        self.sl_section.setEnabled(False)
        self.sl_section.valueChanged.connect(self._on_section_slider)
        self.bar_show.add(self.sl_section)
        sep3 = QWidget(self.bar_show); sep3.setFixedSize(1, 16); sep3.setStyleSheet(f"background: {t.border};"); self.bar_show.add(sep3)
        self.btn_isolate = _MiniToggle("独立显示", "仅显示当前选中的部件", checkable=True)
        self.btn_isolate.clicked.connect(self._on_isolate_clicked)
        self.bar_show.add(self.btn_isolate)
        bfit = IconButton("fit", "模型居中并适配视图 (F)", 26, 14, parent=self.bar_show)
        bfit.clicked.connect(self.fit_view)
        self.bar_show.add(bfit)
        self._overlays.append(self.bar_show)

        # 顶部提示条（拾取模式 / 加载中）
        self.chip_hint = QLabel("", self)
        self.chip_hint.setFont(th.font(12, 500))
        self.chip_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.chip_hint.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.chip_hint.hide()

        self._busy = False
        self._busy_t0 = 0.0
        self._busy_timer = QTimer(self)
        self._busy_timer.setInterval(80)
        self._busy_timer.timeout.connect(self._update_busy_chip)

    def _layout_overlays(self):
        if not hasattr(self, "bar_views"):
            return
        w, h = self.width(), self.height()
        self.bar_views.adjustSize()
        self.bar_views.move(12, 12)
        self.bar_show.adjustSize()
        self.bar_show.move(max(8, (w - self.bar_show.width()) // 2), h - self.bar_show.height() - 12)
        self.chip_hint.adjustSize()
        self.chip_hint.move((w - self.chip_hint.width()) // 2, 14)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._layout_overlays()

    def set_busy(self, busy: bool, text: str = "正在计算几何…"):
        self._busy = busy
        self._busy_text = text
        if busy:
            self._busy_t0 = time.time()
            if hasattr(self, "chip_hint"):
                self.chip_hint.show(); self.chip_hint.raise_()
            self._busy_timer.start()
            self._update_busy_chip()
        else:
            self._busy_timer.stop()
            self._update_hint_chip()

    def _update_busy_chip(self):
        if not self._busy or not hasattr(self, "chip_hint"):
            return
        dots = "." * (1 + int((time.time() - self._busy_t0) * 3) % 3)
        self.chip_hint.setText(f"  {self._busy_text}{dots}  ")
        self.chip_hint.setStyleSheet(
            f"background: {th.c('accent', 0.92).name(QColor.NameFormat.HexArgb)}; color: white; border-radius: 12px; padding: 5px 12px;")
        self.chip_hint.adjustSize(); self._layout_overlays()

    def _update_hint_chip(self):
        if not hasattr(self, "chip_hint"):
            return
        if self._busy:
            return
        if self._pick_mode:
            txt = {"mount": "  单击模型背板选择孔位中心 · Esc 取消  ", "led": "  单击字腔放置 LED · Esc 取消  "}.get(self._pick_mode, "")
            self.chip_hint.setText(txt)
            self.chip_hint.setStyleSheet(f"background: {th.c('overlay', 0.94).name(QColor.NameFormat.HexArgb)}; color: {th.theme().accent}; border: 1px solid {th.theme().accent}; border-radius: 12px; padding: 5px 12px;")
            self.chip_hint.show(); self.chip_hint.adjustSize(); self._layout_overlays()
        else:
            self.chip_hint.hide()

    # ------------------------------------------------------------ 数据接口
    def set_result(self, result, params: dict | None = None):
        """载入/更新模型结果。"""
        params = params or {}
        self._parts = []
        self._items = []
        self._back_z = float(params.get("back_thickness", 2.0))
        stand = params.get("stand") or {}
        stand_h = float(stand.get("height", 0.0)) if stand.get("enabled") else 0.0
        self._floor_z = self._back_z + stand_h
        self._stand_info = getattr(result, "stand_info", None) if result is not None else None
        self._translucent_preview = bool(params.get("translucent_preview", True))
        if result is not None:
            for p in result.parts:
                self._parts.append({
                    "id": p.id, "kind": p.kind, "name": p.name, "mesh": p.mesh, "edges": p.edges(),
                    "color": _hex_to_rgb(p.color), "translucent": bool(p.translucent and self._translucent_preview),
                    "emissive": bool(p.emissive), "explode_factor": float(p.explode_factor),
                    "selected": False, "explode": 0.0,
                })
            sinfo = self._stand_info if (self._stand_info and self._stand_info.get("enabled")) else None
            sh_ = float(sinfo.get("height", 0.0)) if sinfo else 0.0
            ly_min_ = float(sinfo.get("ly_min", 0.0)) if sinfo else 0.0
            plane_ = "xz" if sinfo else "xy"
            # 可选择的标记对象：LED 灯条实例与安装孔位 / 侧面引线孔
            lp = params.get("led", {}) or {}
            led_tol = float(lp.get("tolerance", 0.3)); led_sw = float(lp.get("clip_wall", 1.4))
            for led in result.leds:
                if sinfo:
                    wz_ = float(led["y"]) - ly_min_ + sh_
                    wy_ = -(self._back_z + float(led.get("height", 3.0)) * 0.5 + 0.4)
                    wx_ = float(led["x"])
                else:
                    wx_, wy_, wz_ = float(led["x"]), float(led["y"]), self._floor_z + 0.8
                if led.get("type") == "bar":
                    hl = float(led.get("w", 25.0)) / 2.0 + led_tol + led_sw
                    hw = float(led.get("h", 6.0)) / 2.0 + led_tol + led_sw
                    self._items.append({"type": "led", "id": led["id"], "letter": led["letter"],
                                        "x": led["x"], "y": led["y"], "wx": wx_, "wy": wy_, "wz": wz_, "plane": plane_,
                                        "rot": led.get("rot", 0.0), "hl": hl, "hw": hw, "r": max(hl, hw),
                                        "z": wz_, "label": "灯条"})
                else:
                    r_led = (float(lp.get("diameter", led.get("w", 8))) / 2.0 if led.get("type", "round") == "round"
                             else max(led["w"], led["h"]) / 2.0) + led_tol + led_sw
                    self._items.append({"type": "led", "id": led["id"], "letter": led["letter"],
                                        "x": led["x"], "y": led["y"], "wx": wx_, "wy": wy_, "wz": wz_, "plane": plane_,
                                        "rot": led.get("rot", 0.0), "r": r_led, "z": wz_, "label": "LED"})
            for m in result.mounts:
                if m.get("type") == "stand_wire":
                    continue
                rr = float(m.get("cb_diameter", m.get("diameter", 3.4))) / 2.0 if m.get("type") == "counterbore" else float(m.get("diameter", 3.4)) / 2.0
                if m.get("type") == "post":
                    rr = float(m.get("diameter", 7.0)) / 2.0
                is_side = m.get("type") == "side_wire" or m.get("_side")
                if sinfo:
                    if is_side:
                        wx_, wy_, wz_ = float(m.get("x", 0.0)), -float(m.get("z", 5.0)) - 0.35, float(m.get("y", 0.0)) - ly_min_ + sh_
                    else:
                        wx_, wy_, wz_ = float(m.get("x", 0.0)), 0.35, float(m.get("y", 0.0)) - ly_min_ + sh_
                else:
                    wx_, wy_, wz_ = float(m.get("x", 0.0)), float(m.get("y", 0.0)), (float(m.get("z", 5.0)) + stand_h if is_side else self._floor_z + 0.3)
                if is_side:
                    self._items.append({"type": "mount", "id": m.get("id", ""), "letter": m.get("_letter", 0),
                                        "x": float(m.get("x", 0.0)), "y": float(m.get("y", 0.0)), "rot": 0.0,
                                        "wx": wx_, "wy": wy_, "wz": wz_, "plane": plane_,
                                        "r": max(rr, 2.0) + 1.5, "z": wz_,
                                        "label": m.get("_name", "引线孔"), "mtype": "side_wire", "locked_xy": True})
                else:
                    self._items.append({"type": "mount", "id": m.get("id", ""), "letter": m.get("_letter", 0),
                                        "x": float(m.get("x", 0.0)), "y": float(m.get("y", 0.0)), "rot": 0.0,
                                        "wx": wx_, "wy": wy_, "wz": wz_, "plane": plane_,
                                        "r": max(rr, 1.5), "z": wz_,
                                        "label": m.get("_name", "孔位"), "mtype": m.get("type", "through")})
            if result.bounds[3] > result.bounds[0]:
                self._bounds = result.bounds
        self._selected_item = None
        self._drag_preview_xy = None
        self._drag_preview_world = None
        self._upload_scene()
        self.update()

    def set_visibility(self, hidden: set[str], locked: set[str]):
        self._hidden = set(hidden)
        self._locked = set(locked)
        self._pick_data = None
        if self._selected_part in self._hidden:
            self._selected_part = None
        self.update()

    def set_selected_part(self, pid: str | None):
        self._selected_part = pid
        for p in self._parts:
            p["selected"] = (p["id"] == pid)
        if pid is not None:
            # 自动取消会隐藏选中件的独立显示
            pass
        self.update()

    def set_selected_item(self, item: dict | None):
        self._selected_item = item
        self._drag_preview_xy = None
        self._drag_preview_world = None
        self.update()

    def set_isolate(self, on: bool):
        self._isolate = bool(on)
        self._pick_data = None
        if hasattr(self, "btn_isolate"):
            self.btn_isolate.setChecked(on)
        self.update()

    def set_theme_refresh(self):
        self._upload_scene()
        self.update()

    def set_printer(self, printer: dict):
        self._bed = (float(printer.get("x", 256)), float(printer.get("y", 256)))

    def set_bed_out(self, out: bool):
        self._bed_out = out
        self.update()

    def set_pick_mode(self, mode: str | None):
        self._pick_mode = mode
        self.setCursor(Qt.CursorShape.CrossCursor if mode else Qt.CursorShape.ArrowCursor)
        self._update_hint_chip()

    def set_explode(self, value: float, animate: bool = True):
        self._explode_target = max(0.0, float(value))
        if hasattr(self, "sl_explode"):
            self.sl_explode.setValue(self._explode_target, emit=False)
        if not animate:
            self._explode = self._explode_target
            self._apply_explode()
        else:
            self._ensure_anim()
        self._update_explode_label()
        self.update()

    def _update_explode_label(self):
        if hasattr(self, "lbl_explode"):
            self.lbl_explode.setText(f"{int(round(self._explode_target))} mm")

    def _apply_explode(self):
        for p in self._parts:
            p["explode"] = self._explode * p["explode_factor"]
        self._pick_data = None
        self.update()

    def _on_explode_slider(self, v: float):
        self._explode_target = float(v)
        self._update_explode_label()
        self._ensure_anim()
        if hasattr(self, "btn_asm"):
            self.btn_asm.setChecked(v < 0.5)
        self.explodeChanged.emit(float(v))

    def _on_asm_clicked(self):
        if self.btn_asm.isChecked():
            self.set_explode(0.0, animate=True)
            self.explodeChanged.emit(0.0)
        else:
            self.btn_asm.setChecked(self._explode_target < 0.5)

    def _on_section_clicked(self):
        self._section_on = self.btn_section.isChecked()
        self.sl_section.setEnabled(self._section_on)
        self.update()

    def _on_section_slider(self, v: float):
        self._section_t = float(v) / 100.0
        self.update()

    def _on_isolate_clicked(self):
        self._isolate = self.btn_isolate.isChecked()
        if self._isolate and self._selected_part is None:
            # 无选中时独立显示第一个可见部件
            for p in self._parts:
                if p["id"] not in self._hidden:
                    self.set_selected_part(p["id"])
                    self.partClicked.emit(p["id"])
                    break
        self.update()

    def set_ortho(self, on: bool):
        self._ortho = bool(on)
        if hasattr(self, "btn_ortho"):
            self.btn_ortho.setChecked(self._ortho)
        self.update()

    def set_grid(self, on: bool):
        self._show_grid = bool(on)
        if hasattr(self, "btn_grid"):
            self.btn_grid.setChecked(on)
        self.update()

    def set_bed_preview(self, on: bool):
        self._show_bed = bool(on)
        if hasattr(self, "btn_bed"):
            self.btn_bed.setChecked(on)
        self.update()

    def set_view_preset(self, key: str, animate: bool = True):
        presets = {
            "iso": (32.0, 26.0), "front": (0.0, 0.0), "top": (0.0, 88.0),
            "right": (90.0, 0.0), "back": (180.0, 0.0), "left": (-90.0, 0.0),
        }
        yaw, pitch = presets.get(key, presets["iso"])
        # 选择最短旋转路径
        cur = self._yaw % 360.0
        tgt = yaw % 360.0
        diff = (tgt - cur + 540.0) % 360.0 - 180.0
        self._cam_goal = {"yaw": self._yaw + diff, "pitch": pitch, "dist": self._fit_dist(), "target": self._center()}
        if not animate:
            self._yaw = self._cam_goal["yaw"]; self._pitch = pitch; self._dist = self._cam_goal["dist"]; self._target = self._cam_goal["target"]
            self._cam_goal = None
            self.update()
        else:
            self._ensure_anim()

    def _center(self):
        b = self._bounds
        return np.array([(b[0] + b[3]) / 2.0, (b[1] + b[4]) / 2.0, (b[2] + b[5]) / 2.0], dtype=np.float64)

    def _fit_dist(self) -> float:
        b = self._bounds
        w, h, z = b[3] - b[0], b[4] - b[1], b[5] - b[2]
        radius = 0.5 * math.sqrt(w * w + h * h + z * z)
        radius = max(radius, 10.0)
        fov = math.radians(self.FOV)
        return radius / math.tan(fov / 2.0) * 1.12

    FOV = 32.0

    def fit_view(self, animate: bool = True):
        self._cam_goal = {"yaw": self._yaw, "pitch": self._pitch, "dist": self._fit_dist(), "target": self._center()}
        if not animate:
            self._dist = self._cam_goal["dist"]; self._target = self._cam_goal["target"]; self._cam_goal = None
            self.update()
        else:
            self._ensure_anim()

    def reset_camera(self):
        self._yaw, self._pitch = 32.0, 26.0
        self._cam_goal = {"yaw": self._yaw, "pitch": self._pitch, "dist": self._fit_dist(), "target": self._center()}
        self._ensure_anim()

    # ------------------------------------------------------------ 动画
    def _ensure_anim(self):
        if not self._anim_timer.isActive():
            self._anim_timer.start()

    def _tick(self):
        active = False
        if self._cam_goal is not None:
            k = 0.2
            self._yaw += (self._cam_goal["yaw"] - self._yaw) * k
            self._pitch += (self._cam_goal["pitch"] - self._pitch) * k
            self._dist += (self._cam_goal["dist"] - self._dist) * k
            self._target += (self._cam_goal["target"] - self._target) * k
            if (abs(self._cam_goal["yaw"] - self._yaw) < 0.05 and abs(self._cam_goal["pitch"] - self._pitch) < 0.05 and
                    abs(self._cam_goal["dist"] - self._dist) < 0.2 and float(np.linalg.norm(self._cam_goal["target"] - self._target)) < 0.05):
                self._yaw = self._cam_goal["yaw"]; self._pitch = self._cam_goal["pitch"]; self._dist = self._cam_goal["dist"]; self._target = self._cam_goal["target"]
                self._cam_goal = None
            active = True
        if abs(self._explode_target - self._explode) > 1e-3:
            self._explode += (self._explode_target - self._explode) * 0.22
            if abs(self._explode_target - self._explode) < 0.05:
                self._explode = self._explode_target
            self._apply_explode()
            active = True
        self.cameraChanged.emit()
        self.update()
        if not active:
            self._anim_timer.stop()

    # ------------------------------------------------------------ 相机矩阵
    def _cam_pos(self) -> np.ndarray:
        yaw = math.radians(self._yaw)
        pitch = math.radians(self._pitch)
        d = np.array([math.sin(yaw) * math.cos(pitch), -math.cos(yaw) * math.cos(pitch), math.sin(pitch)])
        return self._target + d * self._dist

    def _matrices(self):
        eye = self._cam_pos()
        tgt = self._target
        view = QMatrix4x4()
        view.lookAt(QVector3D(*eye), QVector3D(*tgt), QVector3D(0, 0, 1))
        aspect = max(self.width(), 1) / max(self.height(), 1)
        proj = QMatrix4x4()
        if self._ortho:
            hh = self._dist * math.tan(math.radians(self.FOV) / 2.0)
            proj.ortho(-hh * aspect, hh * aspect, -hh, hh, -20000.0, 20000.0)
        else:
            proj.perspective(self.FOV, aspect, max(0.5, self._dist * 0.01), max(5000.0, self._dist * 12.0))
        return eye, view, proj

    def _ray(self, x: float, y: float):
        """屏幕像素 -> 世界射线 (origin, dir)。"""
        w, h = max(self.width(), 1), max(self.height(), 1)
        nx = 2.0 * x / w - 1.0
        ny = 1.0 - 2.0 * y / h
        eye = self._cam_pos()
        fwd = self._target - eye
        fwd /= np.linalg.norm(fwd)
        right = np.cross(fwd, np.array([0.0, 0.0, 1.0]))
        rn = np.linalg.norm(right)
        if rn < 1e-6:
            right = np.array([1.0, 0.0, 0.0])
        else:
            right /= rn
        up = np.cross(right, fwd)
        aspect = w / h
        th_ = math.tan(math.radians(self.FOV) / 2.0)
        if self._ortho:
            hh = self._dist * th_
            origin = eye + right * nx * hh * aspect + up * ny * hh
            return origin, fwd
        d = fwd + right * nx * th_ * aspect + up * ny * th_
        d /= np.linalg.norm(d)
        return eye, d

    def project(self, pt) -> QPointF:
        eye, view, proj = self._matrices()
        mvp = proj * view
        v = mvp.map(QVector4D(float(pt[0]), float(pt[1]), float(pt[2]), 1.0))
        if abs(v.w()) < 1e-9:
            return QPointF(-10000, -10000)
        nx, ny = v.x() / v.w(), v.y() / v.w()
        return QPointF((nx + 1) * 0.5 * self.width(), (1 - ny) * 0.5 * self.height())

    def _ray_plane_z(self, x: float, y: float, z: float):
        o, d = self._ray(x, y)
        if abs(d[2]) < 1e-7:
            return None
        t = (z - o[2]) / d[2]
        if t <= 0:
            return None
        return o + d * t

    # ------------------------------------------------------------ GL 生命周期
    def initializeGL(self):
        ctx = self.context()
        fmt = ctx.format() if ctx is not None else None
        ver = tuple(fmt.version()) if fmt is not None else (0, 0)
        if ctx is None or not ctx.isValid() or ver < (3, 3):
            self._ctx_ready = False
            self._gl = None
            return
        self._gl = ctx.functions()
        self._prog_bg = self._make_prog(VS_BG, FS_BG)
        self._prog_mesh = self._make_prog(VS_MESH, FS_MESH)
        self._prog_line = self._make_prog(VS_LINE2, FS_LINE2)
        if not (self._prog_bg.isLinked() and self._prog_mesh.isLinked() and self._prog_line.isLinked()):
            self._ctx_ready = False
            return
        self._vao_bg = QOpenGLVertexArrayObject(self); self._vao_bg.create()
        self._vao = QOpenGLVertexArrayObject(self); self._vao.create()
        self._vbo = QOpenGLBuffer(QOpenGLBuffer.Type.VertexBuffer); self._vbo.create()
        self._ibo = QOpenGLBuffer(QOpenGLBuffer.Type.IndexBuffer); self._ibo.create()
        self._evbo = QOpenGLBuffer(QOpenGLBuffer.Type.VertexBuffer); self._evbo.create()
        self._dyn_vbo = QOpenGLBuffer(QOpenGLBuffer.Type.VertexBuffer); self._dyn_vbo.create()
        self._edge_vao = QOpenGLVertexArrayObject(self); self._edge_vao.create()
        self._dyn_vao = QOpenGLVertexArrayObject(self); self._dyn_vao.create()
        for vao, buf in ((self._edge_vao, self._evbo), (self._dyn_vao, self._dyn_vbo)):
            vao.bind(); buf.bind()
            self._prog_line.bind()
            self._prog_line.enableAttributeArray(0)
            self._prog_line.setAttributeBuffer(0, GL_FLOAT, 0, 3, 12)
            self._prog_line.release()
            vao.release(); buf.release()
        self._ctx_ready = True
        self._upload_scene()

    def _make_prog(self, vs: str, fs: str):
        prog = QOpenGLShaderProgram(self)
        prog.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Vertex, vs)
        prog.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Fragment, fs)
        if not prog.link():
            print("shader link failed:", prog.log())
        return prog

    def _upload_scene(self):
        if not self._ctx_ready:
            return
        self.makeCurrent()
        try:
            vchunks, echunks = [], []
            voff = eoff = 0
            gpu = {}
            for p in self._parts:
                m = p["mesh"]
                if m is None or m.is_empty:
                    gpu[p["id"]] = None
                    continue
                pos = m.positions.astype(np.float32)
                nrm = m.normals.astype(np.float32)
                idx = m.indices.reshape(-1).astype(np.int64)
                v = np.concatenate([pos[idx], nrm[idx]], axis=1)  # 每面独立顶点，直接 glDrawArrays
                e = p["edges"]
                ecount = int(e.shape[0] * 2) if e is not None and len(e) else 0
                gpu[p["id"]] = {"v_first": voff, "v_count": len(v), "e_first": eoff, "e_count": ecount}
                vchunks.append(v)
                if ecount:
                    echunks.append(e.reshape(-1, 3).astype(np.float32))
                voff += len(v)
                eoff += ecount
            self._gpu = gpu
            self._part_index = {p["id"]: p for p in self._parts}
            if vchunks:
                vdata = np.concatenate(vchunks, axis=0)
                self._vbo.bind(); self._vbo.allocate(vdata.tobytes(), vdata.nbytes); self._vbo.release()
                self._vao.bind()
                self._vbo.bind()
                self._prog_mesh.bind()
                self._prog_mesh.enableAttributeArray(0); self._prog_mesh.setAttributeBuffer(0, GL_FLOAT, 0, 3, 24)
                self._prog_mesh.enableAttributeArray(1); self._prog_mesh.setAttributeBuffer(1, GL_FLOAT, 12, 3, 24)
                self._prog_mesh.release()
                self._vbo.release()
                self._vao.release()
            if echunks:
                edata = np.concatenate(echunks, axis=0)
                self._evbo.bind(); self._evbo.allocate(edata.tobytes(), edata.nbytes); self._evbo.release()
            self._pick_data = None
        finally:
            self.doneCurrent()

    def _build_pick_data(self):
        data = []
        for p in self._parts:
            if p["id"] in self._hidden:
                continue
            if self._isolate and self._selected_part and p["id"] != self._selected_part:
                continue
            m = p["mesh"]
            if m is None or m.is_empty:
                continue
            pos = m.positions.astype(np.float64)
            t = m.indices
            data.append((p["id"], pos, t))
        self._pick_data = data

    # ------------------------------------------------------------ 绘制
    def paintGL(self):
        if not self._ctx_ready:
            return
        gl = self._gl
        t = th.theme()
        dpr = self.devicePixelRatioF()
        gl.glViewport(0, 0, int(self.width() * dpr), int(self.height() * dpr))
        gl.glDisable(GL_CULL_FACE)
        gl.glDisable(GL_BLEND)
        gl.glDisable(GL_DEPTH_TEST)
        # 背景
        self._vao_bg.bind()
        self._prog_bg.bind()
        top = t.c("view_top"); bot = t.c("view_bottom")
        _u3(gl, self._prog_bg, "uTop", top.redF(), top.greenF(), top.blueF())
        _u3(gl, self._prog_bg, "uBottom", bot.redF(), bot.greenF(), bot.blueF())
        gl.glDrawArrays(GL_TRIANGLES, 0, 3)
        self._prog_bg.release()
        self._vao_bg.release()

        if not self._parts:
            return

        eye, view, proj = self._matrices()
        clip = 1.0 if self._section_on else 0.0
        bmin_y, bmax_y = self._bounds[1], self._bounds[4]
        clip_y = bmin_y + (bmax_y - bmin_y) * self._section_t
        acc = t.c("accent")

        gl.glEnable(GL_DEPTH_TEST)
        gl.glDepthFunc(GL_LESS)
        gl.glDepthMask(True)
        gl.glClear(GL_DEPTH_BUFFER_BIT)
        gl.glEnable(GL_POLYGON_OFFSET_FILL)
        gl.glPolygonOffset(1.2, 1.2)

        visible = [p for p in self._parts if p["id"] not in self._hidden and (not self._isolate or not self._selected_part or p["id"] == self._selected_part)]
        opaque = [p for p in visible if not p["translucent"]]
        trans = [p for p in visible if p["translucent"]]

        def draw_mesh_pass(parts):
            self._prog_mesh.bind()
            _um(self._prog_mesh, "uView", view)
            _um(self._prog_mesh, "uProj", proj)
            _u3(gl, self._prog_mesh, "uCamPos", eye[0], eye[1], eye[2])
            _u3(gl, self._prog_mesh, "uAccent", acc.redF(), acc.greenF(), acc.blueF())
            _u1(gl, self._prog_mesh, "uClipOn", clip)
            _u1(gl, self._prog_mesh, "uClipY", clip_y)
            self._vao.bind()
            for p in parts:
                g = self._gpu.get(p["id"])
                if not g:
                    continue
                model = QMatrix4x4()
                model.translate(0.0, 0.0, float(p["explode"]))
                _um(self._prog_mesh, "uModel", model)
                _u4(gl, self._prog_mesh, "uBaseColor", p["color"][0], p["color"][1], p["color"][2], 1.0)
                _u1(gl, self._prog_mesh, "uSelected", 1.0 if p["selected"] else 0.0)
                _u1(gl, self._prog_mesh, "uEmissive", 1.0 if p["emissive"] else 0.0)
                _u1(gl, self._prog_mesh, "uAlphaScale", 1.0 if not p["translucent"] else 0.52)
                gl.glDrawArrays(GL_TRIANGLES, g["v_first"], g["v_count"])
            self._vao.release()
            self._prog_mesh.release()

        def draw_edge_pass(parts, color_override=None, alpha=0.55):
            self._prog_line.bind()
            _um(self._prog_line, "uView", view)
            _um(self._prog_line, "uProj", proj)
            _u1(gl, self._prog_line, "uClipOn", clip)
            _u1(gl, self._prog_line, "uClipY", clip_y)
            self._edge_vao.bind()
            for p in parts:
                g = self._gpu.get(p["id"])
                if not g or g["e_count"] == 0:
                    continue
                model = QMatrix4x4()
                model.translate(0.0, 0.0, float(p["explode"]))
                _um(self._prog_line, "uModel", model)
                if color_override is not None and p["selected"]:
                    c = color_override
                    _uc(gl, self._prog_line, "uColor", c, 0.95)
                elif p["selected"]:
                    _uc(gl, self._prog_line, "uColor", acc, 0.9)
                else:
                    edge_col = QColor("#0B0E13") if t.dark else QColor("#5C6675")
                    _uc(gl, self._prog_line, "uColor", edge_col, alpha * 0.75)
                gl.glLineWidth(1.0)
                gl.glDrawArrays(GL_LINES, g["e_first"], g["e_count"])
            self._edge_vao.release()
            self._prog_line.release()

        # 1) 不透明部件
        draw_mesh_pass(opaque)
        gl.glDisable(GL_POLYGON_OFFSET_FILL)
        # 2) 平台 / 网格 / 坐标轴（在部件之后绘制，利用深度测试）
        self._draw_ground(view, proj, t)
        # 3) 轮廓线
        gl.glEnable(GL_BLEND)
        gl.glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
        draw_edge_pass(opaque)
        # 4) 半透明部件
        gl.glEnable(GL_BLEND)
        gl.glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
        gl.glDepthMask(False)
        draw_mesh_pass(trans)
        draw_edge_pass(trans, alpha=0.75)
        gl.glDepthMask(True)
        # 5) 选中标记（LED / 孔位）
        self._draw_markers(view, proj, acc)
        gl.glDisable(GL_BLEND)

    def _draw_ground(self, view, proj, t: th.Theme):
        gl = self._gl
        if not (self._show_bed or self._show_grid):
            return
        segs = []
        px, py = self._bed
        hx, hy = px / 2.0, py / 2.0
        z = -0.02
        # 平台边框
        border = [(-hx, -hy, z), (hx, -hy, z), (hx, -hy, z), (hx, hy, z), (hx, hy, z), (-hx, hy, z), (-hx, hy, z), (-hx, -hy, z)]
        # 网格线
        grid = []
        step = 20.0
        x = -math.floor(hx / step) * step
        while x <= hx + 0.01:
            grid += [(x, -hy, z), (x, hy, z)]
            x += step
        y = -math.floor(hy / step) * step
        while y <= hy + 0.01:
            grid += [(-hx, y, z), (hx, y, z)]
            y += step
        # 坐标轴
        al = min(30.0, min(px, py) * 0.12)
        axes = [(-hx, -hy, 0.02), (-hx + al, -hy, 0.02), (-hx, -hy, 0.02), (-hx, -hy + al, 0.02), (-hx, -hy, 0.02), (-hx, -hy, al)]
        self._draw_lines(view, proj, border, QColor(255, 255, 255, 0) if False else (t.c("bed_edge", 0.9) if not self._bed_out else t.c("error", 0.95)), 1.6, width_px=2.0)
        if self._show_grid:
            self._draw_lines(view, proj, grid, t.c("grid", 0.55 if t.dark else 0.7), 1.0, width_px=1.0)
        self._draw_lines(view, proj, axes[0:2], QColor("#F25853"), 1.0, width_px=2.2)
        self._draw_lines(view, proj, axes[2:4], QColor("#36C97E"), 1.0, width_px=2.2)
        self._draw_lines(view, proj, axes[4:6], QColor("#4C8FFF"), 1.0, width_px=2.2)

    def _draw_lines(self, view, proj, pts: list, color: QColor, alpha: float, width_px: float = 1.0):
        if not pts:
            return
        gl = self._gl
        arr = np.asarray(pts, dtype=np.float32).reshape(-1, 3)
        self._dyn_vbo.bind()
        self._dyn_vbo.allocate(arr.tobytes(), arr.nbytes)
        self._dyn_vbo.release()
        self._dyn_vao.bind()
        prog = self._prog_line
        prog.bind()
        _um(prog, "uModel", QMatrix4x4())
        _um(prog, "uView", view)
        _um(prog, "uProj", proj)
        a = (color.alphaF() if color.alpha() < 255 else alpha)
        _uc(gl, prog, "uColor", color, a)
        _u1(gl, prog, "uClipOn", 0.0)
        _u1(gl, prog, "uClipY", 0.0)
        gl.glLineWidth(width_px)
        gl.glDrawArrays(GL_LINES, 0, len(arr))
        gl.glLineWidth(1.0)
        prog.release()
        self._dyn_vao.release()

    def _draw_markers(self, view, proj, acc: QColor):
        item = self._selected_item
        if item is None:
            return
        wx, wy, wz = item["wx"], item["wy"], item["wz"]
        if self._drag_preview_world is not None:
            wx, wy, wz = self._drag_preview_world
        plane = item.get("plane", "xy")

        def P(du, dv):
            if plane == "xz":
                return (wx + du, wy, wz + dv)
            return (wx + du, wy + dv, wz)

        r = max(2.5, item.get("r", 4.0))
        pts = []
        if item.get("hl"):
            a = math.radians(item.get("rot", 0.0))
            ux, uy = math.cos(a), math.sin(a)
            vx, vy = -uy, ux
            hl, hw = float(item["hl"]), float(item["hw"])
            corners = [(ux * sx * hl + vx * sy * hw, uy * sx * hl + vy * sy * hw) for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
            for i in range(4):
                c0, c1 = corners[i], corners[(i + 1) % 4]
                pts += [P(c0[0], c0[1]), P(c1[0], c1[1])]
            pts += [P(-ux * (hl + 3), -uy * (hl + 3)), P(-ux * hl * 0.5, -uy * hl * 0.5)]
            pts += [P(ux * hl * 0.5, uy * hl * 0.5), P(ux * (hl + 3), uy * (hl + 3))]
            pts += [P(-vx * (hw + 2.5), -vy * (hw + 2.5)), P(-vx * (hw * 0.4), -vy * (hw * 0.4))]
            pts += [P(vx * (hw * 0.4), vy * (hw * 0.4)), P(vx * (hw + 2.5), vy * (hw + 2.5))]
        else:
            seg = 28
            for i in range(seg):
                a0 = 2 * math.pi * i / seg
                a1 = 2 * math.pi * (i + 1) / seg
                pts += [P(math.cos(a0) * r, math.sin(a0) * r), P(math.cos(a1) * r, math.sin(a1) * r)]
            for ang in (0, 90):
                a = math.radians(ang)
                dx, dy = math.cos(a) * (r + 2.5), math.sin(a) * (r + 2.5)
                pts += [P(-dx, -dy), P(-dx * 0.55, -dy * 0.55)]
                pts += [P(dx * 0.55, dy * 0.55), P(dx, dy)]
        self._draw_lines(view, proj, pts, acc, 1.0, width_px=2.4)
        c = []
        rr = min(r * 0.28, 3.0)
        for i in range(12):
            a0 = 2 * math.pi * i / 12
            a1 = 2 * math.pi * (i + 1) / 12
            c += [P(math.cos(a0) * rr, math.sin(a0) * rr), P(math.cos(a1) * rr, math.sin(a1) * rr)]
        self._draw_lines(view, proj, c, acc, 1.0, width_px=2.2)

    def _world_to_local_xy(self, wx: float, wy: float, wz: float):
        """世界拾取点/拖动点 → 字形本地 (x, y)（立牌立起时做逆变换）。"""
        sinfo = self._stand_info
        if sinfo and sinfo.get("enabled"):
            return float(wx), float(wz) - float(sinfo.get("height", 0.0)) + float(sinfo.get("ly_min", 0.0))
        return float(wx), float(wy)

    def _ray_plane_item(self, sx: float, sy: float, item: dict):
        """把屏幕点投到标记点所在的平面上（xy 平面或立牌立起后的 xz 竖直平面）。"""
        if item.get("plane") == "xz":
            o, d = self._ray(sx, sy)
            if abs(d[1]) < 1e-7:
                return None
            t = (float(item["wy"]) - o[1]) / d[1]
            if t <= 0:
                return None
            return o + d * t
        return self._ray_plane_z(sx, sy, float(item.get("wz", self._back_z)))

    # ------------------------------------------------------------ 鼠标交互
    def mousePressEvent(self, e):
        self.setFocus()
        self._press_pos = e.position()
        self._last_pos = e.position()
        self._button = e.button()
        self._moved = False
        if e.button() == Qt.MouseButton.LeftButton:
            # 优先检测标记点（孔位 / LED） —— 选中或近距离点击
            hit = self._hit_item(e.position())
            if hit is not None and (self._selected_item and hit["id"] == self._selected_item.get("id") and hit["type"] == self._selected_item.get("type")):
                if not hit.get("locked_xy"):
                    self._drag_item = hit
                return
        e.accept()

    def mouseMoveEvent(self, e):
        pos = e.position()
        if self._drag_item is not None and (e.buttons() & Qt.MouseButton.LeftButton):
            p = self._ray_plane_item(pos.x(), pos.y(), self._drag_item)
            if p is not None:
                self._drag_preview_world = (float(p[0]), float(p[1]), float(p[2]))
                lx, ly = self._world_to_local_xy(float(p[0]), float(p[1]), float(p[2]))
                self.itemDragMoved.emit(self._drag_item["id"], lx, ly)
                self.update()
            return
        if self._press_pos is None or self._last_pos is None:
            if self._pick_mode:
                self.setCursor(Qt.CursorShape.CrossCursor)
            return
        dx = pos.x() - self._last_pos.x()
        dy = pos.y() - self._last_pos.y()
        if (pos - self._press_pos).manhattanLength() > 3:
            self._moved = True
        if self._moved:
            if self._button == Qt.MouseButton.LeftButton and not self._pick_mode:
                self._yaw -= dx * 0.42
                self._pitch = max(-8.0, min(89.0, self._pitch + dy * 0.36))
                self._cam_goal = None
                self.update()
            elif self._button in (Qt.MouseButton.RightButton, Qt.MouseButton.MiddleButton):
                eye = self._cam_pos()
                fwd = self._target - eye; fwd /= np.linalg.norm(fwd)
                right = np.cross(fwd, np.array([0.0, 0.0, 1.0]))
                rn = np.linalg.norm(right)
                right = right / rn if rn > 1e-6 else np.array([1.0, 0.0, 0.0])
                up = np.cross(right, fwd)
                scale = self._dist * 0.0014
                self._target = self._target - right * dx * scale + up * dy * scale
                self._cam_goal = None
                self.update()
        self._last_pos = pos

    def mouseReleaseEvent(self, e):
        pos = e.position()
        if self._drag_item is not None and e.button() == Qt.MouseButton.LeftButton:
            item = self._drag_item
            self._drag_item = None
            p = self._ray_plane_item(pos.x(), pos.y(), item)
            if p is not None and (pos - self._press_pos).manhattanLength() > 2:
                lx, ly = self._world_to_local_xy(float(p[0]), float(p[1]), float(p[2]))
                self.itemDragFinished.emit(item["id"], lx, ly)
            self._drag_preview_world = None
            self.update()
            self._press_pos = None
            return
        if self._moved or self._button != Qt.MouseButton.LeftButton:
            self._press_pos = None
            return
        self._press_pos = None
        if self._pick_mode:
            hit = self._pick_part_full(pos.x(), pos.y())
            if hit is not None:
                pid_h, pt_h, n_h = hit
                self.surfacePicked.emit(pid_h, float(pt_h[0]), float(pt_h[1]), float(pt_h[2]),
                                        float(n_h[0]), float(n_h[1]), float(n_h[2]))
            else:
                p = self._ray_plane_z(pos.x(), pos.y(), self._floor_z)
                if p is not None:
                    self.pointPicked.emit(float(p[0]), float(p[1]), self._floor_z)
            return
        # 1) 标记点
        hit = self._hit_item(pos)
        if hit is not None:
            self.itemClicked.emit({"type": hit["type"], "id": hit["id"], "letter": hit["letter"]})
            return
        # 2) 部件拾取
        pid = self._pick_part(pos.x(), pos.y())
        self.partClicked.emit(pid)

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and not self._pick_mode:
            pid = self._pick_part(e.position().x(), e.position().y())
            if pid:
                self.set_view_preset("iso")
        e.accept()

    def wheelEvent(self, e):
        delta = e.angleDelta().y()
        if delta == 0:
            return
        factor = math.exp(-delta * 0.0011)
        self._dist = max(20.0, min(20000.0, self._dist * factor))
        if self._cam_goal is not None:
            self._cam_goal["dist"] = self._dist
        self.update()
        e.accept()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape and self._pick_mode:
            self.set_pick_mode(None)
            self.pickModeCancelled.emit()
            e.accept()
            return
        if e.key() == Qt.Key.Key_F:
            self.fit_view()
            e.accept()
            return
        super().keyPressEvent(e)

    def _hit_item(self, pos: QPointF):
        best = None
        best_d = 13.0
        for it in self._items:
            wx, wy, wz = it["wx"], it["wy"], it["wz"]
            if self._drag_preview_world is not None and self._selected_item and self._selected_item.get("id") == it["id"]:
                wx, wy, wz = self._drag_preview_world
            sp = self.project((wx, wy, wz))
            d = math.hypot(sp.x() - pos.x(), sp.y() - pos.y())
            lim = 18.0 if it.get("hl") else best_d
            if d < lim and d < best_d or (best is None and d < lim):
                best_d = min(best_d, lim)
                best = it
        return best

    def _pick_part_full(self, sx: float, sy: float):
        """射线拾取：返回 (part_id, hit_point, normal) 或 None。"""
        if self._pick_data is None:
            self._build_pick_data()
        o, d = self._ray(sx, sy)
        best_t = 1e18
        best = None
        for pid, pos, tris in self._pick_data:
            p = self._part_index.get(pid)
            off_z = p["explode"] if p else 0.0
            off = np.array([0.0, 0.0, off_z])
            v0 = pos[tris[:, 0]] + off
            v1 = pos[tris[:, 1]] + off
            v2 = pos[tris[:, 2]] + off
            e1 = v1 - v0
            e2 = v2 - v0
            pv = np.cross(d, e2)
            det = np.einsum("ij,ij->i", e1, pv)
            ok = np.abs(det) > 1e-10
            inv = np.where(ok, 1.0 / np.where(ok, det, 1.0), 0.0)
            tv = o - v0
            u = np.einsum("ij,ij->i", tv, pv) * inv
            qv = np.cross(tv, e1)
            v = (qv @ d) * inv
            t = np.einsum("ij,ij->i", e2, qv) * inv
            hit = ok & (u >= -1e-6) & (v >= -1e-6) & (u + v <= 1.0 + 1e-6) & (t > 1e-4)
            if np.any(hit):
                idxs = np.nonzero(hit)[0]
                tm = t[idxs]
                k = int(np.argmin(tm))
                if float(tm[k]) < best_t:
                    ti = int(idxs[k])
                    n = np.cross(e1[ti], e2[ti])
                    ln = float(np.linalg.norm(n))
                    if ln > 1e-12:
                        n = n / ln
                    best_t = float(tm[k])
                    best = (pid, o + d * best_t, n)
        return best

    def _pick_part(self, sx: float, sy: float) -> str | None:
        hit = self._pick_part_full(sx, sy)
        return hit[0] if hit is not None else None

    def reset_pick_cache(self):
        self._pick_data = None

    def simulate_click(self, sx: float, sy: float):
        """供自动化测试调用：执行一次选择点击。"""
        hit = self._hit_item(QPointF(sx, sy))
        if hit is not None:
            self.itemClicked.emit({"type": hit["type"], "id": hit["id"], "letter": hit["letter"]})
            return
        self.partClicked.emit(self._pick_part(sx, sy))

    def simulate_pick_point(self, sx: float, sy: float):
        """供自动化测试调用：模拟拾取模式下的取点点击。"""
        hit = self._pick_part_full(sx, sy)
        if hit is not None:
            pid_h, pt_h, n_h = hit
            self.surfacePicked.emit(pid_h, float(pt_h[0]), float(pt_h[1]), float(pt_h[2]),
                                    float(n_h[0]), float(n_h[1]), float(n_h[2]))
            return
        p = self._ray_plane_z(sx, sy, self._floor_z)
        if p is not None:
            self.pointPicked.emit(float(p[0]), float(p[1]), self._floor_z)
