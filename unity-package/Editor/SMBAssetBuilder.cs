#if UNITY_EDITOR
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using UnityEditor;
using UnityEditor.Animations;
using UnityEngine;
using UnityEngine.Rendering;

namespace StellarMeshBridge.Editor
{
    public sealed class SMBSyncReport
    {
        public bool Ok;
        public string FbxAssetPath = "";
        public string Pipeline = "";
        public int MaterialCount;
        public int ClipCount;
        public string ControllerPath = "";
        public string PrefabPath = "";
        public string Error = "";
    }

    /// <summary>
    /// Resident zero-recompile AssetPostprocessor & PBR/HDRP/URP/Built-in asset builder.
    /// Automatically detects any FBX paired with `<stem>_materials.json` inside `Assets/`
    /// and builds native Unity Materials, Pipeline Shaders, HDRP MaskMaps, AnimatorController,
    /// and Prefab IN-PLACE while preserving `.meta` GUIDs and triggering ZERO C# recompilations.
    /// </summary>
    public sealed class SMBAssetBuilder : AssetPostprocessor
    {
        private static readonly string[] AutoLoopKeywords = new[]
        {
            "idle", "loop", "walk", "run", "flame", "fire", "burn",
            "float", "spin", "hover", "breathe", "glow", "pulse",
            "ambient", "cycle", "rotate", "fly", "swim", "stand", "wait"
        };

        private static readonly HashSet<string> PendingWatchFiles = new HashSet<string>(StringComparer.OrdinalIgnoreCase);

        private static bool ShouldAutoLoop(string clipName)
        {
            if (!SMBSettings.AutoLoopAnimations || string.IsNullOrEmpty(clipName))
                return false;
            string lower = clipName.ToLowerInvariant();
            foreach (string kw in AutoLoopKeywords)
            {
                if (lower.Contains(kw))
                    return true;
            }
            return false;
        }

        public static string GetManifestPathForFbx(string fbxAssetPath)
        {
            if (string.IsNullOrEmpty(fbxAssetPath))
                return null;
            if (!fbxAssetPath.EndsWith(".fbx", StringComparison.OrdinalIgnoreCase))
                return null;
            string dir = Path.GetDirectoryName(fbxAssetPath)?.Replace("\\", "/");
            if (string.IsNullOrEmpty(dir))
                return null;
            string stem = Path.GetFileNameWithoutExtension(fbxAssetPath);
            string candidate = dir + "/" + stem + "_materials.json";
            return File.Exists(candidate) ? candidate : null;
        }

        private static bool TryFindManifestForTexture(string texAssetPath, out List<SMBMaterialSpec> specs)
        {
            specs = null;
            if (string.IsNullOrEmpty(texAssetPath))
                return false;
            string texDir = Path.GetDirectoryName(texAssetPath)?.Replace("\\", "/");
            if (string.IsNullOrEmpty(texDir))
                return false;
            string parentDir = Path.GetDirectoryName(texDir)?.Replace("\\", "/");
            if (string.IsNullOrEmpty(parentDir) || !Directory.Exists(parentDir))
                return false;

            string dirName = Path.GetFileName(texDir);
            string manifestPath = null;
            if (dirName.EndsWith("_textures", StringComparison.OrdinalIgnoreCase))
            {
                string stem = dirName.Substring(0, dirName.Length - "_textures".Length);
                string cand = parentDir + "/" + stem + "_materials.json";
                if (File.Exists(cand))
                    manifestPath = cand;
            }
            if (manifestPath == null)
            {
                string[] jsons = Directory.GetFiles(parentDir, "*_materials.json", SearchOption.TopDirectoryOnly);
                if (jsons.Length > 0)
                    manifestPath = jsons[0];
            }
            if (string.IsNullOrEmpty(manifestPath))
                return false;

            specs = SMBMaterialManifestLoader.LoadFromFile(manifestPath);
            return specs.Count > 0;
        }

        private void OnPreprocessTexture()
        {
            if (string.IsNullOrEmpty(assetPath))
                return;

            string fileName = Path.GetFileName(assetPath);
            TextureImporter ti = assetImporter as TextureImporter;
            if (ti == null)
                return;

            // Fast path for auto-packed HDRP MaskMaps
            if (fileName.EndsWith("_HDRP_MaskMap.png", StringComparison.OrdinalIgnoreCase))
            {
                ti.sRGBTexture = false;
                ti.alphaSource = TextureImporterAlphaSource.FromInput;
                return;
            }

            if (!TryFindManifestForTexture(assetPath, out List<SMBMaterialSpec> specs))
                return;

            bool isNormal = false;
            bool isLinear = false;
            bool isAlphaColor = false;

            foreach (SMBMaterialSpec spec in specs)
            {
                if (!string.IsNullOrEmpty(spec.NormalTex) &&
                    string.Equals(spec.NormalTex, fileName, StringComparison.OrdinalIgnoreCase))
                {
                    isNormal = true;
                    break;
                }
                if ((!string.IsNullOrEmpty(spec.MetallicSmoothTex) &&
                     string.Equals(spec.MetallicSmoothTex, fileName, StringComparison.OrdinalIgnoreCase)) ||
                    (!string.IsNullOrEmpty(spec.OcclusionTex) &&
                     string.Equals(spec.OcclusionTex, fileName, StringComparison.OrdinalIgnoreCase)))
                {
                    isLinear = true;
                    break;
                }
                if ((spec.IsTransparent || spec.IsAlphaClip) &&
                    !string.IsNullOrEmpty(spec.BaseTex) &&
                    string.Equals(spec.BaseTex, fileName, StringComparison.OrdinalIgnoreCase))
                {
                    isAlphaColor = true;
                }
            }

            if (isNormal && ti.textureType != TextureImporterType.NormalMap)
            {
                ti.textureType = TextureImporterType.NormalMap;
            }
            else if (isLinear && ti.sRGBTexture)
            {
                ti.sRGBTexture = false;
                ti.alphaSource = TextureImporterAlphaSource.FromInput;
            }
            else if (isAlphaColor && !ti.alphaIsTransparency)
            {
                ti.alphaSource = TextureImporterAlphaSource.FromInput;
                ti.alphaIsTransparency = true;
            }
        }

        private void OnPreprocessAnimation()
        {
            if (string.IsNullOrEmpty(GetManifestPathForFbx(assetPath)))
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
            {
                if (ShouldAutoLoop(defaults[i].name))
                    defaults[i].loopTime = true;
            }
            importer.clipAnimations = defaults;
        }

        private static void OnPostprocessAllAssets(
            string[] importedAssets,
            string[] deletedAssets,
            string[] movedAssets,
            string[] movedFromAssetPaths)
        {
            if (importedAssets == null || importedAssets.Length == 0)
                return;

            HashSet<string> fbxsToSync = new HashSet<string>(StringComparer.OrdinalIgnoreCase);

            foreach (string path in importedAssets)
            {
                if (string.IsNullOrEmpty(path))
                    continue;
                string norm = path.Replace("\\", "/");

                if (norm.EndsWith(".fbx", StringComparison.OrdinalIgnoreCase) &&
                    !string.IsNullOrEmpty(GetManifestPathForFbx(norm)))
                {
                    fbxsToSync.Add(norm);
                }
                else if (norm.EndsWith("_materials.json", StringComparison.OrdinalIgnoreCase))
                {
                    string fbxCand = norm.Substring(0, norm.Length - "_materials.json".Length) + ".fbx";
                    if (File.Exists(fbxCand))
                        fbxsToSync.Add(fbxCand);
                }
                else if (SMBSettings.WatchEnabled && IsWatchSourceModel(norm))
                {
                    QueueWatchConversion(norm);
                }
            }

            foreach (string fbxPath in fbxsToSync)
            {
                string captured = fbxPath;
                EditorApplication.delayCall += () => SyncAsset(captured, rebuildStatesInPlace: false, forceUpdateMaterials: false);
            }
        }

        private static bool IsWatchSourceModel(string assetPath)
        {
            string watchRoot = SMBSettings.WatchFolder.TrimEnd('/') + "/";
            if (!assetPath.StartsWith(watchRoot, StringComparison.OrdinalIgnoreCase))
                return false;
            string ext = Path.GetExtension(assetPath).ToLowerInvariant();
            return ext == ".glb" || ext == ".gltf" || ext == ".obj";
        }

        private static void QueueWatchConversion(string assetPath)
        {
            if (!PendingWatchFiles.Add(assetPath))
                return;
            EditorApplication.delayCall += () =>
            {
                PendingWatchFiles.Remove(assetPath);
                if (!File.Exists(assetPath))
                    return;
                string fullInput = Path.GetFullPath(assetPath);
                SMBConverterRunner.ConvertIntoUnityAsync(
                    new[] { fullInput },
                    SMBSettings.OutputAssetFolder,
                    SMBSettings.WrapInSubfolder,
                    null);
            };
        }

        public static List<string> FindAllManagedFbxAssets()
        {
            var result = new List<string>();
            string[] guids = AssetDatabase.FindAssets("t:Model");
            foreach (string guid in guids)
            {
                string path = AssetDatabase.GUIDToAssetPath(guid);
                if (!string.IsNullOrEmpty(GetManifestPathForFbx(path)))
                    result.Add(path);
            }
            return result;
        }

        [MenuItem("Tools/StellarMeshBridge/重新同步工程内全部模型材质与 Shader")]
        public static void ResyncAllManagedModels()
        {
            List<string> fbxs = FindAllManagedFbxAssets();
            if (fbxs.Count == 0)
            {
                Debug.Log("[StellarMeshBridge] 当前工程中未找到带 *_materials.json 的受管 FBX 模型。");
                return;
            }
            int ok = 0;
            foreach (string fbx in fbxs)
            {
                SMBSyncReport rep = SyncAsset(fbx, rebuildStatesInPlace: true, forceUpdateMaterials: true);
                if (rep.Ok) ok++;
            }
            Debug.Log($"[StellarMeshBridge] 已按当前管线 ({SMBSettings.DetectPipeline()}) 重新同步 {ok}/{fbxs.Count} 个模型。");
        }

        public static SMBSyncReport SyncAsset(string fbxAssetPath, bool rebuildStatesInPlace, bool forceUpdateMaterials)
        {
            var report = new SMBSyncReport
            {
                FbxAssetPath = fbxAssetPath ?? "",
                Pipeline = SMBSettings.DetectPipeline().ToString()
            };

            if (string.IsNullOrEmpty(fbxAssetPath) || !File.Exists(fbxAssetPath))
            {
                report.Error = "FBX 文件不存在: " + fbxAssetPath;
                return report;
            }

            string manifestPath = GetManifestPathForFbx(fbxAssetPath);
            List<SMBMaterialSpec> specs = string.IsNullOrEmpty(manifestPath)
                ? new List<SMBMaterialSpec>()
                : SMBMaterialManifestLoader.LoadFromFile(manifestPath);

            report.MaterialCount = specs.Count;

            if (specs.Count > 0)
            {
                bool reimported = SyncMaterials(fbxAssetPath, manifestPath, specs, forceUpdateMaterials);
                if (reimported)
                {
                    // Reimport triggers OnPostprocessAllAssets, or continue synchronously if caller wants report
                    SyncAnimatorAndPrefab(fbxAssetPath, specs, rebuildStatesInPlace, report);
                    report.Ok = true;
                    return report;
                }
            }

            SyncAnimatorAndPrefab(fbxAssetPath, specs, rebuildStatesInPlace, report);
            report.Ok = true;
            return report;
        }

        private static string ComputeSpecTag(string manifestPath, SMBPipelineKind pipeline)
        {
            string raw = File.Exists(manifestPath) ? File.ReadAllText(manifestPath, Encoding.UTF8) : "";
            string key = $"smb_upm:{SMBSettings.PluginVersion}:{pipeline}:{raw}";
            using (SHA1 sha1 = SHA1.Create())
            {
                byte[] hash = sha1.ComputeHash(Encoding.UTF8.GetBytes(key));
                var sb = new StringBuilder(16);
                for (int i = 0; i < 6; i++)
                    sb.Append(hash[i].ToString("x2"));
                return "smb_upm:" + sb.ToString();
            }
        }

        private static Color LinearToSrgbColor(float r, float g, float b, float a)
        {
            return new Color(
                Mathf.LinearToGammaSpace(Mathf.Clamp01(r)),
                Mathf.LinearToGammaSpace(Mathf.Clamp01(g)),
                Mathf.LinearToGammaSpace(Mathf.Clamp01(b)),
                Mathf.Clamp01(a));
        }

        private static string SanitizeFilePart(string name)
        {
            char[] invalid = Path.GetInvalidFileNameChars();
            string cleaned = name ?? "Material";
            foreach (char c in invalid)
                cleaned = cleaned.Replace(c, '_');
            return string.IsNullOrWhiteSpace(cleaned) ? "Material" : cleaned.Trim();
        }

        private static Texture2D LoadModelTexture(string fbxDir, string stem, string texFileName, bool isNormal, bool isLinearData, bool isAlphaColor = false)
        {
            if (string.IsNullOrEmpty(texFileName))
                return null;

            string[] candidates = new[]
            {
                fbxDir + "/" + stem + "_textures/" + texFileName,
                fbxDir + "/" + stem + ".fbm/" + texFileName,
                fbxDir + "/" + texFileName
            };

            foreach (string p in candidates)
            {
                if (!File.Exists(p))
                    continue;
                TextureImporter ti = AssetImporter.GetAtPath(p) as TextureImporter;
                if (ti != null)
                {
                    bool changed = false;
                    if (isNormal && ti.textureType != TextureImporterType.NormalMap)
                    {
                        ti.textureType = TextureImporterType.NormalMap;
                        changed = true;
                    }
                    else if (isLinearData && ti.sRGBTexture)
                    {
                        ti.sRGBTexture = false;
                        ti.alphaSource = TextureImporterAlphaSource.FromInput;
                        changed = true;
                    }
                    else if (isAlphaColor && !ti.alphaIsTransparency)
                    {
                        ti.alphaSource = TextureImporterAlphaSource.FromInput;
                        ti.alphaIsTransparency = true;
                        changed = true;
                    }
                    if (changed)
                        ti.SaveAndReimport();
                }
                Texture2D t = AssetDatabase.LoadAssetAtPath<Texture2D>(p);
                if (t != null)
                    return t;
            }
            return null;
        }

        /// <summary>
        /// Auto-pack HDRP MaskMap (R=Metallic, G=AmbientOcclusion, B=DetailMask(0), A=Smoothness)
        /// from extracted Unity_MetallicSmoothness (R+A) and AO (G) textures.
        /// </summary>
        private static Texture2D BuildOrLoadHdrpMaskMap(
            string fbxDir,
            string stem,
            SMBMaterialSpec spec)
        {
            if (string.IsNullOrEmpty(spec.MetallicSmoothTex) && string.IsNullOrEmpty(spec.OcclusionTex))
                return null;

            string texDir = fbxDir + "/" + stem + "_textures";
            if (!Directory.Exists(texDir))
                Directory.CreateDirectory(texDir);

            string maskFileName = SanitizeFilePart(spec.Name) + "_HDRP_MaskMap.png";
            string maskAssetPath = texDir + "/" + maskFileName;

            Texture2D msTex = ReadRawPngTexture(fbxDir, stem, spec.MetallicSmoothTex);
            Texture2D aoTex = ReadRawPngTexture(fbxDir, stem, spec.OcclusionTex);
            if (msTex == null && aoTex == null)
                return null;

            try
            {
                int w = msTex != null ? msTex.width : aoTex.width;
                int h = msTex != null ? msTex.height : aoTex.height;
                var outTex = new Texture2D(w, h, TextureFormat.RGBA32, mipChain: false, linear: true);
                Color32[] pixels = new Color32[w * h];

                byte defMetal = (byte)Mathf.RoundToInt(Mathf.Clamp01(spec.Metallic) * 255f);
                byte defSmooth = (byte)Mathf.RoundToInt(Mathf.Clamp01(1f - spec.Roughness) * 255f);

                for (int y = 0; y < h; y++)
                {
                    float v = (y + 0.5f) / h;
                    for (int x = 0; x < w; x++)
                    {
                        float u = (x + 0.5f) / w;
                        byte r = defMetal;
                        byte a = defSmooth;
                        byte g = 255;

                        if (msTex != null)
                        {
                            Color c = msTex.GetPixelBilinear(u, v);
                            r = (byte)Mathf.RoundToInt(Mathf.Clamp01(c.r) * 255f);
                            a = (byte)Mathf.RoundToInt(Mathf.Clamp01(c.a) * 255f);
                        }
                        if (aoTex != null)
                        {
                            Color c = aoTex.GetPixelBilinear(u, v);
                            g = (byte)Mathf.RoundToInt(Mathf.Clamp01(c.g) * 255f);
                        }
                        pixels[y * w + x] = new Color32(r, g, 0, a);
                    }
                }

                outTex.SetPixels32(pixels);
                outTex.Apply(false, false);
                byte[] png = outTex.EncodeToPNG();
                UnityEngine.Object.DestroyImmediate(outTex);

                File.WriteAllBytes(maskAssetPath, png);
                AssetDatabase.ImportAsset(maskAssetPath, ImportAssetOptions.ForceSynchronousImport);

                TextureImporter ti = AssetImporter.GetAtPath(maskAssetPath) as TextureImporter;
                if (ti != null && ti.sRGBTexture)
                {
                    ti.sRGBTexture = false;
                    ti.alphaSource = TextureImporterAlphaSource.FromInput;
                    ti.SaveAndReimport();
                }

                return AssetDatabase.LoadAssetAtPath<Texture2D>(maskAssetPath);
            }
            finally
            {
                if (msTex != null) UnityEngine.Object.DestroyImmediate(msTex);
                if (aoTex != null) UnityEngine.Object.DestroyImmediate(aoTex);
            }
        }

        private static Texture2D ReadRawPngTexture(string fbxDir, string stem, string texFileName)
        {
            if (string.IsNullOrEmpty(texFileName))
                return null;
            string[] candidates = new[]
            {
                fbxDir + "/" + stem + "_textures/" + texFileName,
                fbxDir + "/" + stem + ".fbm/" + texFileName,
                fbxDir + "/" + texFileName
            };
            foreach (string p in candidates)
            {
                if (!File.Exists(p))
                    continue;
                try
                {
                    byte[] bytes = File.ReadAllBytes(p);
                    var tex = new Texture2D(2, 2, TextureFormat.RGBA32, mipChain: false, linear: true);
                    if (tex.LoadImage(bytes))
                        return tex;
                    UnityEngine.Object.DestroyImmediate(tex);
                }
                catch (Exception) { }
            }
            return null;
        }

        private static Shader ResolveBaseLitShader(SMBPipelineKind pipeline)
        {
            switch (pipeline)
            {
                case SMBPipelineKind.URP:
                    return Shader.Find("Universal Render Pipeline/Lit") ?? Shader.Find("Standard");
                case SMBPipelineKind.HDRP:
                    return Shader.Find("HDRP/Lit") ?? Shader.Find("Standard");
                default:
                    return Shader.Find("Standard");
            }
        }

        private static bool SyncMaterials(
            string fbxAssetPath,
            string manifestPath,
            List<SMBMaterialSpec> specs,
            bool forceUpdateMaterials)
        {
            ModelImporter importer = AssetImporter.GetAtPath(fbxAssetPath) as ModelImporter;
            if (importer == null)
                return false;

            SMBPipelineKind pipeline = SMBSettings.DetectPipeline();
            string specTag = ComputeSpecTag(manifestPath, pipeline);
            bool specChanged = !string.Equals(importer.userData, specTag, StringComparison.Ordinal);
            bool shouldUpdate = forceUpdateMaterials || specChanged;

            string fbxDir = Path.GetDirectoryName(fbxAssetPath).Replace("\\", "/");
            string stem = Path.GetFileNameWithoutExtension(fbxAssetPath);
            string texFolder = fbxDir + "/" + stem + "_textures";
            string matsFolder = fbxDir + "/Materials";

            bool needsAnyTex = specs.Any(s =>
                !string.IsNullOrEmpty(s.BaseTex) || !string.IsNullOrEmpty(s.NormalTex) ||
                !string.IsNullOrEmpty(s.MetallicSmoothTex) || !string.IsNullOrEmpty(s.OcclusionTex) ||
                !string.IsNullOrEmpty(s.EmissiveTex));

            if (needsAnyTex && !Directory.Exists(texFolder))
            {
                Directory.CreateDirectory(texFolder);
                try
                {
                    importer.ExtractTextures(texFolder);
                    AssetDatabase.Refresh();
                }
                catch (Exception) { }
            }

            Shader litShader = ResolveBaseLitShader(pipeline);
            if (litShader == null)
                return false;

            Shader complexLitShader = pipeline == SMBPipelineKind.URP
                ? Shader.Find("Universal Render Pipeline/Complex Lit")
                : null;

            bool needsVc = specs.Any(s => s.UsesVertexColor);
            bool needsVfx = specs.Any(s => s.IsVfxLike());

            Shader vcShader = needsVc ? SMBShaderTemplates.EnsureShader(pipeline, isVfx: false) : null;
            Shader vfxShader = needsVfx ? SMBShaderTemplates.EnsureShader(pipeline, isVfx: true) : null;

            if (!Directory.Exists(matsFolder))
                Directory.CreateDirectory(matsFolder);

            bool needReimport = false;
            if (importer.materialImportMode == ModelImporterMaterialImportMode.None)
            {
                importer.materialImportMode = ModelImporterMaterialImportMode.ImportStandard;
                needReimport = true;
            }
            if (specChanged)
            {
                importer.userData = specTag;
                needReimport = true;
            }

            Dictionary<AssetImporter.SourceAssetIdentifier, UnityEngine.Object> existingRemaps = importer.GetExternalObjectMap();
            int createdOrUpdated = 0;

            foreach (SMBMaterialSpec spec in specs)
            {
                bool isVfxLike = spec.IsVfxLike();
                Shader targetShader = litShader;
                if (isVfxLike && vfxShader != null)
                    targetShader = vfxShader;
                else if (spec.UsesVertexColor && vcShader != null)
                    targetShader = vcShader;
                else if (pipeline == SMBPipelineKind.URP && spec.CoatWeight > 0.001f && complexLitShader != null)
                    targetShader = complexLitShader;

                string matPath = matsFolder + "/" + SanitizeFilePart(spec.Name) + ".mat";
                Material mat = AssetDatabase.LoadAssetAtPath<Material>(matPath);
                bool isNew = mat == null;

                if (isNew)
                {
                    mat = new Material(targetShader);
                    AssetDatabase.CreateAsset(mat, matPath);
                }

                if (isNew || shouldUpdate)
                {
                    if (mat.shader != targetShader)
                        mat.shader = targetShader;

                    bool usingCustomVfx = isVfxLike && vfxShader != null && targetShader == vfxShader;
                    ApplyMaterialSpec(mat, spec, pipeline, usingCustomVfx, fbxDir, stem);
                    EditorUtility.SetDirty(mat);
                    createdOrUpdated++;
                }

                var id = new AssetImporter.SourceAssetIdentifier(typeof(Material), spec.Name);
                if (!existingRemaps.TryGetValue(id, out UnityEngine.Object currentMapped) || currentMapped != mat)
                {
                    importer.AddRemap(id, mat);
                    needReimport = true;
                }
            }

            if (createdOrUpdated > 0)
                AssetDatabase.SaveAssets();

            if (needReimport)
            {
                importer.SaveAndReimport();
                Debug.Log($"[StellarMeshBridge] 已按 {pipeline} 管线自动还原 {specs.Count} 个材质并绑定到 FBX: {fbxAssetPath}");
                return true;
            }

            return false;
        }

        private static void ApplyMaterialSpec(
            Material mat,
            SMBMaterialSpec spec,
            SMBPipelineKind pipeline,
            bool usingCustomVfx,
            string fbxDir,
            string stem)
        {
            Texture2D baseTex = LoadModelTexture(fbxDir, stem, spec.BaseTex, false, false, spec.IsTransparent || spec.IsAlphaClip);
            Texture2D normalTex = LoadModelTexture(fbxDir, stem, spec.NormalTex, true, false);
            Texture2D metSmoothTex = LoadModelTexture(fbxDir, stem, spec.MetallicSmoothTex, false, true);
            Texture2D occTex = LoadModelTexture(fbxDir, stem, spec.OcclusionTex, false, true);
            Texture2D emissiveTex = LoadModelTexture(fbxDir, stem, spec.EmissiveTex, false, false);

            Color baseCol = LinearToSrgbColor(spec.R, spec.G, spec.B, spec.Alpha);
            float smoothness = Mathf.Clamp01(1f - spec.Roughness);
            Vector2 uvScale = new Vector2(spec.UvScaleX, spec.UvScaleY);
            Vector2 uvOffset = new Vector2(spec.UvOffsetX, spec.UvOffsetY);

            if (pipeline == SMBPipelineKind.HDRP)
            {
                ApplyHdrpMaterial(mat, spec, usingCustomVfx, fbxDir, stem, baseTex, normalTex, emissiveTex, baseCol, smoothness, uvScale, uvOffset);
            }
            else if (pipeline == SMBPipelineKind.URP)
            {
                ApplyUrpMaterial(mat, spec, usingCustomVfx, baseTex, normalTex, metSmoothTex, occTex, emissiveTex, baseCol, smoothness, uvScale, uvOffset);
            }
            else
            {
                ApplyBuiltInMaterial(mat, spec, usingCustomVfx, baseTex, normalTex, metSmoothTex, occTex, emissiveTex, baseCol, smoothness, uvScale, uvOffset);
            }
        }

        private static void ApplyUrpMaterial(
            Material mat,
            SMBMaterialSpec spec,
            bool usingCustomVfx,
            Texture2D baseTex,
            Texture2D normalTex,
            Texture2D metSmoothTex,
            Texture2D occTex,
            Texture2D emissiveTex,
            Color baseCol,
            float smoothness,
            Vector2 uvScale,
            Vector2 uvOffset)
        {
            if (mat.HasProperty("_BaseMap"))
            {
                mat.SetTexture("_BaseMap", baseTex);
                mat.SetTextureScale("_BaseMap", uvScale);
                mat.SetTextureOffset("_BaseMap", uvOffset);
            }
            if (mat.HasProperty("_BaseColor")) mat.SetColor("_BaseColor", baseCol);

            if (usingCustomVfx)
            {
                if (spec.UsesVertexColor) mat.EnableKeyword("_USE_VERTEX_COLOR");
                else mat.DisableKeyword("_USE_VERTEX_COLOR");

                if (mat.HasProperty("_SrcBlend")) mat.SetInt("_SrcBlend", (int)BlendMode.SrcAlpha);
                if (mat.HasProperty("_DstBlend")) mat.SetInt("_DstBlend", (int)BlendMode.OneMinusSrcAlpha);
                if (mat.HasProperty("_Cull")) mat.SetInt("_Cull", spec.DoubleSided ? (int)CullMode.Off : (int)CullMode.Back);
                mat.SetOverrideTag("RenderType", "Transparent");
                mat.renderQueue = (int)RenderQueue.Transparent;
            }
            else
            {
                if (metSmoothTex != null && mat.HasProperty("_MetallicGlossMap"))
                {
                    mat.SetTexture("_MetallicGlossMap", metSmoothTex);
                    if (mat.HasProperty("_Metallic")) mat.SetFloat("_Metallic", 1f);
                    if (mat.HasProperty("_Smoothness")) mat.SetFloat("_Smoothness", 1f);
                    if (mat.HasProperty("_SmoothnessTextureChannel")) mat.SetFloat("_SmoothnessTextureChannel", 0f);
                    mat.EnableKeyword("_METALLICSPECGLOSSMAP");
                }
                else
                {
                    if (mat.HasProperty("_MetallicGlossMap")) mat.SetTexture("_MetallicGlossMap", null);
                    if (mat.HasProperty("_Metallic")) mat.SetFloat("_Metallic", spec.Metallic);
                    if (mat.HasProperty("_Smoothness")) mat.SetFloat("_Smoothness", smoothness);
                    mat.DisableKeyword("_METALLICSPECGLOSSMAP");
                }

                ApplyCommonNormalOcclusion(mat, spec, normalTex, occTex);

                if (spec.CoatWeight > 0.001f && mat.HasProperty("_ClearCoatMask"))
                {
                    if (mat.HasProperty("_ClearCoat")) mat.SetFloat("_ClearCoat", 1f);
                    mat.SetFloat("_ClearCoatMask", Mathf.Clamp01(spec.CoatWeight));
                    if (mat.HasProperty("_ClearCoatSmoothness")) mat.SetFloat("_ClearCoatSmoothness", Mathf.Clamp01(1f - spec.CoatRoughness));
                    mat.EnableKeyword("_CLEARCOAT");
                }

                bool treatTransparent = spec.IsTransparent || spec.TransmissionWeight > 0.15f;
                if (treatTransparent)
                {
                    if (spec.TransmissionWeight > 0.15f && !spec.IsTransparent)
                    {
                        Color glassCol = baseCol;
                        glassCol.a = Mathf.Clamp(1f - spec.TransmissionWeight * 0.78f, 0.12f, 0.92f);
                        if (mat.HasProperty("_BaseColor")) mat.SetColor("_BaseColor", glassCol);
                    }
                    if (mat.HasProperty("_Surface")) mat.SetFloat("_Surface", 1f);
                    if (mat.HasProperty("_Blend")) mat.SetFloat("_Blend", 0f);
                    if (mat.HasProperty("_AlphaClip")) mat.SetFloat("_AlphaClip", 0f);
                    if (mat.HasProperty("_BlendModePreserveSpecular")) mat.SetFloat("_BlendModePreserveSpecular", spec.TransmissionWeight > 0.15f ? 1f : 0f);
                    if (mat.HasProperty("_SrcBlend")) mat.SetInt("_SrcBlend", (int)BlendMode.SrcAlpha);
                    if (mat.HasProperty("_DstBlend")) mat.SetInt("_DstBlend", (int)BlendMode.OneMinusSrcAlpha);
                    if (mat.HasProperty("_SrcBlendAlpha")) mat.SetInt("_SrcBlendAlpha", (int)BlendMode.One);
                    if (mat.HasProperty("_DstBlendAlpha")) mat.SetInt("_DstBlendAlpha", (int)BlendMode.OneMinusSrcAlpha);
                    if (mat.HasProperty("_ZWrite")) mat.SetInt("_ZWrite", 0);
                    mat.EnableKeyword("_SURFACE_TYPE_TRANSPARENT");
                    mat.DisableKeyword("_ALPHATEST_ON");
                    mat.DisableKeyword("_ALPHAPREMULTIPLY_ON");
                    mat.DisableKeyword("_ALPHAMODULATE_ON");
                    mat.SetOverrideTag("RenderType", "Transparent");
                    mat.renderQueue = (int)RenderQueue.Transparent;
                }
                else if (spec.IsAlphaClip)
                {
                    if (mat.HasProperty("_Surface")) mat.SetFloat("_Surface", 0f);
                    if (mat.HasProperty("_AlphaClip")) mat.SetFloat("_AlphaClip", 1f);
                    if (mat.HasProperty("_Cutoff")) mat.SetFloat("_Cutoff", spec.AlphaCutoff);
                    mat.EnableKeyword("_ALPHATEST_ON");
                    mat.DisableKeyword("_SURFACE_TYPE_TRANSPARENT");
                    mat.DisableKeyword("_ALPHAPREMULTIPLY_ON");
                    mat.SetOverrideTag("RenderType", "TransparentCutout");
                    mat.renderQueue = (int)RenderQueue.AlphaTest;
                }
                else
                {
                    if (mat.HasProperty("_Surface")) mat.SetFloat("_Surface", 0f);
                    if (mat.HasProperty("_AlphaClip")) mat.SetFloat("_AlphaClip", 0f);
                    if (mat.HasProperty("_SrcBlend")) mat.SetInt("_SrcBlend", (int)BlendMode.One);
                    if (mat.HasProperty("_DstBlend")) mat.SetInt("_DstBlend", (int)BlendMode.Zero);
                    if (mat.HasProperty("_ZWrite")) mat.SetInt("_ZWrite", 1);
                    mat.DisableKeyword("_SURFACE_TYPE_TRANSPARENT");
                    mat.DisableKeyword("_ALPHATEST_ON");
                    mat.DisableKeyword("_ALPHAPREMULTIPLY_ON");
                    mat.SetOverrideTag("RenderType", "Opaque");
                    mat.renderQueue = -1;
                }

                if (mat.HasProperty("_Cull"))
                    mat.SetInt("_Cull", spec.DoubleSided ? (int)CullMode.Off : (int)CullMode.Back);
            }

            ApplyStandardEmission(mat, spec, emissiveTex, "_EmissionMap", "_EmissionColor");
        }

        private static void ApplyBuiltInMaterial(
            Material mat,
            SMBMaterialSpec spec,
            bool usingCustomVfx,
            Texture2D baseTex,
            Texture2D normalTex,
            Texture2D metSmoothTex,
            Texture2D occTex,
            Texture2D emissiveTex,
            Color baseCol,
            float smoothness,
            Vector2 uvScale,
            Vector2 uvOffset)
        {
            if (mat.HasProperty("_MainTex"))
            {
                mat.SetTexture("_MainTex", baseTex);
                mat.SetTextureScale("_MainTex", uvScale);
                mat.SetTextureOffset("_MainTex", uvOffset);
            }
            if (mat.HasProperty("_Color")) mat.SetColor("_Color", baseCol);

            if (usingCustomVfx)
            {
                if (spec.UsesVertexColor) mat.EnableKeyword("_USE_VERTEX_COLOR");
                else mat.DisableKeyword("_USE_VERTEX_COLOR");

                if (mat.HasProperty("_SrcBlend")) mat.SetInt("_SrcBlend", (int)BlendMode.SrcAlpha);
                if (mat.HasProperty("_DstBlend")) mat.SetInt("_DstBlend", (int)BlendMode.OneMinusSrcAlpha);
                if (mat.HasProperty("_Cull")) mat.SetInt("_Cull", spec.DoubleSided ? (int)CullMode.Off : (int)CullMode.Back);
                mat.SetOverrideTag("RenderType", "Transparent");
                mat.renderQueue = (int)RenderQueue.Transparent;
            }
            else
            {
                if (metSmoothTex != null && mat.HasProperty("_MetallicGlossMap"))
                {
                    mat.SetTexture("_MetallicGlossMap", metSmoothTex);
                    if (mat.HasProperty("_Metallic")) mat.SetFloat("_Metallic", 1f);
                    if (mat.HasProperty("_GlossMapScale")) mat.SetFloat("_GlossMapScale", 1f);
                    if (mat.HasProperty("_SmoothnessTextureChannel")) mat.SetFloat("_SmoothnessTextureChannel", 0f);
                    mat.EnableKeyword("_METALLICGLOSSMAP");
                }
                else
                {
                    if (mat.HasProperty("_MetallicGlossMap")) mat.SetTexture("_MetallicGlossMap", null);
                    if (mat.HasProperty("_Metallic")) mat.SetFloat("_Metallic", spec.Metallic);
                    if (mat.HasProperty("_Glossiness")) mat.SetFloat("_Glossiness", smoothness);
                    mat.DisableKeyword("_METALLICGLOSSMAP");
                }

                ApplyCommonNormalOcclusion(mat, spec, normalTex, occTex);

                bool treatTransparent = spec.IsTransparent || spec.TransmissionWeight > 0.15f;
                if (treatTransparent)
                {
                    if (spec.TransmissionWeight > 0.15f && !spec.IsTransparent)
                    {
                        Color glassCol = baseCol;
                        glassCol.a = Mathf.Clamp(1f - spec.TransmissionWeight * 0.78f, 0.12f, 0.92f);
                        if (mat.HasProperty("_Color")) mat.SetColor("_Color", glassCol);
                    }
                    if (mat.HasProperty("_Mode")) mat.SetFloat("_Mode", 2f);
                    if (mat.HasProperty("_SrcBlend")) mat.SetInt("_SrcBlend", (int)BlendMode.SrcAlpha);
                    if (mat.HasProperty("_DstBlend")) mat.SetInt("_DstBlend", (int)BlendMode.OneMinusSrcAlpha);
                    if (mat.HasProperty("_ZWrite")) mat.SetInt("_ZWrite", 0);
                    mat.DisableKeyword("_ALPHATEST_ON");
                    mat.EnableKeyword("_ALPHABLEND_ON");
                    mat.DisableKeyword("_ALPHAPREMULTIPLY_ON");
                    mat.SetOverrideTag("RenderType", "Transparent");
                    mat.renderQueue = (int)RenderQueue.Transparent;
                }
                else if (spec.IsAlphaClip)
                {
                    if (mat.HasProperty("_Mode")) mat.SetFloat("_Mode", 1f);
                    if (mat.HasProperty("_Cutoff")) mat.SetFloat("_Cutoff", spec.AlphaCutoff);
                    mat.EnableKeyword("_ALPHATEST_ON");
                    mat.DisableKeyword("_ALPHABLEND_ON");
                    mat.DisableKeyword("_ALPHAPREMULTIPLY_ON");
                    mat.SetOverrideTag("RenderType", "TransparentCutout");
                    mat.renderQueue = (int)RenderQueue.AlphaTest;
                }
                else
                {
                    if (mat.HasProperty("_Mode")) mat.SetFloat("_Mode", 0f);
                    if (mat.HasProperty("_SrcBlend")) mat.SetInt("_SrcBlend", (int)BlendMode.One);
                    if (mat.HasProperty("_DstBlend")) mat.SetInt("_DstBlend", (int)BlendMode.Zero);
                    if (mat.HasProperty("_ZWrite")) mat.SetInt("_ZWrite", 1);
                    mat.DisableKeyword("_ALPHATEST_ON");
                    mat.DisableKeyword("_ALPHABLEND_ON");
                    mat.DisableKeyword("_ALPHAPREMULTIPLY_ON");
                    mat.SetOverrideTag("RenderType", "Opaque");
                    mat.renderQueue = -1;
                }

                if (mat.HasProperty("_Cull"))
                    mat.SetInt("_Cull", spec.DoubleSided ? (int)CullMode.Off : (int)CullMode.Back);
            }

            ApplyStandardEmission(mat, spec, emissiveTex, "_EmissionMap", "_EmissionColor");
        }

        private static void ApplyHdrpMaterial(
            Material mat,
            SMBMaterialSpec spec,
            bool usingCustomVfx,
            string fbxDir,
            string stem,
            Texture2D baseTex,
            Texture2D normalTex,
            Texture2D emissiveTex,
            Color baseCol,
            float smoothness,
            Vector2 uvScale,
            Vector2 uvOffset)
        {
            if (mat.HasProperty("_BaseColorMap"))
            {
                mat.SetTexture("_BaseColorMap", baseTex);
                mat.SetTextureScale("_BaseColorMap", uvScale);
                mat.SetTextureOffset("_BaseColorMap", uvOffset);
            }
            if (mat.HasProperty("_BaseColor")) mat.SetColor("_BaseColor", baseCol);

            if (usingCustomVfx)
            {
                if (spec.UsesVertexColor) mat.EnableKeyword("_USE_VERTEX_COLOR");
                else mat.DisableKeyword("_USE_VERTEX_COLOR");

                if (mat.HasProperty("_SrcBlend")) mat.SetInt("_SrcBlend", (int)BlendMode.SrcAlpha);
                if (mat.HasProperty("_DstBlend")) mat.SetInt("_DstBlend", (int)BlendMode.OneMinusSrcAlpha);
                if (mat.HasProperty("_Cull")) mat.SetInt("_Cull", spec.DoubleSided ? (int)CullMode.Off : (int)CullMode.Back);
                mat.SetOverrideTag("RenderType", "Transparent");
                mat.renderQueue = (int)RenderQueue.Transparent;
                ApplyStandardEmission(mat, spec, emissiveTex, "_EmissiveColorMap", "_EmissiveColor");
                return;
            }

            // Pack and bind native HDRP _MaskMap (R=Metallic, G=AO, B=0, A=Smoothness)
            Texture2D maskMap = BuildOrLoadHdrpMaskMap(fbxDir, stem, spec);
            if (maskMap != null && mat.HasProperty("_MaskMap"))
            {
                mat.SetTexture("_MaskMap", maskMap);
                if (mat.HasProperty("_Metallic")) mat.SetFloat("_Metallic", 1f);
                if (mat.HasProperty("_SmoothnessRemapMin")) mat.SetFloat("_SmoothnessRemapMin", 0f);
                if (mat.HasProperty("_SmoothnessRemapMax")) mat.SetFloat("_SmoothnessRemapMax", 1f);
                if (mat.HasProperty("_AORemapMin")) mat.SetFloat("_AORemapMin", Mathf.Clamp01(1f - spec.OcclusionStrength));
                if (mat.HasProperty("_AORemapMax")) mat.SetFloat("_AORemapMax", 1f);
                mat.EnableKeyword("_MASKMAP");
            }
            else
            {
                if (mat.HasProperty("_MaskMap")) mat.SetTexture("_MaskMap", null);
                if (mat.HasProperty("_Metallic")) mat.SetFloat("_Metallic", spec.Metallic);
                if (mat.HasProperty("_Smoothness")) mat.SetFloat("_Smoothness", smoothness);
                mat.DisableKeyword("_MASKMAP");
            }

            if (normalTex != null && mat.HasProperty("_NormalMap"))
            {
                mat.SetTexture("_NormalMap", normalTex);
                if (mat.HasProperty("_NormalScale")) mat.SetFloat("_NormalScale", spec.NormalScale);
                mat.EnableKeyword("_NORMALMAP");
                mat.EnableKeyword("_NORMALMAP_TANGENT_SPACE");
            }
            else
            {
                if (mat.HasProperty("_NormalMap")) mat.SetTexture("_NormalMap", null);
                mat.DisableKeyword("_NORMALMAP");
            }

            if (spec.CoatWeight > 0.001f && mat.HasProperty("_CoatMask"))
            {
                mat.SetFloat("_CoatMask", Mathf.Clamp01(spec.CoatWeight));
                mat.EnableKeyword("_MATERIAL_FEATURE_CLEAR_COAT");
            }
            else
            {
                mat.DisableKeyword("_MATERIAL_FEATURE_CLEAR_COAT");
            }

            bool treatTransparent = spec.IsTransparent || spec.TransmissionWeight > 0.15f;
            if (treatTransparent)
            {
                if (mat.HasProperty("_SurfaceType")) mat.SetFloat("_SurfaceType", 1f);
                if (mat.HasProperty("_BlendMode")) mat.SetFloat("_BlendMode", 0f);
                if (mat.HasProperty("_AlphaCutoffEnable")) mat.SetFloat("_AlphaCutoffEnable", 0f);
                if (mat.HasProperty("_ZWrite")) mat.SetInt("_ZWrite", 0);
                mat.EnableKeyword("_SURFACE_TYPE_TRANSPARENT");
                mat.EnableKeyword("_BLENDMODE_ALPHA");
                mat.DisableKeyword("_ALPHATEST_ON");
                mat.SetOverrideTag("RenderType", "Transparent");
                mat.renderQueue = (int)RenderQueue.Transparent;

                if (spec.TransmissionWeight > 0.15f)
                {
                    if (mat.HasProperty("_RefractionModel")) mat.SetFloat("_RefractionModel", 1f);
                    if (mat.HasProperty("_Ior")) mat.SetFloat("_Ior", Mathf.Clamp(spec.Ior, 1.0f, 2.5f));
                    if (mat.HasProperty("_TransmittanceColor")) mat.SetColor("_TransmittanceColor", baseCol);
                    mat.EnableKeyword("_REFRACTION_PLANE");
                }
            }
            else if (spec.IsAlphaClip)
            {
                if (mat.HasProperty("_SurfaceType")) mat.SetFloat("_SurfaceType", 0f);
                if (mat.HasProperty("_AlphaCutoffEnable")) mat.SetFloat("_AlphaCutoffEnable", 1f);
                if (mat.HasProperty("_AlphaCutoff")) mat.SetFloat("_AlphaCutoff", spec.AlphaCutoff);
                mat.DisableKeyword("_SURFACE_TYPE_TRANSPARENT");
                mat.EnableKeyword("_ALPHATEST_ON");
                mat.SetOverrideTag("RenderType", "TransparentCutout");
                mat.renderQueue = (int)RenderQueue.AlphaTest;
            }
            else
            {
                if (mat.HasProperty("_SurfaceType")) mat.SetFloat("_SurfaceType", 0f);
                if (mat.HasProperty("_AlphaCutoffEnable")) mat.SetFloat("_AlphaCutoffEnable", 0f);
                if (mat.HasProperty("_ZWrite")) mat.SetInt("_ZWrite", 1);
                mat.DisableKeyword("_SURFACE_TYPE_TRANSPARENT");
                mat.DisableKeyword("_ALPHATEST_ON");
                mat.SetOverrideTag("RenderType", "Opaque");
                mat.renderQueue = -1;
            }

            if (mat.HasProperty("_DoubleSidedEnable"))
            {
                mat.SetFloat("_DoubleSidedEnable", spec.DoubleSided ? 1f : 0f);
                if (spec.DoubleSided)
                {
                    mat.EnableKeyword("_DOUBLESIDED_ON");
                    if (mat.HasProperty("_CullMode")) mat.SetFloat("_CullMode", 0f);
                    if (mat.HasProperty("_CullModeForward")) mat.SetFloat("_CullModeForward", 0f);
                }
                else
                {
                    mat.DisableKeyword("_DOUBLESIDED_ON");
                    if (mat.HasProperty("_CullMode")) mat.SetFloat("_CullMode", 2f);
                    if (mat.HasProperty("_CullModeForward")) mat.SetFloat("_CullModeForward", 2f);
                }
            }

            bool hasEm = spec.EmStrength > 0.001f &&
                         (spec.EmR > 0.001f || spec.EmG > 0.001f || spec.EmB > 0.001f || emissiveTex != null);
            if (hasEm)
            {
                if (mat.HasProperty("_EmissiveColorMap")) mat.SetTexture("_EmissiveColorMap", emissiveTex);
                if (mat.HasProperty("_UseEmissiveIntensity")) mat.SetFloat("_UseEmissiveIntensity", 1f);
                if (mat.HasProperty("_EmissiveIntensity")) mat.SetFloat("_EmissiveIntensity", spec.EmStrength);
                if (mat.HasProperty("_EmissiveColorLDR")) mat.SetColor("_EmissiveColorLDR", LinearToSrgbColor(spec.EmR, spec.EmG, spec.EmB, 1f));
                if (mat.HasProperty("_EmissiveColor"))
                    mat.SetColor("_EmissiveColor", new Color(spec.EmR * spec.EmStrength, spec.EmG * spec.EmStrength, spec.EmB * spec.EmStrength, 1f));
                if (mat.HasProperty("_EmissiveExposureWeight")) mat.SetFloat("_EmissiveExposureWeight", 0.85f);
                mat.EnableKeyword("_EMISSIVE_COLOR_MAP");
            }
            else
            {
                if (mat.HasProperty("_EmissiveColor")) mat.SetColor("_EmissiveColor", Color.black);
                if (mat.HasProperty("_EmissiveColorMap")) mat.SetTexture("_EmissiveColorMap", null);
                mat.DisableKeyword("_EMISSIVE_COLOR_MAP");
            }
        }

        private static void ApplyCommonNormalOcclusion(
            Material mat,
            SMBMaterialSpec spec,
            Texture2D normalTex,
            Texture2D occTex)
        {
            if (normalTex != null && mat.HasProperty("_BumpMap"))
            {
                mat.SetTexture("_BumpMap", normalTex);
                if (mat.HasProperty("_BumpScale")) mat.SetFloat("_BumpScale", spec.NormalScale);
                mat.EnableKeyword("_NORMALMAP");
            }
            else
            {
                if (mat.HasProperty("_BumpMap")) mat.SetTexture("_BumpMap", null);
                mat.DisableKeyword("_NORMALMAP");
            }

            if (occTex != null && mat.HasProperty("_OcclusionMap"))
            {
                mat.SetTexture("_OcclusionMap", occTex);
                if (mat.HasProperty("_OcclusionStrength")) mat.SetFloat("_OcclusionStrength", spec.OcclusionStrength);
                mat.EnableKeyword("_OCCLUSIONMAP");
            }
            else
            {
                if (mat.HasProperty("_OcclusionMap")) mat.SetTexture("_OcclusionMap", null);
                mat.DisableKeyword("_OCCLUSIONMAP");
            }
        }

        private static void ApplyStandardEmission(
            Material mat,
            SMBMaterialSpec spec,
            Texture2D emissiveTex,
            string mapProp,
            string colorProp)
        {
            bool hasEmission = spec.EmStrength > 0.001f &&
                               (spec.EmR > 0.001f || spec.EmG > 0.001f || spec.EmB > 0.001f || emissiveTex != null);
            if (hasEmission && mat.HasProperty(colorProp))
            {
                mat.EnableKeyword("_EMISSION");
                mat.globalIlluminationFlags = MaterialGlobalIlluminationFlags.RealtimeEmissive;
                if (mat.HasProperty(mapProp)) mat.SetTexture(mapProp, emissiveTex);

                Color emBase = QualitySettings.activeColorSpace == ColorSpace.Linear
                    ? new Color(spec.EmR, spec.EmG, spec.EmB, 1f)
                    : LinearToSrgbColor(spec.EmR, spec.EmG, spec.EmB, 1f);
                mat.SetColor(colorProp, new Color(
                    emBase.r * spec.EmStrength,
                    emBase.g * spec.EmStrength,
                    emBase.b * spec.EmStrength,
                    1f));
            }
            else if (mat.HasProperty(colorProp))
            {
                mat.DisableKeyword("_EMISSION");
                if (mat.HasProperty(mapProp)) mat.SetTexture(mapProp, null);
                mat.SetColor(colorProp, Color.black);
            }
        }

        private static bool ApplyVfxRendererSettings(GameObject root, List<SMBMaterialSpec> specs)
        {
            if (root == null || specs == null || specs.Count == 0)
                return false;

            HashSet<string> vfxMatNames = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            foreach (SMBMaterialSpec spec in specs)
            {
                if (spec.IsVfxLike())
                {
                    vfxMatNames.Add(spec.Name);
                    vfxMatNames.Add(SanitizeFilePart(spec.Name));
                }
            }
            if (vfxMatNames.Count == 0)
                return false;

            bool changed = false;
            foreach (Renderer r in root.GetComponentsInChildren<Renderer>(true))
            {
                if (r == null || r.sharedMaterials == null || r.sharedMaterials.Length == 0)
                    continue;
                bool hasAny = false;
                bool allVfx = true;
                foreach (Material m in r.sharedMaterials)
                {
                    if (m == null) continue;
                    hasAny = true;
                    if (!vfxMatNames.Contains(m.name))
                    {
                        allVfx = false;
                        break;
                    }
                }
                if (hasAny && allVfx)
                {
                    if (r.shadowCastingMode != ShadowCastingMode.Off)
                    {
                        r.shadowCastingMode = ShadowCastingMode.Off;
                        changed = true;
                    }
                    if (r.receiveShadows)
                    {
                        r.receiveShadows = false;
                        changed = true;
                    }
                }
            }
            return changed;
        }

        private static void SyncAnimatorAndPrefab(
            string fbxAssetPath,
            List<SMBMaterialSpec> specs,
            bool rebuildStatesInPlace,
            SMBSyncReport report)
        {
            UnityEngine.Object[] subAssets = AssetDatabase.LoadAllAssetsAtPath(fbxAssetPath);
            List<AnimationClip> clips = subAssets
                .OfType<AnimationClip>()
                .Where(c => c != null && !c.name.StartsWith("__preview__", StringComparison.OrdinalIgnoreCase))
                .OrderBy(c => c.name, StringComparer.OrdinalIgnoreCase)
                .ToList();

            report.ClipCount = clips.Count;

            string dir = Path.GetDirectoryName(fbxAssetPath).Replace("\\", "/");
            string stem = Path.GetFileNameWithoutExtension(fbxAssetPath);
            string controllerPath = dir + "/" + stem + "_Animator.controller";
            string prefabPath = dir + "/" + stem + ".prefab";

            AnimatorController controller = null;
            bool modified = false;

            if (clips.Count > 0)
            {
                report.ControllerPath = controllerPath;
                var clipByName = new Dictionary<string, AnimationClip>(StringComparer.OrdinalIgnoreCase);
                foreach (AnimationClip c in clips)
                    if (!clipByName.ContainsKey(c.name))
                        clipByName[c.name] = c;

                controller = AssetDatabase.LoadAssetAtPath<AnimatorController>(controllerPath);
                bool isNewController = controller == null;
                if (isNewController)
                    controller = AnimatorController.CreateAnimatorControllerAtPath(controllerPath);

                AnimatorStateMachine sm = controller.layers[0].stateMachine;
                modified |= isNewController;

                if (rebuildStatesInPlace && !isNewController)
                {
                    foreach (AnimatorStateTransition t in sm.anyStateTransitions.ToArray())
                        sm.RemoveAnyStateTransition(t);
                    foreach (ChildAnimatorState cs in sm.states.ToArray())
                        sm.RemoveState(cs.state);
                    for (int p = controller.parameters.Length - 1; p >= 0; p--)
                        controller.RemoveParameter(p);
                    modified = true;
                }

                var existingStates = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
                AnimationClip defaultClip = clips.FirstOrDefault(
                    c => c.name.IndexOf("idle", StringComparison.OrdinalIgnoreCase) >= 0) ?? clips[0];
                AnimatorState preferredDefault = null;

                foreach (ChildAnimatorState cs in sm.states)
                {
                    if (cs.state == null) continue;
                    existingStates.Add(cs.state.name);
                    if (clipByName.TryGetValue(cs.state.name, out AnimationClip matched))
                    {
                        if (cs.state.motion != matched)
                        {
                            cs.state.motion = matched;
                            modified = true;
                        }
                        if (matched == defaultClip)
                            preferredDefault = cs.state;
                    }
                }

                var existingParams = new HashSet<string>(controller.parameters.Select(p => p.name), StringComparer.Ordinal);
                int idx = sm.states.Length;

                foreach (AnimationClip clip in clips)
                {
                    if (existingStates.Contains(clip.name))
                        continue;

                    AnimatorState state = sm.AddState(clip.name, new Vector3(300f, idx * 70f, 0f));
                    idx++;
                    state.motion = clip;
                    existingStates.Add(clip.name);
                    modified = true;

                    if (clip == defaultClip)
                        preferredDefault = state;

                    if (!existingParams.Contains(clip.name))
                    {
                        controller.AddParameter(clip.name, AnimatorControllerParameterType.Trigger);
                        existingParams.Add(clip.name);
                    }

                    AnimatorStateTransition tr = sm.AddAnyStateTransition(state);
                    tr.hasExitTime = false;
                    tr.duration = 0.15f;
                    tr.canTransitionToSelf = true;
                    tr.AddCondition(AnimatorConditionMode.If, 0f, clip.name);
                }

                if ((isNewController || rebuildStatesInPlace || sm.defaultState == null) && preferredDefault != null)
                {
                    sm.defaultState = preferredDefault;
                    modified = true;
                }

                if (modified)
                    EditorUtility.SetDirty(controller);
            }

            GameObject fbxAsset = AssetDatabase.LoadAssetAtPath<GameObject>(fbxAssetPath);
            if (fbxAsset != null)
            {
                report.PrefabPath = prefabPath;
                GameObject existingPrefab = AssetDatabase.LoadAssetAtPath<GameObject>(prefabPath);
                if (existingPrefab == null)
                {
                    GameObject instance = (GameObject)PrefabUtility.InstantiatePrefab(fbxAsset);
                    try
                    {
                        if (controller != null)
                        {
                            Animator anim = instance.GetComponent<Animator>() ?? instance.AddComponent<Animator>();
                            anim.runtimeAnimatorController = controller;
                        }
                        ApplyVfxRendererSettings(instance, specs);
                        PrefabUtility.SaveAsPrefabAsset(instance, prefabPath);
                        modified = true;
                    }
                    finally
                    {
                        UnityEngine.Object.DestroyImmediate(instance);
                    }
                }
                else
                {
                    Animator prefabAnim = existingPrefab.GetComponent<Animator>();
                    bool needAnimFix = controller != null && (prefabAnim == null || prefabAnim.runtimeAnimatorController == null);
                    if (needAnimFix || rebuildStatesInPlace)
                    {
                        GameObject contents = PrefabUtility.LoadPrefabContents(prefabPath);
                        try
                        {
                            bool prefabChanged = false;
                            if (needAnimFix)
                            {
                                Animator anim = contents.GetComponent<Animator>() ?? contents.AddComponent<Animator>();
                                anim.runtimeAnimatorController = controller;
                                prefabChanged = true;
                            }
                            if (ApplyVfxRendererSettings(contents, specs))
                                prefabChanged = true;
                            if (prefabChanged)
                            {
                                PrefabUtility.SaveAsPrefabAsset(contents, prefabPath);
                                modified = true;
                            }
                        }
                        finally
                        {
                            PrefabUtility.UnloadPrefabContents(contents);
                        }
                    }
                }
            }

            if (modified)
            {
                AssetDatabase.SaveAssets();
                AssetDatabase.Refresh();
            }
        }
    }
}
#endif
