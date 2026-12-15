#if UNITY_EDITOR
using System;
using System.IO;
using UnityEditor;
using UnityEngine;
using UnityEngine.Rendering;

namespace StellarMeshBridge.Editor
{
    public enum SMBPipelineKind
    {
        BuiltIn,
        URP,
        HDRP
    }

    public static class SMBSettings
    {
        public const string PluginVersion = "1.7.0";
        public const string ShadersFolder = "Assets/StellarMeshBridge/GeneratedShaders";

        private const string PrefPrefix = "StellarMeshBridge_";
        private const string KeyCliPath = PrefPrefix + "CliPath";
        private const string KeyBlenderPath = PrefPrefix + "BlenderPath";
        private const string KeyOutputDir = PrefPrefix + "OutputDir";
        private const string KeyWatchEnabled = PrefPrefix + "WatchEnabled";
        private const string KeyWatchFolder = PrefPrefix + "WatchFolder";
        private const string KeyBridgeEnabled = PrefPrefix + "BridgeEnabled";
        private const string KeyBridgePort = PrefPrefix + "BridgePort";
        private const string KeyAutoLoop = PrefPrefix + "AutoLoop";
        private const string KeyWrapInFolder = PrefPrefix + "WrapInFolder";

        public static string CliPath
        {
            get => EditorPrefs.GetString(KeyCliPath, "");
            set => EditorPrefs.SetString(KeyCliPath, value ?? "");
        }

        public static string BlenderPath
        {
            get => EditorPrefs.GetString(KeyBlenderPath, "");
            set => EditorPrefs.SetString(KeyBlenderPath, value ?? "");
        }

        public static string OutputAssetFolder
        {
            get => EditorPrefs.GetString(KeyOutputDir, "Assets/Art/StellarMeshBridge");
            set => EditorPrefs.SetString(KeyOutputDir, string.IsNullOrWhiteSpace(value) ? "Assets/Art/StellarMeshBridge" : value.Trim().Replace("\\", "/"));
        }

        public static bool WatchEnabled
        {
            get => EditorPrefs.GetBool(KeyWatchEnabled, false);
            set => EditorPrefs.SetBool(KeyWatchEnabled, value);
        }

        public static string WatchFolder
        {
            get => EditorPrefs.GetString(KeyWatchFolder, "Assets/RawModels");
            set => EditorPrefs.SetString(KeyWatchFolder, string.IsNullOrWhiteSpace(value) ? "Assets/RawModels" : value.Trim().Replace("\\", "/"));
        }

        public static bool BridgeEnabled
        {
            get => EditorPrefs.GetBool(KeyBridgeEnabled, true);
            set => EditorPrefs.SetBool(KeyBridgeEnabled, value);
        }

        public static int BridgePort
        {
            get => Mathf.Clamp(EditorPrefs.GetInt(KeyBridgePort, 28461), 1024, 65535);
            set => EditorPrefs.SetInt(KeyBridgePort, Mathf.Clamp(value, 1024, 65535));
        }

        public static bool AutoLoopAnimations
        {
            get => EditorPrefs.GetBool(KeyAutoLoop, true);
            set => EditorPrefs.SetBool(KeyAutoLoop, value);
        }

        public static bool WrapInSubfolder
        {
            get => EditorPrefs.GetBool(KeyWrapInFolder, true);
            set => EditorPrefs.SetBool(KeyWrapInFolder, value);
        }

        /// <summary>
        /// Detect active Render Pipeline safely on both Unity 2022.3 LTS and Unity 6 (6000.x).
        /// Checks QualitySettings.renderPipeline override before default GraphicsSettings pipeline.
        /// </summary>
        public static SMBPipelineKind DetectPipeline()
        {
            RenderPipelineAsset rp = QualitySettings.renderPipeline;
            if (rp == null)
            {
#if UNITY_6000_0_OR_NEWER
                rp = GraphicsSettings.defaultRenderPipeline;
#else
                rp = GraphicsSettings.currentRenderPipeline;
#endif
            }

            if (rp != null)
            {
                string typeName = rp.GetType().Name;
                if (typeName.IndexOf("Universal", StringComparison.OrdinalIgnoreCase) >= 0)
                    return SMBPipelineKind.URP;
                if (typeName.IndexOf("HD", StringComparison.OrdinalIgnoreCase) >= 0 ||
                    typeName.IndexOf("HighDefinition", StringComparison.OrdinalIgnoreCase) >= 0)
                    return SMBPipelineKind.HDRP;
            }
            return SMBPipelineKind.BuiltIn;
        }

        public static string GetSharedPortableRoot()
        {
            string localApp = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
            if (string.IsNullOrEmpty(localApp))
                localApp = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
            return Path.Combine(localApp, "StellarMeshBridge", "blender_runtime");
        }

        /// <summary>
        /// Auto-locate StellarMeshBridge.exe or source app.py if CliPath is not manually set.
        /// </summary>
        public static string ResolveCliEntry(out bool isPythonScript)
        {
            isPythonScript = false;
            string saved = CliPath;
            if (!string.IsNullOrEmpty(saved) && File.Exists(saved))
            {
                isPythonScript = saved.EndsWith(".py", StringComparison.OrdinalIgnoreCase);
                return saved;
            }

            string projectRoot = Path.GetFullPath(Path.Combine(Application.dataPath, ".."));
            string[] candidates = new[]
            {
                Path.Combine(projectRoot, "StellarMeshBridge.exe"),
                Path.Combine(projectRoot, "Tools", "StellarMeshBridge.exe"),
                Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "StellarMeshBridge", "StellarMeshBridge.exe"),
                @"C:\GitProject\StellarMeshBridge\dist\StellarMeshBridge.exe",
                @"C:\GitProject\StellarMeshBridge\app.py",
                Path.GetFullPath(Path.Combine(projectRoot, "..", "StellarMeshBridge", "app.py")),
                Path.GetFullPath(Path.Combine(projectRoot, "..", "StellarMeshBridge", "dist", "StellarMeshBridge.exe")),
            };

            // Also check parent directory of local UPM package (e.g. file:../StellarMeshBridge/unity-package)
            var pkgInfo = UnityEditor.PackageManager.PackageInfo.FindForAssembly(typeof(SMBSettings).Assembly);
            if (pkgInfo != null && !string.IsNullOrEmpty(pkgInfo.resolvedPath))
            {
                string repoRoot = Path.GetFullPath(Path.Combine(pkgInfo.resolvedPath, ".."));
                string repoApp = Path.Combine(repoRoot, "app.py");
                string repoExe = Path.Combine(repoRoot, "dist", "StellarMeshBridge.exe");
                if (File.Exists(repoExe))
                {
                    isPythonScript = false;
                    return repoExe;
                }
                if (File.Exists(repoApp))
                {
                    isPythonScript = true;
                    return repoApp;
                }
            }

            foreach (string c in candidates)
            {
                if (!string.IsNullOrEmpty(c) && File.Exists(c))
                {
                    isPythonScript = c.EndsWith(".py", StringComparison.OrdinalIgnoreCase);
                    return c;
                }
            }

            return null;
        }

        public static string ResolveBlenderExecutable()
        {
            string saved = BlenderPath;
            if (!string.IsNullOrEmpty(saved) && File.Exists(saved))
                return saved;

            string sharedRoot = GetSharedPortableRoot();
            string foundShared = FindBlenderInRoot(sharedRoot);
            if (!string.IsNullOrEmpty(foundShared))
                return foundShared;

            bool isPy;
            string cli = ResolveCliEntry(out isPy);
            if (!string.IsNullOrEmpty(cli))
            {
                string cliDir = Path.GetDirectoryName(cli);
                string localFound = FindBlenderInRoot(Path.Combine(cliDir, "blender_runtime"));
                if (!string.IsNullOrEmpty(localFound))
                    return localFound;
            }

            foreach (string drive in new[] { "C:", "D:", "E:" })
            {
                string bf = drive + @"\Program Files\Blender Foundation";
                if (!Directory.Exists(bf))
                    continue;
                string[] dirs = Directory.GetDirectories(bf, "Blender*");
                Array.Sort(dirs, StringComparer.OrdinalIgnoreCase);
                Array.Reverse(dirs);
                foreach (string d in dirs)
                {
                    string exe = Path.Combine(d, "blender.exe");
                    if (File.Exists(exe))
                        return exe;
                }
            }
            return null;
        }

        private static string FindBlenderInRoot(string root)
        {
            if (string.IsNullOrEmpty(root) || !Directory.Exists(root))
                return null;
            string direct = Path.Combine(root, "blender.exe");
            if (File.Exists(direct))
                return direct;
            try
            {
                string[] hits = Directory.GetFiles(root, "blender.exe", SearchOption.AllDirectories);
                if (hits.Length > 0)
                {
                    Array.Sort(hits, StringComparer.OrdinalIgnoreCase);
                    return hits[hits.Length - 1];
                }
            }
            catch (Exception) { }
            return null;
        }
    }
}
#endif
