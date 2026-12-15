# StellarMeshBridge — 3D 模型高保真转换工具

> **作者**：小梦  
> **联系 QQ**：`2649933509`  
> **开源协议**：MIT License

一站式 **Blender 便携环境安装 + 3D 模型高保真格式转换工具**，专为将 Three.js / Web / 外部工具导出的 `.glb` / `.gltf`（以及 `.obj` / `.fbx`）模型批量转换为 **Unity / Unreal Engine / Godot** 可直接使用的 `.fbx` / `.obj` / `.glb` 资产而设计。内置 **Blender 4.5 LTS 便携版一键下载、SHA-256 校验与离线导入**。

---

## 快速开始

### 方式一：直接下载 EXE（推荐）

前往本仓库的 **Releases** 页面下载 `StellarMeshBridge.exe`：

1. 双击运行 `StellarMeshBridge.exe`（或直接将模型文件/文件夹拖到 `.exe` 图标上）。
2. 若本机未安装 Blender，点击界面上方 **「一键下载安装 Blender 4.5 LTS（便携版）」**（或在无外网机器上点击 **「从本地 ZIP 离线安装」**）。
3. 将 `.glb` / `.gltf` / `.obj` / `.fbx` 文件或整个文件夹**直接拖拽到软件窗口中**（或点击「添加模型文件 / 添加文件夹」按钮选取），选择目标引擎预设（默认 Unity），点击 **「开始批量转换」**。

### 方式二：从源码运行 / 自行打包 EXE

需要 Windows 10/11 + Python 3.10+（内置 Tkinter）：

```powershell
# 直接运行图形界面
python app.py

# 使用独立虚拟环境打包单文件 StellarMeshBridge.exe
powershell -ExecutionPolicy Bypass -File .\build.ps1
```

### 方式三：安装 Unity 专属插件（UPM，支持 Unity 2022.3 LTS & Unity 6 全管线）

在 Unity 中打开 **Window → Package Manager → `+` → Add package from git URL...**，输入：

```text
https://github.com/StarrDream/StellarMeshBridge.git?path=unity-package
```

安装后打开菜单 **Tools → StellarMeshBridge → Control Panel**：
- **零 C# 脚本重编译**：插件内置常驻 `AssetPostprocessor` 直接解析 `*_materials.json`，导入 100 个模型 0 次 Domain Reload。
- **全管线超越 glTFast 的材质还原（URP 14/17、HDRP 14/17、Built-in RP）**：
  - 自动生成 HDRP 原生 `_MaskMap.png`（`R=Metallic / G=AO / A=Smoothness`），还原 HDRP Clearcoat（`_CoatMask`）与折射玻璃（`Transmission / IOR`）；
  - 按当前管线按需生成共享 Shader（`SMB_*_LitVertexColor` 含 URP `DepthNormals` SSAO、`SMB_*_TransparentEmissiveVFX` 保色相软 HDR 压缩），零跨管线编译报错；
  - 保留无限 HDR 自发光、完整 `KHR_texture_transform`、WebP 无损解码、双面与 VFX 阴影清理，并原地更新 `.controller` 与 `.prefab`（永不断 `.meta` GUID）。
- **全局共享便携 Blender**：一键安装至 `%LOCALAPPDATA%\StellarMeshBridge\blender_runtime`，所有 Unity 项目共享同一份运行时。
- **AI / MCP 实时桥接（`127.0.0.1:28461`）**：支持 AI 直接转模型进 `Assets/`、触发刷新重建并渲染 **4 视角 Unity 预览图**供 AI 视觉验收。

### 方式四：接入 AI Agent（MCP Server + 结构化 JSON CLI）

将零依赖 MCP Server（[mcp_server.py](file:///C:/GitProject/StellarMeshBridge/mcp_server.py)）添加到 Antigravity / Claude Code / Cursor / Codex 的 MCP 配置：

```json
{
  "mcpServers": {
    "stellarmeshbridge": {
      "command": "python",
      "args": ["C:\\GitProject\\StellarMeshBridge\\mcp_server.py"]
    }
  }
}
```

也可直接调用结构化 `--json` CLI（详见 `skills/stellarmeshbridge/SKILL.md`）：

```powershell
# Unity UPM 插件模式 + 结构化 JSON 输出（零单模型 .cs 脚本）
.\StellarMeshBridge.exe --cli --unity-plugin-mode --json -i .\model.glb -o D:\UnityProj\Assets\Art\Models

# 一键安装全局共享便携版 Blender 4.5 LTS
.\StellarMeshBridge.exe --install-blender --shared-blender --json
```

---

## 核心特性

1. **一站式 Blender 环境管理**
   - 自动检测顺序：同目录 `blender_runtime/` → 已保存配置 → 系统 `PATH` → `Program Files\Blender Foundation`
   - 一键从 Blender 官方源下载最新 **4.5 LTS Windows x64 ZIP**，内置 **HTTP Range 断点续传、自动重试与国内镜像源回退（NJU / 清华 TUNA / 阿里云）**，自动校验官方 **SHA-256** 并开启 `portable` 隔离模式（不写注册表、不污染 `AppData`）
   - 支持**从本地 ZIP 离线安装**或手动指定已有 `blender.exe`
2. **高保真转换参数（针对 Unity / UE / Godot 优化）**
   - `FBX_SCALE_ALL` + `-Z Forward / Y Up`，避免进 Unity 出现 100 倍缩放与朝向错乱
   - `bake_space_transform = False`：保护骨骼蒙皮与动画不被旋转烘焙破坏
   - `bake_anim_simplify_factor = 0.0`：默认零抽帧无损烘焙，逐帧保留动画曲线
   - **原生 Y-Up 无 `-90°` 导出（非骨骼模型）**：对 Three.js 等无骨骼层级/静态模型执行精确相似变换输出纯原生 Y-Up FBX，进 Unity 场景与动画预览均默认 `(0, 0, 0)` 正朝向，彻底告别手动改 `X = -90`
   - **统一多节点 / 骨骼 / 形态键动画打包（修复 Three.js 无骨骼多节点动画拆碎与坐标偏移）**：自动按 30fps 对齐 glTF 动画时间轴、恢复精确 glTF Rest Pose，并将多节点层级动画（如宝箱盖/锁扣/拉环/宝石协同动画）、骨骼动画与形态键（BlendShape）动画统一导出为干净的独立 FBX 动画片段（不再被 Blender 拆碎成 `节点|动画` 残缺片段）
   - **按模型名独立子文件夹收纳 + Unity 全自动 PBR 材质/通道/Animator 构建**：
     - 每个模型默认收纳到同名子目录（含 `.fbx`、贴图目录、`materials.json`）；
     - 选择 Unity 预设可一键生成 `Editor/*_AutoAnimator.cs`，整目录拖入 Unity `Assets/` 后自动：
       - 重打包 glTF ORM/金属度/粗糙度贴图为 Unity 原生 **`_MetallicSmoothness.png`**（R=Metallic、A=1-Roughness）与 **`_AO.png`**，自动设置 Linear（非 sRGB）与 NormalMap 导入器；
       - **管线自适应 Shader + 全通道 PBR 材质自动还原（URP / HDRP / Built-in）**：自动识别项目渲染管线，按需生成零依赖 `SMB_*_LitVertexColor.shader`（让 Unity 完整支持 Three.js `vertexColors` 顶点色缝隙 AO）与 `SMB_*_TransparentEmissiveVFX.shader`（无阴影、无天空盒反光、LDR/HDR 保色相软压缩，彻底杜绝暖金特效偏绿/爆白），并支持 Clearcoat 自动切 `URP/Complex Lit`、Linear→sRGB 精确颜色、`KHR_texture_transform` UV 平铺/偏移、法线强度、`Cull Off` 双面与 `alphaIsTransparency`；
       - 自动创建并就地修复附带全部动画的 `.controller`（含 `Idle`/`Loop`/`Flame` 自动 `Loop Time` 且保留 `.meta` GUID）与预绑好的 `.prefab`。
   - **修复 GLB 转 FBX 多贴图与嵌套节点丢贴图**：支持 `EXT_texture_webp` WebP 贴图导入，递归解包 `vertexColors + map + tint` 多层乘法节点与独立 `alphaMap` 合成，彻底解决带顶点色金币/财宝丢贴图、`*.fbm` 撞车及发灰问题
   - 自动清理 Blender glTF 导入器生成的 `glTF_not_exported`（`Icosphere`）骨骼辅助网格，避免导入引擎后多出杂余 Mesh
   - 自动识别含 **BlendShape / Morph Target (`Shape Keys`)** 的网格，导出时自动关闭 `use_mesh_modifiers` 防止形态键被静默剥离
   - `mesh_smooth_type = 'FACE'` + `use_tspace = True`：保留平滑组与切线空间
   - 可选**同时提取无损 PNG 贴图目录**及 **PBR 材质参数清单 (`materials.json`)**，便于进 Unity 后使用原生 `TextureImporter` 压缩（ASTC/BC7）与材质还原
   - **修复 GLB 转 FBX 多贴图路径与内嵌丢失**：导出前自动将内置打包贴图实体化为唯一无损 PNG 并重绑 `filepath`，彻底解决 Blender 导出 FBX 时所有贴图撞车成裸 `*.fbm` 目录、丢贴图以及进 Unity 发灰（`DiffuseColor=0.8`）和带染色系数丢贴图的问题
   - **支持原生窗口拖拽**：基于 Windows 原生 `WM_DROPFILES`（零第三方依赖），可直接把单个/多个模型或整个目录拖入窗口，同时保留按钮选取与 `Delete` 快捷键移除
   - **独立外置 Markdown 规范提示词（免重新构建热更新）**：Three.js 建模、动画与特效规范提示词独立存放在 `prompts/threejs_modeling_prompt.md`，软件每次点击复制/查看均实时读取该 `.md` 文件；后续只需编辑本地 `.md` 或向 GitHub 推送更新后的提示词文档，用户在软件内点击 **「从 GitHub 更新规范」**（或 CLI `--update-prompt`）即可获取最新提示词，**完全无需重新编译打包软件**
   - 每个文件转换后自动统计并输出：网格数、顶点数、三角面数、材质数、贴图数、骨骼数、BlendShape 数、动画列表与兼容性提示。

---

## 命令行（CLI）用法

```powershell
# 查看版本与作者信息
.\StellarMeshBridge.exe --version

# 输出 Three.js 建模/动画/特效规范提示词（动态读取 prompts/threejs_modeling_prompt.md）
.\StellarMeshBridge.exe --print-prompt

# 从 GitHub 同步最新 Three.js 建模规范提示词到本地 prompts/threejs_modeling_prompt.md（无需重打包）
.\StellarMeshBridge.exe --update-prompt

# 检测本机 Blender 环境
.\StellarMeshBridge.exe --detect-blender

# 一键下载并安装便携版 Blender 4.5 LTS
.\StellarMeshBridge.exe --install-blender

# 从本地 ZIP 离线安装便携版 Blender
.\StellarMeshBridge.exe --install-blender --local-zip D:\downloads\blender-4.5.17-windows-x64.zip

# 单文件或整个目录批量转换为 Unity FBX（含无损贴图提取、材质清单和默认 Animator 脚本）
.\StellarMeshBridge.exe --cli -i .\models -o .\out_fbx --preset unity --extract-textures --material-manifest --unity-animator
```

---

## 项目结构

```text
StellarMeshBridge/
├── unity-package/                  # Unity 专属 UPM 插件（Unity 2022.3 LTS & Unity 6，URP / HDRP / Built-in）
│   ├── package.json                # com.starrdream.stellarmeshbridge
│   └── Editor/
│       ├── SMBAssetBuilder.cs      # 零重编译常驻导入器（全管线 PBR / HDRP MaskMap / Clearcoat / Animator / Prefab）
│       ├── SMBShaderTemplates.cs   # URP 14/17、HDRP 14/17、Built-in 按需生成 Shader 库
│       ├── SMBEditorBridge.cs      # 本地 AI / MCP 实时控制桥接（127.0.0.1:28461）
│       ├── SMBPreviewRenderer.cs   # Unity 4 视角 / 动画帧渲染预览图生成器（供 AI 视觉验收）
│       ├── SMBConverterRunner.cs   # 异步后台转换与共享 Blender 安装调度器
│       ├── SMBEditorWindow.cs      # Unity Editor 控制面板（Tools/StellarMeshBridge/Control Panel）
│       ├── SMBMaterialManifest.cs  # 零依赖 *_materials.json 解析器
│       └── SMBSettings.cs          # 插件配置与 Unity 2022/6 管线探测
├── prompts/
│   └── threejs_modeling_prompt.md  # 独立外置 Three.js 生产级建模与 GLB 导出规范提示词（可独立更新，免重构建）
├── skills/
│   └── stellarmeshbridge/SKILL.md  # AI Agent 技能指引（MCP + CLI + Unity 闭环）
├── mcp_server.py                   # 零依赖 Python stdio MCP Server（供 AI 直接调用）
├── app.py              # GUI + CLI 双模式主程序
├── blender_env.py      # Blender 环境探测、4.5 LTS 便携版断点续传下载/镜像回退/SHA-256 校验与离线解压
├── blender_worker.py   # 无头 Blender 核心转换脚本（支持版本兼容参数过滤）
├── converter.py        # 批量调度器与子进程控制
├── threejs_prompt.py   # 提示词文档动态读取与 GitHub 远程热更新加载器
├── unity_helper.py     # Unity Editor 材质/Shader/默认 Animator/预制体自动构建脚本生成器
├── unity_shaders.py    # 管线自适应 URP / Built-in 顶点色 PBR 与透明发光 VFX Shader 模板
├── win_dnd.py          # Windows 原生 WM_DROPFILES 窗口拖拽模块（零第三方依赖）
├── build.ps1           # 独立 venv + PyInstaller 单文件打包脚本
├── version_info.txt    # Windows EXE 版本与署名元数据
├── test_e2e.py         # 带骨骼/动画/BlendShape/贴图的端到端回归测试
├── LICENSE             # MIT 开源协议
└── README.md
```

---

## 关于“无损转换”的客观边界说明

- **几何与骨骼/节点动画**：顶点数、UV、平滑组、蒙皮权重、骨骼层级、多节点层级协同动画、BlendShape 与多段动画关键帧（`Simplify = 0`）均可高保真保留。
- **特效边界**：`THREE.Points` 粒子、自定义 GLSL `ShaderMaterial` 与 JS `animate()` 驱动的灯光闪烁无法跨 glTF/FBX 保留；建议专注高质量 3D 模型与动画转换，复杂特效统一在模型外侧预留 `VFX_*Socket` 空节点挂点，导入 Unity（ParticleSystem / VFX Graph）或 UE（Niagara）后挂接引擎原生粒子。
- **材质协议差异**：FBX 规范原生仅支持传统 Phong/Lambert 模型，无法直接承载 glTF 2.0 的高级 PBR 扩展（如 Clearcoat、Transmission、双面标记或合并 ORM 贴图通道）。开启「额外提取无损 PNG 贴图」+「导出 PBR 材质清单 (`materials.json`)」后，可在 Unity / UE 材质球中按清单精准还原。

---

## 作者与联系

- **作者**：小梦
- **QQ**：`2649933509`
