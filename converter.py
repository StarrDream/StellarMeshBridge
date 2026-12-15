"""
Conversion runner that invokes headless Blender with `blender_worker.py`.

Author: 小梦 (QQ: 2649933509)
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from blender_env import CREATE_NO_WINDOW, get_resource_path

SUPPORTED_INPUT_EXTS = {".glb", ".gltf", ".obj", ".fbx"}


@dataclass
class ConvertOptions:
    output_format: str = "fbx"
    preset: str = "unity"
    embed_textures: bool = True
    extract_textures: bool = False
    export_material_manifest: bool = False
    export_animations: bool = True
    simplify_anim: float = 0.0
    add_leaf_bones: bool = False
    preserve_shape_keys: bool = True
    triangulate: bool = False
    global_scale: float = 1.0


@dataclass
class ConversionResult:
    ok: bool
    input_path: Path
    output_path: Path
    elapsed_sec: float = 0.0
    output_size_bytes: int = 0
    stats: dict = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    error: str = ""
    textures_dir: Optional[str] = None
    material_manifest: Optional[str] = None


LogCallback = Callable[[str, str], None]  # (level, message)


def collect_input_files(paths: list[Path], recursive: bool = True) -> list[tuple[Path, Path]]:
    """
    Expand files/directories into a list of (file_path, base_root_dir) tuples
    so batch conversion can preserve relative subdirectory structure.
    """
    results: list[tuple[Path, Path]] = []
    seen: set[str] = set()

    for p in paths:
        p = p.resolve()
        if p.is_file():
            if p.suffix.lower() in SUPPORTED_INPUT_EXTS:
                key = str(p).lower()
                if key not in seen:
                    seen.add(key)
                    results.append((p, p.parent))
        elif p.is_dir():
            iterator = p.rglob("*") if recursive else p.glob("*")
            for f in sorted(iterator):
                if f.is_file() and f.suffix.lower() in SUPPORTED_INPUT_EXTS:
                    key = str(f.resolve()).lower()
                    if key not in seen:
                        seen.add(key)
                        results.append((f.resolve(), p))
    return results


def resolve_output_path(
    input_path: Path,
    base_root: Path,
    output_dir: Optional[Path],
    output_format: str,
) -> Path:
    ext = "." + output_format.lower().lstrip(".")
    if output_dir is None:
        target_dir = input_path.parent / f"converted_{output_format.lower()}"
        out = target_dir / f"{input_path.stem}{ext}"
    else:
        try:
            rel = input_path.parent.relative_to(base_root)
        except ValueError:
            rel = Path(".")
        out = output_dir / rel / f"{input_path.stem}{ext}"

    # Avoid overwriting the exact same input file in place
    if out.resolve() == input_path.resolve():
        out = out.with_name(f"{input_path.stem}_converted{ext}")
    return out


def convert_single_file(
    blender_exe: Path,
    input_path: Path,
    output_path: Path,
    options: ConvertOptions,
    log_cb: Optional[LogCallback] = None,
    cancel_event: Optional[threading.Event] = None,
) -> ConversionResult:
    start_ts = time.monotonic()
    worker_script = get_resource_path("blender_worker.py")
    if not worker_script.is_file():
        return ConversionResult(
            ok=False,
            input_path=input_path,
            output_path=output_path,
            error=f"缺少核心转换脚本: {worker_script}",
        )

    with tempfile.TemporaryDirectory(prefix="model_conv_") as tmp_dir:
        tmp_path = Path(tmp_dir)
        job_cfg_path = tmp_path / "job.json"
        report_path = tmp_path / "report.json"

        job_payload = {
            "input": str(input_path),
            "output": str(output_path),
            "output_format": options.output_format,
            "preset": options.preset,
            "embed_textures": options.embed_textures,
            "extract_textures": options.extract_textures,
            "export_material_manifest": options.export_material_manifest,
            "export_animations": options.export_animations,
            "simplify_anim": options.simplify_anim,
            "add_leaf_bones": options.add_leaf_bones,
            "preserve_shape_keys": options.preserve_shape_keys,
            "triangulate": options.triangulate,
            "global_scale": options.global_scale,
            "report_path": str(report_path),
        }
        job_cfg_path.write_text(
            json.dumps(job_payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        cmd = [
            str(blender_exe),
            "--background",
            "--factory-startup",
            "--python-exit-code",
            "1",
            "--python",
            str(worker_script),
            "--",
            "--config",
            str(job_cfg_path),
        ]

        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"

        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            creationflags=CREATE_NO_WINDOW,
        )

        output_lines: list[str] = []
        assert proc.stdout is not None

        def _reader():
            for line in proc.stdout:
                output_lines.append(line.rstrip())

        reader_thread = threading.Thread(target=_reader, daemon=True)
        reader_thread.start()

        while proc.poll() is None:
            if cancel_event and cancel_event.is_set():
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                reader_thread.join(timeout=1)
                return ConversionResult(
                    ok=False,
                    input_path=input_path,
                    output_path=output_path,
                    elapsed_sec=time.monotonic() - start_ts,
                    error="已取消",
                )
            time.sleep(0.1)

        reader_thread.join(timeout=2)
        elapsed = time.monotonic() - start_ts

        if report_path.exists():
            try:
                rep = json.loads(report_path.read_text(encoding="utf-8"))
            except Exception as exc:
                return ConversionResult(
                    ok=False,
                    input_path=input_path,
                    output_path=output_path,
                    elapsed_sec=elapsed,
                    error=f"读取转换报告失败: {exc}",
                )
            if rep.get("ok"):
                return ConversionResult(
                    ok=True,
                    input_path=input_path,
                    output_path=Path(rep["output"]),
                    elapsed_sec=elapsed,
                    output_size_bytes=int(rep.get("output_size_bytes", 0)),
                    stats=rep.get("stats", {}),
                    warnings=rep.get("warnings", []),
                    textures_dir=rep.get("textures_dir"),
                    material_manifest=rep.get("material_manifest"),
                )
            return ConversionResult(
                ok=False,
                input_path=input_path,
                output_path=output_path,
                elapsed_sec=elapsed,
                error=rep.get("error") or "Blender 转换脚本返回失败",
            )

        tail = "\n".join(output_lines[-12:]) if output_lines else "(无输出)"
        return ConversionResult(
            ok=False,
            input_path=input_path,
            output_path=output_path,
            elapsed_sec=elapsed,
            error=f"Blender 异常退出 (code={proc.returncode}):\n{tail}",
        )
