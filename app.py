"""
StellarMeshBridge: One-stop Blender LTS portable installer + high-fidelity 3D model converter
(GLB/GLTF/OBJ/FBX -> Unity/Unreal/Godot FBX/OBJ/GLB).

Supports both Windows GUI (double-click) and CLI (`--cli`, `--install-blender`, `--detect-blender`).

Author: 小梦 (QQ: 2649933509)
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import sys
import threading
from pathlib import Path
from typing import Optional

from blender_env import (
    BlenderInfo,
    detect_blender,
    get_app_dir,
    install_blender_portable,
    load_config,
    query_blender_version,
    save_config,
)
from converter import (
    SUPPORTED_INPUT_EXTS,
    ConversionResult,
    ConvertOptions,
    collect_input_files,
    convert_single_file,
    resolve_output_path,
)
from threejs_prompt import (
    ensure_external_prompt_file,
    load_threejs_prompt,
    sync_prompt_from_remote,
)
from win_dnd import WinDropTarget

APP_TITLE = "3D 模型高保真转换工具（GLB / GLTF → Unity / UE / Godot）"
APP_REPO_NAME = "StellarMeshBridge"
APP_VERSION = "1.7.0"
APP_AUTHOR = "小梦"
APP_CONTACT_QQ = "2649933509"

PRESET_LABELS = [
    ("unity", "Unity (推荐 · FBX All / -Z / Y Up / 零抽帧)"),
    ("unreal", "Unreal Engine (-Z / Y Up / 切线空间)"),
    ("godot", "Godot (-Z / Y Up)"),
    ("standard", "通用标准 (不强制缩放到 Unity 比例)"),
]

FORMAT_LABELS = [
    ("fbx", "FBX (.fbx) - 骨骼/动画/通用引擎首选"),
    ("obj", "OBJ (.obj + .mtl) - 静态网格与材质"),
    ("glb", "GLB (.glb) - glTF 2.0 规范化重导出"),
]


def _enable_dpi_awareness() -> None:
    if os.name != "nt":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def _attach_console_if_needed() -> None:
    """Attach to parent console when a windowed exe is invoked with CLI flags."""
    if os.name == "nt" and (sys.stdout is None or sys.stderr is None):
        try:
            if ctypes.windll.kernel32.AttachConsole(-1):
                if sys.stdout is None:
                    sys.stdout = open("CONOUT$", "w", errors="replace")
                if sys.stderr is None:
                    sys.stderr = open("CONOUT$", "w", errors="replace")
        except Exception:
            pass

    for stream in (sys.stdout, sys.stderr):
        if stream is None or not hasattr(stream, "reconfigure"):
            continue
        try:
            if hasattr(stream, "isatty") and not stream.isatty():
                stream.reconfigure(encoding="utf-8", errors="replace")
            else:
                stream.reconfigure(errors="replace")
        except Exception:
            pass

def format_size(size_bytes: int) -> str:
    if size_bytes < 1024:
        return f"{size_bytes} B"
    if size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} KB"
    return f"{size_bytes / (1024 * 1024):.2f} MB"


def format_result_summary(res: ConversionResult) -> str:
    st = res.stats or {}
    parts = [
        f"耗时 {res.elapsed_sec:.1f}s",
        f"输出 {format_size(res.output_size_bytes)}",
        f"网格 {st.get('mesh_count', 0)}",
        f"顶点 {st.get('vertex_count', 0)}",
        f"三角面 {st.get('triangle_count', 0)}",
        f"材质 {st.get('material_count', 0)}",
        f"贴图 {st.get('image_count', 0)}",
    ]
    if st.get("bone_count", 0):
        parts.append(f"骨骼 {st['bone_count']}")
    if st.get("shape_key_count", 0):
        parts.append(f"BlendShape {st['shape_key_count']}")
    if st.get("action_count", 0):
        act_names = [a["name"] for a in st.get("actions", [])[:5]]
        extra = f" 等{st['action_count']}段" if st["action_count"] > 5 else ""
        parts.append(f"动画[{', '.join(act_names)}{extra}]")
    return " | ".join(parts)


# ---------------------------------------------------------------------------
# CLI Mode
# ---------------------------------------------------------------------------
def run_cli(argv: list[str]) -> int:
    _attach_console_if_needed()
    parser = argparse.ArgumentParser(
        prog="StellarMeshBridge",
        description=f"3D 模型高保真转换工具 (Blender 便携环境安装 + GLB/GLTF 转 FBX/OBJ) | 作者: {APP_AUTHOR} (QQ: {APP_CONTACT_QQ})",
    )
    parser.add_argument(
        "-v",
        "--version",
        action="version",
        version=f"3D 模型高保真转换工具 ({APP_REPO_NAME}) v{APP_VERSION} | 作者: {APP_AUTHOR} | QQ: {APP_CONTACT_QQ}",
    )
    parser.add_argument("--cli", action="store_true", help="强制命令行无界面模式")
    parser.add_argument("--print-prompt", action="store_true", help="输出 Three.js 建模与特效规范提示词并退出")
    parser.add_argument("--update-prompt", action="store_true", help="从 GitHub 同步最新 Three.js 建模规范提示词 (.md) 并退出")
    parser.add_argument("--detect-blender", action="store_true", help="检测当前可用 Blender 环境并退出")
    parser.add_argument("--install-blender", action="store_true", help="下载并安装便携版 Blender 4.5 LTS")
    parser.add_argument("--local-zip", type=str, default=None, help="配合 --install-blender 使用本地 Blender ZIP 包离线安装")
    parser.add_argument("--blender", type=str, default=None, help="手动指定 blender.exe 路径")
    parser.add_argument("-i", "--input", nargs="+", default=[], help="输入文件或文件夹路径")
    parser.add_argument("-o", "--output", type=str, default=None, help="输出文件或输出目录路径")
    parser.add_argument("--format", choices=["fbx", "obj", "glb"], default="fbx", help="输出格式 (默认 fbx)")
    parser.add_argument("--preset", choices=["unity", "unreal", "godot", "standard"], default="unity", help="目标引擎预设 (默认 unity)")
    parser.add_argument("--no-embed-textures", action="store_true", help="不内嵌贴图到 FBX")
    parser.add_argument("--extract-textures", action="store_true", help="额外提取无损 PNG 贴图目录")
    parser.add_argument("--material-manifest", action="store_true", help="导出 PBR 材质参数清单 materials.json")
    parser.add_argument("--no-animations", action="store_true", help="不导出动画")
    parser.add_argument("--simplify-anim", type=float, default=0.0, help="动画关键帧简化系数 (0.0=零抽帧无损烘焙)")
    parser.add_argument("--add-leaf-bones", action="store_true", help="添加末端叶骨骼")
    parser.add_argument("--triangulate", action="store_true", help="导出三角化网格（不含形态键的网格）")
    parser.add_argument("--scale", type=float, default=1.0, help="全局缩放系数 (默认 1.0)")
    parser.add_argument("--unity-animator", action="store_true", help="为 Unity FBX 生成默认 Animator + 预制体自动构建脚本 (Editor/*.cs)")
    parser.add_argument("--unity-plugin-mode", action="store_true", help="Unity UPM 插件模式：导出 FBX + 独立贴图 + materials.json，不生成重复的单模型 Editor/*.cs 脚本")
    parser.add_argument("--shared-blender", action="store_true", help="配合 --install-blender 将便携版 Blender 安装至全局共享目录 (%LOCALAPPDATA%\\StellarMeshBridge\\blender_runtime)")
    parser.add_argument("--json", dest="json_output", action="store_true", help="以结构化 JSON 输出执行结果（便于 AI / Unity 插件 / CI 自动化调用）")
    parser.add_argument("--no-subfolder", action="store_true", help="目录输出时不按模型名创建独立子文件夹")

    args = parser.parse_args(argv)

    def _emit_json(payload: dict) -> None:
        print(json.dumps(payload, ensure_ascii=False, indent=2), flush=True)

    if args.print_prompt:
        loaded = load_threejs_prompt()
        if args.json_output:
            _emit_json({
                "ok": True,
                "source": loaded.source_label,
                "source_path": str(loaded.source_path) if loaded.source_path else None,
                "prompt": loaded.prompt_text,
            })
        else:
            print(loaded.prompt_text)
        return 0

    if args.update_prompt:
        try:
            saved_path, source_name, loaded = sync_prompt_from_remote()
            if args.json_output:
                _emit_json({
                    "ok": True,
                    "source": source_name,
                    "saved_path": str(saved_path),
                    "chars": len(loaded.prompt_text),
                })
            else:
                print(f"[OK] 已从 {source_name} 同步最新提示词 ({len(loaded.prompt_text)} 字符) -> {saved_path}")
            return 0
        except Exception as exc:
            if args.json_output:
                _emit_json({"ok": False, "error": str(exc)})
            else:
                print(f"[ERROR] 更新提示词失败: {exc}", file=sys.stderr)
            return 1

    if args.detect_blender:
        info = detect_blender(args.blender)
        if info:
            if args.json_output:
                _emit_json({
                    "ok": True,
                    "found": True,
                    "version": info.version,
                    "source": info.source,
                    "path": str(info.path),
                })
            else:
                print(f"[OK] Blender {info.version} ({info.source}): {info.path}")
            return 0
        if args.json_output:
            _emit_json({"ok": False, "found": False, "error": "未检测到 Blender"})
        else:
            print("[MISSING] 未检测到 Blender，可运行 `--install-blender` 自动安装便携版。")
        return 2

    if args.install_blender:
        def _cb(stage, cur, total, speed, msg):
            if args.json_output:
                print(f"[{stage}] {msg}", file=sys.stderr, flush=True)
            else:
                print(f"[{stage}] {msg}", flush=True)

        try:
            local_zip = Path(args.local_zip) if args.local_zip else None
            info = install_blender_portable(
                progress_cb=_cb,
                local_zip_path=local_zip,
                shared=args.shared_blender,
            )
            if args.json_output:
                _emit_json({
                    "ok": True,
                    "version": info.version,
                    "source": info.source,
                    "path": str(info.path),
                })
            else:
                print(f"[OK] Blender 便携环境安装完成: Blender {info.version} -> {info.path}")
            return 0
        except Exception as exc:
            if args.json_output:
                _emit_json({"ok": False, "error": str(exc)})
            else:
                print(f"[ERROR] 安装失败: {exc}", file=sys.stderr)
            return 1

    if not args.input:
        if args.json_output:
            _emit_json({"ok": False, "error": "未提供输入文件或目录 (--input)"})
        else:
            parser.print_help()
        return 1

    info = detect_blender(args.blender)
    if not info:
        err_msg = "未找到可用的 Blender 环境。请先执行 `--install-blender` 或用 `--blender` 指定路径。"
        if args.json_output:
            _emit_json({"ok": False, "error": err_msg})
        else:
            print(f"[ERROR] {err_msg}", file=sys.stderr)
        return 2

    if not args.json_output:
        print(f"[INFO] 使用 Blender {info.version} ({info.source}): {info.path}")
    items = collect_input_files([Path(p) for p in args.input], recursive=True)
    if not items:
        err_msg = "未找到可转换的模型文件 (.glb/.gltf/.obj/.fbx)。"
        if args.json_output:
            _emit_json({"ok": False, "error": err_msg})
        else:
            print(f"[ERROR] {err_msg}", file=sys.stderr)
        return 1

    plugin_mode = bool(args.unity_plugin_mode)
    options = ConvertOptions(
        output_format="fbx" if plugin_mode else args.format,
        preset="unity" if plugin_mode else args.preset,
        embed_textures=not args.no_embed_textures,
        extract_textures=args.extract_textures or plugin_mode,
        export_material_manifest=args.material_manifest or plugin_mode,
        export_animations=not args.no_animations,
        simplify_anim=args.simplify_anim,
        add_leaf_bones=args.add_leaf_bones,
        preserve_shape_keys=True,
        triangulate=args.triangulate,
        global_scale=args.scale,
        wrap_in_folder=not args.no_subfolder,
        generate_unity_animator=args.unity_animator and not plugin_mode,
        unity_plugin_mode=plugin_mode,
    )

    single_explicit_out: Optional[Path] = None
    out_dir: Optional[Path] = None
    if args.output:
        out_p = Path(args.output)
        if len(items) == 1 and out_p.suffix.lower() in (".fbx", ".obj", ".glb"):
            single_explicit_out = out_p.resolve()
        else:
            out_dir = out_p.resolve()

    ok_count = 0
    fail_count = 0
    results_json: list[dict] = []

    for idx, (src, base_root) in enumerate(items, start=1):
        dst = (
            single_explicit_out
            if single_explicit_out
            else resolve_output_path(
                src,
                base_root,
                out_dir,
                options.output_format,
                wrap_in_folder=options.wrap_in_folder,
            )
        )
        if args.json_output:
            print(f"[{idx}/{len(items)}] 转换中: {src.name} -> {dst}", file=sys.stderr, flush=True)
        else:
            print(f"[{idx}/{len(items)}] 转换中: {src.name} -> {dst}", flush=True)
        res = convert_single_file(info.path, src, dst, options)
        results_json.append(res.to_dict())
        if res.ok:
            ok_count += 1
            if not args.json_output:
                print(f"  [OK] {format_result_summary(res)}")
                if res.textures_dir:
                    print(f"  [TEX] 独立贴图目录: {res.textures_dir}")
                if res.material_manifest:
                    print(f"  [MAT] 材质参数清单: {res.material_manifest}")
                if res.unity_animator_script:
                    print(f"  [UNITY] 默认 Animator 脚本: {res.unity_animator_script}")
                for w in res.warnings:
                    print(f"  [WARN] {w}")
        else:
            fail_count += 1
            if not args.json_output:
                print(f"  [FAIL] {res.error}", file=sys.stderr)

    if args.json_output:
        _emit_json({
            "ok": fail_count == 0,
            "version": APP_VERSION,
            "blender": {"version": info.version, "source": info.source, "path": str(info.path)},
            "ok_count": ok_count,
            "fail_count": fail_count,
            "total": len(items),
            "results": results_json,
        })
    else:
        print(f"\n转换完成: 成功 {ok_count} / 失败 {fail_count} / 总计 {len(items)}")
    return 0 if fail_count == 0 else 1


# ---------------------------------------------------------------------------
# GUI Mode
# ---------------------------------------------------------------------------
def run_gui(initial_paths: list[Path]) -> int:
    import tkinter as tk
    from tkinter import filedialog, messagebox, scrolledtext, ttk

    _enable_dpi_awareness()

    class ConverterApp:
        def __init__(self, root: tk.Tk):
            self.root = root
            self.root.title(f"{APP_TITLE}  v{APP_VERSION}  -  作者：{APP_AUTHOR}")
            self.root.geometry("980x760")
            self.root.minsize(860, 650)
            self.cfg = load_config()
            self.blender_info: Optional[BlenderInfo] = None
            self.input_items: list[tuple[Path, Path]] = []
            self.last_output_dir: Optional[Path] = None

            self.busy = False
            self.cancel_event = threading.Event()
            self._drop_target: Optional[WinDropTarget] = None

            self._setup_style()
            self._build_ui()
            self._load_saved_prefs()
            self._setup_drag_and_drop()

            if initial_paths:
                self._add_paths(initial_paths, source="启动拖入")

            self._log(f"[关于] 3D 模型高保真转换工具 ({APP_REPO_NAME}) v{APP_VERSION} | 作者：{APP_AUTHOR} | QQ：{APP_CONTACT_QQ}", "INFO")
            if self._drop_target and self._drop_target.enabled:
                self._log("[交互] 已启用窗口拖拽：可直接将模型文件或文件夹拖入窗口添加到队列。", "INFO")
            self._refresh_blender_status()
        def _setup_style(self) -> None:
            style = ttk.Style()
            for theme in ("vista", "xpnative", "clam"):
                if theme in style.theme_names():
                    style.theme_use(theme)
                    break
            default_font = ("Microsoft YaHei UI", 9)
            self.root.option_add("*Font", default_font)
            style.configure("TLabelframe.Label", font=("Microsoft YaHei UI", 9, "bold"))
            style.configure("Accent.TButton", font=("Microsoft YaHei UI", 9, "bold"))

        def _build_ui(self) -> None:
            outer = ttk.Frame(self.root, padding=12)
            outer.pack(fill="both", expand=True)

            # --- 1. Blender Environment Frame ---
            env_frame = ttk.LabelFrame(outer, text="1. Blender 运行环境（便携免配置 / 自动识别）", padding=10)
            env_frame.pack(fill="x", pady=(0, 8))

            status_row = ttk.Frame(env_frame)
            status_row.pack(fill="x")

            self.env_badge = tk.Label(
                status_row,
                text="检测中",
                fg="white",
                bg="#6c757d",
                padx=8,
                pady=2,
                font=("Microsoft YaHei UI", 9, "bold"),
            )
            self.env_badge.pack(side="left")

            self.env_text_var = tk.StringVar(value="正在检测本机 Blender 环境...")
            ttk.Label(status_row, textvariable=self.env_text_var).pack(side="left", padx=(10, 0), fill="x", expand=True)

            btn_row = ttk.Frame(env_frame)
            btn_row.pack(fill="x", pady=(8, 0))

            self.btn_install_blender = ttk.Button(
                btn_row,
                text="一键下载安装 Blender 4.5 LTS（便携版）",
                command=self._on_install_blender,
                style="Accent.TButton",
            )
            self.btn_install_blender.pack(side="left")

            self.btn_install_zip = ttk.Button(
                btn_row,
                text="从本地 ZIP 离线安装",
                command=self._on_install_local_zip,
            )
            self.btn_install_zip.pack(side="left", padx=(8, 0))

            self.btn_pick_blender = ttk.Button(
                btn_row,
                text="手动指定 blender.exe",
                command=self._on_pick_blender,
            )
            self.btn_pick_blender.pack(side="left", padx=(8, 0))

            self.btn_redetect = ttk.Button(
                btn_row,
                text="重新检测",
                command=self._refresh_blender_status,
            )
            self.btn_redetect.pack(side="left", padx=(8, 0))

            self.env_prog_var = tk.DoubleVar(value=0.0)
            self.env_prog_bar = ttk.Progressbar(env_frame, variable=self.env_prog_var, maximum=100.0)
            self.env_prog_bar.pack(fill="x", pady=(6, 0))

            self.env_detail_var = tk.StringVar(value="")
            self.env_detail_label = ttk.Label(env_frame, textvariable=self.env_detail_var, foreground="#555555")
            self.env_detail_label.pack(anchor="w", pady=(2, 0))

            # --- 2. Input / Output Frame ---
            io_frame = ttk.LabelFrame(
                outer,
                text="2. 待转换模型列表（可直接拖入文件/文件夹，或点击下方按钮选取）",
                padding=8,
            )
            io_frame.pack(fill="both", expand=False, pady=(0, 6))

            io_top = ttk.Frame(io_frame)
            io_top.pack(fill="x", pady=(0, 5))

            self.btn_add_files = ttk.Button(io_top, text="添加模型文件...", command=self._on_add_files)
            self.btn_add_files.pack(side="left")

            self.btn_add_dir = ttk.Button(io_top, text="添加文件夹（含子目录）...", command=self._on_add_dir)
            self.btn_add_dir.pack(side="left", padx=(8, 0))

            self.btn_remove_sel = ttk.Button(io_top, text="移除选中", command=self._on_remove_selected)
            self.btn_remove_sel.pack(side="left", padx=(8, 0))

            self.btn_clear_files = ttk.Button(io_top, text="清空列表", command=self._on_clear_files)
            self.btn_clear_files.pack(side="left", padx=(8, 0))

            self.file_count_var = tk.StringVar(value="已选 0 个文件")
            ttk.Label(io_top, textvariable=self.file_count_var, foreground="#444444").pack(side="right")

            list_container = ttk.Frame(io_frame)
            list_container.pack(fill="both", expand=True)

            self.file_listbox = tk.Listbox(list_container, height=4, selectmode=tk.EXTENDED)
            list_scroll = ttk.Scrollbar(list_container, orient="vertical", command=self.file_listbox.yview)
            self.file_listbox.configure(yscrollcommand=list_scroll.set)
            self.file_listbox.pack(side="left", fill="both", expand=True)
            list_scroll.pack(side="right", fill="y")
            self.file_listbox.bind("<Delete>", lambda _e: self._on_remove_selected())

            self.drop_hint_var = tk.StringVar(
                value="提示：支持 .glb / .gltf / .obj / .fbx，可将单个/多个文件或整个文件夹直接拖拽到此窗口中（按 Delete 键可移除选中项）。"
            )
            ttk.Label(io_frame, textvariable=self.drop_hint_var, foreground="#555555").pack(anchor="w", pady=(4, 0))

            out_row = ttk.Frame(io_frame)
            out_row.pack(fill="x", pady=(8, 0))

            ttk.Label(out_row, text="输出目录：").pack(side="left")
            self.output_dir_var = tk.StringVar(value="")
            self.output_entry = ttk.Entry(out_row, textvariable=self.output_dir_var)
            self.output_entry.pack(side="left", fill="x", expand=True, padx=(4, 6))

            self.btn_pick_out = ttk.Button(out_row, text="选择目录...", command=self._on_pick_output_dir)
            self.btn_pick_out.pack(side="left")

            self.btn_reset_out = ttk.Button(out_row, text="留空=源文件旁", command=lambda: self.output_dir_var.set(""))
            self.btn_reset_out.pack(side="left", padx=(6, 0))

            # --- 3. Conversion Options Frame ---
            opt_frame = ttk.LabelFrame(outer, text="3. 转换参数与高保真选项", padding=8)
            opt_frame.pack(fill="x", pady=(0, 6))

            row1 = ttk.Frame(opt_frame)
            row1.pack(fill="x", pady=(0, 5))

            ttk.Label(row1, text="目标引擎预设：").pack(side="left")
            self.preset_combo = ttk.Combobox(
                row1,
                state="readonly",
                width=42,
                values=[label for _, label in PRESET_LABELS],
            )
            self.preset_combo.current(0)
            self.preset_combo.pack(side="left", padx=(4, 16))
            self.preset_combo.bind("<<ComboboxSelected>>", lambda _e: self._sync_option_states())

            ttk.Label(row1, text="输出格式：").pack(side="left")
            self.format_combo = ttk.Combobox(
                row1,
                state="readonly",
                width=32,
                values=[label for _, label in FORMAT_LABELS],
            )
            self.format_combo.current(0)
            self.format_combo.pack(side="left", padx=(4, 0))
            self.format_combo.bind("<<ComboboxSelected>>", lambda _e: self._sync_option_states())

            row2 = ttk.Frame(opt_frame)
            row2.pack(fill="x", pady=(2, 2))

            self.var_embed_tex = tk.BooleanVar(value=True)
            self.var_export_anim = tk.BooleanVar(value=True)
            self.var_zero_simplify = tk.BooleanVar(value=True)
            self.var_keep_shapekeys = tk.BooleanVar(value=True)

            ttk.Checkbutton(row2, text="内嵌贴图 (Embed Textures)", variable=self.var_embed_tex).pack(side="left", padx=(0, 14))
            ttk.Checkbutton(row2, text="导出全部动画（骨骼/多节点）", variable=self.var_export_anim).pack(side="left", padx=(0, 14))
            ttk.Checkbutton(row2, text="零抽帧无损烘焙 (Simplify=0)", variable=self.var_zero_simplify).pack(side="left", padx=(0, 14))
            ttk.Checkbutton(row2, text="保护 BlendShape / Morph", variable=self.var_keep_shapekeys).pack(side="left")

            row3 = ttk.Frame(opt_frame)
            row3.pack(fill="x", pady=(2, 2))

            self.var_extract_tex = tk.BooleanVar(value=True)
            self.var_mat_manifest = tk.BooleanVar(value=True)
            self.var_leaf_bones = tk.BooleanVar(value=False)
            self.var_triangulate = tk.BooleanVar(value=False)

            ttk.Checkbutton(row3, text="额外提取无损 PNG 贴图（便于引擎压缩）", variable=self.var_extract_tex).pack(side="left", padx=(0, 14))
            ttk.Checkbutton(row3, text="导出 PBR 材质清单 (materials.json)", variable=self.var_mat_manifest).pack(side="left", padx=(0, 14))
            ttk.Checkbutton(row3, text="添加末端叶骨骼", variable=self.var_leaf_bones).pack(side="left", padx=(0, 14))
            ttk.Checkbutton(row3, text="三角化静态网格", variable=self.var_triangulate).pack(side="left")

            row4 = ttk.Frame(opt_frame)
            row4.pack(fill="x", pady=(2, 0))

            self.var_wrap_folder = tk.BooleanVar(value=True)
            self.var_unity_animator = tk.BooleanVar(value=True)

            ttk.Checkbutton(
                row4,
                text="按模型名创建独立文件夹收纳（推荐，整洁不散乱）",
                variable=self.var_wrap_folder,
            ).pack(side="left", padx=(0, 18))

            self.chk_unity_animator = ttk.Checkbutton(
                row4,
                text="Unity 专属：自动还原 PBR/透明特效材质 + 默认 Animator 与预制体脚本",
                variable=self.var_unity_animator,
            )
            self.chk_unity_animator.pack(side="left")
            self._sync_option_states()

            # --- 4. Action + AI Prompt Bar + Log Frame ---
            act_frame = ttk.Frame(outer)
            act_frame.pack(fill="x", pady=(0, 5))

            self.btn_start = ttk.Button(
                act_frame,
                text="开始批量转换",
                command=self._on_start_convert,
                style="Accent.TButton",
            )
            self.btn_start.pack(side="left")

            self.btn_cancel = ttk.Button(
                act_frame,
                text="取消当前任务",
                command=self._on_cancel,
                state="disabled",
            )
            self.btn_cancel.pack(side="left", padx=(6, 0))

            self.btn_open_out = ttk.Button(
                act_frame,
                text="打开输出目录",
                command=self._on_open_output_dir,
            )
            self.btn_open_out.pack(side="left", padx=(6, 0))

            ttk.Separator(act_frame, orient="vertical").pack(side="left", fill="y", padx=10, pady=2)

            self.btn_copy_prompt = ttk.Button(
                act_frame,
                text="复制 Three.js 建模规范提示词",
                command=self._on_copy_prompt,
                style="Accent.TButton",
            )
            self.btn_copy_prompt.pack(side="left")

            self.btn_preview_prompt = ttk.Button(
                act_frame,
                text="查看规范",
                command=self._on_preview_prompt,
            )
            self.btn_preview_prompt.pack(side="left", padx=(6, 0))

            self.conv_status_var = tk.StringVar(value="就绪")
            ttk.Label(act_frame, textvariable=self.conv_status_var, foreground="#333333").pack(side="right")

            self.conv_prog_var = tk.DoubleVar(value=0.0)
            self.conv_prog_bar = ttk.Progressbar(outer, variable=self.conv_prog_var, maximum=100.0)
            self.conv_prog_bar.pack(fill="x", pady=(0, 5))

            # Pack footer with side="bottom" BEFORE expand=True log_frame so it NEVER clips off-screen
            footer = ttk.Frame(outer)
            footer.pack(side="bottom", fill="x", pady=(6, 0))
            ttk.Label(
                footer,
                text=f"作者：{APP_AUTHOR}   |   QQ：{APP_CONTACT_QQ}   |   v{APP_VERSION}",
                foreground="#555555",
            ).pack(side="left")
            ttk.Button(
                footer,
                text="复制 QQ",
                command=self._on_copy_qq,
                width=10,
            ).pack(side="right")

            log_frame = ttk.LabelFrame(outer, text="执行日志与完整性校验报告", padding=6)
            log_frame.pack(fill="both", expand=True)

            self.log_text = scrolledtext.ScrolledText(
                log_frame,
                height=7,
                wrap="word",
                state="disabled",
                font=("Consolas", 9),
                bg="#1e1e1e",
                fg="#dcdcdc",
                insertbackground="white",
            )
            self.log_text.pack(fill="both", expand=True)
            self.log_text.tag_configure("INFO", foreground="#dcdcdc")
            self.log_text.tag_configure("OK", foreground="#6ccb5f")
            self.log_text.tag_configure("WARN", foreground="#f2c94c")
            self.log_text.tag_configure("ERR", foreground="#ff6b6b")

        def _sync_option_states(self) -> None:
            preset_key = PRESET_LABELS[self.preset_combo.current()][0]
            fmt_key = FORMAT_LABELS[self.format_combo.current()][0]
            is_unity_fbx = (preset_key == "unity" and fmt_key == "fbx")
            self.chk_unity_animator.configure(state="normal" if is_unity_fbx else "disabled")

        def _on_copy_prompt(self) -> None:
            try:
                loaded = load_threejs_prompt()
                self.root.clipboard_clear()
                self.root.clipboard_append(loaded.prompt_text)
                self.root.update_idletasks()
                self._log(
                    f"[规范] 已复制 Three.js 建模规范提示词到剪贴板（{loaded.source_label}）。",
                    "OK",
                )
                self.btn_copy_prompt.configure(text="已复制规范 ✓")
                self.root.after(2000, lambda: self.btn_copy_prompt.configure(text="复制 Three.js 建模规范提示词"))
            except Exception as exc:
                self._log(f"[规范] 复制失败：{exc}", "WARN")

        def _on_preview_prompt(self) -> None:
            win = tk.Toplevel(self.root)
            win.title("Three.js 建模、动画与特效生成规范提示词")
            win.geometry("820x620")
            win.minsize(640, 440)
            win.transient(self.root)

            frame = ttk.Frame(win, padding=12)
            frame.pack(fill="both", expand=True)

            ttk.Label(
                frame,
                text="将以下规范提示词直接发给 AI，可确保生成的 Three.js 模型、动画与特效兼容 Unity (glTFast) / UE / Godot 及 StellarMeshBridge 转换：",
                foreground="#333333",
                wraplength=780,
            ).pack(anchor="w", pady=(0, 4))

            source_var = tk.StringVar(value="")
            ttk.Label(
                frame,
                textvariable=source_var,
                foreground="#666666",
                wraplength=780,
            ).pack(anchor="w", pady=(0, 8))

            txt = scrolledtext.ScrolledText(
                frame,
                wrap="word",
                font=("Microsoft YaHei UI", 9),
            )
            txt.pack(fill="both", expand=True)

            def _reload_text() -> None:
                loaded = load_threejs_prompt()
                source_var.set(f"当前读取：{loaded.source_label}（修改该 .md 或从 GitHub 更新后立即生效，无需重新打包）")
                txt.configure(state="normal")
                txt.delete("1.0", "end")
                txt.insert("1.0", loaded.prompt_text)
                txt.configure(state="disabled")

            _reload_text()

            btn_bar = ttk.Frame(frame)
            btn_bar.pack(fill="x", pady=(10, 0))

            def _copy_and_feedback():
                self._on_copy_prompt()
                copy_btn.configure(text="已复制到剪贴板 ✓")
                win.after(1800, lambda: copy_btn.configure(text="一键复制全部规范"))

            def _open_local_md():
                try:
                    md_path = ensure_external_prompt_file()
                    os.startfile(str(md_path))
                    self._log(f"[规范] 已打开本地提示词文档：{md_path}", "INFO")
                    _reload_text()
                except Exception as exc:
                    messagebox.showerror("打开失败", f"无法打开提示词文档：\n{exc}", parent=win)

            def _sync_remote():
                sync_btn.configure(state="disabled", text="正在同步...")
                source_var.set("正在从 GitHub / CDN 拉取最新 prompts/threejs_modeling_prompt.md ...")

                def _worker():
                    try:
                        saved_path, src_name, loaded = sync_prompt_from_remote()

                        def _ok():
                            if not win.winfo_exists():
                                return
                            sync_btn.configure(state="normal", text="从 GitHub 更新规范")
                            _reload_text()
                            self._log(
                                f"[规范] 已从 {src_name} 同步最新提示词 ({len(loaded.prompt_text)} 字符) -> {saved_path}",
                                "OK",
                            )
                            messagebox.showinfo(
                                "更新完成",
                                f"已从 {src_name} 同步最新提示词文档！\n保存路径：{saved_path}",
                                parent=win,
                            )

                        self.root.after(0, _ok)
                    except Exception as exc:
                        err = str(exc)

                        def _fail():
                            if not win.winfo_exists():
                                return
                            sync_btn.configure(state="normal", text="从 GitHub 更新规范")
                            _reload_text()
                            self._log(f"[规范] 在线更新失败：{err}", "ERR")
                            messagebox.showerror("更新失败", f"无法同步远程提示词：\n{err}", parent=win)

                        self.root.after(0, _fail)

                threading.Thread(target=_worker, daemon=True).start()

            copy_btn = ttk.Button(
                btn_bar,
                text="一键复制全部规范",
                command=_copy_and_feedback,
                style="Accent.TButton",
            )
            copy_btn.pack(side="left")

            sync_btn = ttk.Button(
                btn_bar,
                text="从 GitHub 更新规范",
                command=_sync_remote,
            )
            sync_btn.pack(side="left", padx=(8, 0))

            ttk.Button(
                btn_bar,
                text="打开本地 .md",
                command=_open_local_md,
            ).pack(side="left", padx=(8, 0))

            ttk.Button(
                btn_bar,
                text="重新读取",
                command=_reload_text,
            ).pack(side="left", padx=(8, 0))

            ttk.Button(btn_bar, text="关闭", command=win.destroy, width=10).pack(side="right")

        def _on_copy_qq(self) -> None:
            try:
                self.root.clipboard_clear()
                self.root.clipboard_append(APP_CONTACT_QQ)
                self.root.update_idletasks()
                self._log(f"[联系] 已复制作者 QQ 到剪贴板：{APP_CONTACT_QQ}（{APP_AUTHOR}）", "OK")
            except Exception as exc:
                self._log(f"[联系] 复制失败：{exc}", "WARN")

        def _load_saved_prefs(self) -> None:
            saved_out = self.cfg.get("output_dir", "")
            if saved_out:
                self.output_dir_var.set(saved_out)

        def _log(self, msg: str, level: str = "INFO") -> None:
            def _append():
                self.log_text.configure(state="normal")
                self.log_text.insert("end", msg + "\n", level)
                self.log_text.see("end")
                self.log_text.configure(state="disabled")

            self.root.after(0, _append)

        def _set_busy(self, busy: bool) -> None:
            self.busy = busy
            state = "disabled" if busy else "normal"
            for btn in (
                self.btn_install_blender,
                self.btn_install_zip,
                self.btn_pick_blender,
                self.btn_redetect,
                self.btn_add_files,
                self.btn_add_dir,
                self.btn_remove_sel,
                self.btn_clear_files,
                self.btn_pick_out,
                self.btn_reset_out,
                self.btn_start,
            ):
                btn.configure(state=state)
            self.btn_cancel.configure(state="normal" if busy else "disabled")

        def _refresh_blender_status(self) -> None:
            info = detect_blender()
            self.blender_info = info
            if info:
                self.env_badge.configure(text="已就绪", bg="#2e7d32")
                self.env_text_var.set(f"Blender {info.version} ({info.source})  —  {info.path}")
                self._log(f"[环境] 检测到 Blender {info.version} ({info.source}): {info.path}", "OK")
            else:
                self.env_badge.configure(text="未安装", bg="#d84315")
                self.env_text_var.set("未检测到 Blender。请点击下方“一键下载安装 Blender 4.5 LTS（便携版）”或手动指定。")
                self._log("[环境] 未检测到可用 Blender。", "WARN")

        def _on_pick_blender(self) -> None:
            path_str = filedialog.askopenfilename(
                title="选择 blender.exe",
                filetypes=[("Blender 可执行文件", "blender.exe"), ("可执行文件", "*.exe")],
            )
            if not path_str:
                return
            exe = Path(path_str)
            ver = query_blender_version(exe)
            if not ver:
                messagebox.showerror("无效的 Blender", f"无法从以下路径验证 Blender 版本：\n{exe}")
                return
            self.cfg["blender_path"] = str(exe.resolve())
            save_config(self.cfg)
            self._refresh_blender_status()

        def _on_install_blender(self) -> None:
            if self.busy:
                return
            self._start_blender_install(local_zip=None)

        def _on_install_local_zip(self) -> None:
            if self.busy:
                return
            zip_str = filedialog.askopenfilename(
                title="选择本地 Blender Windows x64 ZIP 压缩包",
                filetypes=[("ZIP 压缩包", "*.zip")],
            )
            if not zip_str:
                return
            self._start_blender_install(local_zip=Path(zip_str))

        def _start_blender_install(self, local_zip: Optional[Path]) -> None:
            self.cancel_event.clear()
            self._set_busy(True)
            self.env_prog_var.set(0.0)
            self._log("[环境] 开始安装 Blender 4.5 LTS 便携运行时...", "INFO")

            def _progress(stage: str, cur: int, total: int, speed: float, msg: str) -> None:
                def _ui():
                    self.env_detail_var.set(msg)
                    if total > 0:
                        pct = min(100.0, (cur / total) * 100.0)
                        self.env_prog_var.set(pct)

                self.root.after(0, _ui)

            def _worker() -> None:
                try:
                    info = install_blender_portable(
                        progress_cb=_progress,
                        cancel_event=self.cancel_event,
                        local_zip_path=local_zip,
                    )

                    def _ok():
                        self.env_prog_var.set(100.0)
                        self.env_detail_var.set(f"安装完成：Blender {info.version} 已部署到便携目录。")
                        self._refresh_blender_status()
                        self._set_busy(False)
                        messagebox.showinfo("安装完成", f"Blender {info.version} 便携环境已准备就绪！\n路径：{info.path}")

                    self.root.after(0, _ok)
                except InterruptedError:
                    def _cancelled():
                        self.env_detail_var.set("已取消 Blender 安装。")
                        self._log("[环境] 用户取消了 Blender 安装。", "WARN")
                        self._set_busy(False)

                    self.root.after(0, _cancelled)
                except Exception as exc:
                    err_msg = str(exc)

                    def _err():
                        self.env_detail_var.set(f"安装失败：{err_msg}")
                        self._log(f"[环境] 安装失败: {err_msg}", "ERR")
                        self._set_busy(False)
                        messagebox.showerror("安装失败", f"Blender 环境安装失败：\n{err_msg}")

                    self.root.after(0, _err)

            threading.Thread(target=_worker, daemon=True).start()

        def _setup_drag_and_drop(self) -> None:
            try:
                self._drop_target = WinDropTarget(self.root, self._on_files_dropped)
            except Exception as exc:
                self._drop_target = None
                self._log(f"[交互] 拖拽功能初始化失败（仍可使用按钮选取）: {exc}", "WARN")

        def _on_files_dropped(self, paths: list[Path]) -> None:
            if self.busy:
                self._log("[拖拽] 当前正在执行任务，请等待完成或取消后再拖入文件。", "WARN")
                return
            self._add_paths(paths, source="拖拽")

        def _add_paths(self, paths: list[Path], source: str = "队列") -> None:
            existing = {str(p).lower() for p, _ in self.input_items}
            new_items = collect_input_files(paths, recursive=True)
            added = 0
            duplicates = 0
            for fpath, root_dir in new_items:
                key = str(fpath).lower()
                if key not in existing:
                    existing.add(key)
                    self.input_items.append((fpath, root_dir))
                    self.file_listbox.insert("end", str(fpath))
                    added += 1
                else:
                    duplicates += 1
            self.file_count_var.set(f"已选 {len(self.input_items)} 个文件")

            if added > 0:
                extra = f"（跳过 {duplicates} 个重复项）" if duplicates else ""
                self._log(f"[{source}] 已添加 {added} 个模型文件{extra}。", "OK" if source == "拖拽" else "INFO")
            elif duplicates > 0:
                self._log(f"[{source}] 检测到 {duplicates} 个模型文件，均已在待转换列表中。", "WARN")
            else:
                exts = " / ".join(sorted(SUPPORTED_INPUT_EXTS))
                self._log(f"[{source}] 未发现受支持的模型文件（支持格式：{exts}）。", "WARN")

        def _on_add_files(self) -> None:
            files = filedialog.askopenfilenames(
                title="选择 3D 模型文件",
                filetypes=[
                    ("3D 模型文件", "*.glb *.gltf *.obj *.fbx"),
                    ("glTF / GLB", "*.glb *.gltf"),
                    ("OBJ", "*.obj"),
                    ("FBX", "*.fbx"),
                    ("所有文件", "*.*"),
                ],
            )
            if files:
                self._add_paths([Path(f) for f in files])

        def _on_add_dir(self) -> None:
            d = filedialog.askdirectory(title="选择包含模型文件的文件夹")
            if d:
                self._add_paths([Path(d)])

        def _on_remove_selected(self) -> None:
            indices = list(self.file_listbox.curselection())
            for idx in reversed(indices):
                self.file_listbox.delete(idx)
                del self.input_items[idx]
            self.file_count_var.set(f"已选 {len(self.input_items)} 个文件")

        def _on_clear_files(self) -> None:
            self.file_listbox.delete(0, "end")
            self.input_items.clear()
            self.file_count_var.set("已选 0 个文件")

        def _on_pick_output_dir(self) -> None:
            d = filedialog.askdirectory(title="选择转换输出目录")
            if d:
                self.output_dir_var.set(d)
                self.cfg["output_dir"] = d
                save_config(self.cfg)

        def _on_open_output_dir(self) -> None:
            out_str = self.output_dir_var.get().strip()
            target = Path(out_str) if out_str else self.last_output_dir
            if not target or not target.exists():
                target = get_app_dir()
            try:
                os.startfile(str(target))
            except Exception as exc:
                messagebox.showerror("打开失败", str(exc))

        def _on_cancel(self) -> None:
            self.cancel_event.set()
            self._log("[操作] 正在取消当前任务...", "WARN")

        def _current_options(self) -> ConvertOptions:
            preset_key = PRESET_LABELS[self.preset_combo.current()][0]
            fmt_key = FORMAT_LABELS[self.format_combo.current()][0]
            return ConvertOptions(
                output_format=fmt_key,
                preset=preset_key,
                embed_textures=self.var_embed_tex.get(),
                extract_textures=self.var_extract_tex.get(),
                export_material_manifest=self.var_mat_manifest.get(),
                export_animations=self.var_export_anim.get(),
                simplify_anim=0.0 if self.var_zero_simplify.get() else 1.0,
                add_leaf_bones=self.var_leaf_bones.get(),
                preserve_shape_keys=self.var_keep_shapekeys.get(),
                triangulate=self.var_triangulate.get(),
                global_scale=1.0,
                wrap_in_folder=self.var_wrap_folder.get(),
                generate_unity_animator=(preset_key == "unity" and fmt_key == "fbx" and self.var_unity_animator.get()),
            )

        def _on_start_convert(self) -> None:
            if self.busy:
                return
            if not self.blender_info:
                if messagebox.askyesno(
                    "缺少 Blender 环境",
                    "当前未检测到 Blender，是否立即一键下载并安装 Blender 4.5 LTS 便携版？",
                ):
                    self._on_install_blender()
                return
            if not self.input_items:
                messagebox.showwarning("未选择文件", "请先添加至少一个 .glb / .gltf / .obj / .fbx 文件。")
                return

            out_str = self.output_dir_var.get().strip()
            out_dir = Path(out_str).resolve() if out_str else None
            if out_dir:
                self.cfg["output_dir"] = str(out_dir)
                save_config(self.cfg)

            options = self._current_options()
            tasks = list(self.input_items)
            blender_exe = self.blender_info.path

            self.cancel_event.clear()
            self._set_busy(True)
            self.conv_prog_var.set(0.0)
            self._log("=" * 70, "INFO")
            self._log(
                f"[开始] 共 {len(tasks)} 个文件 | 目标预设: {options.preset} | 输出格式: .{options.output_format}",
                "INFO",
            )

            def _worker() -> None:
                ok_count = 0
                fail_count = 0
                total = len(tasks)

                for idx, (src, base_root) in enumerate(tasks, start=1):
                    if self.cancel_event.is_set():
                        break
                    dst = resolve_output_path(
                        src,
                        base_root,
                        out_dir,
                        options.output_format,
                        wrap_in_folder=options.wrap_in_folder,
                    )
                    self.last_output_dir = dst.parent
                    self.root.after(0, lambda i=idx, t=total, name=src.name: self.conv_status_var.set(f"转换中 ({i}/{t}): {name}"))
                    self._log(f"[{idx}/{total}] 转换: {src.name} -> {dst}", "INFO")

                    res = convert_single_file(
                        blender_exe,
                        src,
                        dst,
                        options,
                        cancel_event=self.cancel_event,
                    )
                    if res.ok:
                        ok_count += 1
                        self._log(f"  [成功] {format_result_summary(res)}", "OK")
                        if res.textures_dir:
                            self._log(f"  [贴图] 已提取无损 PNG 至: {res.textures_dir}", "INFO")
                        if res.material_manifest:
                            self._log(f"  [材质] 已生成 PBR 清单: {res.material_manifest}", "INFO")
                        if res.unity_animator_script:
                            self._log(
                                f"  [Unity] 已生成默认 Animator + 预制体脚本（整目录拖入 Unity Assets 即可自动创建）: {res.unity_animator_script}",
                                "OK",
                            )
                        for w in res.warnings:
                            self._log(f"  [提示] {w}", "WARN")
                    else:
                        fail_count += 1
                        self._log(f"  [失败] {res.error}", "ERR")

                    pct = (idx / total) * 100.0
                    self.root.after(0, lambda v=pct: self.conv_prog_var.set(v))

                cancelled = self.cancel_event.is_set()

                def _done():
                    self._set_busy(False)
                    if cancelled:
                        self.conv_status_var.set(f"已取消（已完成 {ok_count}，失败 {fail_count}）")
                        self._log(f"[取消] 批处理中止：成功 {ok_count} / 失败 {fail_count}", "WARN")
                    else:
                        self.conv_status_var.set(f"完成：成功 {ok_count}，失败 {fail_count}")
                        self._log(f"[完成] 全部处理完毕：成功 {ok_count} / 失败 {fail_count} / 总计 {total}", "OK" if fail_count == 0 else "WARN")

                self.root.after(0, _done)

            threading.Thread(target=_worker, daemon=True).start()

    root = tk.Tk()
    ConverterApp(root)
    root.mainloop()
    return 0


def main() -> int:
    argv = sys.argv[1:]
    cli_flags = {
        "--cli",
        "--print-prompt",
        "--update-prompt",
        "--detect-blender",
        "--install-blender",
        "-i",
        "--input",
        "-h",
        "--help",
        "-v",
        "--version",
    }
    if any(arg in cli_flags for arg in argv):
        return run_cli(argv)

    # Support dragging model files/folders directly onto StellarMeshBridge.exe
    dropped_paths = [Path(a) for a in argv if Path(a).exists()]
    return run_gui(dropped_paths)


if __name__ == "__main__":
    sys.exit(main())
