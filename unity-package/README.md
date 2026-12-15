# StellarMeshBridge Unity Plugin (UPM)

High-fidelity **GLB / GLTF / OBJ / FBX → Unity** asset bridge for **Unity 2022.3 LTS & Unity 6 (6000.x)**, supporting **URP, HDRP, and Built-in RP** with zero external package dependencies.

## Install via Unity Package Manager (Git URL)

1. Open **Window → Package Manager** in Unity.
2. Click **`+` → Add package from git URL...**
3. Enter:
   ```text
   https://github.com/StarrDream/StellarMeshBridge.git?path=unity-package
   ```
4. Open **Tools → StellarMeshBridge → Control Panel**.

## Key Advantages Over Runtime glTF Importers

- **Zero per-model script recompilation**: A single resident `AssetPostprocessor` parses `*_materials.json` directly—importing 100 models triggers 0 C# Domain Reloads.
- **Full Render Pipeline Fidelity (URP / HDRP / Built-in)**:
  - Automatic `_MaskMap` packing (`R=Metallic, G=AO, A=Smoothness`) for `HDRP/Lit`
  - Clearcoat (`URP/Complex Lit` & `HDRP/Lit` `_CoatMask`), Transmission/IOR, UV Tiling/Offset, Double-Sided, Linear→sRGB tint calibration, unlimited HDR Emission
  - On-demand pipeline-matched Vertex Color PBR (`COLOR_0` crevice AO) & hue-preserving Transparent Emissive VFX shaders (zero compile conflicts across pipelines)
- **Native FBX + Animator + Prefab Workflow**:
  - Native Y-Up `(0, 0, 0)` orientation, unified multi-node/skeletal/BlendShape `AnimationClip`s, automatic `Loop Time` detection, GUID-preserving Animator & Prefab updates
- **AI / MCP Editor Bridge (`127.0.0.1:28461`)**:
  - Lets AI agents directly convert models into `Assets/`, trigger Unity refresh & material/Prefab rebuild, and render multi-angle Unity preview PNGs for automated visual QA.
