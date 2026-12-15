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
from unity_helper import generate_unity_auto_animator_script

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
    wrap_in_folder: bool = True
    generate_unity_animator: bool = False
    unity_plugin_mode: bool = False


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
    unity_animator_script: Optional[str] = None

    def to_dict(self) -> dict:
        return {
            "ok": self.ok,
            "input": str(self.input_path),
            "output": str(self.output_path),
            "elapsed_sec": round(self.elapsed_sec, 3),
            "output_size_bytes": self.output_size_bytes,
            "stats": self.stats,
            "warnings": self.warnings,
            "error": self.error,
            "textures_dir": self.textures_dir,
            "material_manifest": self.material_manifest,
            "unity_animator_script": self.unity_animator_script,
        }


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
    wrap_in_folder: bool = True,
) -> Path:
    ext = "." + output_format.lower().lstrip(".")
    if output_dir is None:
        target_dir = input_path.parent / f"converted_{output_format.lower()}"
        if wrap_in_folder:
            target_dir = target_dir / input_path.stem
        out = target_dir / f"{input_path.stem}{ext}"
    else:
        try:
            rel = input_path.parent.relative_to(base_root)
        except ValueError:
            rel = Path(".")
        target_dir = output_dir / rel
        if wrap_in_folder:
            target_dir = target_dir / input_path.stem
        out = target_dir / f"{input_path.stem}{ext}"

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

        effective_extract = options.extract_textures or options.unity_plugin_mode
        effective_manifest = options.export_material_manifest or options.unity_plugin_mode
        effective_gen_script = options.generate_unity_animator and not options.unity_plugin_mode

        job_payload = {
            "input": str(input_path),
            "output": str(output_path),
            "output_format": options.output_format,
            "preset": options.preset,
            "embed_textures": options.embed_textures,
            "extract_textures": effective_extract,
            "export_material_manifest": effective_manifest,
            "export_animations": options.export_animations,
            "simplify_anim": options.simplify_anim,
            "add_leaf_bones": options.add_leaf_bones,
            "preserve_shape_keys": options.preserve_shape_keys,
            "triangulate": options.triangulate,
            "global_scale": options.global_scale,
            "generate_unity_animator": effective_gen_script,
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
                out_file = Path(rep["output"])
                stats = rep.get("stats", {})
                warnings = list(rep.get("warnings", []))
                unity_script_str: Optional[str] = None

                if (
                    effective_gen_script
                    and options.preset.lower() == "unity"
                    and options.output_format.lower() == "fbx"
                ):
                    materials_data = rep.get("materials", [])
                    has_anim = options.export_animations and int(stats.get("action_count", 0)) > 0
                    if has_anim or materials_data:
                        try:
                            script_path = generate_unity_auto_animator_script(
                                out_file,
                                stats.get("actions", []) if has_anim else [],
                                materials_data,
                            )
                            unity_script_str = str(script_path)
                        except Exception as exc:
                            warnings.append(f"生成 Unity 自动构建脚本失败: {exc}")
                    else:
                        warnings.append("模型不含动画与材质，已跳过生成 Unity 自动构建脚本。")

                return ConversionResult(
                    ok=True,
                    input_path=input_path,
                    output_path=out_file,
                    elapsed_sec=elapsed,
                    output_size_bytes=int(rep.get("output_size_bytes", 0)),
                    stats=stats,
                    warnings=warnings,
                    textures_dir=rep.get("textures_dir"),
                    material_manifest=rep.get("material_manifest"),
                    unity_animator_script=unity_script_str,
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
