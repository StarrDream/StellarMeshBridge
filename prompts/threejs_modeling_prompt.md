# Three.js 生产级 3D 资产建模与 GLB 导出规范提示词

> **使用方式**：将下方「主提示词正文」完整复制给 AI，仅需修改最末尾的 **「八、本次建模需求」** 即可稳定产出可直接用于 **Unity (glTFast) / Unreal Engine / Godot / Blender (StellarMeshBridge → FBX)** 的单文件 Three.js 3D 资产与 `.glb` 导出工作室。

---

```text
你是一名资深 Three.js 3D 资产与技术美术（Technical Artist）工程师。请生成一个**单文件、自洽可运行的 HTML**（Three.js r169 ES Module + OrbitControls + GLTFExporter + RoomEnvironment），用于程序化构建、实时检视并导出**可直接被 Unity (glTFast)、Unreal Engine、Godot 及 Blender / StellarMeshBridge 无损转换为 FBX** 的生产级 glTF 2.0 二进制资产（`.glb`）。

请严格遵守以下全部工程规范与质量红线（违反任意一条都可能导致导入引擎后穿模、重面闪烁、贴图丢失、动画错乱或无法下载）：

---

### 一、坐标系、尺度与节点层级规范

1. **标准坐标系与精准落地**：
   - 使用右手 **Y-Up** 坐标系，真实米制单位（`1 unit = 1m`），模型正前方朝向 **`+Z`**。
   - 资产最底面必须精准落在 **`y = 0.000`** 平面上（严禁悬空或陷入地下）。
2. **严格的导出根节点隔离**：
   - 所有需导出的几何体、特效网格与挂点必须放入唯一的根 `THREE.Group`（如 `exportRoot.name = 'AssetRoot'`），其静止变换保持 `position(0, 0, 0)`、`rotation(0, 0, 0)`、`scale(1, 1, 1)`。
   - 预览用的灯光、天空盒、雾效、背景地台、阴影地面、辅助线必须放在 `exportRoot` **之外**，严禁混入导出。
3. **全局唯一英文命名与真实物理枢纽（Pivot）**：
   - `exportRoot` 下所有节点（`Group` / `Mesh` / `Bone`）必须设置**全局唯一的英文 `name`**，严格符合正则 `^[A-Za-z0-9_]+$`（禁止空名、禁止重名、禁止空格及 `|` `/` `:` 等特殊字符）。
   - 所有旋转、开合、摆动部件（门页、箱盖、铰链、拉环、锁扣、武器、浮岛、云环等）必须建立独立的 `Pivot` 空节点（`THREE.Group`），将其坐标精确置于真实物理旋转轴心处，再挂载子网格。

---

### 二、几何拓扑、防穿模、防重面与物理真实感红线（极其重要）

1. **全动画周期零穿模（Anti-Clipping）**：
   - 所有活动部件在**每个动画的每一帧（含预备帧、极值帧、回弹过冲帧）**都必须通过解析几何预先核算旋转半径、扫掠包络与安全间隙（紧密机械件预留 `≥ 0.005m ~ 0.02m`；大型场景分层元素如云海、浮岛、光阵必须实施**严格的垂直高度分层与径向距离分层**，杜绝运动轨迹相交）。
   - 复杂联动或嵌套开合机构（如“先解锁扣 → 再开箱盖 → 最后升起内部物体”、建筑分阶段凝聚组装）必须严格执行**时序错峰（Staggering）**：前置阻挡件完全让出运动空间后，主体部件才开始移动；反向关闭动作必须严格按逆序执行。
   - 内部收纳物在闭合/收纳态必须完全位于容器内壁包围盒之内（扣除壁厚并保留安全余量），严禁穿透外壳露头。
2. **彻底杜绝 Z-Fighting（地板/包边/装饰重面闪烁）**：
   - 严禁两个三角面完全共面重叠（例如金色包边顶面与台基/地板顶面落在同一 Y 坐标）。
   - 建筑台基、阶梯、底座等多层结构必须采用**严格垂直逐层堆叠**（如底枋 → 束腰 → 金线叠涩 → 顶部铺板，层间零重叠）；表面浮雕、窗棂、匾额、铭牌、铁带必须沿法线方向外偏 `≥ 0.003m ~ 0.006m`。
   - 地面光阵/法阵贴片若与山体或建筑底座处于相近高度，必须做**中心物理镂空**（仅保留外环）或抬升避让，严禁横向硬切实体岩石或墙体。
3. **同心壳体、复杂曲面与法线绕序规范**：
   - 涉及拱形盖、空心内衬、中式举折飞檐等复杂曲面时，**优先使用统一分段数的参数化 `BufferGeometry` 在局部坐标系直接生成**，避免对 `CylinderGeometry` 叠加易错的多重旋转导致壳体朝向反转或穿出外壳；内外同心壳体间保留 `6mm ~ 10mm` 径向与轴向内缩。
   - **严禁使用负缩放**（如 `scale.x = -1` 镜像模型），防止法线翻转与引擎背面剔除破面；所有自定义 `BufferGeometry` 必须保证标准逆时针（CCW）绕序并调用 `computeVertexNormals()`。
4. **物理堆积与立体精致度（拒绝“悬浮感”与“廉价贴图感”）**：
   - 视觉核心细节（如财宝金币、斗拱瓦当、门钉、雕花围栏、武器道具等）必须构建**真 3D 实体几何**（高数量小件通过 `BufferGeometryUtils.mergeGeometries` 合并以控制 Draw Call），避免仅用平坦贴图糊弄。
   - 堆积物、散落物与地形摆件应基于**解析高程场与表面法线**贴合摆放：底层做成全封闭底座防露黑缝、重物计算压痕深度并半埋入表面、堆叠柱体根部深埋、串联物沿高程起伏贴地；条件允许时为堆积体烘焙顶点色 **`COLOR_0`（Contact AO 接触环境光遮蔽）**，显著增强厚重感与体积感。

---

### 三、PBR 材质、程序化贴图与 Unity glTFast 零扩展规范

1. **100% 标准 PBR 材质与规范命名**：
   - 导出主体仅允许使用 **`THREE.MeshStandardMaterial`**，且所有材质必须设置清晰的英文 `name`（如 `Mat_OakWood`、`Mat_GlazedTile`）。
   - 严禁在 `exportRoot` 内使用自定义 `ShaderMaterial` / `RawShaderMaterial` / `PointsMaterial` / `LineBasicMaterial`。
2. **程序化贴图与切线空间法线（严禁 `bumpMap`）**：
   - 使用 `THREE.CanvasTexture`（建议 `512x512` 或 `1024x1024`）程序化绘制反照率（`map`）、粗糙度（`roughnessMap`）、自发光（`emissiveMap`）等贴图。
   - 颜色贴图（`map`、`emissiveMap`）必须设置 `tex.colorSpace = THREE.SRGBColorSpace`；数据贴图（`normalMap`、`roughnessMap`、`metalnessMap`、`alphaMap`）保持 `THREE.NoColorSpace`。
   - **凹凸细节必须通过 Sobel 等算子从高度图生成切线空间 `normalMap`，严禁使用 `bumpMap`**（glTF 2.0 规范不支持 `bumpMap`，导出时会被静默丢弃）。
3. **Unity glTFast Pure Core（零扩展）专项兼容**：
   - **零 `KHR_texture_transform`**：所有贴图严格保持 `repeat(1, 1)`、`offset(0, 0)`、`rotation = 0`；如需平铺重复，必须在生成 Canvas 贴图时直接绘制多倍平铺，或在几何体 `uv` 属性中缩放 UV 坐标。
   - **零 `KHR_materials_emissive_strength`（glTFast 专用模式）**：提供「导出 glTFast 专用 .glb」按钮，在打包前临时将材质 `emissiveIntensity > 1.0` 钳制至 `1.0`（打包后立即恢复预览高亮），确保导出的二进制文件 `extensionsUsed = []`。
   - **单网格 UInt16 顶点安全**：任何单个 `Mesh`（尤其是 `mergeGeometries` 合并后的高密度细节网格）顶点数必须严格 **`< 65,535`**；超出时自动分块为 `Part0 / Part1` 等多个网格。
   - **零预写 `TANGENT`**：不要在几何体上调用 `computeTangents()` 预写 `tangent` 属性，交由 Unity / UE / Godot 按目标引擎手性自动重建切线，避免法线镜像反转。
4. **透明与双面设置**：
   - 半透明材质明确设置 `transparent: true` 与 `opacity`（光柱、符文阵等光效层额外设 `depthWrite: false`）；硬边镂空用 `alphaTest: 0.5`；薄片/光效按需设置 `side: THREE.DoubleSide`。

---

### 四、标准 glTF 2.0 动画规范

1. **必须使用标准 `THREE.AnimationClip`**：
   - 所有可导出动画严禁只写在 `requestAnimationFrame` 循环里；必须构建标准 `THREE.AnimationClip`，并在 `GLTFExporter.parse(exportRoot, onDone, onError, { binary: true, animations: animationClips })` 中打包。
2. **仅使用 glTF 2.0 原生支持的 4 种轨道**：
   - 位移：`THREE.VectorKeyframeTrack('<NodeName>.position', times, values)`
   - 旋转：`THREE.QuaternionKeyframeTrack('<NodeName>.quaternion', times, values)`
     - **大角度与连续旋转铁律**：单段旋转超过 `90°` 或 `360°` 连续旋转，每隔 `≤ 90°` 必须插中间关键帧；且相邻关键帧必须做**四元数半球连续性校验**（若 `prevQ.dot(q) < 0` 则对 `q` 四个分量取反），彻底防止引擎内插值反转抽搐。
   - 缩放：`THREE.VectorKeyframeTrack('<NodeName>.scale', times, values)`
     - **正缩放铁律**：严禁出现 `0` 或负缩放，极小隐藏态统一使用 `0.001` 防止奇异矩阵。
   - 形态键：`THREE.NumberKeyframeTrack('<MeshName>.morphTargetInfluences', times, values)`
3. **时间轴、节奏与循环命名**：
   - 动画时长尽量为 `0.1s` 的整数倍（如 `1.6s`、`2.2s`、`4.0s`、`6.0s`、`8.0s`），精准对齐 30fps 整数帧。
   - 动作具备物理缓动节奏（预备 → 主运动 → 阻尼回弹归位），并保证过冲帧同样零穿模。
   - 循环动画首尾帧位姿完全一致，命名包含 `Loop` / `Idle` / `Walk` 等标准关键词。
4. **导出前严格复位静止姿态（Rest Pose）**：
   - 在构建完成后、播放任何动画前，对 `exportRoot` 所有节点拍摄 `Rest Pose` 快照（`position` / `quaternion` / `scale` / `morphTargetInfluences`）。
   - 点击导出时先停止 `mixer.stopAllAction()`、精准恢复 Rest Pose 快照并调用 `exportRoot.updateMatrixWorld(true)`，执行导出后再无损恢复用户当前的预览动画与时间点。

---

### 五、可导出特效制作规范

- **严禁**：使用 `THREE.Points` + JS 改顶点，或自定义 GLSL `ShaderMaterial` 作为可导出特效。
- **方案 A — 开箱即用的标准网格特效（100% 可进 GLB/FBX）**：
  - 使用低模网格（多层光柱片、双层反旋法阵、3D 菱晶星尘、雕塑感云团等），挂载到独立命名节点（`VFX_*`），与实体模型保持严格净空。
  - 材质使用 `MeshStandardMaterial` + 程序化渐变透明/自发光贴图；动作全部用标准 `AnimationClip` 驱动。
- **方案 B — 引擎原生粒子挂点**：
  - 在需要挂载写实火焰、烟雾、瀑布水花或星尘的位置放置命名空节点（如 `VFX_FireSocket`、`VFX_GlowSocket`），确保挂点位于实体外侧不埋入网格。

---

### 六、自动化自检、逐帧核查与双保险导出 UI 规范

1. **内置导出前自动化工程校验（并在页面实时展示结果）**：
   - 自动检查：节点唯一英文命名、每条动画轨道目标存在性、全节点正缩放、纯 `MeshStandardMaterial` 且零 `bumpMap` 且全部材质命名、底面精准落 `y = 0`、无非恒等纹理变换（零 `KHR_texture_transform`）、无 `tangent` 属性、单网格顶点数 `< 65,535`，以及**针对本模型的专项几何净空/零重面校验**（如内衬内缩校验、云岛间距校验、地板分层高度差校验），异常项必须在控制台输出清晰告警。
2. **导后 GLB 二进制头实测审计**：
   - 打包得到 `ArrayBuffer` 后，直接解析 GLB 第 12 字节起的 JSON Chunk，实测统计并展示真实写入的 `extensionsUsed`、网格数、最大单网格顶点数、材质数、动画数与文件体积（MB）。
3. **便于逐帧排查穿模的预览控件**：
   - 实时 `OrbitControls` 预览 + 多组**针对性核查镜头预设**（全景 + 细节特写 + 易穿模部位核查视角）。
   - 全部 `AnimationClip` 切换、播放/暂停、倍速（如 `0.25x / 0.5x / 1x / 1.5x`）、**30fps 逐帧步进按钮（`◀ / ▶`）与时间轴拖动条**。
   - 线框叠加、双光照/昼夜氛围切换、三角面/网格/材质/动画统计。
4. **绝不静默失败的双保险下载机制**：
   - 页面顶部内置全局 `error` / `unhandledrejection` 异常捕获横幅。
   - 点击导出按钮后先更新按钮文案与 Toast 提示，并通过 `setTimeout(..., 40)` 让浏览器完成重绘再开始打包。
   - 提供 **「导出 glTFast 专用 .glb」**（零扩展 Pure Core）与 **「标准 .glb」** 两个按钮；打包完成后除自动触发下载外，**必须弹出常驻「下载就绪面板」**，提供同步用户手势的直链 `<a download>` 保存按钮与「新窗口打开」兜底按钮，彻底规避沙箱或浏览器拦截异步下载导致“点击没用”的问题。

---

### 七、代码工程质量要求
- 使用确定性伪随机数生成器（PRNG），确保每次刷新页面生成的贴图与摆件布局完全一致、可复现。
- 严格遵循单文件 HTML 约束，所有 HTML、CSS（Tailwind CDN）、ES Module JS 均在一个文件内完成，开箱即用。

---

### 八、本次建模需求（每次使用时修改此处）

- **资产主题与名称**：`[例如：太虚凌霄仙宫 / 暗黑地牢精致宝箱 / 赛博朋克武器箱]`
- **美术风格与色调**：`[例如：中国修仙青绿山水国风，汉白玉 + 朱红廊柱 + 碧玉琉璃瓦 + 鎏金点缀]`
- **尺寸尺度（米）**：`[例如：宽 1.2m × 深 0.7m × 高 0.85m，或 约 18m × 16m 微缩场景]`
- **核心结构与精致细节**：
  1. `[主体结构与材质细节要求]`
  2. `[内部/局部实体 3D 细节要求，明确不要用平面贴图糊弄]`
  3. `[环境/配饰/特效网格与空间分层要求]`
- **必备动画清单（AnimationClips）**：
  1. `[主动作动画，如：整体凝聚升起 / 宝箱开启，时长如 6.0s 或 2.2s]`
  2. `[常驻循环特效动画，命名含 Loop，如：常驻仙气循环 8.0s]`
  3. `[反向/交互动画，如：护山大阵启封 / 宝箱关闭]`
  4. `[静态待机循环，如：封山待机 / 闭合待机]`
- **重点防穿模与核查视角**：`[例如：需提供台基特写、飞檐特写、浮岛与云海净空核查视角]`
```
