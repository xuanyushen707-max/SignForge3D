"""Bambu Studio 一键发布：自动定位安装路径 → 导出整体装配彩色 3MF → 启动 Bambu Studio 打开（切片 / 打印）。"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import time

from . import project as proj

EXE_NAME = "bambu-studio.exe"


def _registry_candidates() -> list[str]:
    out: list[str] = []
    if os.name != "nt":
        return out
    try:
        import winreg
    except Exception:
        return out
    roots = [
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
    ]
    for root, path in roots:
        try:
            with winreg.OpenKey(root, path) as key:
                for i in range(winreg.QueryInfoKey(key)[0]):
                    try:
                        sub = winreg.EnumKey(key, i)
                        with winreg.OpenKey(key, sub) as sk:
                            def q(name: str) -> str:
                                try:
                                    return str(winreg.QueryValueEx(sk, name)[0])
                                except Exception:
                                    return ""
                            disp = q("DisplayName").lower()
                            if "bambu studio" not in disp and "bambu-studio" not in disp and "bambu studio" not in sub.lower():
                                continue
                            loc = q("InstallLocation").strip('"').strip()
                            if loc:
                                out.append(os.path.join(loc, EXE_NAME))
                            icon = q("DisplayIcon").split(",")[0].strip().strip('"')
                            if os.path.basename(icon).lower() in ("bambu-studio.exe", "bambustudio.exe", "bambu studio.exe"):
                                out.append(icon)
                                out.append(os.path.join(os.path.dirname(icon), EXE_NAME))
                    except Exception:
                        continue
        except Exception:
            continue
    return out


def candidate_paths() -> list[str]:
    """常见安装位置 + 注册表卸载信息 + PATH 中的 Bambu Studio 可执行文件候选。"""
    cands: list[str] = []
    pf = os.environ.get("ProgramFiles", r"C:\Program Files")
    pf86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    la = os.environ.get("LOCALAPPDATA", "")
    if pf:
        cands.append(os.path.join(pf, "Bambu Studio", EXE_NAME))
        cands.append(os.path.join(pf, "BambuStudio", EXE_NAME))
    if pf86:
        cands.append(os.path.join(pf86, "Bambu Studio", EXE_NAME))
    if la:
        cands.append(os.path.join(la, "Programs", "Bambu Studio", EXE_NAME))
        cands.append(os.path.join(la, "Bambu Studio", EXE_NAME))
    cands.extend(_registry_candidates())
    for nm in ("bambu-studio", "bambu-studio.exe", "BambuStudio"):
        try:
            w = shutil.which(nm)
            if w:
                cands.append(w)
        except Exception:
            pass
    seen, uniq = set(), []
    for c in cands:
        k = os.path.normcase(os.path.normpath(c))
        if k not in seen:
            seen.add(k)
            uniq.append(c)
    return uniq


def find_bambu_studio(preferred: str | None = None) -> str | None:
    """返回可用的 bambu-studio.exe 路径；优先用户指定路径，其次环境变量 SIGNFORGE_BAMBU_STUDIO，再自动检测。"""
    if preferred and os.path.isfile(preferred):
        return preferred
    env = os.environ.get("SIGNFORGE_BAMBU_STUDIO", "")
    if env and os.path.isfile(env):
        return env
    for c in candidate_paths():
        try:
            if c and os.path.isfile(c):
                return c
        except Exception:
            continue
    return None


def launch_bambu_studio(exe_path: str, file_path: str):
    """用 Bambu Studio 打开导出的 3MF（独立进程，不阻塞界面）。返回 Popen。"""
    cwd = os.path.dirname(exe_path) or None
    kwargs: dict = {"cwd": cwd, "close_fds": True}
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    else:
        kwargs["start_new_session"] = True
    return subprocess.Popen([exe_path, file_path], **kwargs)


def job_dir(name: str) -> str:
    """为本次发布创建独立的输出目录（保留最近发布记录，便于在 Bambu Studio 中重新打开）。"""
    root = os.path.join(proj.app_data_dir(), "bambu_jobs")
    safe = re.sub(r'[\\/:*?"<>|\s]+', "_", (name or "SignForge")).strip("_") or "SignForge"
    d = os.path.join(root, f"{safe}_{time.strftime('%Y%m%d_%H%M%S')}")
    os.makedirs(d, exist_ok=True)
    return d


def publish(state, exe_path: str, launch=None) -> dict:
    """导出整体装配彩色 3MF（含清单）并启动 Bambu Studio 打开该文件。
    返回 {ok, file, dir, report, exe, error, proc}。launch 可注入以便测试。"""
    if launch is None:
        launch = launch_bambu_studio
    res = state.result
    if res is None or state.is_building:
        return {"ok": False, "error": "模型尚未生成完成，请稍候。"}
    if not res.ok:
        return {"ok": False, "error": "模型存在几何错误，无法发布到 Bambu Studio。"}
    out_dir = job_dir(state.doc.get("name") or "SignForge")
    base = "".join(c if c not in '\\/:*?"<>|' else "_" for c in (state.doc.get("name") or "SignForge"))
    report = state.export_document(out_dir, base, {"assembly_3mf": True, "flat_3mf": False, "stl": False, "manifest": True})
    if not report.get("ok"):
        return {"ok": False, "error": "3MF 导出或独立校验未通过", "report": report}
    f3mf = next((f for f in report.get("files", []) if str(f).lower().endswith(".3mf")), None)
    if not f3mf:
        return {"ok": False, "error": "未生成 3MF 文件", "report": report}
    try:
        proc = launch(exe_path, f3mf)
    except Exception as exc:
        return {"ok": False, "error": f"启动 Bambu Studio 失败：{exc}", "file": f3mf, "dir": out_dir, "report": report}
    return {"ok": True, "file": f3mf, "dir": out_dir, "report": report, "exe": exe_path, "proc": proc}
