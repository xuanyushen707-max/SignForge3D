"""软件联网检查更新与一键更新核心逻辑（不依赖 Qt，便于测试）。

更新清单（优先）：https://yudian.runs-on.dev/signforge/latest.json（羽电科技官网静态清单，含版本 / 说明 / 下载地址 / 大小 / SHA-256）
回退：GitHub Releases API 最新正式版。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile

APP_NAME = "SignForge 3D"
REPO_URL = "https://github.com/xuanyushen707-max/SignForge3D"
RELEASES_PAGE = "https://github.com/xuanyushen707-max/SignForge3D/releases/latest"
SITE_SOFTWARE_URL = "https://yudian.runs-on.dev/services/software"
MANIFEST_URL = "https://yudian.runs-on.dev/signforge/latest.json"
GITHUB_LATEST_API = "https://api.github.com/repos/xuanyushen707-max/SignForge3D/releases/latest"
UPDATE_URL_ENV = "SIGNFORGE_UPDATE_URL"
NO_CHECK_ENV = "SIGNFORGE_NO_UPDATE_CHECK"
USER_AGENT = "SignForge3D-Updater/1.0"


class UpdaterError(RuntimeError):
    pass


def parse_version(v: str) -> tuple[int, ...]:
    """把 'v1.10.0' / '1.10' / '1.10.0-beta' 解析为可比较元组。"""
    s = str(v or "").strip().lower()
    if s.startswith("v"):
        s = s[1:]
    m = re.match(r"(\d+(?:\.\d+)*)", s)
    if not m:
        return (0,)
    parts = [int(x) for x in m.group(1).split(".") if x != ""]
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts)


def is_newer(remote_version: str, current_version: str) -> bool:
    return parse_version(remote_version) > parse_version(current_version)


def _http_get(url: str, timeout: float = 6.0) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json, */*"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _manifest_from_dict(data: dict, source: str = "manifest") -> dict | None:
    if not isinstance(data, dict):
        return None
    ver = str(data.get("version") or "").strip()
    url = str(data.get("download_url") or "").strip()
    if not ver or not url:
        return None
    urls = [url]
    for k in ("mirror_url", "mirror_url_2"):
        u = str(data.get(k) or "").strip()
        if u and u not in urls:
            urls.append(u)
    return {
        "version": ver.lstrip("vV"),
        "notes": str(data.get("notes") or data.get("body") or "").strip(),
        "download_url": url,
        "download_urls": urls,
        "release_page": str(data.get("release_page") or RELEASES_PAGE),
        "repo": str(data.get("repo") or REPO_URL),
        "size_bytes": int(data.get("size_bytes") or 0),
        "sha256": str(data.get("sha256") or "").strip().lower(),
        "installer_url": str(data.get("installer_url") or "").strip(),
        "installer_size_bytes": int(data.get("installer_size_bytes") or 0),
        "installer_sha256": str(data.get("installer_sha256") or "").strip().lower(),
        "released": str(data.get("released") or data.get("published_at") or ""),
        "source": source,
    }


def _manifest_from_github_release(rel: dict) -> dict | None:
    if not isinstance(rel, dict) or rel.get("draft"):
        return None
    tag = str(rel.get("tag_name") or "").strip()
    best = None
    for a in rel.get("assets") or []:
        name = str(a.get("name") or "").lower()
        if name.endswith(".zip") and ("win64" in name or "win" in name or "win64" not in name):
            best = a
            if "win64" in name or "win" in name:
                break
    if best is None:
        return None
    sha = ""
    dig = str(best.get("digest") or "")
    if dig.lower().startswith("sha256:"):
        sha = dig.split(":", 1)[1].strip().lower()
    inst = None
    for a in rel.get("assets") or []:
        nm = str(a.get("name") or "").lower()
        if nm.endswith(".exe") and ("setup" in nm or "installer" in nm):
            inst = a
            break
    inst_sha = ""
    if inst is not None:
        idig = str(inst.get("digest") or "")
        if idig.lower().startswith("sha256:"):
            inst_sha = idig.split(":", 1)[1].strip().lower()
    return {
        "version": tag.lstrip("vV"),
        "notes": str(rel.get("body") or "").strip(),
        "download_url": str(best.get("browser_download_url") or ""),
        "download_urls": [str(best.get("browser_download_url") or "")],
        "release_page": str(rel.get("html_url") or RELEASES_PAGE),
        "repo": REPO_URL,
        "size_bytes": int(best.get("size") or 0),
        "sha256": sha,
        "installer_url": str(inst.get("browser_download_url") or "") if inst is not None else "",
        "installer_size_bytes": int(inst.get("size") or 0) if inst is not None else 0,
        "installer_sha256": inst_sha,
        "released": str(rel.get("published_at") or ""),
        "source": "github",
    }


def manifest_candidates(manifest_url: str | None = None) -> list[tuple[str, str]]:
    """返回 [(kind, url)]：官网清单优先、GitHub API 回退。允许环境变量覆盖（测试 / 镜像）。"""
    cands = []
    murl = (manifest_url or os.environ.get(UPDATE_URL_ENV) or "").strip() or MANIFEST_URL
    if murl.lower().endswith(".json") and "api.github.com" in murl:
        cands.append(("github_api", murl))
    else:
        cands.append(("manifest", murl))
    if not any(u == GITHUB_LATEST_API for _, u in cands):
        cands.append(("github_api", GITHUB_LATEST_API))
    return cands


def fetch_manifest(manifest_url: str | None = None, timeout: float = 6.0) -> dict:
    """获取最新版本清单（官网失败自动回退 GitHub）。失败抛 UpdaterError。"""
    errors = []
    for kind, url in manifest_candidates(manifest_url):
        try:
            raw = _http_get(url, timeout=timeout)
            data = json.loads(raw.decode("utf-8", errors="ignore"))
            if kind == "manifest":
                info = _manifest_from_dict(data, source="manifest")
                # 允许官网清单把 GitHub API 作为 fallback 字段
                if info is None and isinstance(data, dict) and isinstance(data.get("github_latest_api"), str):
                    raise UpdaterError("invalid manifest")
            else:
                info = _manifest_from_github_release(data)
        except Exception as exc:
            errors.append(f"{url} -> {type(exc).__name__}: {exc}")
            continue
        if info and info.get("download_url"):
            return info
        errors.append(f"{url} -> 清单格式无效")
    raise UpdaterError("；".join(errors[-2:]) if errors else "无法获取更新清单")


def check_for_update(current_version: str, manifest_url: str | None = None, timeout: float = 6.0) -> dict | None:
    """联网检查更新：有更新返回更新信息 dict，已是最新返回 None，网络 / 格式错误抛 UpdaterError。"""
    info = fetch_manifest(manifest_url=manifest_url, timeout=timeout)
    if is_newer(info["version"], current_version):
        info["current_version"] = current_version
        return info
    return None


def _looks_like_update_zip(path: str) -> None:
    """校验下载文件是合法 ZIP 且包含 SignForge3D.exe。"""
    try:
        with zipfile.ZipFile(path, "r") as z:
            bad = z.testzip()
            if bad is not None:
                raise UpdaterError(f"更新包校验失败：{bad}")
            names = z.namelist()
            if not any(n.replace("\\", "/").lower().endswith("signforge3d.exe") for n in names):
                raise UpdaterError("更新包内未找到 SignForge3D.exe")
    except zipfile.BadZipFile as exc:
        raise UpdaterError(f"更新包不是有效的 ZIP：{exc}") from exc


def download_update(info: dict, dest_zip: str, progress=None, cancel=None, timeout: float = 25.0) -> str:
    """流式下载更新包（带进度 / 取消 / 大小与 SHA-256 校验）。progress(done_bytes, total_bytes)。"""
    os.makedirs(os.path.dirname(os.path.abspath(dest_zip)), exist_ok=True)
    urls = info.get("download_urls") or [info.get("download_url")]
    urls = [u for u in urls if u]
    errors = []
    last_err = None
    for url in urls:
        tmp = dest_zip + ".part"
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/octet-stream"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                total = int(resp.headers.get("Content-Length") or 0) or int(info.get("size_bytes") or 0)
                done = 0
                h = hashlib.sha256()
                last_t = time.time()
                with open(tmp, "wb") as f:
                    while True:
                        if cancel is not None and cancel():
                            raise UpdaterError("已取消下载")
                        chunk = resp.read(256 * 1024)
                        if not chunk:
                            break
                        f.write(chunk)
                        h.update(chunk)
                        done += len(chunk)
                        if progress is not None:
                            progress(done, total)
                        if time.time() - last_t > 30:
                            last_t = time.time()
            size_expect = int(info.get("size_bytes") or 0)
            if size_expect > 0 and done != size_expect:
                raise UpdaterError(f"下载大小不一致（{done} / {size_expect}）")
            sha_expect = str(info.get("sha256") or "").strip().lower()
            if sha_expect and h.hexdigest().lower() != sha_expect:
                raise UpdaterError("更新包 SHA-256 校验失败，文件可能损坏")
            os.replace(tmp, dest_zip)
            _looks_like_update_zip(dest_zip)
            return dest_zip
        except UpdaterError as exc:
            if "已取消" in str(exc) or "SHA-256" in str(exc) or "校验失败" in str(exc) or "大小不一致" in str(exc):
                last_err = exc
                try:
                    if os.path.exists(tmp):
                        os.remove(tmp)
                except OSError:
                    pass
                if "已取消" in str(exc):
                    raise
                errors.append(f"{url} -> {exc}")
                continue
            last_err = exc
            errors.append(f"{url} -> {exc}")
        except Exception as exc:
            last_err = exc
            errors.append(f"{url} -> {type(exc).__name__}: {exc}")
        finally:
            try:
                if os.path.exists(tmp):
                    os.remove(tmp)
            except OSError:
                pass
    raise UpdaterError("下载更新失败：" + ("；".join(errors[-2:]) if errors else str(last_err)))


def extract_update(zip_path: str, stage_root: str) -> str:
    """安全解压更新包到临时目录（防 Zip Slip），返回含 SignForge3D.exe 的目录。"""
    stage_root = os.path.abspath(stage_root)
    if os.path.isdir(stage_root):
        shutil.rmtree(stage_root, ignore_errors=True)
    os.makedirs(stage_root, exist_ok=True)
    with zipfile.ZipFile(zip_path, "r") as z:
        for member in z.infolist():
            name = member.filename.replace("\\", "/")
            if name.endswith("/"):
                continue
            parts = [p for p in name.split("/") if p not in ("", ".")]
            if any(p == ".." for p in parts) or name.startswith("/") or (len(name) > 1 and name[1] == ":"):
                raise UpdaterError(f"更新包包含非法路径：{member.filename}")
            target = os.path.join(stage_root, *parts)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with z.open(member) as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst)
    for root, _dirs, files in os.walk(stage_root):
        if any(fn.lower() == "signforge3d.exe" for fn in files):
            return root
    raise UpdaterError("更新包解压后未找到 SignForge3D.exe")


def write_apply_script(stage_app_dir: str, target_dir: str, pid: int | None = None, script_dir: str | None = None) -> str:
    """生成等待旧进程退出 → robocopy 覆盖 → 重新启动新版本的批处理脚本。"""
    stage_app_dir = os.path.abspath(stage_app_dir)
    target_dir = os.path.abspath(target_dir)
    sdir = os.path.abspath(script_dir or os.path.dirname(stage_app_dir))
    os.makedirs(sdir, exist_ok=True)
    bat = os.path.join(sdir, "apply_update.bat")
    stage_root = os.path.dirname(stage_app_dir)
    pid_s = int(pid) if pid else 0
    lines = [
        "@echo off",
        "chcp 65001 >nul",
        "setlocal",
        f'set "SRC={stage_app_dir}"',
        f'set "DST={target_dir}"',
        f'set "STAGE={stage_root}"',
    ]
    if pid_s > 0:
        lines += [
            ":wait",
            f'tasklist /FI "PID eq {pid_s}" /NH 2>nul | find "{pid_s}" >nul',
            "if not errorlevel 1 (",
            "  timeout /t 1 /nobreak >nul",
            "  goto wait",
            ")",
        ]
    else:
        lines += ["timeout /t 2 /nobreak >nul"]
    lines += [
        'robocopy "%SRC%" "%DST%" /E /R:3 /W:1 /NFL /NDL /NJH /NJS /NP >nul',
        "if errorlevel 8 goto :fail",
        'start "" "%DST%\\SignForge3D.exe"',
        ":fail",
        'rd /s /q "%STAGE%" >nul 2>nul',
        "exit /b 0",
    ]
    with open(bat, "w", encoding="utf-8", newline="\r\n") as f:
        f.write("\r\n".join(lines) + "\r\n")
    return bat


def launch_apply_script(bat_path: str) -> None:
    """脱离当前进程启动更新批处理（旧进程退出后自动覆盖并重启软件）。"""
    flags = 0
    if sys.platform == "win32":
        flags = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    subprocess.Popen(["cmd", "/c", bat_path], creationflags=flags, close_fds=True)


def default_update_dir(version: str) -> str:
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    safe = re.sub(r"[^0-9A-Za-z._-]", "_", str(version))
    return os.path.join(base, "SignForge3D", "update", f"v{safe}")


def start_update(info: dict, current_exe_dir: str | None = None, pid: int | None = None,
                 progress=None, cancel=None) -> str:
    """一键更新（打包版）：下载 → 校验 → 解压 → 生成并启动更新脚本。返回批处理路径。"""
    if not getattr(sys, "frozen", False):
        raise UpdaterError("当前为源码运行模式，无法自动替换程序；请前往发布页下载新版本。")
    exe_dir = os.path.abspath(current_exe_dir or os.path.dirname(sys.executable))
    root = default_update_dir(info.get("version", "new"))
    os.makedirs(root, exist_ok=True)
    zip_path = os.path.join(root, f"SignForge3D-v{info.get('version', 'new')}-win64.zip")
    download_update(info, zip_path, progress=progress, cancel=cancel)
    stage = os.path.join(root, "staging")
    app_dir = extract_update(zip_path, stage)
    bat = write_apply_script(app_dir, exe_dir, pid=pid if pid is not None else os.getpid(), script_dir=root)
    launch_apply_script(bat)
    return bat
