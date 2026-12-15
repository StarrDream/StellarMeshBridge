"""
Zero-dependency Model Context Protocol (MCP) stdio Server for StellarMeshBridge.

Allows AI agents (Antigravity, Claude Code, Cursor, Codex, Windsurf, etc.) to:
  1. Read / hot-update the Three.js production modeling specification prompt.
  2. Detect & install the shared portable Blender 4.5 LTS runtime.
  3. Convert GLB/GLTF/OBJ/FBX models directly into an open Unity project's `Assets/`
     using high-fidelity FBX + repacked PBR textures + `*_materials.json` (zero C# recompile).
  4. Communicate with the Unity Editor plugin's localhost Bridge (`127.0.0.1:28461`)
     to refresh `AssetDatabase`, rebuild URP/HDRP/Built-in materials & Prefabs, and
     render 4-angle Unity studio preview PNGs for automated visual QA.

Run:
    python mcp_server.py

Author: 小梦 (QQ: 2649933509)
"""

from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from blender_env import detect_blender, get_shared_portable_root, install_blender_portable
from converter import ConvertOptions, collect_input_files, convert_single_file, resolve_output_path
from threejs_prompt import load_threejs_prompt, sync_prompt_from_remote

SERVER_NAME = "stellarmeshbridge"
SERVER_VERSION = "1.7.0"
DEFAULT_UNITY_PORT = 28461


def _unity_request(
    endpoint: str,
    port: int = DEFAULT_UNITY_PORT,
    payload: dict[str, Any] | None = None,
    timeout: float = 45.0,
) -> dict[str, Any]:
    url = f"http://127.0.0.1:{int(port)}{endpoint}"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    if payload is None:
        req = urllib.request.Request(url, method="GET")
    else:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=data,
            method="POST",
            headers={"Content-Type": "application/json; charset=utf-8"},
        )
    try:
        with opener.open(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return json.loads(raw) if raw.strip() else {"ok": True}
    except urllib.error.HTTPError as exc:
        body = ""
        try:
            body = exc.read().decode("utf-8", errors="replace")
            parsed = json.loads(body)
            if isinstance(parsed, dict):
                return parsed
        except Exception:
            pass
        return {"ok": False, "error": f"HTTP {exc.code}: {body or exc.reason}"}
    except Exception as exc:
        return {"ok": False, "error": f"无法连接 Unity Editor Bridge ({url}): {exc}"}


def _tool_get_threejs_prompt(args: dict[str, Any]) -> dict[str, Any]:
    if args.get("sync_remote"):
        saved_path, src_name, loaded = sync_prompt_from_remote()
        return {
            "ok": True,
            "synced_from": src_name,
            "source_path": str(saved_path),
            "source": loaded.source_label,
            "prompt": loaded.prompt_text,
        }
    loaded = load_threejs_prompt()
    return {
        "ok": True,
        "source": loaded.source_label,
        "source_path": str(loaded.source_path) if loaded.source_path else None,
        "prompt": loaded.prompt_text,
    }


def _tool_check_environment(args: dict[str, Any]) -> dict[str, Any]:
    port = int(args.get("unity_bridge_port") or DEFAULT_UNITY_PORT)
    blender = detect_blender(args.get("blender_path"))
    unity_health = _unity_request("/health", port=port, payload=None, timeout=2.5)
    return {
        "ok": True,
        "server_version": SERVER_VERSION,
        "repo_dir": str(Path(__file__).resolve().parent),
        "shared_blender_root": str(get_shared_portable_root()),
        "blender": (
            {
                "found": True,
                "version": blender.version,
                "source": blender.source,
                "path": str(blender.path),
            }
            if blender
            else {"found": False}
        ),
        "unity_bridge": unity_health,
    }


def _tool_install_blender(args: dict[str, Any]) -> dict[str, Any]:
    shared = bool(args.get("shared", True))
    local_zip_str = str(args.get("local_zip") or "").strip()
    local_zip = Path(local_zip_str) if local_zip_str else None
    info = install_blender_portable(local_zip_path=local_zip, shared=shared)
    return {
        "ok": True,
        "version": info.version,
        "source": info.source,
        "path": str(info.path),
    }


def _tool_convert_model_to_unity(args: dict[str, Any]) -> dict[str, Any]:
    input_str = str(args.get("input_path") or "").strip()
    if not input_str:
        return {"ok": False, "error": "缺少必填参数 input_path"}

    port = int(args.get("unity_bridge_port") or DEFAULT_UNITY_PORT)
    unity_plugin_mode = bool(args.get("unity_plugin_mode", True))
    refresh_unity = bool(args.get("refresh_unity", True))
    wrap_in_folder = bool(args.get("wrap_in_folder", True))
    output_dir_str = str(args.get("output_dir") or "").strip()

    blender = detect_blender(args.get("blender_path"))
    if not blender:
        return {
            "ok": False,
            "error": "未检测到 Blender，请先调用 install_blender 工具安装全局共享便携版 Blender 4.5 LTS。",
        }

    # If output_dir is omitted and Unity Bridge is alive, auto-target the open Unity project!
    unity_health = _unity_request("/health", port=port, payload=None, timeout=2.0) if (refresh_unity or not output_dir_str) else {"ok": False}
    if not output_dir_str and unity_health.get("ok"):
        proj_root = unity_health.get("project_root", "")
        rel_out = unity_health.get("output_folder", "Assets/Art/StellarMeshBridge")
        if proj_root:
            output_dir_str = str(Path(proj_root) / rel_out)

    items = collect_input_files([Path(input_str)], recursive=True)
    if not items:
        return {"ok": False, "error": f"未找到可转换的 3D 模型文件 (.glb/.gltf/.obj/.fbx): {input_str}"}

    options = ConvertOptions(
        output_format="fbx",
        preset="unity",
        embed_textures=bool(args.get("embed_textures", True)),
        extract_textures=True,
        export_material_manifest=True,
        export_animations=bool(args.get("export_animations", True)),
        simplify_anim=float(args.get("simplify_anim", 0.0)),
        add_leaf_bones=bool(args.get("add_leaf_bones", False)),
        preserve_shape_keys=True,
        triangulate=bool(args.get("triangulate", False)),
        global_scale=float(args.get("global_scale", 1.0)),
        wrap_in_folder=wrap_in_folder,
        generate_unity_animator=not unity_plugin_mode,
        unity_plugin_mode=unity_plugin_mode,
    )

    out_dir = Path(output_dir_str).resolve() if output_dir_str else None
    results: list[dict[str, Any]] = []
    unity_syncs: list[dict[str, Any]] = []
    ok_count = 0

    for src, base_root in items:
        dst = resolve_output_path(src, base_root, out_dir, "fbx", wrap_in_folder=wrap_in_folder)
        res = convert_single_file(blender.path, src, dst, options)
        res_dict = res.to_dict()
        results.append(res_dict)
        if res.ok:
            ok_count += 1
            if refresh_unity and unity_health.get("ok"):
                sync_resp = _unity_request(
                    "/refresh",
                    port=port,
                    payload={"asset_path": str(res.output_path), "force": True},
                    timeout=45.0,
                )
                unity_syncs.append(sync_resp)

    return {
        "ok": ok_count == len(items),
        "ok_count": ok_count,
        "total": len(items),
        "blender": {"version": blender.version, "path": str(blender.path)},
        "results": results,
        "unity_syncs": unity_syncs,
    }


def _tool_unity_refresh_and_sync(args: dict[str, Any]) -> dict[str, Any]:
    port = int(args.get("unity_bridge_port") or DEFAULT_UNITY_PORT)
    return _unity_request(
        "/refresh",
        port=port,
        payload={
            "asset_path": str(args.get("asset_path") or ""),
            "force": bool(args.get("force", True)),
        },
        timeout=45.0,
    )


def _tool_unity_render_preview(args: dict[str, Any]) -> dict[str, Any]:
    asset_path = str(args.get("asset_path") or "").strip()
    if not asset_path:
        return {"ok": False, "error": "缺少必填参数 asset_path（如 Assets/Art/.../Model.prefab）"}
    port = int(args.get("unity_bridge_port") or DEFAULT_UNITY_PORT)
    return _unity_request(
        "/preview",
        port=port,
        payload={
            "asset_path": asset_path,
            "output_png": str(args.get("output_png") or ""),
            "width": int(args.get("width", 1024)),
            "height": int(args.get("height", 1024)),
            "multi_angle": bool(args.get("multi_angle", True)),
            "yaw": float(args.get("yaw", 35.0)),
            "pitch": float(args.get("pitch", 18.0)),
            "clip_name": str(args.get("clip_name") or ""),
            "normalized_time": float(args.get("normalized_time", 0.0)),
        },
        timeout=45.0,
    )


def _tool_unity_resync_all(args: dict[str, Any]) -> dict[str, Any]:
    port = int(args.get("unity_bridge_port") or DEFAULT_UNITY_PORT)
    return _unity_request("/resync", port=port, payload={}, timeout=60.0)


TOOLS_SCHEMA: list[dict[str, Any]] = [
    {
        "name": "get_threejs_prompt",
        "description": "获取最新 Three.js 生产级 3D 资产建模与 GLB 导出规范提示词（支持直接从 GitHub 拉取热更新）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "sync_remote": {
                    "type": "boolean",
                    "description": "是否先从 GitHub/CDN 同步最新 prompts/threejs_modeling_prompt.md",
                    "default": False,
                }
            },
        },
    },
    {
        "name": "check_environment",
        "description": "检测本机 Blender 4.5 LTS 便携环境及当前打开的 Unity Editor Bridge 状态（Unity 版本、项目路径、渲染管线 URP/HDRP/BuiltIn）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "unity_bridge_port": {"type": "integer", "default": DEFAULT_UNITY_PORT},
                "blender_path": {"type": "string", "description": "可选自定义 blender.exe 路径"},
            },
        },
    },
    {
        "name": "install_blender",
        "description": "下载并安装便携版 Blender 4.5 LTS 到全局共享目录（支持 HTTP Range 断点续传与国内镜像源回退）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "shared": {"type": "boolean", "default": True},
                "local_zip": {"type": "string", "description": "可选本地离线 ZIP 包路径"},
            },
        },
    },
    {
        "name": "convert_model_to_unity",
        "description": "将 .glb/.gltf/.obj/.fbx 高保真转换为 Unity 原生 FBX + 无损 PBR 贴图 + materials.json；若 Unity Editor 已打开则自动落盘到工程 Assets 目录并触发 Unity 刷新与材质/Shader/Animator/Prefab 构建。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "input_path": {"type": "string", "description": "输入模型文件或目录的绝对路径"},
                "output_dir": {
                    "type": "string",
                    "description": "输出目录（留空且 Unity Bridge 在线时自动输出到当前 Unity 工程的默认目录）",
                },
                "unity_plugin_mode": {
                    "type": "boolean",
                    "description": "true=配合 Unity UPM 插件零脚本重编译；false=生成独立 Editor/*_AutoAnimator.cs 脚本",
                    "default": True,
                },
                "wrap_in_folder": {"type": "boolean", "default": True},
                "refresh_unity": {"type": "boolean", "default": True},
                "export_animations": {"type": "boolean", "default": True},
                "simplify_anim": {"type": "number", "default": 0.0},
                "global_scale": {"type": "number", "default": 1.0},
                "unity_bridge_port": {"type": "integer", "default": DEFAULT_UNITY_PORT},
            },
            "required": ["input_path"],
        },
    },
    {
        "name": "unity_refresh_and_sync",
        "description": "通知运行中的 Unity Editor 刷新 AssetDatabase，并按当前管线（URP/HDRP/Built-in）同步指定 FBX 的 PBR 材质、Shader、Animator 与 Prefab。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "asset_path": {"type": "string", "description": "Unity 工程内资产路径（如 Assets/Art/.../Model.fbx）或绝对路径"},
                "force": {"type": "boolean", "default": True},
                "unity_bridge_port": {"type": "integer", "default": DEFAULT_UNITY_PORT},
            },
        },
    },
    {
        "name": "unity_render_preview",
        "description": "在运行中的 Unity Editor 内渲染指定 Prefab/FBX 的多视角（4 视角网格图）或指定动画帧 PNG 预览图，供 AI 直接视觉验收穿模与材质效果。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "asset_path": {"type": "string", "description": "Unity 资产路径（如 Assets/Art/.../Model.prefab 或 .fbx）"},
                "output_png": {"type": "string", "description": "可选输出 PNG 绝对路径（留空自动存临时目录）"},
                "width": {"type": "integer", "default": 1024},
                "height": {"type": "integer", "default": 1024},
                "multi_angle": {"type": "boolean", "default": True},
                "yaw": {"type": "number", "default": 35.0},
                "pitch": {"type": "number", "default": 18.0},
                "clip_name": {"type": "string", "description": "可选动画片段名称，用于采样特定动画帧"},
                "normalized_time": {"type": "number", "default": 0.0},
                "unity_bridge_port": {"type": "integer", "default": DEFAULT_UNITY_PORT},
            },
            "required": ["asset_path"],
        },
    },
    {
        "name": "unity_resync_all",
        "description": "按当前 Unity 工程的激活渲染管线（URP / HDRP / Built-in）一键重新同步所有 StellarMeshBridge 管理的模型材质与 Shader。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "unity_bridge_port": {"type": "integer", "default": DEFAULT_UNITY_PORT},
            },
        },
    },
]

TOOL_HANDLERS = {
    "get_threejs_prompt": _tool_get_threejs_prompt,
    "check_environment": _tool_check_environment,
    "install_blender": _tool_install_blender,
    "convert_model_to_unity": _tool_convert_model_to_unity,
    "unity_refresh_and_sync": _tool_unity_refresh_and_sync,
    "unity_render_preview": _tool_unity_render_preview,
    "unity_resync_all": _tool_unity_resync_all,
}


def _send_message(msg: dict[str, Any]) -> None:
    line = json.dumps(msg, ensure_ascii=False)
    sys.stdout.write(line + "\n")
    sys.stdout.flush()


def handle_rpc_request(req: dict[str, Any]) -> dict[str, Any] | None:
    method = req.get("method", "")
    req_id = req.get("id")
    params = req.get("params") or {}

    if method == "initialize":
        proto = params.get("protocolVersion") or "2024-11-05"
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": proto,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            },
        }

    if method.startswith("notifications/"):
        return None

    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS_SCHEMA}}

    if method == "tools/call":
        name = params.get("name", "")
        arguments = params.get("arguments") or {}
        handler = TOOL_HANDLERS.get(name)
        if not handler:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32601, "message": f"Unknown tool: {name}"},
            }
        try:
            res = handler(arguments)
            is_err = isinstance(res, dict) and res.get("ok") is False
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False, indent=2)}],
                    "isError": is_err,
                },
            }
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)}],
                    "isError": True,
                },
            }

    if req_id is None:
        return None
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def main() -> int:
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError as exc:
            _send_message({
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": f"Parse error: {exc}"},
            })
            continue
        resp = handle_rpc_request(req)
        if resp is not None:
            _send_message(resp)
    return 0


if __name__ == "__main__":
    sys.exit(main())
