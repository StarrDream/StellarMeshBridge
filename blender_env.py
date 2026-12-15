"""
Blender environment detection, portable LTS download/verification, and installation.

Author: 小梦 (QQ: 2649933509)
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

BLENDER_LTS_SERIES = "Blender4.5"
BLENDER_RELEASE_BASE = f"https://download.blender.org/release/{BLENDER_LTS_SERIES}/"
FALLBACK_ZIP_NAME = "blender-4.5.17-windows-x64.zip"
CONFIG_FILENAME = "stellar_mesh_bridge_config.json"
PORTABLE_RUNTIME_DIRNAME = "blender_runtime"

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


@dataclass
class BlenderInfo:
    path: Path
    version: str
    source: str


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


def fetch_latest_lts_release() -> tuple[str, str, Optional[str]]:
    """
    Query Blender official 4.5 LTS release index and return:
    (zip_filename, download_url, expected_sha256_or_none)
    """
    req = urllib.request.Request(
        BLENDER_RELEASE_BASE,
        headers={"User-Agent": "StellarMeshBridge/1.0"},
    )
    zip_name = FALLBACK_ZIP_NAME
    sha_name: Optional[str] = None

    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            html = resp.read().decode("utf-8", errors="ignore")
        zips = sorted(
            set(re.findall(r"blender-4\.5\.\d+-windows-x64\.zip", html)),
            key=lambda s: [int(x) for x in re.findall(r"\d+", s)],
        )
        if zips:
            zip_name = zips[-1]
            ver_match = re.search(r"blender-(4\.5\.\d+)-windows-x64\.zip", zip_name)
            if ver_match:
                candidate_sha = f"blender-{ver_match.group(1)}.sha256"
                if candidate_sha in html:
                    sha_name = candidate_sha
    except Exception:
        # Fallback to known valid 4.5 LTS release
        zip_name = FALLBACK_ZIP_NAME
        sha_name = "blender-4.5.17.sha256"

    zip_url = BLENDER_RELEASE_BASE + zip_name
    expected_sha256: Optional[str] = None

    if sha_name:
        try:
            sha_req = urllib.request.Request(
                BLENDER_RELEASE_BASE + sha_name,
                headers={"User-Agent": "StellarMeshBridge/1.0"},
            )
            with urllib.request.urlopen(sha_req, timeout=15) as resp:
                sha_text = resp.read().decode("utf-8", errors="ignore")
            for line in sha_text.splitlines():
                parts = line.strip().split()
                if len(parts) >= 2 and parts[1].lstrip("*") == zip_name:
                    expected_sha256 = parts[0].lower()
                    break
        except Exception:
            expected_sha256 = None

    return zip_name, zip_url, expected_sha256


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
) -> BlenderInfo:
    """
    Download (or use local ZIP) and install Blender 4.5 LTS portable runtime.
    Returns verified BlenderInfo.
    """
    import time

    root = target_root or get_portable_root()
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
            progress_cb("resolve", 0, 0, 0.0, "正在查询官方最新 Blender 4.5 LTS 版本...")
        zip_name, zip_url, expected_sha256 = fetch_latest_lts_release()

        part_path = root / f"{zip_name}.part"
        zip_path = root / zip_name
        cleanup_zip = True

        if progress_cb:
            progress_cb("download", 0, 0, 0.0, f"开始下载 {zip_name} ...")

        req = urllib.request.Request(
            zip_url,
            headers={"User-Agent": "StellarMeshBridge/1.0"},
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                total_bytes = int(resp.headers.get("Content-Length", "0") or 0)
                downloaded = 0
                start_ts = time.monotonic()
                last_report = 0.0

                with part_path.open("wb") as out_f:
                    while True:
                        if cancel_event and cancel_event.is_set():
                            raise InterruptedError("用户取消了下载")
                        chunk = resp.read(256 * 1024)
                        if not chunk:
                            break
                        out_f.write(chunk)
                        downloaded += len(chunk)
                        now = time.monotonic()
                        if progress_cb and (now - last_report >= 0.15 or downloaded == total_bytes):
                            elapsed = max(now - start_ts, 0.001)
                            speed = downloaded / elapsed
                            mb_done = downloaded / (1024 * 1024)
                            mb_total = total_bytes / (1024 * 1024) if total_bytes else 0.0
                            mb_speed = speed / (1024 * 1024)
                            if total_bytes:
                                msg = f"正在下载 {zip_name}: {mb_done:.1f} / {mb_total:.1f} MB ({mb_speed:.2f} MB/s)"
                            else:
                                msg = f"正在下载 {zip_name}: {mb_done:.1f} MB ({mb_speed:.2f} MB/s)"
                            progress_cb("download", downloaded, total_bytes, speed, msg)
                            last_report = now

            if zip_path.exists():
                zip_path.unlink()
            part_path.replace(zip_path)
        except Exception:
            if part_path.exists():
                try:
                    part_path.unlink()
                except Exception:
                    pass
            raise

        if expected_sha256:
            if progress_cb:
                progress_cb("verify", 0, 1, 0.0, "正在校验 SHA-256 完整性...")
            actual_sha256 = _compute_sha256(zip_path, cancel_event=cancel_event)
            if actual_sha256 != expected_sha256:
                try:
                    zip_path.unlink()
                except Exception:
                    pass
                raise RuntimeError(
                    f"SHA-256 校验失败，文件可能已损坏。\n期望: {expected_sha256}\n实际: {actual_sha256}"
                )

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
