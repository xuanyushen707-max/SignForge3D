"""SignForge 3D 启动入口（羽电工作室）。

用法： python main.py [--smoke] [--no-splash] [--project path.signforge]
"""
from __future__ import annotations

import os
import sys
import time

FROZEN = getattr(sys, "frozen", False)
ROOT = os.path.dirname(sys.executable) if FROZEN else os.path.dirname(os.path.abspath(__file__))
if not FROZEN and ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from PySide6.QtCore import Qt, QTimer, QCoreApplication
from PySide6.QtGui import QSurfaceFormat, QGuiApplication
from PySide6.QtWidgets import QApplication



_T0 = time.time()


def _tlog(msg: str) -> None:
    if os.environ.get("SIGNFORGE_STARTUP_TIMING") != "1":
        return
    try:
        base = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "SignForge3D")
        os.makedirs(base, exist_ok=True)
        with open(os.path.join(base, "startup_timing.log"), "a", encoding="utf-8") as f:
            f.write(f"[{time.time() - _T0:6.2f}s] {msg}\n")
    except Exception:
        pass


def _setup_smoke(win, args):
    """--smoke 自检：轮询等待首次生成完成后写结果并退出（不显示开机动画）。"""
    import threading
    import time
    import traceback as _tb
    _t0 = time.time()
    _dbg = os.path.join(ROOT, "_smoke_debug.txt")

    def _log(msg):
        try:
            with open(_dbg, "a", encoding="utf-8") as f:
                f.write(f"[{time.time() - _t0:.2f}s] {msg}\n")
        except Exception:
            pass
        try:
            print(msg)
        except Exception:
            pass

    def _excepthook(et, ev, tb):
        _log("EXC " + "".join(_tb.format_exception(et, ev, tb)))

    sys.excepthook = _excepthook
    try:
        threading.excepthook = lambda a: _log("THREAD_EXC " + "".join(_tb.format_exception(a.exc_type, a.exc_value, a.exc_traceback)))
    except Exception:
        pass
    try:
        open(_dbg, "w", encoding="utf-8").close()
    except Exception:
        pass
    _log(f"smoke start frozen={FROZEN} meipass={getattr(sys, '_MEIPASS', None)}")

    def _finish():
        st = win.state
        res = st.result
        ok = bool(res is not None and res.ok)
        _log(f"finish kind={st.kind} result_kind={st.result_kind} building={st.is_building} ok={ok} size={res.size if res else None}")
        try:
            if res is not None:
                page = win.page_modeling if st.kind == "letters" else win.stack.currentWidget()
                page.viewport.grabFramebuffer().save(os.path.join(ROOT, "_smoke_viewport.png"))
        except Exception as exc:
            _log("grab err " + repr(exc))
        text = ("SMOKE_OK " if ok else "SMOKE_FAIL ") + str(res.size if res else None)
        try:
            with open(os.path.join(ROOT, "_smoke_result.txt"), "w", encoding="utf-8") as f:
                f.write(text)
        except Exception as exc:
            _log("write err " + repr(exc))
        _log(text)
        QApplication.instance().quit()

    def _smoke():
        st = win.state
        if (st.result is not None and not st.is_building and not st._debounce.isActive()) or time.time() - _t0 > 25.0:
            _finish()
            return
        _log(f"wait kind={st.kind} building={st.is_building} result={st.result is not None} deb={st._debounce.isActive()}")
        QTimer.singleShot(400, _smoke)

    QTimer.singleShot(300, _smoke)


def _run_gl_probe(out_path: str) -> int:
    """子进程探测默认 OpenGL 是否可用（需 OpenGL 3.3 Core）；结果写入 JSON 文件。"""
    import json as _json
    fmt = QSurfaceFormat()
    fmt.setVersion(3, 3)
    fmt.setProfile(QSurfaceFormat.OpenGLContextProfile.CoreProfile)
    fmt.setDepthBufferSize(24)
    QSurfaceFormat.setDefaultFormat(fmt)
    app = QApplication([sys.argv[0]])
    ok = False
    ver = [0, 0]
    try:
        from PySide6.QtGui import QOpenGLContext, QOffscreenSurface
        ctx = QOpenGLContext()
        ctx.setFormat(fmt)
        if ctx.create():
            surf = QOffscreenSurface()
            surf.setFormat(fmt)
            surf.create()
            if ctx.makeCurrent(surf):
                f = ctx.format()
                ver = list(f.version())
                ok = (not ctx.isOpenGLES()) and tuple(ver) >= (3, 3)
                ctx.doneCurrent()
            surf.destroy()
        ctx.deleteLater()
    except Exception:
        ok = False
    try:
        if out_path:
            with open(out_path, "w", encoding="utf-8") as f:
                _json.dump({"ok": bool(ok), "version": ver}, f)
    except Exception:
        pass
    return 0


def _choose_gl_mode(args: list[str]) -> str:
    """选择 OpenGL 后端：desktop（默认）或 software（显卡驱动不支持 OpenGL 3.3 时自动回退软件渲染）。
    首次启动运行一次探测子进程并缓存结果（显卡驱动 / Qt 版本变化后自动重新探测），后续启动无额外开销。"""
    import json as _json
    import subprocess as _sp
    import tempfile as _tf
    if "--software-gl" in args or os.environ.get("SIGNFORGE_SOFTWARE_GL", "").strip().lower() in ("1", "true", "yes", "on"):
        return "software"
    env_gl = os.environ.get("QT_OPENGL", "").strip().lower()
    if env_gl:
        return env_gl
    base = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "SignForge3D")
    cache = os.path.join(base, "gl_mode.json")
    key_parts = []
    try:
        import PySide6 as _ps
        key_parts.append(str(_ps.__version__))
    except Exception:
        pass
    try:
        op = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "System32", "opengl32.dll")
        st = os.stat(op)
        key_parts.append(f"{st.st_size}:{int(st.st_mtime)}")
    except Exception:
        pass
    key = "|".join(key_parts)
    try:
        with open(cache, "r", encoding="utf-8") as f:
            data = _json.load(f)
        if data.get("key") == key and data.get("mode") in ("desktop", "software"):
            return data["mode"]
    except Exception:
        pass
    mode = "desktop"
    try:
        out = os.path.join(_tf.gettempdir(), f"signforge_gl_probe_{os.getpid()}.json")
        if getattr(sys, "frozen", False):
            cmd = [sys.executable, "--gl-probe", out]
        else:
            cmd = [sys.executable, os.path.abspath(__file__), "--gl-probe", out]
        flags = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW
        _sp.run(cmd, timeout=25, stdout=_sp.DEVNULL, stderr=_sp.DEVNULL, creationflags=flags)
        if os.path.isfile(out):
            with open(out, "r", encoding="utf-8") as f:
                res = _json.load(f)
            if res.get("ok") is False:
                mode = "software"
        try:
            if os.path.exists(out):
                os.remove(out)
        except OSError:
            pass
    except Exception:
        mode = "desktop"
    try:
        os.makedirs(base, exist_ok=True)
        with open(cache, "w", encoding="utf-8") as f:
            _json.dump({"key": key, "mode": mode}, f)
    except Exception:
        pass
    return mode


def _report_startup_error(exc):
    """启动异常时写入日志并显示中文提示，避免用户只看到窗口一闪而过或空白。"""
    import time as _time
    import traceback as _tb
    text = "".join(_tb.format_exception(type(exc), exc, exc.__traceback__))
    log_path = ""
    try:
        base = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "SignForge3D")
        os.makedirs(base, exist_ok=True)
        log_path = os.path.join(base, "startup_error.log")
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(f"\n===== {_time.strftime('%Y-%m-%d %H:%M:%S')} =====\n{text}\n")
    except Exception:
        pass
    try:
        from PySide6.QtWidgets import QMessageBox
        extra = f"\n详细日志已保存到：\n{log_path}\n请将该文件发送给羽电工作室排查。" if log_path else ""
        QMessageBox.critical(None, "SignForge 3D 启动失败",
                             f"软件启动时遇到异常，未能打开主界面。\n\n"
                             f"错误信息：{type(exc).__name__}: {str(exc)[:300]}{extra}")
    except Exception:
        pass


def main() -> int:
    _tlog("main enter")
    args = sys.argv[1:]
    if "--gl-probe" in args:
        idx = args.index("--gl-probe")
        return _run_gl_probe(args[idx + 1] if idx + 1 < len(args) else "")
    _gl_mode = _choose_gl_mode(args)
    _tlog(f"gl mode decided: {_gl_mode}")
    if _gl_mode == "software":
        # 显卡驱动不支持 OpenGL 3.3（如远程桌面 / 虚拟机 / 老旧集显）：自动回退 Qt 软件渲染（opengl32sw.dll）
        QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_UseSoftwareOpenGL, True)
    os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "1")
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    fmt = QSurfaceFormat()
    fmt.setVersion(3, 3)
    fmt.setProfile(QSurfaceFormat.OpenGLContextProfile.CoreProfile)
    fmt.setSamples(4)
    fmt.setDepthBufferSize(24)
    fmt.setSwapBehavior(QSurfaceFormat.SwapBehavior.DoubleBuffer)
    QSurfaceFormat.setDefaultFormat(fmt)
    app = QApplication(sys.argv)
    app.setApplicationName("SignForge 3D")
    app.setApplicationDisplayName("SignForge 3D")
    app.setOrganizationName("羽电工作室")
    _tlog("QApplication created")

    from app import theme
    _tlog("theme imported")
    theme.set_theme_mode("dark")
    _tlog("theme applied")

    def _after_show(win):
        if "--project" in args:
            try:
                p = args[args.index("--project") + 1]
                QTimer.singleShot(200, lambda: win._open_path(p))
            except Exception:
                pass
        if "--smoke" in args:
            _setup_smoke(win, args)

    use_splash = ("--smoke" not in args) and ("--no-splash" not in args) and os.environ.get("SIGNFORGE_NO_SPLASH") != "1"
    holder = {}
    if use_splash:
        splash = None
        try:
            from app.splash import SplashScreen
            splash = SplashScreen()
            splash.show()
            splash.raise_()
            splash.start()
            _tlog("splash shown")
        except Exception:
            splash = None

        def _boot():
            _tlog("boot start")
            from core import auth
            need_gate = (not auth.is_skipped()) and (not auth.token_status().get("valid"))
            _tlog(f"gate check need={need_gate}")
            if need_gate:
                # 首次启动 / 令牌已过期：先完成服务器令牌验证，通过后才进入主界面
                if splash is not None:
                    try:
                        splash.hide()
                    except Exception:
                        pass
                from app import auth_ui
                ok, _st = auth_ui.run_gate(None)
                _tlog(f"gate done ok={ok}")
                if not ok:
                    if splash is not None:
                        try:
                            splash.close()
                        except Exception:
                            pass
                    app.quit()
                    return
            try:
                from app.main_window import MainWindow
                _tlog("MainWindow imported")
                win = MainWindow()
                _tlog("MainWindow constructed")
                holder["win"] = win
                if splash is not None and splash.isVisible():
                    splash.finish(win)      # finish() 内先显示主窗口再淡出开机画面
                else:
                    win.show()
                _tlog("main window shown")
                _after_show(win)
            except Exception as exc:
                if splash is not None:
                    try:
                        splash.close()
                    except Exception:
                        pass
                _report_startup_error(exc)
                app.quit()
                return

        QTimer.singleShot(1850, _boot)
    else:
        from app import auth_ui
        if not auth_ui.run_gate(None)[0]:
            return 0
        try:
            from app.main_window import MainWindow
            win = MainWindow()
        except Exception as exc:
            _report_startup_error(exc)
            return 1
        holder["win"] = win
        win.show()
        _after_show(win)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
