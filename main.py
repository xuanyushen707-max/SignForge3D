"""SignForge 3D 启动入口（羽电工作室）。

用法： python main.py [--smoke] [--no-splash] [--project path.signforge]
"""
from __future__ import annotations

import os
import sys

FROZEN = getattr(sys, "frozen", False)
ROOT = os.path.dirname(sys.executable) if FROZEN else os.path.dirname(os.path.abspath(__file__))
if not FROZEN and ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QSurfaceFormat, QGuiApplication
from PySide6.QtWidgets import QApplication

from app import auth_ui
from core import auth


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


def main() -> int:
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

    from app import theme
    from app.main_window import MainWindow
    theme.set_theme_mode("dark")
    args = sys.argv[1:]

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
        except Exception:
            splash = None

        def _boot():
            need_gate = (not auth.is_skipped()) and (not auth.token_status().get("valid"))
            if need_gate:
                # 首次启动 / 令牌已过期：先完成服务器令牌验证，通过后才进入主界面
                if splash is not None:
                    try:
                        splash.hide()
                    except Exception:
                        pass
                ok, _st = auth_ui.run_gate(None)
                if not ok:
                    if splash is not None:
                        try:
                            splash.close()
                        except Exception:
                            pass
                    app.quit()
                    return
            try:
                win = MainWindow()
                holder["win"] = win
                if splash is not None and splash.isVisible():
                    splash.finish(win)      # finish() 内先显示主窗口再淡出开机画面
                else:
                    win.show()
                _after_show(win)
            except Exception:
                if splash is not None:
                    try:
                        splash.close()
                    except Exception:
                        pass
                raise

        QTimer.singleShot(1850, _boot)
    else:
        if not auth_ui.run_gate(None)[0]:
            return 0
        win = MainWindow()
        holder["win"] = win
        win.show()
        _after_show(win)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
