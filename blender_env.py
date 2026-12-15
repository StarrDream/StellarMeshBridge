"""
Blender environment detection, portable LTS download/verification, and installation.

Author: 小梦 (QQ: 2649933509)
"""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import re
import shutil
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

BLENDER_LTS_SERIES = "Blender4.5"
BLENDER_RELEASE_BASE = f"https://download.blender.org/release/{BLENDER_LTS_SERIES}/"
BLENDER_MIRROR_BASES: list[tuple[str, str]] = [
    ("南大镜像(NJU)", f"https://mirror.nju.edu.cn/blender/release/{BLENDER_LTS_SERIES}/"),
    ("清华镜像(TUNA)", f"https://mirrors.tuna.tsinghua.edu.cn/blender/release/{BLENDER_LTS_SERIES}/"),
    ("阿里云镜像", f"https://mirrors.aliyun.com/blender/release/{BLENDER_LTS_SERIES}/"),
]
FALLBACK_ZIP_NAME = "blender-4.5.17-windows-x64.zip"
CONFIG_FILENAME = "stellar_mesh_bridge_config.json"
PORTABLE_RUNTIME_DIRNAME = "blender_runtime"
USER_AGENT = "StellarMeshBridge/1.6"
DOWNLOAD_CHUNK_SIZE = 64 * 1024
DOWNLOAD_TIMEOUT_SECONDS = 35
MAX_CONSECUTIVE_STALLS_PER_SOURCE = 3
MAX_ATTEMPTS_PER_SOURCE = 8

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


@dataclass
class BlenderInfo:
    path: Path
    version: str
    source: str


@dataclass
class DownloadSource:
    label: str
    zip_name: str
    zip_url: str
    expected_sha256: Optional[str]
    direct: bool = False


ProgressCallback = Callable[[str, int, int, float, str], None]


def get_app_dir() -> Path:
    """Return directory containing the executable (frozen) or script (dev)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def get_resource_path(filename: str) -> Path:
    """Return path to bundled data file in PyInstaller or source tree."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        candidate = Path(sys._MEIPASS) / filename
        if candidate.exists():
            return candidate
    return Path(__file__).resolve().parent / filename


def get_config_path() -> Path:
    return get_app_dir() / CONFIG_FILENAME


def get_portable_root() -> Path:
    return get_app_dir() / PORTABLE_RUNTIME_DIRNAME


def get_shared_portable_root() -> Path:
    """
    Global user-level portable runtime shared by GUI, CLI, MCP Server,
    and Unity UPM plugins across all Unity projects.
    """
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share"))
    return base / "StellarMeshBridge" / PORTABLE_RUNTIME_DIRNAME


def load_config() -> dict:
    cfg_path = get_config_path()
    if cfg_path.exists():
        try:
            return json.loads(cfg_path.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def save_config(data: dict) -> None:
    cfg_path = get_config_path()
    try:
        cfg_path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except Exception:
        pass


def query_blender_version(blender_exe: Path) -> Optional[str]:
    """Run `blender --version` and return parsed version string or None."""
    if not blender_exe or not blender_exe.is_file():
        return None
    try:
        proc = subprocess.run(
            [str(blender_exe), "--version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
            creationflags=CREATE_NO_WINDOW,
        )
        if proc.returncode != 0:
            return None
        first_line = (proc.stdout or "").strip().splitlines()
        if not first_line:
            return None
        match = re.search(r"Blender\s+([0-9]+\.[0-9]+(?:\.[0-9]+)?)", first_line[0])
        return match.group(1) if match else first_line[0].strip()
    except Exception:
        return None


def _version_sort_key(path: Path) -> tuple[int, ...]:
    nums = re.findall(r"\d+", str(path))
    return tuple(int(n) for n in nums) if nums else (0,)


def _find_portable_blender(root: Path) -> Optional[Path]:
    if not root.exists():
        return None
    candidates = list(root.glob("blender.exe")) + list(root.glob("*/blender.exe")) + list(root.glob("*/*/blender.exe"))
    candidates = [p for p in candidates if p.is_file()]
    if not candidates:
        return None
    candidates.sort(key=_version_sort_key, reverse=True)
    return candidates[0]


def detect_blender(custom_path: Optional[str] = None) -> Optional[BlenderInfo]:
    """Detect available Blender executable in priority order."""
    candidates: list[tuple[Path, str]] = []

    if custom_path:
        candidates.append((Path(custom_path), "自定义路径"))

    portable_exe = _find_portable_blender(get_portable_root())
    if portable_exe:
        candidates.append((portable_exe, "便携版运行时"))

    shared_exe = _find_portable_blender(get_shared_portable_root())
    if shared_exe:
        candidates.append((shared_exe, "全局共享便携版"))

    cfg = load_config()
    saved_path = cfg.get("blender_path")
    if saved_path:
        candidates.append((Path(saved_path), "已保存配置"))

    which_blender = shutil.which("blender")
    if which_blender:
        candidates.append((Path(which_blender), "系统 PATH"))

    for drive in ("C:", "D:", "E:"):
        base = Path(f"{drive}\\Program Files\\Blender Foundation")
        if base.exists():
            found = sorted(base.glob("Blender*\\blender.exe"), key=_version_sort_key, reverse=True)
            for exe in found:
                candidates.append((exe, "系统安装目录"))

    seen: set[str] = set()
    for exe, source in candidates:
        try:
            resolved = str(exe.resolve()).lower()
        except Exception:
            resolved = str(exe).lower()
        if resolved in seen:
            continue
        seen.add(resolved)
        ver = query_blender_version(exe)
        if ver:
            return BlenderInfo(path=exe.resolve(), version=ver, source=source)

    return None


def _make_opener(direct: bool = False) -> urllib.request.OpenerDirector:
    if direct:
        return urllib.request.build_opener(urllib.request.ProxyHandler({}))
    return urllib.request.build_opener()


def _parse_latest_zip_from_index(
    base_url: str,
    direct: bool = False,
    timeout: int = 12,
) -> Optional[str]:
    req = urllib.request.Request(base_url, headers={"User-Agent": USER_AGENT})
    opener = _make_opener(direct=direct)
    with opener.open(req, timeout=timeout) as resp:
        html = resp.read().decode("utf-8", errors="ignore")
    zips = sorted(
        set(re.findall(r"blender-4\.5\.\d+-windows-x64\.zip", html)),
        key=lambda s: [int(x) for x in re.findall(r"\d+", s)],
    )
    return zips[-1] if zips else None


def _fetch_sha256_for_zip(
    zip_name: str,
    base_urls: list[tuple[str, bool]],
    timeout: int = 12,
) -> Optional[str]:
    ver_match = re.search(r"blender-(4\.5\.\d+)-windows-x64\.zip", zip_name)
    if not ver_match:
        return None
    sha_name = f"blender-{ver_match.group(1)}.sha256"
    for base_url, direct in base_urls:
        try:
            req = urllib.request.Request(
                base_url + sha_name,
                headers={"User-Agent": USER_AGENT},
            )
            opener = _make_opener(direct=direct)
            with opener.open(req, timeout=timeout) as resp:
                sha_text = resp.read().decode("utf-8", errors="ignore")
            for line in sha_text.splitlines():
                parts = line.strip().split()
                if len(parts) >= 2 and parts[1].lstrip("*") == zip_name:
                    return parts[0].lower()
        except Exception:
            continue
    return None


def _head_url_ok(url: str, direct: bool = False, timeout: int = 5) -> bool:
    try:
        req = urllib.request.Request(
            url,
            method="HEAD",
            headers={"User-Agent": USER_AGENT},
        )
        opener = _make_opener(direct=direct)
        with opener.open(req, timeout=timeout) as resp:
            return 200 <= getattr(resp, "status", 200) < 300
    except Exception:
        return False


def fetch_latest_lts_release() -> tuple[str, str, Optional[str]]:
    """
    Query Blender official 4.5 LTS release index and return:
    (zip_filename, download_url, expected_sha256_or_none)
    """
    zip_name: Optional[str] = None
    for direct in (False, True):
        try:
            zip_name = _parse_latest_zip_from_index(
                BLENDER_RELEASE_BASE,
                direct=direct,
                timeout=15,
            )
            if zip_name:
                break
        except Exception:
            continue

    if not zip_name:
        zip_name = FALLBACK_ZIP_NAME

    zip_url = BLENDER_RELEASE_BASE + zip_name
    expected_sha256 = _fetch_sha256_for_zip(
        zip_name,
        [(BLENDER_RELEASE_BASE, False), (BLENDER_RELEASE_BASE, True)],
        timeout=15,
    )
    return zip_name, zip_url, expected_sha256


def _build_primary_sources(
    zip_name: str,
    zip_url: str,
    expected_sha256: Optional[str],
    cancel_event: Optional[threading.Event] = None,
) -> list[DownloadSource]:
    """
    Build ordered download sources for the latest official release:
    1) Any domestic mirror that already hosts the exact same latest version (direct)
    2) Official release server (system network)
    3) Official release server (direct bypass if a system proxy is configured)
    """
    sources: list[DownloadSource] = []

    for label, mirror_base in BLENDER_MIRROR_BASES:
        if cancel_event and cancel_event.is_set():
            raise InterruptedError("用户取消了下载")
        mirror_url = mirror_base + zip_name
        if _head_url_ok(mirror_url, direct=True, timeout=4):
            sources.append(
                DownloadSource(
                    label=label,
                    zip_name=zip_name,
                    zip_url=mirror_url,
                    expected_sha256=expected_sha256,
                    direct=True,
                )
            )

    sources.append(
        DownloadSource(
            label="官方源",
            zip_name=zip_name,
            zip_url=zip_url,
            expected_sha256=expected_sha256,
            direct=False,
        )
    )
    if urllib.request.getproxies():
        sources.append(
            DownloadSource(
                label="官方源(直连)",
                zip_name=zip_name,
                zip_url=zip_url,
                expected_sha256=expected_sha256,
                direct=True,
            )
        )
    return sources


def _resolve_fallback_mirror_sources(
    exclude_urls: set[str],
    cancel_event: Optional[threading.Event] = None,
) -> list[DownloadSource]:
    """
    Resolve latest 4.5 LTS packages from domestic mirrors when primary sources fail.
    Still verifies integrity against official SHA-256 whenever reachable.
    """
    fallbacks: list[DownloadSource] = []
    for label, mirror_base in BLENDER_MIRROR_BASES:
        if cancel_event and cancel_event.is_set():
            raise InterruptedError("用户取消了下载")
        try:
            mirror_zip = _parse_latest_zip_from_index(mirror_base, direct=True, timeout=10)
        except Exception:
            continue
        if not mirror_zip:
            continue
        mirror_url = mirror_base + mirror_zip
        if mirror_url in exclude_urls:
            continue
        sha256 = _fetch_sha256_for_zip(
            mirror_zip,
            [
                (BLENDER_RELEASE_BASE, True),
                (BLENDER_RELEASE_BASE, False),
                (mirror_base, True),
            ],
            timeout=10,
        )
        fallbacks.append(
            DownloadSource(
                label=label,
                zip_name=mirror_zip,
                zip_url=mirror_url,
                expected_sha256=sha256,
                direct=True,
            )
        )
    return fallbacks


def _parse_content_range_total(header_value: Optional[str]) -> tuple[Optional[int], Optional[int]]:
    """Parse 'bytes start-end/total' and return (start, total)."""
    if not header_value:
        return None, None
    match = re.match(r"bytes\s+(\d+)-(\d+)/(\d+|\*)", header_value.strip(), re.IGNORECASE)
    if not match:
        return None, None
    start = int(match.group(1))
    total = int(match.group(3)) if match.group(3).isdigit() else None
    return start, total


def _download_from_source_with_resume(
    source: DownloadSource,
    part_path: Path,
    progress_cb: Optional[ProgressCallback] = None,
    cancel_event: Optional[threading.Event] = None,
) -> None:
    """
    Download `source.zip_url` into `part_path` with HTTP Range resume and automatic retries.
    Keeps `part_path` intact across transient network errors so progress is preserved.
    """
    opener = _make_opener(direct=source.direct)
    consecutive_stalls = 0
    last_error: Optional[Exception] = None

    for attempt in range(1, MAX_ATTEMPTS_PER_SOURCE + 1):
        if cancel_event and cancel_event.is_set():
            raise InterruptedError("用户取消了下载")

        existing_bytes = part_path.stat().st_size if part_path.exists() else 0
        headers = {"User-Agent": USER_AGENT}
        if existing_bytes > 0:
            headers["Range"] = f"bytes={existing_bytes}-"

        req = urllib.request.Request(source.zip_url, headers=headers)
        attempt_bytes = 0

        try:
            with opener.open(req, timeout=DOWNLOAD_TIMEOUT_SECONDS) as resp:
                status = getattr(resp, "status", 200)
                if existing_bytes > 0 and status == 206:
                    range_start, range_total = _parse_content_range_total(
                        resp.headers.get("Content-Range")
                    )
                    if range_start is not None and range_start != existing_bytes:
                        # Offset mismatch; restart cleanly from 0
                        existing_bytes = 0
                        open_mode = "wb"
                        total_bytes = int(resp.headers.get("Content-Length", "0") or 0)
                    else:
                        open_mode = "ab"
                        content_len = int(resp.headers.get("Content-Length", "0") or 0)
                        total_bytes = range_total or (
                            existing_bytes + content_len if content_len else 0
                        )
                else:
                    # Fresh download or server ignored Range (200 OK)
                    existing_bytes = 0
                    open_mode = "wb"
                    total_bytes = int(resp.headers.get("Content-Length", "0") or 0)

                downloaded = existing_bytes
                start_ts = time.monotonic()
                last_report = 0.0

                if progress_cb:
                    resume_tag = "续传" if open_mode == "ab" else "下载"
                    mb_done = downloaded / (1024 * 1024)
                    mb_total = total_bytes / (1024 * 1024) if total_bytes else 0.0
                    if total_bytes:
                        init_msg = f"[{source.label}] 开始{resume_tag} {source.zip_name}: {mb_done:.1f} / {mb_total:.1f} MB"
                    else:
                        init_msg = f"[{source.label}] 开始{resume_tag} {source.zip_name}..."
                    progress_cb("download", downloaded, total_bytes, 0.0, init_msg)

                with part_path.open(open_mode) as out_f:
                    while True:
                        if cancel_event and cancel_event.is_set():
                            raise InterruptedError("用户取消了下载")
                        chunk = resp.read(DOWNLOAD_CHUNK_SIZE)
                        if not chunk:
                            break
                        out_f.write(chunk)
                        chunk_len = len(chunk)
                        downloaded += chunk_len
                        attempt_bytes += chunk_len
                        now = time.monotonic()
                        if progress_cb and (
                            now - last_report >= 0.15
                            or (total_bytes and downloaded >= total_bytes)
                        ):
                            elapsed = max(now - start_ts, 0.001)
                            speed = attempt_bytes / elapsed
                            mb_done = downloaded / (1024 * 1024)
                            mb_total = total_bytes / (1024 * 1024) if total_bytes else 0.0
                            mb_speed = speed / (1024 * 1024)
                            if total_bytes:
                                msg = (
                                    f"[{source.label}] 正在下载 {source.zip_name}: "
                                    f"{mb_done:.1f} / {mb_total:.1f} MB ({mb_speed:.2f} MB/s)"
                                )
                            else:
                                msg = (
                                    f"[{source.label}] 正在下载 {source.zip_name}: "
                                    f"{mb_done:.1f} MB ({mb_speed:.2f} MB/s)"
                                )
                            progress_cb("download", downloaded, total_bytes, speed, msg)
                            last_report = now

                if total_bytes > 0 and downloaded < total_bytes:
                    raise http.client.IncompleteRead(b"", expected=total_bytes - downloaded)
                return

        except InterruptedError:
            raise
        except urllib.error.HTTPError as exc:
            last_error = exc
            if exc.code == 416 and existing_bytes > 0:
                cr = exc.headers.get("Content-Range", "") if exc.headers else ""
                m_done = re.match(r"bytes\s+\*/(\d+)", cr.strip(), re.IGNORECASE)
                if m_done and int(m_done.group(1)) == existing_bytes:
                    return
                # Partial file is invalid or oversized; reset and retry from 0
                try:
                    part_path.unlink(missing_ok=True)
                except Exception:
                    pass
                consecutive_stalls += 1
            elif exc.code in (400, 401, 403, 404, 410):
                raise
            else:
                consecutive_stalls = 0 if attempt_bytes >= 256 * 1024 else consecutive_stalls + 1
        except (
            TimeoutError,
            socket.timeout,
            urllib.error.URLError,
            http.client.HTTPException,
            ssl.SSLError,
            ConnectionError,
            OSError,
        ) as exc:
            last_error = exc
            if attempt_bytes >= 256 * 1024:
                consecutive_stalls = 0
            else:
                consecutive_stalls += 1

        if consecutive_stalls >= MAX_CONSECUTIVE_STALLS_PER_SOURCE or attempt >= MAX_ATTEMPTS_PER_SOURCE:
            break

        wait_s = min(6.0, 1.5 * (consecutive_stalls + 1))
        cur_bytes = part_path.stat().st_size if part_path.exists() else 0
        if progress_cb:
            progress_cb(
                "download",
                cur_bytes,
                0,
                0.0,
                (
                    f"[{source.label}] 下载超时/波动（{last_error}），"
                    f"{wait_s:.0f}s 后自动断点续传（已下 {cur_bytes / (1024 * 1024):.1f} MB）..."
                ),
            )
        if cancel_event:
            if cancel_event.wait(wait_s):
                raise InterruptedError("用户取消了下载")
        else:
            time.sleep(wait_s)

    raise RuntimeError(f"[{source.label}] 下载失败：{last_error}")


def _compute_sha256(file_path: Path, cancel_event: Optional[threading.Event] = None) -> str:
    h = hashlib.sha256()
    with file_path.open("rb") as f:
        while True:
            if cancel_event and cancel_event.is_set():
                raise InterruptedError("用户取消了校验")
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest().lower()


def _extract_blender_zip(
    zip_path: Path,
    target_root: Path,
    progress_cb: Optional[ProgressCallback] = None,
    cancel_event: Optional[threading.Event] = None,
) -> Path:
    target_root.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "r") as zf:
        members = zf.infolist()
        total = len(members)
        for idx, member in enumerate(members, start=1):
            if cancel_event and cancel_event.is_set():
                raise InterruptedError("用户取消了解压")
            zf.extract(member, target_root)
            if progress_cb and (idx % 50 == 0 or idx == total):
                progress_cb("extract", idx, total, 0.0, f"正在解压 Blender 文件 ({idx}/{total})...")

    exe = _find_portable_blender(target_root)
    if not exe:
        raise RuntimeError(f"解压完成，但未在 {target_root} 中找到 blender.exe")

    # Enable true Blender 4.2+ portable mode so user AppData is untouched
    portable_dir = exe.parent / "portable"
    portable_dir.mkdir(exist_ok=True)
    return exe


def install_blender_portable(
    target_root: Optional[Path] = None,
    progress_cb: Optional[ProgressCallback] = None,
    cancel_event: Optional[threading.Event] = None,
    local_zip_path: Optional[Path] = None,
    shared: bool = False,
) -> BlenderInfo:
    """
    Download (or use local ZIP) and install Blender 4.5 LTS portable runtime.
    Supports HTTP Range resume, automatic retries, and domestic mirror fallback.
    Returns verified BlenderInfo.
    """
    root = target_root or (get_shared_portable_root() if shared else get_portable_root())
    root.mkdir(parents=True, exist_ok=True)

    cleanup_zip = False
    if local_zip_path is not None:
        zip_path = Path(local_zip_path)
        if not zip_path.is_file():
            raise FileNotFoundError(f"未找到本地 ZIP 文件: {zip_path}")
        if progress_cb:
            progress_cb("extract", 0, 1, 0.0, f"准备从本地压缩包解压: {zip_path.name}")
    else:
        if progress_cb:
            progress_cb("resolve", 0, 0, 0.0, "正在查询官方最新 Blender 4.5 LTS 版本与可用镜像源...")
        zip_name, zip_url, expected_sha256 = fetch_latest_lts_release()

        primary_sources = _build_primary_sources(
            zip_name,
            zip_url,
            expected_sha256,
            cancel_event=cancel_event,
        )
        tried_urls: set[str] = set()
        errors: list[str] = []
        downloaded_source: Optional[DownloadSource] = None
        zip_path = root / zip_name
        cleanup_zip = True

        def _try_sources(source_list: list[DownloadSource]) -> Optional[DownloadSource]:
            nonlocal zip_path
            for idx, src in enumerate(source_list):
                if cancel_event and cancel_event.is_set():
                    raise InterruptedError("用户取消了下载")
                tried_urls.add(src.zip_url)
                part_path = root / f"{src.zip_name}.part"
                target_zip = root / src.zip_name
                try:
                    _download_from_source_with_resume(
                        src,
                        part_path,
                        progress_cb=progress_cb,
                        cancel_event=cancel_event,
                    )
                    if target_zip.exists():
                        target_zip.unlink()
                    part_path.replace(target_zip)

                    if src.expected_sha256:
                        if progress_cb:
                            progress_cb("verify", 0, 1, 0.0, f"正在校验 {src.zip_name} 的 SHA-256 完整性...")
                        actual_sha256 = _compute_sha256(target_zip, cancel_event=cancel_event)
                        if actual_sha256 != src.expected_sha256:
                            try:
                                target_zip.unlink(missing_ok=True)
                            except Exception:
                                pass
                            raise RuntimeError(
                                f"[{src.label}] SHA-256 校验失败（文件可能已损坏）"
                            )

                    zip_path = target_zip
                    return src
                except InterruptedError:
                    raise
                except Exception as exc:
                    errors.append(str(exc))
                    if progress_cb and idx + 1 < len(source_list):
                        next_src = source_list[idx + 1]
                        progress_cb(
                            "download",
                            0,
                            0,
                            0.0,
                            f"[{src.label}] 不可用，自动切换至 [{next_src.label}] 继续下载...",
                        )
            return None

        downloaded_source = _try_sources(primary_sources)
        if downloaded_source is None:
            if progress_cb:
                progress_cb(
                    "resolve",
                    0,
                    0,
                    0.0,
                    "官方源连接不稳定，正在自动切换国内高速镜像源（NJU / 清华 TUNA / 阿里云）...",
                )
            fallback_sources = _resolve_fallback_mirror_sources(
                exclude_urls=tried_urls,
                cancel_event=cancel_event,
            )
            if fallback_sources:
                downloaded_source = _try_sources(fallback_sources)

        if downloaded_source is None:
            detail = "\n".join(f"- {e}" for e in errors[-4:]) if errors else "所有下载源均不可用"
            raise RuntimeError(
                f"所有下载源均失败，请检查网络连接或使用「从本地 ZIP 离线安装」：\n{detail}"
            )

        # Clean up any leftover .part files from other versions/attempts
        for leftover in root.glob("*.zip.part"):
            try:
                leftover.unlink(missing_ok=True)
            except Exception:
                pass

    exe_path = _extract_blender_zip(
        zip_path,
        root,
        progress_cb=progress_cb,
        cancel_event=cancel_event,
    )

    if cleanup_zip and zip_path.exists():
        try:
            zip_path.unlink()
        except Exception:
            pass

    if progress_cb:
        progress_cb("check", 1, 1, 0.0, "正在验证 Blender 可执行环境...")

    version = query_blender_version(exe_path)
    if not version:
        raise RuntimeError(f"Blender 已解压到 {exe_path}，但无法正常运行 `--version` 验证。")

    cfg = load_config()
    cfg["blender_path"] = str(exe_path.resolve())
    save_config(cfg)

    return BlenderInfo(path=exe_path.resolve(), version=version, source="便携版运行时")
