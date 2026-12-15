"""
Standardized AI prompt specification for generating Three.js 3D models & VFX
that convert cleanly via StellarMeshBridge (GLB -> Unity / Unreal / Godot FBX).

Author: 小梦 (QQ: 2649933509)
"""

from __future__ import annotations

THREEJS_MODEL_SPEC_PROMPT = """你是一名资深 Three.js 3D 资产与技术美术工程师。请生成一个单文件 HTML（Three.js ES Module + OrbitControls + GLTFExporter），用于制作并导出**可直接通过 Blender / StellarMeshBridge 无损转换为 Unity / Unreal Engine / Godot FBX** 的生产级 glTF 2.0 (`.glb`) 资产。

请严格遵守以下全部工程与质量规范（任何违背都可能导致游戏引擎导入后穿模、脱节、贴图丢失、动画失效或坐标错乱）：

### 一、坐标系、尺度与节点层级规范
1. **标准坐标系与落地对齐**：
   - 使用右手 **Y-Up** 坐标系，真实米制单位（`1 unit = 1m`），模型正前方朝向 **`+Z`**，整体最底面精准落在 **`y = 0`** 平面上（严禁悬空或陷入地下）。
2. **严格的导出根节点隔离**：
   - 所有需导出的模型与特效网格必须放入唯一的根 `THREE.Group`（例如 `exportRoot.name = 'AssetRoot'`），其静止变换必须保持 `position(0,0,0)`、`rotation(0,0,0)`、`scale(1,1,1)`。
   - 预览用的灯光、地面、底座、天空盒、辅助网格必须放在 `exportRoot` **之外**，严禁混入导出。
3. **全局唯一命名与真实枢纽（Pivot）**：
   - 所有参与动画的 `Group` / `Mesh` / `Bone` 必须设置**全局唯一的英文 `name`**（仅使用字母、数字、下划线，禁止留空、禁止重名、禁止含 `|` `/` `:` 空格等特殊字符）。
   - 所有旋转或摆动部件（如门页、箱盖、铰链、机械臂、武器、拉环、锁扣）必须建立独立 `Pivot` 空节点（`THREE.Group`），并将其坐标精确置于真实物理旋转轴心处，再挂载子网格。

### 二、几何拓扑与防穿模 / 防脱节质量红线（极其重要）
1. **全动画周期防穿模（Anti-Clipping）**：
   - 所有活动部件在**每个动画的每一帧（含预备帧、极值帧、回弹过冲帧）**都必须通过解析几何预先核算旋转半径、扫掠包络与安全间隙（活动部件间预留 `≥ 0.005m ~ 0.02m` 物理间隙），**严禁出现部件互相穿透/穿模**。
   - 复杂联动或嵌套开合机构（如“先解锁扣→再开箱盖→最后升起内部物体”、多节机械臂折叠）必须严格设计**时序错峰（Staggering）**：前置阻挡件完全让出运动空间后，主体部件才开始移动；反向动作必须严格按逆序执行，绝不穿插。
   - 内部收纳物（如箱内财宝、机身内部零件）在闭合/收纳态必须完全位于容器内壁包围盒之内（扣除壁厚并保留余量），不得穿透外壳露头。
   - **半圆柱/拱顶内衬严禁误叠二次旋转**：`THREE.CylinderGeometry(r, r, len, segs, 1, true, 0, Math.PI)` 仅需 `rotateZ(Math.PI / 2)` 即可令弧面朝 `+Y` 上方并沿 `X` 轴延展；**严禁再叠加 `rotateX(-Math.PI / 2)`**（否则拱顶会向下翻转 90° 直接穿模插穿主体）。任何拱顶、内衬、曲面网格生成后都必须检查其世界包围盒 `Box3` 是否落在预期区域内。
2. **关节连续与防脱节（Anti-Detachment）**：
   - 相连的运动部件必须通过正确的父子层级挂接并共享铰链/关节轴心，运动全程不得出现肉眼可见的“脱节漂浮”、“断轴”或“错位漂移”。
   - 除设计上明确属于悬浮魔法物（且配有悬浮动画）外，其余支撑件、装饰件均需与主体可靠贴合，严禁无故悬空。
3. **防 Z-Fighting（重面闪烁）与法线错误**：
   - 贴附于表面的装饰层（包边、铁带、内衬、徽章、浮雕、贴花片）必须在法线方向外偏或内缩 `≥ 0.002m ~ 0.005m`，禁止两个三角面完全共面重叠造成引擎内闪烁。
   - **严禁使用负缩放**（如 `scale.x = -1` 镜像模型），防止法线翻转与背面剔除破面；自定义 `BufferGeometry` 必须保证正确的逆时针（CCW）绕序并调用 `computeVertexNormals()`。

### 三、PBR 材质与贴图规范（确保 100% 进 GLB → FBX）
1. **仅使用标准 PBR 材质**：
   - 导出资产主体必须使用 **`THREE.MeshStandardMaterial`**；严禁使用自定义 `ShaderMaterial` / `RawShaderMaterial` / `PointsMaterial` / `LineBasicMaterial` 作为导出主体（glTF 与 FBX 规范均不支持自定义 GLSL Shader）。
2. **程序化贴图要求**：
   - 使用 `THREE.CanvasTexture` 生成程序化贴图（建议 `512x512` 或 `1024x1024`），颜色贴图（`map`、`emissiveMap`）设置 `tex.colorSpace = THREE.SRGBColorSpace`；数据贴图（`normalMap`、`roughnessMap`、`metalnessMap`、`alphaMap`）保持线性空间。
   - **表面凹凸请使用切线空间 `normalMap`（法线贴图），不要仅依赖 `bumpMap`**（glTF 2.0 规范不包含 `bumpMap`，`GLTFExporter` 会静默忽略 `bumpMap`）。
   - **严禁依赖 `vertexColors: true` 实现主体上色或缝隙阴影（AO）**：Unity（URP/Lit、Standard）与 UE 默认 PBR Shader 均**忽略网格顶点色**，会导致导入引擎后层次发平、色彩偏差。请直接将暗角与缝隙阴影绘制进 `CanvasTexture` 的 `map` 或独立 `aoMap` 中。
3. **透明与双面设置**：
   - 半透明材质明确设置 `transparent: true` 与 `opacity`（或带 Alpha 通道的 `map` / `alphaMap`）；硬边镂空使用 `alphaTest: 0.5`。
   - 薄片几何体（布料、叶片、火焰片）按需设置 `side: THREE.DoubleSide`。

### 四、标准 glTF 2.0 动画规范（防丢失、防错位、防抽搐）
1. **必须使用标准 `THREE.AnimationClip`**：
   - 所有可导出动画**严禁只写在 `requestAnimationFrame` / `animate()` 的 JS 循环里**；必须构建标准 `THREE.AnimationClip`，并在导出时通过 `GLTFExporter.parse(exportRoot, onDone, onError, { binary: true, animations: animationClips })` 一起打包。
2. **仅使用 glTF 2.0 原生支持的 4 种轨道**：
   - 位移：`THREE.VectorKeyframeTrack('<NodeName>.position', times, values)`
   - 旋转：`THREE.QuaternionKeyframeTrack('<NodeName>.quaternion', times, values)`（单段旋转超过 `90°` 或 `360°` 连续旋转时，每隔 `≤ 90°` 必须插一个中间关键帧，防止四元数最短路径反转）
   - 缩放：`THREE.VectorKeyframeTrack('<NodeName>.scale', times, values)`（严禁缩放到 `0` 或负值，极小隐藏态请使用 `0.001` 防止矩阵奇异）
   - 形态键（BlendShape）：`THREE.NumberKeyframeTrack('<MeshName>.morphTargetInfluences', times, values)`
3. **物理节奏、时间轴与循环命名**：
   - 动画时长尽量为 `0.1s` 的整数倍（如 `1.0s`、`1.5s`、`2.2s`、`3.2s`），精准对齐 30fps 游戏引擎整数帧。
   - 复杂动作需具备合理的物理重量感与缓动曲线（预备 → 加速主运动 → 阻尼回弹归位），避免机械匀速直来直去；同时确保回弹极值同样不穿模。
   - 循环动画首尾关键帧位姿严格一致，且动画名称建议包含 `Idle` / `Loop` / `Walk` / `Run` / `Flame` 等关键词（导入 Unity 时会自动勾选 `Loop Time` 循环播放）。
4. **导出前必须重置为干净的静止姿态（Rest Pose）**：
   - 点击导出 `.glb` 时，先暂停预览并调用 `mixer.stopAllAction()`，将所有动画节点的 `position` / `rotation` / `scale` 及 `morphTargetInfluences` 精准复位到初始静止态，调用 `exportRoot.updateMatrixWorld(true)` 后再执行 `GLTFExporter.parse(...)`；导出完成后再恢复预览播放。

### 五、特效处理规范（专注模型本体，特效交由目标引擎）
- **核心原则 — 专注高质量 3D 模型与动画，不要在 Three.js 里强行制作复杂粒子/体积光/烟雾/火焰特效**：
  - 标准 glTF/FBX 无法承载自定义 GLSL `ShaderMaterial`、`THREE.Points` 粒子系统、软粒子或动态光照体积雾，强行用面片在 Three.js 里堆复杂特效在导入 Unity/UE 后容易失真。
- **推荐做法 — 预留引擎原生特效挂点（Socket）**：
  - 在需要触发特效的位置放置命名空节点作为挂点（例如 `VFX_FireSocket`、`VFX_GlowSocket`、`VFX_AuraSocket`），确保挂点位于实体外侧、不埋入模型内部。
  - 导出进入 Unity（ParticleSystem / VFX Graph）、Unreal（Niagara）或 Godot 后，直接在这些挂点上挂载引擎原生粒子特效即可获得最佳表现。
- **允许的轻量模型自发光**：
  - 模型本体上的宝石、铭文、符文核心、指示灯等静态或随部件运动的自发光细节，可直接使用 `MeshStandardMaterial` 的 `emissive` / `emissiveIntensity` 表达；若确需半透明光片，务必确保透明区域 RGB 衰减自然并保持 `transparent: true`、`depthWrite: false`。

### 六、内置自检与预览导出界面要求
1. **导出前自动一致性自检**：
   - 在代码中内置导出前校验：检查 `exportRoot` 下所有参与动画的节点名是否全局唯一、每条 `KeyframeTrack` 绑定的目标节点是否真实存在、所有网格缩放是否为正数，并校验关键内衬/拱顶/收纳物子网格的 `Box3` 包围盒不越出外壳边界，若发现异常在控制台输出明确告警。
2. **便于人工核查穿模的预览控件**：
   - 提供实时 3D 预览（OrbitControls）、全部 `AnimationClip` 切换、播放/暂停/倍速、**可逐帧拖动的时间轴进度条**（便于逐帧排查穿模与脱节）、线框叠加、暗/亮双光照切换、面数/材质/动画统计，以及一键导出二进制 `.glb` 按钮。
"""
