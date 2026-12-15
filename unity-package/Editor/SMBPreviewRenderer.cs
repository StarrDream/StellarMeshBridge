#if UNITY_EDITOR
using System;
using System.IO;
using System.Linq;
using UnityEditor;
using UnityEngine;

namespace StellarMeshBridge.Editor
{
    /// <summary>
    /// Renders clean multi-angle (2x2 studio sheet) or single-angle PNG previews of any
    /// imported Prefab/FBX directly inside Unity Editor using `PreviewRenderUtility`.
    /// Works across URP, HDRP, and Built-in RP on Unity 2022.3 LTS and Unity 6, enabling
    /// AI agents to visually inspect actual Unity rendering & animation frames.
    /// </summary>
    public static class SMBPreviewRenderer
    {
        public static bool RenderPreviewPng(
            string assetPath,
            string outputPngPath,
            out string error)
        {
            return RenderPreviewPng(
                assetPath,
                outputPngPath,
                1024,
                1024,
                true,
                35f,
                18f,
                null,
                0f,
                out error);
        }

        public static bool RenderPreviewPng(
            string assetPath,
            string outputPngPath,
            int width,
            int height,
            bool multiAngle,
            float yawDeg,
            float pitchDeg,
            string clipName,
            float normalizedTime,
            out string error)
        {
            error = "";
            if (string.IsNullOrEmpty(assetPath))
            {
                error = "assetPath 不能为空";
                return false;
            }

            GameObject asset = AssetDatabase.LoadAssetAtPath<GameObject>(assetPath);
            if (asset == null)
            {
                error = "未找到 GameObject/Prefab/Model 资产: " + assetPath;
                return false;
            }

            width = Mathf.Clamp(width, 256, 2048);
            height = Mathf.Clamp(height, 256, 2048);

            PreviewRenderUtility preview = null;
            GameObject instance = null;
            bool samplingStarted = false;

            try
            {
                preview = new PreviewRenderUtility();
                preview.camera.clearFlags = CameraClearFlags.SolidColor;
                preview.camera.backgroundColor = new Color(0.14f, 0.15f, 0.18f, 1f);
                preview.camera.fieldOfView = 32f;
                preview.camera.nearClipPlane = 0.01f;
                preview.camera.farClipPlane = 500f;
                preview.ambientColor = new Color(0.32f, 0.34f, 0.38f, 1f);

                if (preview.lights != null && preview.lights.Length > 0 && preview.lights[0] != null)
                {
                    preview.lights[0].intensity = 1.4f;
                    preview.lights[0].color = new Color(1.0f, 0.97f, 0.92f);
                    preview.lights[0].transform.rotation = Quaternion.Euler(42f, -35f, 0f);
                }
                if (preview.lights != null && preview.lights.Length > 1 && preview.lights[1] != null)
                {
                    preview.lights[1].intensity = 0.7f;
                    preview.lights[1].color = new Color(0.75f, 0.85f, 1.0f);
                    preview.lights[1].transform.rotation = Quaternion.Euler(20f, 145f, 0f);
                }

                instance = (GameObject)PrefabUtility.InstantiatePrefab(asset);
                if (instance == null)
                    instance = UnityEngine.Object.Instantiate(asset);

                instance.transform.position = Vector3.zero;
                instance.transform.rotation = Quaternion.identity;
                preview.AddSingleGO(instance);

                // Optional animation frame scrubbing for visual QA at any pose
                if (!string.IsNullOrEmpty(clipName))
                {
                    AnimationClip clip = FindAnimationClip(assetPath, clipName);
                    if (clip != null)
                    {
                        AnimationMode.StartAnimationMode();
                        samplingStarted = true;
                        AnimationMode.BeginSampling();
                        AnimationMode.SampleAnimationClip(instance, clip, Mathf.Clamp01(normalizedTime) * clip.length);
                        AnimationMode.EndSampling();
                    }
                }

                Bounds bounds = ComputeWorldBounds(instance);
                float radius = Mathf.Max(bounds.extents.magnitude, 0.15f);
                float dist = (radius / Mathf.Sin(preview.camera.fieldOfView * 0.5f * Mathf.Deg2Rad)) * 1.18f;

                Texture2D finalTex;
                if (multiAngle)
                {
                    int tileW = width / 2;
                    int tileH = height / 2;
                    finalTex = new Texture2D(tileW * 2, tileH * 2, TextureFormat.RGB24, false);

                    var views = new (float yaw, float pitch, int ox, int oy)[]
                    {
                        (35f,  18f, 0,     tileH), // Top-Left: Front 3/4
                        (215f, 18f, tileW, tileH), // Top-Right: Back 3/4
                        (90f,  10f, 0,     0),     // Bottom-Left: Side
                        (35f,  58f, tileW, 0),     // Bottom-Right: Top-Down 3/4
                    };

                    foreach (var v in views)
                    {
                        Texture2D tile = RenderSingleView(preview, bounds.center, dist, v.yaw, v.pitch, tileW, tileH);
                        try
                        {
                            finalTex.SetPixels(v.ox, v.oy, tileW, tileH, tile.GetPixels());
                        }
                        finally
                        {
                            UnityEngine.Object.DestroyImmediate(tile);
                        }
                    }
                    finalTex.Apply(false, false);
                }
                else
                {
                    finalTex = RenderSingleView(preview, bounds.center, dist, yawDeg, pitchDeg, width, height);
                }

                try
                {
                    string outDir = Path.GetDirectoryName(outputPngPath);
                    if (!string.IsNullOrEmpty(outDir))
                        Directory.CreateDirectory(outDir);
                    File.WriteAllBytes(outputPngPath, finalTex.EncodeToPNG());
                    return true;
                }
                finally
                {
                    UnityEngine.Object.DestroyImmediate(finalTex);
                }
            }
            catch (Exception exc)
            {
                error = exc.Message;
                return false;
            }
            finally
            {
                if (samplingStarted)
                {
                    try { AnimationMode.StopAnimationMode(); } catch (Exception) { }
                }
                if (instance != null)
                    UnityEngine.Object.DestroyImmediate(instance);
                if (preview != null)
                    preview.Cleanup();
            }
        }

        private static Texture2D RenderSingleView(
            PreviewRenderUtility preview,
            Vector3 target,
            float dist,
            float yawDeg,
            float pitchDeg,
            int w,
            int h)
        {
            Quaternion rot = Quaternion.Euler(pitchDeg, yawDeg, 0f);
            Vector3 offset = rot * (Vector3.forward * dist);
            preview.camera.transform.position = target + offset;
            preview.camera.transform.LookAt(target, Vector3.up);

            Rect rect = new Rect(0, 0, w, h);
            preview.BeginStaticPreview(rect);
            preview.camera.Render();
            return preview.EndStaticPreview();
        }

        private static Bounds ComputeWorldBounds(GameObject root)
        {
            Renderer[] renderers = root.GetComponentsInChildren<Renderer>(true);
            bool hasAny = false;
            Bounds bounds = new Bounds(Vector3.zero, Vector3.one * 0.5f);
            foreach (Renderer r in renderers)
            {
                if (r == null) continue;
                if (!hasAny)
                {
                    bounds = r.bounds;
                    hasAny = true;
                }
                else
                {
                    bounds.Encapsulate(r.bounds);
                }
            }
            return bounds;
        }

        private static AnimationClip FindAnimationClip(string assetPath, string clipName)
        {
            string fbxPath = assetPath;
            if (assetPath.EndsWith(".prefab", StringComparison.OrdinalIgnoreCase))
            {
                string cand = Path.ChangeExtension(assetPath, ".fbx");
                if (File.Exists(cand))
                    fbxPath = cand;
            }
            UnityEngine.Object[] subs = AssetDatabase.LoadAllAssetsAtPath(fbxPath);
            return subs.OfType<AnimationClip>()
                .FirstOrDefault(c => c != null && string.Equals(c.name, clipName, StringComparison.OrdinalIgnoreCase));
        }
    }
}
#endif
