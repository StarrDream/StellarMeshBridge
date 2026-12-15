#if UNITY_EDITOR
using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.IO;
using System.Net;
using System.Text;
using System.Threading;
using UnityEditor;
using UnityEngine;

namespace StellarMeshBridge.Editor
{
    /// <summary>
    /// Lightweight localhost-only HTTP bridge (`127.0.0.1:28461`) enabling AI agents,
    /// StellarMeshBridge MCP Server, and external CLIs to:
    ///   - GET  /health   : query Unity version, project path, active render pipeline
    ///   - POST /refresh  : refresh AssetDatabase and sync PBR/Shaders/Animator/Prefab
    ///   - POST /preview  : render multi-angle studio PNG preview for AI visual QA
    ///   - POST /resync   : resync all StellarMeshBridge models for current pipeline
    /// Safely shuts down on AssemblyReload and Editor quit so ports never leak.
    /// </summary>
    [InitializeOnLoad]
    public static class SMBEditorBridge
    {
        private sealed class BridgeJob
        {
            public string Path;
            public string Body;
            public readonly ManualResetEventSlim Done = new ManualResetEventSlim(false);
            public int StatusCode = 200;
            public string ResponseJson = "{}";
        }

        private static HttpListener _listener;
        private static Thread _thread;
        private static volatile bool _running;
        private static readonly ConcurrentQueue<BridgeJob> MainThreadQueue = new ConcurrentQueue<BridgeJob>();

        public static bool IsRunning => _running;
        public static string LastError { get; private set; } = "";

        static SMBEditorBridge()
        {
            EditorApplication.update += ProcessMainThreadJobs;
            AssemblyReloadEvents.beforeAssemblyReload += Stop;
            EditorApplication.quitting += Stop;

            if (SMBSettings.BridgeEnabled)
            {
                EditorApplication.delayCall += Start;
            }
        }

        public static void Start()
        {
            if (_running)
                return;

            LastError = "";
            int port = SMBSettings.BridgePort;
            try
            {
                _listener = new HttpListener();
                _listener.Prefixes.Add($"http://127.0.0.1:{port}/");
                _listener.Start();
                _running = true;

                _thread = new Thread(ListenLoop)
                {
                    IsBackground = true,
                    Name = "StellarMeshBridge.EditorBridge"
                };
                _thread.Start();
            }
            catch (Exception exc)
            {
                LastError = exc.Message;
                _running = false;
                try { _listener?.Close(); } catch (Exception) { }
                _listener = null;
            }
        }

        public static void Stop()
        {
            _running = false;
            try { _listener?.Stop(); } catch (Exception) { }
            try { _listener?.Close(); } catch (Exception) { }
            _listener = null;
        }

        public static void Restart()
        {
            Stop();
            if (SMBSettings.BridgeEnabled)
                Start();
        }

        private static void ListenLoop()
        {
            while (_running && _listener != null)
            {
                HttpListenerContext ctx;
                try
                {
                    ctx = _listener.GetContext();
                }
                catch (Exception)
                {
                    break;
                }

                ThreadPool.QueueUserWorkItem(_ => HandleRequest(ctx));
            }
        }

        private static void HandleRequest(HttpListenerContext ctx)
        {
            try
            {
                string reqPath = ctx.Request.Url?.AbsolutePath ?? "/";
                string reqBody = "";
                if (ctx.Request.HasEntityBody)
                {
                    using (var sr = new StreamReader(ctx.Request.InputStream, Encoding.UTF8))
                        reqBody = sr.ReadToEnd();
                }

                var job = new BridgeJob { Path = reqPath, Body = reqBody };
                MainThreadQueue.Enqueue(job);

                if (!job.Done.Wait(TimeSpan.FromSeconds(45)))
                {
                    WriteJson(ctx.Response, 504, "{\"ok\":false,\"error\":\"Unity 主线程处理超时\"}");
                    return;
                }
                WriteJson(ctx.Response, job.StatusCode, job.ResponseJson);
            }
            catch (Exception exc)
            {
                try
                {
                    WriteJson(ctx.Response, 500, "{\"ok\":false,\"error\":" + SMBMiniJson.Escape(exc.Message) + "}");
                }
                catch (Exception) { }
            }
        }

        private static void WriteJson(HttpListenerResponse resp, int statusCode, string json)
        {
            byte[] bytes = Encoding.UTF8.GetBytes(json ?? "{}");
            resp.StatusCode = statusCode;
            resp.ContentType = "application/json; charset=utf-8";
            resp.ContentLength64 = bytes.Length;
            resp.OutputStream.Write(bytes, 0, bytes.Length);
            resp.OutputStream.Close();
        }

        private static void ProcessMainThreadJobs()
        {
            while (MainThreadQueue.TryDequeue(out BridgeJob job))
            {
                try
                {
                    ExecuteOnMainThread(job);
                }
                catch (Exception exc)
                {
                    job.StatusCode = 500;
                    job.ResponseJson = "{\"ok\":false,\"error\":" + SMBMiniJson.Escape(exc.Message) + "}";
                }
                finally
                {
                    job.Done.Set();
                }
            }
        }

        private static void ExecuteOnMainThread(BridgeJob job)
        {
            string path = (job.Path ?? "/").TrimEnd('/').ToLowerInvariant();
            var payload = SMBMiniJson.Parse(job.Body) as Dictionary<string, object>;

            if (path == "" || path == "/health")
            {
                string projectRoot = Path.GetFullPath(Path.Combine(Application.dataPath, "..")).Replace("\\", "/");
                string dataPath = Application.dataPath.Replace("\\", "/");
                string pipeline = SMBSettings.DetectPipeline().ToString();
                job.ResponseJson = "{" +
                    "\"ok\":true," +
                    "\"plugin_version\":" + SMBMiniJson.Escape(SMBSettings.PluginVersion) + "," +
                    "\"unity_version\":" + SMBMiniJson.Escape(Application.unityVersion) + "," +
                    "\"project_name\":" + SMBMiniJson.Escape(Application.productName) + "," +
                    "\"project_root\":" + SMBMiniJson.Escape(projectRoot) + "," +
                    "\"assets_path\":" + SMBMiniJson.Escape(dataPath) + "," +
                    "\"pipeline\":" + SMBMiniJson.Escape(pipeline) + "," +
                    "\"color_space\":" + SMBMiniJson.Escape(QualitySettings.activeColorSpace.ToString()) + "," +
                    "\"output_folder\":" + SMBMiniJson.Escape(SMBSettings.OutputAssetFolder) +
                    "}";
                return;
            }

            if (path == "/refresh")
            {
                string rawAssetPath = GetStr(payload, "asset_path", "");
                bool force = GetBool(payload, "force", false);

                AssetDatabase.Refresh(ImportAssetOptions.ForceUpdate);

                if (string.IsNullOrEmpty(rawAssetPath))
                {
                    job.ResponseJson = "{\"ok\":true,\"refreshed\":true,\"pipeline\":" +
                                       SMBMiniJson.Escape(SMBSettings.DetectPipeline().ToString()) + "}";
                    return;
                }

                string assetPath = NormalizeToAssetPath(rawAssetPath);
                SMBSyncReport rep = SMBAssetBuilder.SyncAsset(assetPath, rebuildStatesInPlace: force, forceUpdateMaterials: force);
                job.StatusCode = rep.Ok ? 200 : 400;
                job.ResponseJson = "{" +
                    "\"ok\":" + (rep.Ok ? "true" : "false") + "," +
                    "\"asset_path\":" + SMBMiniJson.Escape(rep.FbxAssetPath) + "," +
                    "\"pipeline\":" + SMBMiniJson.Escape(rep.Pipeline) + "," +
                    "\"material_count\":" + rep.MaterialCount + "," +
                    "\"clip_count\":" + rep.ClipCount + "," +
                    "\"controller_path\":" + SMBMiniJson.Escape(rep.ControllerPath) + "," +
                    "\"prefab_path\":" + SMBMiniJson.Escape(rep.PrefabPath) + "," +
                    "\"error\":" + SMBMiniJson.Escape(rep.Error) +
                    "}";
                return;
            }

            if (path == "/resync")
            {
                SMBAssetBuilder.ResyncAllManagedModels();
                job.ResponseJson = "{\"ok\":true,\"pipeline\":" +
                                   SMBMiniJson.Escape(SMBSettings.DetectPipeline().ToString()) + "}";
                return;
            }

            if (path == "/preview")
            {
                string rawAssetPath = GetStr(payload, "asset_path", "");
                string outPng = GetStr(payload, "output_png", "");
                int width = (int)GetNum(payload, "width", 1024);
                int height = (int)GetNum(payload, "height", 1024);
                bool multiAngle = GetBool(payload, "multi_angle", true);
                float yaw = (float)GetNum(payload, "yaw", 35.0);
                float pitch = (float)GetNum(payload, "pitch", 18.0);
                string clipName = GetStr(payload, "clip_name", "");
                float normTime = (float)GetNum(payload, "normalized_time", 0.0);

                string assetPath = NormalizeToAssetPath(rawAssetPath);
                if (string.IsNullOrEmpty(outPng))
                {
                    outPng = Path.Combine(Path.GetTempPath(), "smb_preview_" + Path.GetFileNameWithoutExtension(assetPath) + ".png");
                }

                bool ok = SMBPreviewRenderer.RenderPreviewPng(
                    assetPath, outPng, width, height, multiAngle, yaw, pitch, clipName, normTime, out string err);

                job.StatusCode = ok ? 200 : 400;
                job.ResponseJson = "{" +
                    "\"ok\":" + (ok ? "true" : "false") + "," +
                    "\"asset_path\":" + SMBMiniJson.Escape(assetPath) + "," +
                    "\"output_png\":" + SMBMiniJson.Escape(outPng.Replace("\\", "/")) + "," +
                    "\"pipeline\":" + SMBMiniJson.Escape(SMBSettings.DetectPipeline().ToString()) + "," +
                    "\"error\":" + SMBMiniJson.Escape(err) +
                    "}";
                return;
            }

            job.StatusCode = 404;
            job.ResponseJson = "{\"ok\":false,\"error\":\"Unknown endpoint: " + path + "\"}";
        }

        private static string NormalizeToAssetPath(string path)
        {
            if (string.IsNullOrEmpty(path))
                return "";
            string norm = path.Trim().Replace("\\", "/");
            if (norm.StartsWith("Assets/", StringComparison.OrdinalIgnoreCase))
                return norm;
            string dataPath = Application.dataPath.Replace("\\", "/");
            if (norm.StartsWith(dataPath, StringComparison.OrdinalIgnoreCase))
                return "Assets" + norm.Substring(dataPath.Length);
            return norm;
        }

        private static string GetStr(Dictionary<string, object> d, string key, string defVal)
        {
            if (d != null && d.TryGetValue(key, out object v) && v is string s)
                return s;
            return defVal;
        }

        private static bool GetBool(Dictionary<string, object> d, string key, bool defVal)
        {
            if (d != null && d.TryGetValue(key, out object v) && v is bool b)
                return b;
            return defVal;
        }

        private static double GetNum(Dictionary<string, object> d, string key, double defVal)
        {
            if (d != null && d.TryGetValue(key, out object v))
            {
                if (v is double dv) return dv;
                if (v is int iv) return iv;
                if (v is float fv) return fv;
            }
            return defVal;
        }
    }
}
#endif
