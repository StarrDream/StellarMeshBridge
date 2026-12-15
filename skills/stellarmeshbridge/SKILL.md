---
name: stellarmeshbridge
description: Convert GLB/GLTF/OBJ/FBX 3D models directly into Unity (URP / HDRP / Built-in RP, Unity 2022.3 LTS & Unity 6) with high-fidelity PBR materials, pipeline shaders, Animator, Prefab, and automated Unity preview rendering via CLI or MCP.
---

# StellarMeshBridge AI Agent Workflow

Use this skill whenever the user wants to generate Three.js 3D models, convert `.glb`/`.gltf`/`.obj`/`.fbx` assets into Unity, or visually inspect imported assets inside Unity Editor.

## Preferred Method 1: MCP Tools (`mcp_server.py`)

When the `stellarmeshbridge` MCP server is connected:
1. Call `check_environment` to verify Blender 4.5 LTS and check whether the Unity Editor Bridge (`http://127.0.0.1:28461`) is live (revealing Unity version, project root, and active pipeline `URP` / `HDRP` / `BuiltIn`).
2. Before authoring Three.js 3D models, call `get_threejs_prompt` (pass `sync_remote: true` if latest GitHub rules are needed) and follow every geometric, material, and animation rule strictly.
3. Call `convert_model_to_unity(input_path=...)`:
   - Automatically converts the `.glb` into Unity-native Y-Up `.fbx` + lossless PNG textures + repacked `_MetallicSmoothness.png` / `_AO.png` + `*_materials.json`.
   - With `unity_plugin_mode: true` (default), skips generating per-model `Editor/*.cs` scripts so Unity triggers **0 C# Domain Reloads**.
   - If Unity Editor is open, automatically writes into the open project's `Assets/` folder and triggers `AssetDatabase.Refresh()` + PBR/Shader/HDRP MaskMap/Animator/Prefab synthesis.
4. Call `unity_render_preview(asset_path="Assets/.../Model.prefab", multi_angle=true)` to render a 4-angle Unity studio preview PNG, then inspect the image to verify zero clipping, clean materials, and accurate lighting/emission.

## Fallback Method 2: Structured JSON CLI

When MCP is not configured, run the CLI directly with `--json`:

```powershell
# 1. Check Blender environment
python C:\GitProject\StellarMeshBridge\app.py --detect-blender --json

# 2. Install shared portable Blender 4.5 LTS (once per machine)
python C:\GitProject\StellarMeshBridge\app.py --install-blender --shared-blender --json

# 3. Convert directly into a Unity project using UPM plugin mode (zero C# recompile)
python C:\GitProject\StellarMeshBridge\app.py --cli --unity-plugin-mode --json -i path\to\model.glb -o D:\UnityProj\Assets\Art\Models

# 4. Trigger open Unity Editor Bridge refresh & 4-angle preview (if Unity plugin is installed)
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:28461/refresh -ContentType "application/json" -Body '{"asset_path":"Assets/Art/Models/model/model.fbx","force":true}'
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:28461/preview -ContentType "application/json" -Body '{"asset_path":"Assets/Art/Models/model/model.prefab","multi_angle":true}'
```
