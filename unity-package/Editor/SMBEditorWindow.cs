#if UNITY_EDITOR
using System;
using System.IO;
using UnityEditor;
using UnityEngine;

namespace StellarMeshBridge.Editor
{
    /// <summary>
    /// Unity Editor Control Panel (`Tools/StellarMeshBridge/Control Panel`).
    /// Provides drag-and-drop GLB/GLTF/OBJ -> Unity conversion, shared Blender 4.5 LTS
    /// installer, pipeline resync, preview screenshot generator, prompt manager, and
    /// AI / MCP Editor Bridge controls.
    /// </summary>
    public sealed class SMBEditorWindow : EditorWindow
    {
        private Vector2 _scroll;
        private string _logMessage = "";
        private int _cachedLegacyScriptCount;
        private double _lastLegacyScanTime = -99.0;

        private void OnEnable()
        {
            RefreshLegacyCount();
        }

        private void OnFocus()
        {
            RefreshLegacyCount();
        }

        private void RefreshLegacyCount()
        {
            _cachedLegacyScriptCount = SMBAssetBuilder.FindLegacyAutoAnimatorScripts().Count;
            _lastLegacyScanTime = EditorApplication.timeSinceStartup;
        }

        [MenuItem("Tools/StellarMeshBridge/Control Panel", priority = 1)]
        public static void Open()
        {
            var win = GetWindow<SMBEditorWindow>("StellarMeshBridge");
            win.minSize = new Vector2(480f, 560f);
            win.Show();
        }

        private void OnGUI()
        {
            _scroll = EditorGUILayout.BeginScrollView(_scroll);

            DrawHeader();
            EditorGUILayout.Space(6f);
            DrawEnvironmentSection();
            EditorGUILayout.Space(6f);
            DrawConvertSection();
            EditorGUILayout.Space(6f);
            DrawPipelineToolsSection();
            EditorGUILayout.Space(6f);
            DrawAiBridgeSection();
            EditorGUILayout.Space(6f);
            DrawPromptSection();

            if (!string.IsNullOrEmpty(_logMessage))
            {
                EditorGUILayout.Space(6f);
                EditorGUILayout.HelpBox(_logMessage, MessageType.Info);
            }

            EditorGUILayout.EndScrollView();

            if (SMBConverterRunner.IsBusy)
                Repaint();
        }

        private void DrawHeader()
        {
            SMBPipelineKind pipeline = SMBSettings.DetectPipeline();
            EditorGUILayout.BeginVertical(EditorStyles.helpBox);
            EditorGUILayout.LabelField($"StellarMeshBridge Unity Plugin v{SMBSettings.PluginVersion}", EditorStyles.boldLabel);
            EditorGUILayout.LabelField(
                $"Unity {Application.unityVersion}  |  当前管线: {pipeline}  |  色彩空间: {QualitySettings.activeColorSpace}",
                EditorStyles.miniLabel);
            EditorGUILayout.EndVertical();
        }

        private void DrawEnvironmentSection()
        {
            EditorGUILayout.BeginVertical(EditorStyles.helpBox);
            EditorGUILayout.LabelField("1. 转换引擎与共享便携 Blender 环境", EditorStyles.boldLabel);

            bool isPy;
            string cli = SMBSettings.ResolveCliEntry(out isPy);
            string blender = SMBSettings.ResolveBlenderExecutable();

            EditorGUILayout.BeginHorizontal();
            string newCli = EditorGUILayout.TextField("CLI 路径 (exe / app.py)", string.IsNullOrEmpty(SMBSettings.CliPath) ? (cli ?? "") : SMBSettings.CliPath);
            if (newCli != SMBSettings.CliPath && !string.Equals(newCli, cli, StringComparison.Ordinal))
                SMBSettings.CliPath = newCli;
            if (GUILayout.Button("选择", GUILayout.Width(54f)))
            {
                string picked = EditorUtility.OpenFilePanel("选择 StellarMeshBridge.exe 或 app.py", "", "exe,py");
                if (!string.IsNullOrEmpty(picked))
                    SMBSettings.CliPath = picked;
            }
            EditorGUILayout.EndHorizontal();

            EditorGUILayout.BeginHorizontal();
            string newBlender = EditorGUILayout.TextField("Blender 路径 (自动探测)", string.IsNullOrEmpty(SMBSettings.BlenderPath) ? (blender ?? "") : SMBSettings.BlenderPath);
            if (newBlender != SMBSettings.BlenderPath && !string.Equals(newBlender, blender, StringComparison.Ordinal))
                SMBSettings.BlenderPath = newBlender;
            if (GUILayout.Button("选择", GUILayout.Width(54f)))
            {
                string picked = EditorUtility.OpenFilePanel("选择 blender.exe", "", "exe");
                if (!string.IsNullOrEmpty(picked))
                    SMBSettings.BlenderPath = picked;
            }
            EditorGUILayout.EndHorizontal();

            if (string.IsNullOrEmpty(blender))
            {
                EditorGUILayout.HelpBox("未检测到 Blender。点击下方按钮一键安装全局共享便携版 Blender 4.5 LTS（支持断点续传与国内镜像，所有 Unity 项目共享一份）。", MessageType.Warning);
            }
            else
            {
                EditorGUILayout.LabelField("已就绪: " + blender, EditorStyles.miniLabel);
            }

            GUI.enabled = !SMBConverterRunner.IsBusy;
            if (GUILayout.Button("一键安装全局共享便携版 Blender 4.5 LTS"))
            {
                SMBConverterRunner.InstallSharedBlenderAsync(res =>
                {
                    _logMessage = res.Ok ? "全局共享便携版 Blender 4.5 LTS 安装完成！" : ("安装失败: " + res.Error);
                    Repaint();
                });
            }
            GUI.enabled = true;
            EditorGUILayout.EndVertical();
        }

        private void DrawConvertSection()
        {
            EditorGUILayout.BeginVertical(EditorStyles.helpBox);
            EditorGUILayout.LabelField("2. 拖拽模型一键转入 Unity（零脚本重编译）", EditorStyles.boldLabel);

            SMBSettings.OutputAssetFolder = EditorGUILayout.TextField("输出目录 (Assets/...)", SMBSettings.OutputAssetFolder);
            SMBSettings.WrapInSubfolder = EditorGUILayout.Toggle("按模型名建立独立子目录", SMBSettings.WrapInSubfolder);
            SMBSettings.AutoLoopAnimations = EditorGUILayout.Toggle("自动勾选 Idle/Loop 动画循环", SMBSettings.AutoLoopAnimations);

            EditorGUILayout.Space(4f);
            Rect dropRect = GUILayoutUtility.GetRect(0f, 64f, GUILayout.ExpandWidth(true));
            GUI.Box(dropRect, SMBConverterRunner.IsBusy
                ? SMBConverterRunner.LastStatus
                : "将 .glb / .gltf / .obj / .fbx 文件或文件夹直接拖到此处\n自动高保真转换并生成管线自适应 PBR 材质、Shader、Animator 与 Prefab",
                EditorStyles.centeredGreyMiniLabel);

            HandleDragAndDrop(dropRect);

            EditorGUILayout.BeginHorizontal();
            GUI.enabled = !SMBConverterRunner.IsBusy;
            if (GUILayout.Button("选择模型文件转换"))
            {
                string picked = EditorUtility.OpenFilePanel("选择 3D 模型文件", "", "glb,gltf,obj,fbx");
                if (!string.IsNullOrEmpty(picked))
                {
                    SMBConverterRunner.ConvertIntoUnityAsync(
                        new[] { picked },
                        SMBSettings.OutputAssetFolder,
                        SMBSettings.WrapInSubfolder,
                        res =>
                        {
                            _logMessage = res.Ok ? "转换并导入完成！" : ("转换失败: " + res.Error);
                            Repaint();
                        });
                }
            }
            if (GUILayout.Button("选择文件夹批量转换"))
            {
                string folder = EditorUtility.OpenFolderPanel("选择包含 3D 模型的文件夹", "", "");
                if (!string.IsNullOrEmpty(folder))
                {
                    SMBConverterRunner.ConvertIntoUnityAsync(
                        new[] { folder },
                        SMBSettings.OutputAssetFolder,
                        SMBSettings.WrapInSubfolder,
                        res =>
                        {
                            _logMessage = res.Ok ? "批量转换并导入完成！" : ("批量转换失败: " + res.Error);
                            Repaint();
                        });
                }
            }
            GUI.enabled = true;
            EditorGUILayout.EndHorizontal();

            EditorGUILayout.Space(4f);
            SMBSettings.WatchEnabled = EditorGUILayout.Toggle("自动监听原始模型目录", SMBSettings.WatchEnabled);
            if (SMBSettings.WatchEnabled)
            {
                SMBSettings.WatchFolder = EditorGUILayout.TextField("监听目录 (Assets/...)", SMBSettings.WatchFolder);
            }
            EditorGUILayout.EndVertical();
        }

        private void HandleDragAndDrop(Rect dropRect)
        {
            Event evt = Event.current;
            if (!dropRect.Contains(evt.mousePosition))
                return;

            if (evt.type == EventType.DragUpdated || evt.type == EventType.DragPerform)
            {
                DragAndDrop.visualMode = DragAndDropVisualMode.Copy;
                if (evt.type == EventType.DragPerform)
                {
                    DragAndDrop.AcceptDrag();
                    string[] paths = DragAndDrop.paths;
                    if (paths != null && paths.Length > 0 && !SMBConverterRunner.IsBusy)
                    {
                        SMBConverterRunner.ConvertIntoUnityAsync(
                            paths,
                            SMBSettings.OutputAssetFolder,
                            SMBSettings.WrapInSubfolder,
                            res =>
                            {
                                _logMessage = res.Ok ? $"已转换 {paths.Length} 项并同步到 Unity！" : ("转换失败: " + res.Error);
                                Repaint();
                            });
                    }
                }
                evt.Use();
            }
        }

        private void DrawPipelineToolsSection()
        {
            EditorGUILayout.BeginVertical(EditorStyles.helpBox);
            EditorGUILayout.LabelField("3. 管线材质同步与渲染预览自检", EditorStyles.boldLabel);

            if (EditorApplication.timeSinceStartup - _lastLegacyScanTime > 10.0)
                RefreshLegacyCount();

            if (_cachedLegacyScriptCount > 0)
            {
                EditorGUILayout.HelpBox(
                    $"检测到工程中存在 {_cachedLegacyScriptCount} 个旧版单模型 *_AutoAnimator.cs 脚本。为避免冲突，插件已自动跳过对应模型；点击下方按钮清理后即可切换为插件统一管理（零重编译）。",
                    MessageType.Warning);
                if (GUILayout.Button($"一键清理 {_cachedLegacyScriptCount} 个旧版 *_AutoAnimator.cs 脚本"))
                {
                    int n = SMBAssetBuilder.CleanupLegacyAutoAnimatorScripts();
                    RefreshLegacyCount();
                    _logMessage = $"已清理 {n} 个旧版 *_AutoAnimator.cs 脚本，现由 UPM 插件统一接管。";
                }
            }

            EditorGUILayout.BeginHorizontal();
            if (GUILayout.Button("按当前管线重新同步全部模型"))
            {
                SMBAssetBuilder.ResyncAllManagedModels();
                _logMessage = $"已按当前管线 ({SMBSettings.DetectPipeline()}) 重新同步工程内所有受管模型。";
            }
            if (GUILayout.Button("为选中模型渲染 4 视角预览图"))
            {
                string selectedPath = Selection.activeObject != null ? AssetDatabase.GetAssetPath(Selection.activeObject) : "";
                if (string.IsNullOrEmpty(selectedPath))
                {
                    _logMessage = "请先在 Project 窗口中选中一个 .prefab 或 .fbx 资产。";
                }
                else
                {
                    string outPng = Path.Combine(Path.GetTempPath(), Path.GetFileNameWithoutExtension(selectedPath) + "_unity_preview.png");
                    bool ok = SMBPreviewRenderer.RenderPreviewPng(selectedPath, outPng, 1024, 1024, true, 35f, 18f, null, 0f, out string err);
                    if (ok)
                    {
                        _logMessage = "已生成 Unity 4 视角渲染预览图: " + outPng;
                        EditorUtility.RevealInFinder(outPng);
                    }
                    else
                    {
                        _logMessage = "预览渲染失败: " + err;
                    }
                }
            }
            EditorGUILayout.EndHorizontal();
            EditorGUILayout.EndVertical();
        }

        private void DrawAiBridgeSection()
        {
            EditorGUILayout.BeginVertical(EditorStyles.helpBox);
            EditorGUILayout.LabelField("4. AI / MCP 本地实时桥接 (Editor Bridge)", EditorStyles.boldLabel);

            bool enabled = EditorGUILayout.Toggle("启用本地 Bridge 服务", SMBSettings.BridgeEnabled);
            int port = EditorGUILayout.IntField("监听端口 (127.0.0.1)", SMBSettings.BridgePort);

            if (enabled != SMBSettings.BridgeEnabled || port != SMBSettings.BridgePort)
            {
                SMBSettings.BridgeEnabled = enabled;
                SMBSettings.BridgePort = port;
                SMBEditorBridge.Restart();
            }

            string statusText = SMBEditorBridge.IsRunning
                ? $"运行中: http://127.0.0.1:{SMBSettings.BridgePort}/health"
                : ("未运行" + (string.IsNullOrEmpty(SMBEditorBridge.LastError) ? "" : " (" + SMBEditorBridge.LastError + ")"));
            EditorGUILayout.LabelField("状态: " + statusText, EditorStyles.miniLabel);

            EditorGUILayout.BeginHorizontal();
            if (GUILayout.Button("重启 Bridge"))
                SMBEditorBridge.Restart();
            if (GUILayout.Button("复制 MCP 配置片段"))
            {
                bool isPy;
                string cli = SMBSettings.ResolveCliEntry(out isPy);
                string repoDir = !string.IsNullOrEmpty(cli) ? Path.GetDirectoryName(cli) : @"C:\GitProject\StellarMeshBridge";
                if (repoDir.EndsWith("dist", StringComparison.OrdinalIgnoreCase))
                    repoDir = Path.GetDirectoryName(repoDir);
                string mcpPy = Path.Combine(repoDir, "mcp_server.py").Replace("\\", "\\\\");
                string cfg = "{\n  \"mcpServers\": {\n    \"stellarmeshbridge\": {\n      \"command\": \"python\",\n      \"args\": [\"" + mcpPy + "\"]\n    }\n  }\n}";
                EditorGUIUtility.systemCopyBuffer = cfg;
                _logMessage = "已复制 MCP 配置 JSON 到剪贴板，可直接粘贴到 AI 客户端 MCP 设置中。";
            }
            EditorGUILayout.EndHorizontal();
            EditorGUILayout.EndVertical();
        }

        private void DrawPromptSection()
        {
            EditorGUILayout.BeginVertical(EditorStyles.helpBox);
            EditorGUILayout.LabelField("5. Three.js 生产级建模规范提示词（外置 .md 热更新）", EditorStyles.boldLabel);

            EditorGUILayout.BeginHorizontal();
            if (GUILayout.Button("复制最新 Three.js 建模规范"))
            {
                string prompt = SMBConverterRunner.ReadLatestPromptSync();
                if (!string.IsNullOrEmpty(prompt))
                {
                    EditorGUIUtility.systemCopyBuffer = prompt;
                    _logMessage = $"已复制最新 Three.js 建模规范提示词（{prompt.Length} 字符）到剪贴板！";
                }
                else
                {
                    _logMessage = "读取提示词失败，请检查 CLI 路径配置。";
                }
            }
            GUI.enabled = !SMBConverterRunner.IsBusy;
            if (GUILayout.Button("从 GitHub 同步最新规范"))
            {
                SMBConverterRunner.SyncPromptFromGitHubAsync(res =>
                {
                    _logMessage = res.Ok ? "已从 GitHub 同步最新 Three.js 规范提示词！" : ("同步失败: " + res.Error);
                    Repaint();
                });
            }
            GUI.enabled = true;
            EditorGUILayout.EndHorizontal();
            EditorGUILayout.EndVertical();
        }
    }
}
#endif
