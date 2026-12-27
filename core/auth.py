"""SignForge 3D 服务器令牌验证（有效期 5 天，本地缓存，到期后重新联网验证）。

流程：
1. 首次启动或令牌过期后，软件连接羽电科技服务器（官网 config.js 指向的 API 地址），提交本机设备标识。
2. 服务器签发 HMAC 签名令牌（有效期 5 天），客户端保存到 %LOCALAPPDATA%\\SignForge3D\\license_token.json。
3. 有效期内离线直接进入软件；到期后必须重新连接服务器验证，成功后重新获得 5 天有效期。
"""
from __future__ import annotations

import base64
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import uuid

TOKEN_VALID_DAYS = 5
TOKEN_TTL_SECONDS = TOKEN_VALID_DAYS * 24 * 60 * 60
SKIP_ENV = "SIGNFORGE_SKIP_AUTH"
AUTH_URL_ENV = "SIGNFORGE_AUTH_URL"
LICENSE_DIR_ENV = "SIGNFORGE_LICENSE_DIR"
SITE_BASE_URL = "https://yudian.runs-on.dev"
SITE_CONFIG_URL = SITE_BASE_URL + "/config.js"
# 官方 config.js 与多个镜像（防止部分网络无法访问 GitHub Pages / raw.githubusercontent；GitHub API 内容源可绕过 Pages CDN 延迟）
CONFIG_URLS = [
    SITE_CONFIG_URL,
    "https://raw.githubusercontent.com/xuanyushen707-max/xuanyushen707-max.github.io/main/config.js",
    "https://api.github.com/repos/xuanyushen707-max/xuanyushen707-max.github.io/contents/config.js?ref=main",
    "https://cdn.jsdelivr.net/gh/xuanyushen707-max/xuanyushen707-max.github.io@main/config.js",
    "https://fastly.jsdelivr.net/gh/xuanyushen707-max/xuanyushen707-max.github.io@main/config.js",
]
# 所有静态源都不可用时依次尝试的直连 / 最近一次已知隧道地址（仅作最后兜底，隧道更换后由 config.js 提供最新地址）
FALLBACK_API_BASES = [
    "https://cpfozq-ip-39-106-58-141.tunnelmole.net/functions/v1/app",
    "http://39.106.58.141:8080/functions/v1/app",
]
USER_AGENT = "SignForge3D-Auth/1.0"
CLOCK_SKEW_LIMIT = 6 * 3600
MAX_TOKEN_LIFETIME_SLACK = 3600


class AuthError(RuntimeError):
    pass


def is_skipped() -> bool:
    """开发 / 自动化测试 / 自检跳过令牌验证（环境变量或命令行参数）。"""
    if os.environ.get(SKIP_ENV):
        return True
    for a in sys.argv[1:]:
        if a in ("--smoke", "--skip-auth"):
            return True
    return False


def license_dir() -> str:
    d = os.environ.get(LICENSE_DIR_ENV)
    if not d:
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        d = os.path.join(base, "SignForge3D")
    os.makedirs(d, exist_ok=True)
    return d


def _license_path() -> str:
    return os.path.join(license_dir(), "license_token.json")


def _device_id_path() -> str:
    return os.path.join(license_dir(), "device_id.txt")


def get_device_id() -> str:
    try:
        with open(_device_id_path(), "r", encoding="utf-8") as f:
            did = f.read().strip()
        if re.fullmatch(r"[A-Za-z0-9._:-]{8,80}", did):
            return did
    except OSError:
        pass
    did = "sf-" + uuid.uuid4().hex
    try:
        with open(_device_id_path(), "w", encoding="utf-8") as f:
            f.write(did)
    except OSError:
        pass
    return did


def mask_device_id(did: str) -> str:
    s = str(did or "")
    if len(s) <= 12:
        return s
    return f"{s[:8]}…{s[-4:]}"


def _decode_token_payload(token: str) -> dict | None:
    try:
        seg = token.split(".")[0]
        seg += "=" * ((4 - len(seg) % 4) % 4)
        data = json.loads(base64.urlsafe_b64decode(seg.encode("ascii")).decode("utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def load_license() -> dict:
    try:
        with open(_license_path(), "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_license(data: dict) -> None:
    path = _license_path()
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    except OSError as exc:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass
        raise AuthError(f"无法保存授权令牌：{exc}") from exc


def clear_license() -> None:
    try:
        os.remove(_license_path())
    except OSError:
        pass


def token_status(now: float | None = None) -> dict:
    """检查本地令牌状态（不联网）。返回 valid / expired / reason / expires_at 等。"""
    now = float(time.time() if now is None else now)
    data = load_license()
    did = get_device_id()
    token = str(data.get("token") or "")
    issued_at = float(data.get("issued_at") or 0)
    expires_at = float(data.get("expires_at") or 0)
    out = {
        "valid": False,
        "exists": bool(token),
        "expired": False,
        "reason": "",
        "token": token,
        "device_id": did,
        "issued_at": issued_at,
        "expires_at": expires_at,
        "valid_days": int(data.get("valid_days") or TOKEN_VALID_DAYS),
        "remaining_seconds": 0,
        "server": str(data.get("server") or ""),
    }
    if not token or expires_at <= 0 or issued_at <= 0:
        out["reason"] = "missing"
        return out
    payload = _decode_token_payload(token)
    if not payload or payload.get("typ") != "signforge3d" or payload.get("did") != did:
        out["reason"] = "invalid"
        return out
    if abs(float(payload.get("exp") or 0) - expires_at) > 2:
        out["reason"] = "invalid"
        return out
    if expires_at - issued_at > TOKEN_TTL_SECONDS + MAX_TOKEN_LIFETIME_SLACK:
        out["reason"] = "invalid"
        return out
    if now < issued_at - CLOCK_SKEW_LIMIT:
        out["reason"] = "clock"
        return out
    if now >= expires_at:
        out["expired"] = True
        out["reason"] = "expired"
        return out
    out["valid"] = True
    out["remaining_seconds"] = int(expires_at - now)
    return out


def format_time(ts: float) -> str:
    try:
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(float(ts)))
    except Exception:
        return "--"


def format_remaining(seconds: float) -> str:
    sec = max(0, int(seconds))
    d, rem = divmod(sec, 86400)
    h, rem = divmod(rem, 3600)
    m = rem // 60
    if d > 0:
        return f"{d} 天 {h} 小时"
    if h > 0:
        return f"{h} 小时 {m} 分钟"
    return f"{m} 分钟"


def _http_get(url: str, timeout: float = 6.0) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Cache-Control": "no-cache"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _http_post_json(url: str, payload: dict, timeout: float = 12.0) -> dict:
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=body, method="POST", headers={
        "User-Agent": USER_AGENT,
        "Content-Type": "application/json",
        "Accept": "application/json",
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
    return json.loads(raw.decode("utf-8", errors="replace"))


def parse_api_base_from_config(text: str) -> str:
    raw_text = str(text or "")
    m = re.search(r"apiBase\s*[\"']?\s*[:=]\s*[\"']([^\"']+)[\"']", raw_text)
    if not m:
        # GitHub Contents API 返回 JSON（content 为 base64 编码的 config.js 内容）
        try:
            obj = json.loads(raw_text)
            if isinstance(obj, dict) and obj.get("content"):
                decoded = base64.b64decode(str(obj["content"])).decode("utf-8", errors="ignore")
                m = re.search(r"apiBase\s*[\"']?\s*[:=]\s*[\"']([^\"']+)[\"']", decoded)
        except Exception:
            m = None
    if not m:
        return ""
    base = m.group(1).strip().rstrip("/")
    if not base:
        return ""
    if "/functions/v1/app" not in base:
        base = base + "/functions/v1/app"
    return base


def resolve_api_bases(timeout: float = 6.0, progress=None, cancel=None) -> list[str]:
    """解析服务器 API 地址：依次读取官网 config.js 及镜像（每次请求限时，避免被墙域名拖慢），失败回退备用地址。"""
    override = (os.environ.get(AUTH_URL_ENV) or "").strip()
    if override:
        base = override.rstrip("/")
        if "/functions/v1/app" not in base and "/api/" not in base:
            base += "/functions/v1/app"
        return [base]
    bases: list[str] = []
    ts = int(time.time())
    per_timeout = max(1.2, min(3.0, float(timeout)))
    for cfg_url in CONFIG_URLS:
        if cancel is not None and cancel():
            break
        try:
            if progress:
                progress("正在获取羽电科技服务器地址…")
            sep = "&" if "?" in cfg_url else "?"
            raw = _http_get(f"{cfg_url}{sep}t={ts}", timeout=per_timeout)
            base = parse_api_base_from_config(raw.decode("utf-8", errors="ignore"))
            if base and base not in bases:
                bases.append(base)
                break
        except Exception:
            continue
    for b in FALLBACK_API_BASES:
        if b not in bases:
            bases.append(b)
    return bases


def activate(timeout: float = 12.0, progress=None, cancel=None) -> dict:
    """连接羽电科技服务器签发 / 刷新 5 天令牌并保存。成功返回 token_status() 结果。
    timeout 为总耗时上限；cancel 返回 True 时尽快中止。"""
    from core.project import APP_VERSION
    did = get_device_id()
    deadline = time.time() + max(5.0, float(timeout))
    bases = resolve_api_bases(timeout=min(timeout, 8.0), progress=progress, cancel=cancel)
    if cancel is not None and cancel():
        raise AuthError("已取消")
    if not bases:
        raise AuthError("无法获取羽电科技服务器地址，请检查网络连接后重试。")
    errors: list[str] = []
    payload = {"device_id": did, "app": "SignForge3D", "app_version": APP_VERSION}
    for base in bases:
        if cancel is not None and cancel():
            raise AuthError("已取消")
        remaining = deadline - time.time()
        if remaining < 1.0:
            break
        try:
            if progress:
                progress("正在连接羽电科技服务器验证令牌…")
            data = _http_post_json(f"{base}/api/signforge/token", payload, timeout=max(1.5, min(8.0, remaining)))
            if not isinstance(data, dict) or not data.get("ok") or not data.get("token"):
                raise AuthError("服务器返回的令牌数据无效")
            token = str(data["token"])
            exp = float(data.get("expires_at") or 0)
            iat = float(data.get("issued_at") or 0)
            if exp <= 0 or iat <= 0:
                raise AuthError("服务器返回的令牌缺少有效期信息")
            now = time.time()
            if exp <= now:
                raise AuthError("服务器返回的令牌已过期，请校准系统时间后重试")
            if exp - iat > TOKEN_TTL_SECONDS + MAX_TOKEN_LIFETIME_SLACK:
                raise AuthError("服务器返回的令牌有效期异常")
            rec = {
                "token": token,
                "device_id": did,
                "issued_at": iat,
                "expires_at": exp,
                "valid_days": int(data.get("valid_days") or TOKEN_VALID_DAYS),
                "server": base,
                "app_version": APP_VERSION,
                "verified_at": now,
                "server_time": str(data.get("server_time") or ""),
            }
            save_license(rec)
            st = token_status(now=now)
            if not st["valid"]:
                raise AuthError("令牌本地校验失败，请重试")
            if progress:
                progress(f"验证成功，令牌有效期至 {format_time(exp)}")
            return st
        except AuthError as exc:
            if "无法保存" in str(exc):
                raise
            errors.append(f"{base} -> {exc}")
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                detail = exc.read().decode("utf-8", errors="ignore")[:160]
            except Exception:
                pass
            if exc.code == 403 and "device_revoked" in detail:
                raise AuthError("该设备已被服务器禁用，无法完成令牌验证。") from exc
            errors.append(f"{base} -> HTTP {exc.code} {detail}".strip())
        except Exception as exc:
            errors.append(f"{base} -> {type(exc).__name__}: {exc}")
    raise AuthError("连接羽电科技服务器验证失败：" + ("；".join(errors[-2:]) or "网络不可用"))
