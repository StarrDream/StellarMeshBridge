#if UNITY_EDITOR
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Threading;
using UnityEditor;
using UnityEngine;
using Debug = UnityEngine.Debug;

namespace StellarMeshBridge.Editor
{
    public sealed class SMBCliRunResult
    {
        public bool Ok;
        public int ExitCode;
        public string Stdout = "";
        public string Stderr = "";
        public string Error = "";
    }

    /// <summary>
    /// Runs StellarMeshBridge CLI (`StellarMeshBridge.exe` or `python app.py`) asynchronously
    /// without freezing the Unity Editor UI, then refreshes & syncs converted assets in `Assets/`.
    /// </summary>
    public static class SMBConverterRunner
    {
        public static bool IsBusy { get; private set; }
        public static string LastStatus { get; private set; } = "就绪";

        public static void ConvertIntoUnityAsync(
            string[] inputPaths,
            string outputAssetFolder,
            bool wrapInSubfolder,
            Action<SMBCliRunResult> onDone)
        {
            if (IsBusy)
            {
                onDone?.Invoke(new SMBCliRunResult { Ok = false, Error = "当前已有转换或安装任务正在运行。" });
                return;
            }

            bool isPy;
            string cli = SMBSettings.ResolveCliEntry(out isPy);
            if (string.IsNullOrEmpty(cli))
            {
                string msg = "未找到 StellarMeshBridge.exe 或 app.py，请在控制面板中指定 CLI 路径。";
                LastStatus = msg;
                onDone?.Invoke(new SMBCliRunResult { Ok = false, Error = msg });
                return;
            }

            string outFolder = string.IsNullOrWhiteSpace(outputAssetFolder) ? "Assets/Art/StellarMeshBridge" : outputAssetFolder.Trim();
            string projectRoot = Path.GetFullPath(Path.Combine(Application.dataPath, ".."));
            string fullOutDir = Path.IsPathRooted(outFolder)
                ? outFolder
                : Path.GetFullPath(Path.Combine(projectRoot, outFolder));
            Directory.CreateDirectory(fullOutDir);

            var argList = new List<string>();
            if (isPy)
                argList.Add(Quote(cli));
            argList.Add("--cli");
            argList.Add("--unity-plugin-mode");
            argList.Add("--json");
            if (!wrapInSubfolder)
                argList.Add("--no-subfolder");

            string blender = SMBSettings.ResolveBlenderExecutable();
            if (!string.IsNullOrEmpty(blender))
            {
                argList.Add("--blender");
                argList.Add(Quote(blender));
            }

            argList.Add("-i");
            foreach (string p in inputPaths)
                argList.Add(Quote(p));

            argList.Add("-o");
            argList.Add(Quote(fullOutDir));

            string exe = isPy ? "python" : cli;
            string args = string.Join(" ", argList);

            RunProcessAsync(exe, args, "正在转换模型到 Unity...", res =>
            {
                AssetDatabase.Refresh(ImportAssetOptions.ForceUpdate);
                if (res.Ok)
                {
                    LastStatus = "转换完成并已导入 Unity。";
                    Debug.Log("[StellarMeshBridge] 转换完成：\n" + res.Stdout);
                }
                else
                {
                    LastStatus = "转换失败：" + (string.IsNullOrEmpty(res.Error) ? res.Stderr : res.Error);
                    Debug.LogError("[StellarMeshBridge] 转换失败：\n" + res.Stderr + "\n" + res.Stdout);
                }
                onDone?.Invoke(res);
            });
        }

        public static void InstallSharedBlenderAsync(Action<SMBCliRunResult> onDone)
        {
            if (IsBusy)
            {
                onDone?.Invoke(new SMBCliRunResult { Ok = false, Error = "已有后台任务正在运行。" });
                return;
            }

            bool isPy;
            string cli = SMBSettings.ResolveCliEntry(out isPy);
            if (string.IsNullOrEmpty(cli))
            {
                onDone?.Invoke(new SMBCliRunResult { Ok = false, Error = "未找到 StellarMeshBridge.exe 或 app.py。" });
                return;
            }

            string exe = isPy ? "python" : cli;
            string args = (isPy ? Quote(cli) + " " : "") + "--install-blender --shared-blender --json";

            RunProcessAsync(exe, args, "正在下载并安装共享便携版 Blender 4.5 LTS（支持断点续传与国内镜像）...", res =>
            {
                LastStatus = res.Ok ? "便携版 Blender 4.5 LTS 安装完成！" : ("Blender 安装失败：" + res.Error);
                onDone?.Invoke(res);
            });
        }

        public static void SyncPromptFromGitHubAsync(Action<SMBCliRunResult> onDone)
        {
            bool isPy;
            string cli = SMBSettings.ResolveCliEntry(out isPy);
            if (string.IsNullOrEmpty(cli))
            {
                onDone?.Invoke(new SMBCliRunResult { Ok = false, Error = "未找到 StellarMeshBridge.exe 或 app.py。" });
                return;
            }

            string exe = isPy ? "python" : cli;
            string args = (isPy ? Quote(cli) + " " : "") + "--update-prompt --json";
            RunProcessAsync(exe, args, "正在从 GitHub 同步最新 Three.js 建模规范提示词...", onDone);
        }

        public static string ReadLatestPromptSync()
        {
            bool isPy;
            string cli = SMBSettings.ResolveCliEntry(out isPy);
            if (string.IsNullOrEmpty(cli))
                return null;

            string cliDir = Path.GetDirectoryName(cli);
            string mdPath = Path.Combine(cliDir, "prompts", "threejs_modeling_prompt.md");
            if (File.Exists(mdPath))
                return ExtractPromptBody(File.ReadAllText(mdPath, Encoding.UTF8));

            var psi = new ProcessStartInfo
            {
                FileName = isPy ? "python" : cli,
                Arguments = (isPy ? Quote(cli) + " " : "") + "--print-prompt",
                UseShellExecute = false,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
                CreateNoWindow = true,
                StandardOutputEncoding = Encoding.UTF8
            };
            using (var proc = Process.Start(psi))
            {
                string text = proc.StandardOutput.ReadToEnd();
                proc.WaitForExit(15000);
                return proc.ExitCode == 0 ? text.Trim() : null;
            }
        }

        private static string ExtractPromptBody(string mdText)
        {
            if (string.IsNullOrEmpty(mdText))
                return "";
            string norm = mdText.Replace("\r\n", "\n").Trim();
            int start = norm.IndexOf("```text\n", StringComparison.OrdinalIgnoreCase);
            if (start >= 0)
            {
                start += "```text\n".Length;
                int end = norm.LastIndexOf("\n```", StringComparison.Ordinal);
                if (end > start)
                    return norm.Substring(start, end - start).Trim();
            }
            return norm;
        }

        private static void RunProcessAsync(
            string fileName,
            string arguments,
            string statusMessage,
            Action<SMBCliRunResult> onDone)
        {
            IsBusy = true;
            LastStatus = statusMessage;

            ThreadPool.QueueUserWorkItem(_ =>
            {
                var result = new SMBCliRunResult();
                try
                {
                    var psi = new ProcessStartInfo
                    {
                        FileName = fileName,
                        Arguments = arguments,
                        UseShellExecute = false,
                        RedirectStandardOutput = true,
                        RedirectStandardError = true,
                        CreateNoWindow = true,
                        StandardOutputEncoding = Encoding.UTF8,
                        StandardErrorEncoding = Encoding.UTF8
                    };

                    var stdoutSb = new StringBuilder();
                    var stderrSb = new StringBuilder();

                    using (var proc = new Process { StartInfo = psi })
                    {
                        proc.OutputDataReceived += (s, e) => { if (e.Data != null) stdoutSb.AppendLine(e.Data); };
                        proc.ErrorDataReceived += (s, e) =>
                        {
                            if (e.Data != null)
                            {
                                stderrSb.AppendLine(e.Data);
                                LastStatus = e.Data;
                            }
                        };
                        proc.Start();
                        proc.BeginOutputReadLine();
                        proc.BeginErrorReadLine();
                        proc.WaitForExit();

                        result.ExitCode = proc.ExitCode;
                        result.Stdout = stdoutSb.ToString().Trim();
                        result.Stderr = stderrSb.ToString().Trim();
                        result.Ok = proc.ExitCode == 0;
                        if (!result.Ok)
                            result.Error = string.IsNullOrEmpty(result.Stderr) ? $"退出码 {proc.ExitCode}" : result.Stderr;
                    }
                }
                catch (Exception exc)
                {
                    result.Ok = false;
                    result.Error = exc.Message;
                }

                EditorApplication.delayCall += () =>
                {
                    IsBusy = false;
                    onDone?.Invoke(result);
                };
            });
        }

        private static string Quote(string s)
        {
            if (string.IsNullOrEmpty(s))
                return "\"\"";
            return "\"" + s.Replace("\"", "\\\"") + "\"";
        }
    }
}
#endif
