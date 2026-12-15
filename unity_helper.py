"""
Unity Editor helper script generator for StellarMeshBridge.
Generates a self-contained `#if UNITY_EDITOR` C# script inside `<model_dir>/Editor/`
so that dragging the converted model folder into Unity `Assets/` automatically:
  1. Configures TextureImporters:
     - `NormalMap` for tangent-space normal maps
     - Linear (`sRGBTexture = false`) for repacked `_MetallicSmoothness.png` & `_AO.png`
  2. Builds/updates native Unity PBR Materials (`Materials/*.mat`, supporting URP,
     HDRP, and Built-in Standard automatically) with:
     - Linear->sRGB exact BaseColor tint + BaseMap + UV Tiling & Offset
     - NormalMap + `_BumpScale`
     - Repacked `_MetallicGlossMap` (R=Metallic, A=Smoothness=1-Roughness)
     - `_OcclusionMap` + `_OcclusionStrength`
     - Transparent VFX blending / AlphaClip / Double-Sided (`Cull Off`)
     - Color-space-aware HDR Emission + `_EmissionMap`
  3. Initializes explicit `ModelImporter.clipAnimations` in `OnPreprocessAnimation()`
     with `loopTime = true` for looping clips (Idle/Loop/Walk/Run/Flame/etc.).
  4. Creates & repairs `<model>_Animator.controller` + `<model>.prefab` IN-PLACE
     without deleting assets (preserving `.meta` GUIDs so Scene/Prefab never lose refs).

Author: 小梦 (QQ: 2649933509)
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path


def _escape_cs_string(value: str) -> str:
    return (
        value.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\r", "\\r")
        .replace("\n", "\\n")
    )


def _safe_ascii_stem(stem: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_]+", "_", stem).strip("_")
    if not cleaned:
        cleaned = "Model"
    if cleaned[0].isdigit():
        cleaned = f"M_{cleaned}"
    return cleaned[:40]


def _fmt_f(val: float) -> str:
    return f"{float(val):.4f}f"


def _build_material_specs_cs(materials: list[dict] | None) -> str:
    if not materials:
        return "        // No material specs"

    lines: list[str] = []
    for entry in materials:
        name = str(entry.get("name", "")).strip()
        if not name:
            continue
        pbr = entry.get("pbr") or {}
        tex = entry.get("textures") or {}

        bc = pbr.get("Base Color")
        if isinstance(bc, list) and len(bc) >= 3:
            br, bg, bb = float(bc[0]), float(bc[1]), float(bc[2])
        else:
            br, bg, bb = 1.0, 1.0, 1.0

        alpha = float(pbr.get("Alpha", 1.0))
        metallic = float(pbr.get("Metallic", 0.0))
        roughness = float(pbr.get("Roughness", 0.5))
        occ_strength = float(pbr.get("Occlusion Strength", 1.0))
        normal_scale = float(entry.get("normal_scale", 1.0))

        uv_scale = entry.get("uv_scale") or [1.0, 1.0]
        uv_offset = entry.get("uv_offset") or [0.0, 0.0]
        uv_sx = float(uv_scale[0]) if len(uv_scale) >= 1 else 1.0
        uv_sy = float(uv_scale[1]) if len(uv_scale) >= 2 else 1.0
        uv_ox = float(uv_offset[0]) if len(uv_offset) >= 1 else 0.0
        uv_oy = float(uv_offset[1]) if len(uv_offset) >= 2 else 0.0

        ec = pbr.get("Emission Color")
        if isinstance(ec, list) and len(ec) >= 3:
            er, eg, eb = float(ec[0]), float(ec[1]), float(ec[2])
        else:
            er, eg, eb = 0.0, 0.0, 0.0
        e_str = float(pbr.get("Emission Strength", 0.0))

        is_trans = "true" if entry.get("is_transparent", False) else "false"
        is_clip = "true" if entry.get("is_alpha_clip", False) else "false"
        double_sided = "true" if entry.get("double_sided", False) else "false"
        alpha_cut = float(entry.get("alpha_threshold", 0.5))

        base_tex = (tex.get("Base Color") or [""])[0]
        normal_tex = (tex.get("Normal") or [""])[0]
        emissive_tex = (tex.get("Emission Color") or [""])[0]
        met_smooth_tex = (tex.get("Unity_MetallicSmoothness") or [""])[0]
        occ_tex = (tex.get("Occlusion") or [""])[0]

        lines.append(
            f'        new MaterialSpec("{_escape_cs_string(name)}", '
            f'{_fmt_f(br)}, {_fmt_f(bg)}, {_fmt_f(bb)}, {_fmt_f(alpha)}, '
            f'{_fmt_f(metallic)}, {_fmt_f(roughness)}, {_fmt_f(normal_scale)}, {_fmt_f(occ_strength)}, '
            f'{_fmt_f(uv_sx)}, {_fmt_f(uv_sy)}, {_fmt_f(uv_ox)}, {_fmt_f(uv_oy)}, '
            f'{_fmt_f(er)}, {_fmt_f(eg)}, {_fmt_f(eb)}, {_fmt_f(e_str)}, '
            f'{is_trans}, {is_clip}, {_fmt_f(alpha_cut)}, {double_sided}, '
            f'"{_escape_cs_string(base_tex)}", "{_escape_cs_string(normal_tex)}", '
            f'"{_escape_cs_string(met_smooth_tex)}", "{_escape_cs_string(occ_tex)}", '
            f'"{_escape_cs_string(emissive_tex)}"),'
        )
    return "\n".join(lines) if lines else "        // No material specs"


def generate_unity_auto_animator_script(
    fbx_path: Path,
    actions: list[dict] | None = None,
    materials: list[dict] | None = None,
) -> Path:
    """
    Create `<fbx_dir>/Editor/<safe_stem>_AutoAnimator.cs` alongside `fbx_path`.
    Returns the path to the generated C# script.
    """
    fbx_path = Path(fbx_path)
    model_stem = fbx_path.stem
    fbx_filename = fbx_path.name

    safe_stem = _safe_ascii_stem(model_stem)
    short_hash = hashlib.sha1(f"{fbx_filename}:{model_stem}".encode("utf-8")).hexdigest()[:8]
    class_name = f"StellarMeshBridge_AutoAnimator_{safe_stem}_{short_hash}"
    script_filename = f"{safe_stem}_AutoAnimator.cs"

    editor_dir = fbx_path.parent / "Editor"
    editor_dir.mkdir(parents=True, exist_ok=True)
    script_path = editor_dir / script_filename

    clip_names = [str(a.get("name", "")).strip() for a in (actions or []) if a.get("name")]
    clip_comment = ", ".join(clip_names) if clip_names else "(static model / auto-discovered)"
    menu_label = model_stem.replace("/", "_").replace("\\", "_")
    material_specs_cs = _build_material_specs_cs(materials)

    cs_code = f'''// Auto-generated by StellarMeshBridge (Author: 小梦 | QQ: 2649933509)
// Expected animation clips: {clip_comment}
// Usage: Drag this entire model folder into Unity Assets/.
//        1. Auto-configures NormalMap & Linear data maps (_MetallicSmoothness, _AO).
//        2. Auto-restores full Unity PBR / UV Tiling / Transparent VFX / Emissive / Double-Sided materials (URP/HDRP/Standard).
//        3. Auto-configures Loop Time on Idle/Loop/Flame/Walk/Run clips (editable in FBX Animation tab).
//        4. Auto-creates & repairs `{model_stem}_Animator.controller` + `{model_stem}.prefab` without breaking GUIDs.
#if UNITY_EDITOR
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEditor;
using UnityEditor.Animations;
using UnityEngine;
using UnityEngine.Rendering;

public class {class_name} : AssetPostprocessor
{{
    private const string TargetFbxFileName = "{_escape_cs_string(fbx_filename)}";
    private const string ScriptFileName = "{_escape_cs_string(script_filename)}";

    private sealed class MaterialSpec
    {{
        public readonly string Name;
        public readonly float R, G, B, Alpha;
        public readonly float Metallic, Roughness, NormalScale, OcclusionStrength;
        public readonly float UvScaleX, UvScaleY, UvOffsetX, UvOffsetY;
        public readonly float EmR, EmG, EmB, EmStrength;
        public readonly bool IsTransparent, IsAlphaClip, DoubleSided;
        public readonly float AlphaCutoff;
        public readonly string BaseTex, NormalTex, MetallicSmoothTex, OcclusionTex, EmissiveTex;

        public MaterialSpec(
            string name,
            float r, float g, float b, float alpha,
            float metallic, float roughness, float normalScale, float occlusionStrength,
            float uvScaleX, float uvScaleY, float uvOffsetX, float uvOffsetY,
            float emR, float emG, float emB, float emStrength,
            bool isTransparent, bool isAlphaClip, float alphaCutoff, bool doubleSided,
            string baseTex, string normalTex, string metallicSmoothTex, string occlusionTex, string emissiveTex)
        {{
            Name = name;
            R = r; G = g; B = b; Alpha = alpha;
            Metallic = metallic; Roughness = roughness;
            NormalScale = normalScale; OcclusionStrength = occlusionStrength;
            UvScaleX = uvScaleX; UvScaleY = uvScaleY;
            UvOffsetX = uvOffsetX; UvOffsetY = uvOffsetY;
            EmR = emR; EmG = emG; EmB = emB; EmStrength = emStrength;
            IsTransparent = isTransparent;
            IsAlphaClip = isAlphaClip;
            AlphaCutoff = alphaCutoff;
            DoubleSided = doubleSided;
            BaseTex = baseTex;
            NormalTex = normalTex;
            MetallicSmoothTex = metallicSmoothTex;
            OcclusionTex = occlusionTex;
            EmissiveTex = emissiveTex;
        }}
    }}

    private static readonly MaterialSpec[] MaterialSpecs = new MaterialSpec[]
    {{
{material_specs_cs}
    }};

    private static readonly string[] AutoLoopKeywords = new[]
    {{
        "idle", "loop", "walk", "run", "flame", "fire", "burn",
        "float", "spin", "hover", "breathe", "glow", "pulse",
        "ambient", "cycle", "rotate", "fly", "swim", "stand", "wait"
    }};

    private static bool ShouldAutoLoop(string clipName)
    {{
        if (string.IsNullOrEmpty(clipName))
            return false;
        string lower = clipName.ToLowerInvariant();
        foreach (string kw in AutoLoopKeywords)
        {{
            if (lower.Contains(kw))
                return true;
        }}
        return false;
    }}

    private static bool IsVfxLikeMaterial(MaterialSpec spec)
    {{
        if (spec == null || !spec.IsTransparent)
            return false;
        bool hasEm = spec.EmStrength >= 0.5f &&
            (spec.EmR > 0.001f || spec.EmG > 0.001f || spec.EmB > 0.001f || !string.IsNullOrEmpty(spec.EmissiveTex));
        return hasEm;
    }}

    private static bool MatchesTexRole(string fileName, out bool isNormal, out bool isLinearData, out bool isAlphaColor)
    {{
        isNormal = false;
        isLinearData = false;
        isAlphaColor = false;
        if (string.IsNullOrEmpty(fileName))
            return false;
        foreach (MaterialSpec spec in MaterialSpecs)
        {{
            if (!string.IsNullOrEmpty(spec.NormalTex) &&
                string.Equals(spec.NormalTex, fileName, StringComparison.OrdinalIgnoreCase))
            {{
                isNormal = true;
                return true;
            }}
            if ((!string.IsNullOrEmpty(spec.MetallicSmoothTex) &&
                 string.Equals(spec.MetallicSmoothTex, fileName, StringComparison.OrdinalIgnoreCase)) ||
                (!string.IsNullOrEmpty(spec.OcclusionTex) &&
                 string.Equals(spec.OcclusionTex, fileName, StringComparison.OrdinalIgnoreCase)))
            {{
                isLinearData = true;
                return true;
            }}
            if ((spec.IsTransparent || spec.IsAlphaClip) &&
                !string.IsNullOrEmpty(spec.BaseTex) &&
                string.Equals(spec.BaseTex, fileName, StringComparison.OrdinalIgnoreCase))
            {{
                isAlphaColor = true;
            }}
        }}
        return isAlphaColor;
    }}

    // Automatically configure NormalMap, Linear data maps, and alphaIsTransparency for extracted textures
    private void OnPreprocessTexture()
    {{
        if (MaterialSpecs.Length == 0 || string.IsNullOrEmpty(assetPath))
            return;

        string fileName = Path.GetFileName(assetPath);
        bool isNormal, isLinearData, isAlphaColor;
        if (!MatchesTexRole(fileName, out isNormal, out isLinearData, out isAlphaColor))
            return;

        string texDir = Path.GetDirectoryName(assetPath);
        string parentDir = string.IsNullOrEmpty(texDir) ? null : Path.GetDirectoryName(texDir);
        if (string.IsNullOrEmpty(parentDir))
            return;

        if (!File.Exists(Path.Combine(parentDir, "Editor", ScriptFileName)))
            return;

        TextureImporter texImporter = assetImporter as TextureImporter;
        if (texImporter == null)
            return;

        if (isNormal && texImporter.textureType != TextureImporterType.NormalMap)
        {{
            texImporter.textureType = TextureImporterType.NormalMap;
        }}
        else if (isLinearData && texImporter.sRGBTexture)
        {{
            texImporter.sRGBTexture = false;
            texImporter.alphaSource = TextureImporterAlphaSource.FromInput;
        }}
        else if (isAlphaColor && !texImporter.alphaIsTransparency)
        {{
            texImporter.alphaSource = TextureImporterAlphaSource.FromInput;
            texImporter.alphaIsTransparency = true;
        }}
    }}

    // Runs BEFORE Unity generates sub-asset clip fileIDs.
    private void OnPreprocessAnimation()
    {{
        if (!IsMatchingFbx(assetPath))
            return;

        ModelImporter importer = assetImporter as ModelImporter;
        if (importer == null)
            return;

        if (importer.clipAnimations != null && importer.clipAnimations.Length > 0)
            return;

        ModelImporterClipAnimation[] defaults = importer.defaultClipAnimations;
        if (defaults == null || defaults.Length == 0)
            return;

        for (int i = 0; i < defaults.Length; i++)
        {{
            if (ShouldAutoLoop(defaults[i].name))
            {{
                defaults[i].loopTime = true;
            }}
        }}

        importer.clipAnimations = defaults;
    }}

    [InitializeOnLoadMethod]
    private static void EnsureInitializedAfterCompile()
    {{
        EditorApplication.delayCall += () =>
        {{
            string fbxPath = FindMatchingFbxAssetPath();
            if (string.IsNullOrEmpty(fbxPath))
                return;

            ModelImporter importer = AssetImporter.GetAtPath(fbxPath) as ModelImporter;
            if (importer != null &&
                importer.defaultClipAnimations != null &&
                importer.defaultClipAnimations.Length > 0 &&
                (importer.clipAnimations == null || importer.clipAnimations.Length == 0))
            {{
                AssetDatabase.ImportAsset(fbxPath, ImportAssetOptions.ForceUpdate);
                return;
            }}

            SyncAll(fbxPath, rebuildStatesInPlace: false, forceUpdateMaterials: false);
        }};
    }}

    private static void OnPostprocessAllAssets(
        string[] importedAssets,
        string[] deletedAssets,
        string[] movedAssets,
        string[] movedFromAssetPaths)
    {{
        foreach (string path in importedAssets)
        {{
            if (!IsMatchingFbx(path))
                continue;

            string capturedPath = path;
            EditorApplication.delayCall += () => SyncAll(capturedPath, rebuildStatesInPlace: false, forceUpdateMaterials: false);
        }}
    }}

    [MenuItem("Tools/StellarMeshBridge/重建材质与默认 Animator/{_escape_cs_string(menu_label)}")]
    public static void RebuildFromMenu()
    {{
        string path = FindMatchingFbxAssetPath();
        if (string.IsNullOrEmpty(path))
        {{
            Debug.LogWarning("[StellarMeshBridge] 未在当前工程中找到匹配的模型文件: " + TargetFbxFileName);
            return;
        }}
        SyncAll(path, rebuildStatesInPlace: true, forceUpdateMaterials: true);
    }}

    private static string FindMatchingFbxAssetPath()
    {{
        string[] guids = AssetDatabase.FindAssets("t:Model");
        foreach (string guid in guids)
        {{
            string path = AssetDatabase.GUIDToAssetPath(guid);
            if (IsMatchingFbx(path))
                return path;
        }}
        return null;
    }}

    private static bool IsMatchingFbx(string assetPath)
    {{
        if (string.IsNullOrEmpty(assetPath))
            return false;
        if (!string.Equals(Path.GetFileName(assetPath), TargetFbxFileName, StringComparison.OrdinalIgnoreCase))
            return false;

        string dir = Path.GetDirectoryName(assetPath);
        if (string.IsNullOrEmpty(dir))
            return false;

        string expectedEditorScript = Path.Combine(dir, "Editor", ScriptFileName);
        return File.Exists(expectedEditorScript);
    }}

    private static void SyncAll(string fbxAssetPath, bool rebuildStatesInPlace, bool forceUpdateMaterials)
    {{
        if (string.IsNullOrEmpty(fbxAssetPath) || !File.Exists(fbxAssetPath))
            return;

        bool reimportedForMaterials = SyncMaterials(fbxAssetPath, forceUpdateMaterials);
        if (reimportedForMaterials)
            return;

        SyncAnimatorAndPrefab(fbxAssetPath, rebuildStatesInPlace);
    }}

    private static Shader DetectLitShader(out bool isUrp, out bool isHdrp)
    {{
        isUrp = false;
        isHdrp = false;
        RenderPipelineAsset rp = GraphicsSettings.currentRenderPipeline;
        if (rp != null)
        {{
            string rpName = rp.GetType().Name;
            if (rpName.IndexOf("Universal", StringComparison.OrdinalIgnoreCase) >= 0)
            {{
                Shader s = Shader.Find("Universal Render Pipeline/Lit");
                if (s != null) {{ isUrp = true; return s; }}
            }}
            if (rpName.IndexOf("HD", StringComparison.OrdinalIgnoreCase) >= 0)
            {{
                Shader s = Shader.Find("HDRP/Lit");
                if (s != null) {{ isHdrp = true; return s; }}
            }}
        }}
        return Shader.Find("Standard");
    }}

    private static Texture2D LoadModelTexture(string fbxDir, string stem, string texFileName, bool isNormal, bool isLinearData, bool isAlphaColor = false)
    {{
        if (string.IsNullOrEmpty(texFileName))
            return null;

        string[] candidates = new[]
        {{
            fbxDir + "/" + stem + "_textures/" + texFileName,
            fbxDir + "/" + stem + ".fbm/" + texFileName,
            fbxDir + "/" + texFileName
        }};

        foreach (string p in candidates)
        {{
            if (!File.Exists(p))
                continue;
            TextureImporter ti = AssetImporter.GetAtPath(p) as TextureImporter;
            if (ti != null)
            {{
                bool changed = false;
                if (isNormal && ti.textureType != TextureImporterType.NormalMap)
                {{
                    ti.textureType = TextureImporterType.NormalMap;
                    changed = true;
                }}
                else if (isLinearData && ti.sRGBTexture)
                {{
                    ti.sRGBTexture = false;
                    ti.alphaSource = TextureImporterAlphaSource.FromInput;
                    changed = true;
                }}
                else if (isAlphaColor && !ti.alphaIsTransparency)
                {{
                    ti.alphaSource = TextureImporterAlphaSource.FromInput;
                    ti.alphaIsTransparency = true;
                    changed = true;
                }}
                if (changed)
                    ti.SaveAndReimport();
            }}
            Texture2D t = AssetDatabase.LoadAssetAtPath<Texture2D>(p);
            if (t != null)
                return t;
        }}
        return null;
    }}

    private static string SanitizeFilePart(string name)
    {{
        char[] invalid = Path.GetInvalidFileNameChars();
        string cleaned = name;
        foreach (char c in invalid)
            cleaned = cleaned.Replace(c, '_');
        return string.IsNullOrWhiteSpace(cleaned) ? "Material" : cleaned.Trim();
    }}

    private static Color LinearToSrgbColor(float r, float g, float b, float a)
    {{
        return new Color(
            Mathf.LinearToGammaSpace(Mathf.Clamp01(r)),
            Mathf.LinearToGammaSpace(Mathf.Clamp01(g)),
            Mathf.LinearToGammaSpace(Mathf.Clamp01(b)),
            Mathf.Clamp01(a));
    }}

    private static bool SyncMaterials(string fbxAssetPath, bool forceUpdateMaterials)
    {{
        if (MaterialSpecs.Length == 0)
            return false;

        ModelImporter importer = AssetImporter.GetAtPath(fbxAssetPath) as ModelImporter;
        if (importer == null)
            return false;

        string fbxDir = Path.GetDirectoryName(fbxAssetPath).Replace("\\\\", "/");
        string stem = Path.GetFileNameWithoutExtension(fbxAssetPath);
        string texFolder = fbxDir + "/" + stem + "_textures";
        string matsFolder = fbxDir + "/Materials";

        bool needsAnyTex = MaterialSpecs.Any(s =>
            !string.IsNullOrEmpty(s.BaseTex) || !string.IsNullOrEmpty(s.NormalTex) ||
            !string.IsNullOrEmpty(s.MetallicSmoothTex) || !string.IsNullOrEmpty(s.OcclusionTex) ||
            !string.IsNullOrEmpty(s.EmissiveTex));
        if (needsAnyTex && !Directory.Exists(texFolder))
        {{
            Directory.CreateDirectory(texFolder);
            try
            {{
                importer.ExtractTextures(texFolder);
                AssetDatabase.Refresh();
            }}
            catch (Exception) {{ }}
        }}

        bool isUrp, isHdrp;
        Shader litShader = DetectLitShader(out isUrp, out isHdrp);
        if (litShader == null)
            return false;

        if (!Directory.Exists(matsFolder))
            Directory.CreateDirectory(matsFolder);

        bool needReimport = false;
        if (importer.materialImportMode == ModelImporterMaterialImportMode.None)
        {{
            importer.materialImportMode = ModelImporterMaterialImportMode.ImportStandard;
            needReimport = true;
        }}

        Dictionary<AssetImporter.SourceAssetIdentifier, UnityEngine.Object> existingRemaps = importer.GetExternalObjectMap();
        int createdOrUpdated = 0;

        foreach (MaterialSpec spec in MaterialSpecs)
        {{
            string matPath = matsFolder + "/" + SanitizeFilePart(spec.Name) + ".mat";
            Material mat = AssetDatabase.LoadAssetAtPath<Material>(matPath);
            bool isNew = (mat == null);

            if (isNew)
            {{
                mat = new Material(litShader);
                AssetDatabase.CreateAsset(mat, matPath);
            }}

            if (isNew || forceUpdateMaterials)
            {{
                if (mat.shader != litShader)
                    mat.shader = litShader;

                Texture2D baseTex = LoadModelTexture(fbxDir, stem, spec.BaseTex, false, false, spec.IsTransparent || spec.IsAlphaClip);
                Texture2D normalTex = LoadModelTexture(fbxDir, stem, spec.NormalTex, true, false);
                Texture2D metSmoothTex = LoadModelTexture(fbxDir, stem, spec.MetallicSmoothTex, false, true);
                Texture2D occTex = LoadModelTexture(fbxDir, stem, spec.OcclusionTex, false, true);
                Texture2D emissiveTex = LoadModelTexture(fbxDir, stem, spec.EmissiveTex, false, false);

                // Blender Principled BSDF Base Color is linear; Unity _BaseColor/_Color expects sRGB
                Color baseCol = LinearToSrgbColor(spec.R, spec.G, spec.B, spec.Alpha);
                float smoothness = Mathf.Clamp01(1.0f - spec.Roughness);
                Vector2 uvScale = new Vector2(spec.UvScaleX, spec.UvScaleY);
                Vector2 uvOffset = new Vector2(spec.UvOffsetX, spec.UvOffsetY);

                if (isUrp || isHdrp)
                {{
                    if (mat.HasProperty("_BaseMap"))
                    {{
                        mat.SetTexture("_BaseMap", baseTex);
                        mat.SetTextureScale("_BaseMap", uvScale);
                        mat.SetTextureOffset("_BaseMap", uvOffset);
                    }}
                    if (mat.HasProperty("_BaseColor")) mat.SetColor("_BaseColor", baseCol);
                    if (metSmoothTex != null && mat.HasProperty("_MetallicGlossMap"))
                    {{
                        mat.SetTexture("_MetallicGlossMap", metSmoothTex);
                        if (mat.HasProperty("_Metallic")) mat.SetFloat("_Metallic", 1.0f);
                        if (mat.HasProperty("_Smoothness")) mat.SetFloat("_Smoothness", 1.0f);
                        if (mat.HasProperty("_SmoothnessTextureChannel")) mat.SetFloat("_SmoothnessTextureChannel", 0f);
                        mat.EnableKeyword("_METALLICSPECGLOSSMAP");
                    }}
                    else
                    {{
                        if (mat.HasProperty("_Metallic")) mat.SetFloat("_Metallic", spec.Metallic);
                        if (mat.HasProperty("_Smoothness")) mat.SetFloat("_Smoothness", smoothness);
                        mat.DisableKeyword("_METALLICSPECGLOSSMAP");
                    }}
                }}
                else
                {{
                    if (mat.HasProperty("_MainTex"))
                    {{
                        mat.SetTexture("_MainTex", baseTex);
                        mat.SetTextureScale("_MainTex", uvScale);
                        mat.SetTextureOffset("_MainTex", uvOffset);
                    }}
                    if (mat.HasProperty("_Color")) mat.SetColor("_Color", baseCol);
                    if (metSmoothTex != null && mat.HasProperty("_MetallicGlossMap"))
                    {{
                        mat.SetTexture("_MetallicGlossMap", metSmoothTex);
                        if (mat.HasProperty("_Metallic")) mat.SetFloat("_Metallic", 1.0f);
                        if (mat.HasProperty("_GlossMapScale")) mat.SetFloat("_GlossMapScale", 1.0f);
                        if (mat.HasProperty("_SmoothnessTextureChannel")) mat.SetFloat("_SmoothnessTextureChannel", 0f);
                        mat.EnableKeyword("_METALLICGLOSSMAP");
                    }}
                    else
                    {{
                        if (mat.HasProperty("_Metallic")) mat.SetFloat("_Metallic", spec.Metallic);
                        if (mat.HasProperty("_Glossiness")) mat.SetFloat("_Glossiness", smoothness);
                        mat.DisableKeyword("_METALLICGLOSSMAP");
                    }}
                }}

                if (normalTex != null && mat.HasProperty("_BumpMap"))
                {{
                    mat.SetTexture("_BumpMap", normalTex);
                    if (mat.HasProperty("_BumpScale")) mat.SetFloat("_BumpScale", spec.NormalScale);
                    mat.EnableKeyword("_NORMALMAP");
                }}

                if (occTex != null && mat.HasProperty("_OcclusionMap"))
                {{
                    mat.SetTexture("_OcclusionMap", occTex);
                    if (mat.HasProperty("_OcclusionStrength")) mat.SetFloat("_OcclusionStrength", spec.OcclusionStrength);
                }}

                // Transparent / AlphaClip / Opaque surface setup
                bool isVfxLike = IsVfxLikeMaterial(spec);
                if (spec.IsTransparent)
                {{
                    if (isUrp)
                    {{
                        if (mat.HasProperty("_Surface")) mat.SetFloat("_Surface", 1f);
                        if (mat.HasProperty("_Blend")) mat.SetFloat("_Blend", 0f);
                        if (mat.HasProperty("_AlphaClip")) mat.SetFloat("_AlphaClip", 0f);
                        // CRITICAL for URP 14+: disable PreserveSpecular so URP does NOT force
                        // _ALPHAPREMULTIPLY_ON + _SrcBlend=One (which causes HDR emission to blow out alpha edges!)
                        if (mat.HasProperty("_BlendModePreserveSpecular")) mat.SetFloat("_BlendModePreserveSpecular", 0f);
                        if (mat.HasProperty("_SrcBlend")) mat.SetInt("_SrcBlend", (int)BlendMode.SrcAlpha);
                        if (mat.HasProperty("_DstBlend")) mat.SetInt("_DstBlend", (int)BlendMode.OneMinusSrcAlpha);
                        if (mat.HasProperty("_SrcBlendAlpha")) mat.SetInt("_SrcBlendAlpha", (int)BlendMode.One);
                        if (mat.HasProperty("_DstBlendAlpha")) mat.SetInt("_DstBlendAlpha", (int)BlendMode.OneMinusSrcAlpha);
                        if (mat.HasProperty("_ZWrite")) mat.SetInt("_ZWrite", 0);
                        mat.EnableKeyword("_SURFACE_TYPE_TRANSPARENT");
                        mat.DisableKeyword("_ALPHATEST_ON");
                        mat.DisableKeyword("_ALPHAPREMULTIPLY_ON");
                        mat.DisableKeyword("_ALPHAMODULATE_ON");
                        if (isVfxLike)
                        {{
                            if (mat.HasProperty("_SpecularHighlights")) mat.SetFloat("_SpecularHighlights", 0f);
                            if (mat.HasProperty("_EnvironmentReflections")) mat.SetFloat("_EnvironmentReflections", 0f);
                            if (mat.HasProperty("_ReceiveShadows")) mat.SetFloat("_ReceiveShadows", 0f);
                            mat.EnableKeyword("_SPECULARHIGHLIGHTS_OFF");
                            mat.EnableKeyword("_ENVIRONMENTREFLECTIONS_OFF");
                            mat.EnableKeyword("_RECEIVE_SHADOWS_OFF");
                        }}
                    }}
                    else if (!isHdrp)
                    {{
                        // Built-in Standard: Mode 2 = Fade (SrcAlpha / OneMinusSrcAlpha), avoiding Mode 3 Premultiply emission blowout
                        if (mat.HasProperty("_Mode")) mat.SetFloat("_Mode", 2f);
                        if (mat.HasProperty("_SrcBlend")) mat.SetInt("_SrcBlend", (int)BlendMode.SrcAlpha);
                        if (mat.HasProperty("_DstBlend")) mat.SetInt("_DstBlend", (int)BlendMode.OneMinusSrcAlpha);
                        if (mat.HasProperty("_ZWrite")) mat.SetInt("_ZWrite", 0);
                        mat.DisableKeyword("_ALPHATEST_ON");
                        mat.EnableKeyword("_ALPHABLEND_ON");
                        mat.DisableKeyword("_ALPHAPREMULTIPLY_ON");
                        if (isVfxLike)
                        {{
                            if (mat.HasProperty("_SpecularHighlights")) mat.SetFloat("_SpecularHighlights", 0f);
                            if (mat.HasProperty("_GlossyReflections")) mat.SetFloat("_GlossyReflections", 0f);
                            mat.EnableKeyword("_SPECULARHIGHLIGHTS_OFF");
                            mat.EnableKeyword("_GLOSSYREFLECTIONS_OFF");
                        }}
                    }}
                    mat.SetOverrideTag("RenderType", "Transparent");
                    mat.renderQueue = (int)RenderQueue.Transparent;
                }}
                else if (spec.IsAlphaClip)
                {{
                    if (isUrp)
                    {{
                        if (mat.HasProperty("_Surface")) mat.SetFloat("_Surface", 0f);
                        if (mat.HasProperty("_AlphaClip")) mat.SetFloat("_AlphaClip", 1f);
                        if (mat.HasProperty("_Cutoff")) mat.SetFloat("_Cutoff", spec.AlphaCutoff);
                        mat.EnableKeyword("_ALPHATEST_ON");
                        mat.DisableKeyword("_SURFACE_TYPE_TRANSPARENT");
                        mat.DisableKeyword("_ALPHAPREMULTIPLY_ON");
                    }}
                    else if (!isHdrp)
                    {{
                        if (mat.HasProperty("_Mode")) mat.SetFloat("_Mode", 1f);
                        if (mat.HasProperty("_Cutoff")) mat.SetFloat("_Cutoff", spec.AlphaCutoff);
                        mat.EnableKeyword("_ALPHATEST_ON");
                        mat.DisableKeyword("_ALPHABLEND_ON");
                        mat.DisableKeyword("_ALPHAPREMULTIPLY_ON");
                    }}
                    mat.SetOverrideTag("RenderType", "TransparentCutout");
                    mat.renderQueue = (int)RenderQueue.AlphaTest;
                }}

                if (spec.DoubleSided && mat.HasProperty("_Cull"))
                {{
                    mat.SetInt("_Cull", (int)CullMode.Off);
                }}

                bool hasEmission = spec.EmStrength > 0.001f &&
                    (spec.EmR > 0.001f || spec.EmG > 0.001f || spec.EmB > 0.001f || emissiveTex != null);
                if (hasEmission && mat.HasProperty("_EmissionColor"))
                {{
                    mat.EnableKeyword("_EMISSION");
                    mat.globalIlluminationFlags = MaterialGlobalIlluminationFlags.RealtimeEmissive;
                    if (emissiveTex != null && mat.HasProperty("_EmissionMap"))
                        mat.SetTexture("_EmissionMap", emissiveTex);

                    Color emBase = (QualitySettings.activeColorSpace == ColorSpace.Linear)
                        ? new Color(spec.EmR, spec.EmG, spec.EmB, 1f)
                        : LinearToSrgbColor(spec.EmR, spec.EmG, spec.EmB, 1f);
                    Color emCol = new Color(
                        emBase.r * spec.EmStrength,
                        emBase.g * spec.EmStrength,
                        emBase.b * spec.EmStrength,
                        1f);
                    mat.SetColor("_EmissionColor", emCol);
                }}

                EditorUtility.SetDirty(mat);
                createdOrUpdated++;
            }}

            var id = new AssetImporter.SourceAssetIdentifier(typeof(Material), spec.Name);
            UnityEngine.Object currentMapped;
            if (!existingRemaps.TryGetValue(id, out currentMapped) || currentMapped != mat)
            {{
                importer.AddRemap(id, mat);
                needReimport = true;
            }}
        }}

        if (createdOrUpdated > 0)
            AssetDatabase.SaveAssets();

        if (needReimport)
        {{
            importer.SaveAndReimport();
            Debug.Log("[StellarMeshBridge] 已自动还原 " + MaterialSpecs.Length + " 个原生 Unity PBR/通道/透明特效材质并重映射到 FBX: " + fbxAssetPath);
            return true;
        }}
        return false;
    }}

    private static bool ApplyVfxRendererSettings(GameObject root)
    {{
        if (root == null || MaterialSpecs.Length == 0)
            return false;

        HashSet<string> vfxMatNames = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (MaterialSpec spec in MaterialSpecs)
        {{
            if (IsVfxLikeMaterial(spec))
            {{
                vfxMatNames.Add(spec.Name);
                vfxMatNames.Add(SanitizeFilePart(spec.Name));
            }}
        }}
        if (vfxMatNames.Count == 0)
            return false;

        bool changed = false;
        Renderer[] renderers = root.GetComponentsInChildren<Renderer>(true);
        foreach (Renderer r in renderers)
        {{
            if (r == null)
                continue;
            Material[] mats = r.sharedMaterials;
            if (mats == null || mats.Length == 0)
                continue;

            bool hasAnyMat = false;
            bool allVfx = true;
            foreach (Material m in mats)
            {{
                if (m == null)
                    continue;
                hasAnyMat = true;
                if (!vfxMatNames.Contains(m.name))
                {{
                    allVfx = false;
                    break;
                }}
            }}

            if (hasAnyMat && allVfx)
            {{
                if (r.shadowCastingMode != ShadowCastingMode.Off)
                {{
                    r.shadowCastingMode = ShadowCastingMode.Off;
                    changed = true;
                }}
                if (r.receiveShadows)
                {{
                    r.receiveShadows = false;
                    changed = true;
                }}
            }}
        }}
        return changed;
    }}

    private static void SyncAnimatorAndPrefab(string fbxAssetPath, bool rebuildStatesInPlace)
    {{
        UnityEngine.Object[] subAssets = AssetDatabase.LoadAllAssetsAtPath(fbxAssetPath);
        List<AnimationClip> clips = subAssets
            .OfType<AnimationClip>()
            .Where(c => c != null && !c.name.StartsWith("__preview__", StringComparison.OrdinalIgnoreCase))
            .OrderBy(c => c.name, StringComparer.OrdinalIgnoreCase)
            .ToList();

        if (clips.Count == 0)
            return;

        Dictionary<string, AnimationClip> clipByName = new Dictionary<string, AnimationClip>(StringComparer.OrdinalIgnoreCase);
        foreach (AnimationClip c in clips)
        {{
            if (!clipByName.ContainsKey(c.name))
                clipByName[c.name] = c;
        }}

        string dir = Path.GetDirectoryName(fbxAssetPath).Replace("\\\\", "/");
        string stem = Path.GetFileNameWithoutExtension(fbxAssetPath);
        string controllerPath = dir + "/" + stem + "_Animator.controller";
        string prefabPath = dir + "/" + stem + ".prefab";

        // NEVER delete existing controller asset — preserve its .meta GUID so Scene & Prefab never lose references!
        AnimatorController controller = AssetDatabase.LoadAssetAtPath<AnimatorController>(controllerPath);
        bool isNewController = (controller == null);
        if (isNewController)
        {{
            controller = AnimatorController.CreateAnimatorControllerAtPath(controllerPath);
        }}

        AnimatorStateMachine sm = controller.layers[0].stateMachine;
        bool modified = isNewController;

        if (rebuildStatesInPlace && !isNewController)
        {{
            foreach (AnimatorStateTransition t in sm.anyStateTransitions.ToArray())
                sm.RemoveAnyStateTransition(t);
            foreach (ChildAnimatorState cs in sm.states.ToArray())
                sm.RemoveState(cs.state);
            for (int p = controller.parameters.Length - 1; p >= 0; p--)
                controller.RemoveParameter(p);
            modified = true;
        }}

        HashSet<string> existingStateNames = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        AnimationClip defaultClip = clips.FirstOrDefault(
            c => c.name.IndexOf("idle", StringComparison.OrdinalIgnoreCase) >= 0) ?? clips[0];
        AnimatorState preferredDefaultState = null;

        foreach (ChildAnimatorState cs in sm.states)
        {{
            if (cs.state == null)
                continue;
            existingStateNames.Add(cs.state.name);
            AnimationClip matchedClip;
            if (clipByName.TryGetValue(cs.state.name, out matchedClip))
            {{
                if (cs.state.motion != matchedClip)
                {{
                    cs.state.motion = matchedClip;
                    modified = true;
                }}
                if (matchedClip == defaultClip)
                    preferredDefaultState = cs.state;
            }}
        }}

        HashSet<string> existingParams = new HashSet<string>(
            controller.parameters.Select(p => p.name),
            StringComparer.Ordinal);

        int stateIndex = sm.states.Length;
        foreach (AnimationClip clip in clips)
        {{
            if (existingStateNames.Contains(clip.name))
                continue;

            Vector3 pos = new Vector3(300f, stateIndex * 70f, 0f);
            stateIndex++;
            AnimatorState state = sm.AddState(clip.name, pos);
            state.motion = clip;
            existingStateNames.Add(clip.name);
            modified = true;

            if (clip == defaultClip)
                preferredDefaultState = state;

            string triggerName = clip.name;
            if (!existingParams.Contains(triggerName))
            {{
                controller.AddParameter(triggerName, AnimatorControllerParameterType.Trigger);
                existingParams.Add(triggerName);
            }}

            AnimatorStateTransition trans = sm.AddAnyStateTransition(state);
            trans.hasExitTime = false;
            trans.duration = 0.15f;
            trans.canTransitionToSelf = true;
            trans.AddCondition(AnimatorConditionMode.If, 0f, triggerName);
        }}

        if ((isNewController || rebuildStatesInPlace || sm.defaultState == null) && preferredDefaultState != null)
        {{
            sm.defaultState = preferredDefaultState;
            modified = true;
        }}

        if (modified)
        {{
            EditorUtility.SetDirty(controller);
        }}

        GameObject fbxAsset = AssetDatabase.LoadAssetAtPath<GameObject>(fbxAssetPath);
        if (fbxAsset != null)
        {{
            GameObject existingPrefab = AssetDatabase.LoadAssetAtPath<GameObject>(prefabPath);
            if (existingPrefab == null)
            {{
                GameObject instance = (GameObject)PrefabUtility.InstantiatePrefab(fbxAsset);
                try
                {{
                    Animator animator = instance.GetComponent<Animator>();
                    if (animator == null)
                        animator = instance.AddComponent<Animator>();
                    animator.runtimeAnimatorController = controller;
                    ApplyVfxRendererSettings(instance);
                    PrefabUtility.SaveAsPrefabAsset(instance, prefabPath);
                    modified = true;
                }}
                finally
                {{
                    UnityEngine.Object.DestroyImmediate(instance);
                }}
            }}
            else
            {{
                Animator prefabAnim = existingPrefab.GetComponent<Animator>();
                bool needAnimFix = (prefabAnim == null || prefabAnim.runtimeAnimatorController == null);
                if (needAnimFix || rebuildStatesInPlace)
                {{
                    GameObject contents = PrefabUtility.LoadPrefabContents(prefabPath);
                    try
                    {{
                        bool prefabChanged = false;
                        if (needAnimFix)
                        {{
                            Animator anim = contents.GetComponent<Animator>();
                            if (anim == null)
                                anim = contents.AddComponent<Animator>();
                            anim.runtimeAnimatorController = controller;
                            prefabChanged = true;
                        }}
                        if (ApplyVfxRendererSettings(contents))
                            prefabChanged = true;
                        if (prefabChanged)
                        {{
                            PrefabUtility.SaveAsPrefabAsset(contents, prefabPath);
                            modified = true;
                        }}
                    }}
                    finally
                    {{
                        PrefabUtility.UnloadPrefabContents(contents);
                    }}
                }}
            }}
        }}

        if (modified)
        {{
            AssetDatabase.SaveAssets();
            AssetDatabase.Refresh();
            Debug.Log(
                "[StellarMeshBridge] 已同步默认 Animator (含 " + clips.Count + " 个动画，自动修复引用且保留 GUID): " + controllerPath);
        }}
    }}
}}
#endif
'''
    script_path.write_text(cs_code, encoding="utf-8")
    return script_path
