# Robot Export · SolidCraft URDF Sync 1.2

作者 [Yangzhi (@Durees)](https://github.com/Durees) · [GPL-3.0-or-later](LICENSE)

在 Blender 中跟随 SolidCraft 的关节姿态，优化机械网格，制作 UV 和材质，再从同一个场景导出 OpenUSD、MJCF 和打包的 Blender 工程。

实测环境为 macOS、Blender 4.5.1 LTS、Phobos、SolidCraft 0.73.0。桌面同步调用本机 SolidCraft CLI 和回环控制接口，按 macOS 版路径发现程序。导出模块使用 Blender 内置的 Python、NumPy 和 pxr。独立验收时才需要外部 MuJoCo 和 OpenUSD Python 环境。

## 许可证

RobotExport 采用 [GNU 通用公共许可证第 3 版或任何后续版本](LICENSE)（`GPL-3.0-or-later`）。你可以选择遵循第 3 版，或自由软件基金会发布的任何后续版本，使用、修改和再分发本项目。本项目不提供任何担保。

此授权仅适用于 `RobotExport/` 目录下的项目文件。仓库中的其他插件和第三方依赖各自遵循其原有许可证。安装包内附许可证全文，位于 `sc_urdf_sync/LICENSE`。

## 安装和运行

在 RobotExport 目录执行以下命令，或直接用提供的插件安装包。

```sh
python3 build.py
```

在 Blender 选择 Edit → Preferences → Add-ons → Install from Disk，选择构建出的 ZIP，启用 Phobos 和 SolidCraft URDF Sync。已有旧版本时先禁用旧插件，更新后重启。3D 视图按 N 打开 **SolidCraft**。SolidCraft 中打开 Preferences → Assistant → Agents through MCP → Let AI agents connect。运行插件本身不需要启动 Blender MCP。

1. **已有 URDF**　从空白 Blender 文件点击「URDF → 运动副本 .sc」。程序在源文件旁生成新的 .preview.sc 并请求 SolidCraft 打开。保留源 URDF 和依赖网格，插件会将原文件填入 Robot Export 的物理源。
2. **已有 .sc**　在 SolidCraft 保存并打开装配体，在 URDF Sync 选择 .sc。点击「连接并导入」。没有原始 URDF 时，原生装配体可以使用最近一次同步的 URDF 快照。旧版场景可先更新模型，或手动指定原始 URDF。
3. **联动**　点击「实时跟随旋转 / 滑动」。激活对应的 SolidCraft 标签页，在 3D 视图拖动零件或使用 Drive Joints。插件读取预览和提交后的关节值，在 Blender 物体模式下驱动 Phobos 骨骼。时间线播放、含动画的关节和场景切换会暂停或停止。停止时保留姿态。几何自动拉取与关节跟随分别启动，手动更新或回写会停止监听。
4. **编辑**　用「切换视觉布线」检查边环，在 visual 上做 UV 和材质。编辑前可勾选锁定网格。几何拉取按 link、角色和序号匹配，结构变化时请从新文件重建。关节限位回写只改内存中的同名、同 ID 的单自由度关节，请在 SolidCraft 保存。回写不会更改原始 URDF。导出选定原始 URDF 后，以该文件的物理参数为准。
5. **导出**　进入 Robot Export，选择源和输出位置。机械臂通常保持固定基座，行走的人形机器人通常关闭「固定基座」。选择单项或「导出全部」。后台 Blender 进程关闭脚本自动运行，使用临时场景副本，每次新建独立的时间戳目录。完成前请保持 Blender 打开。未保存的工程请指定绝对输出目录，改过的贴图请先保存或打包。

## 网格处理

「自动」在首次导入或替换 visual 时运行，也可手动处理选中件。不会自动处理碰撞体和惯量。跳过已锁定、已优化、已带 UV、接缝、形态键、顶点组、颜色属性、自定义法线或多材质的网格。重建时新建网格数据，避免与 collision 共用同一份数据。

- **等截面件**　沿局部主轴寻找平面端盖，按原三角面的方向提取外边界和孔圈，划分长直边，在两端向内偏移出四边形边环。利用 Blender 约束德劳内剖分的保孔模式填平面，连接两端形成四边形侧壁。验收检查欧拉特征、边流形状态、非相邻面穿插、包围盒、体积和双向采样距离。默认偏差阈值为 0.05 mm，体积变化阈值为 0.1%。采样距离不是连续曲面的严格误差上界。会保留少量平面多边形。
- **复杂曲面**　使用 BMesh 三角配对，限制面夹角、四边形形状和对角点到平面的距离。遇到凹四边形或翘曲过大的面时恢复原对角线。保持顶点位置，以锐边角度控制平滑。过密、非封闭、无法识别等截面或重建验收失败时走此路径。拓扑检查仍未过则跳过。不会修复所有非流形输入，也不生成角色变形所需的全四边形拓扑。
- **人形机器人**　对头、胸甲、骨盆、手掌和四肢逐件操作，避免跨关节焊接。保留视觉件和碰撞件的独立坐标系。已有蒙皮请继续使用原模型。关闭优化可保留原始 STL。调整设置后若要重做已优化的件，请撤销原操作或重新导入原件。

## 三种输出

| 文件 | 作用 |
|---|---|
| Isaac/robot.usda | 入口。米、千克、Z 向上。刚体、质心、主惯量、关节、驱动与碰撞，引用同目录 visuals.usdc |
| Isaac/visuals.usdc | 可视网格、面角 UV、法线、UsdPreviewSurface 和相对路径贴图 |
| MuJoCo/robot.xml | MJCF、关节限位、扭矩或力控制电机、显式惯量、分离的视觉与碰撞 geom |
| MuJoCo/meshes 和 textures | 按材质拆分的 OBJ 以及 PNG。MJCF 使用底色贴图和简化的镜面参数 |
| Blender/robot.blend | 场景副本，保留制作节点、UV 和已打包的图像。包括原场景其余对象。外部链接库、视频、缓存及 CAD 文件仍需另行管理 |
| manifest.json | 本次目标、连杆、关节、三角面数、贴图和警告 |

物理导出只读取绑定模型。以 URDF 零位计算坐标，消除当前 Phobos 关节姿态，保留 visual 的局部偏移和可求值修改器。SolidCraft 的空根固定连接可合并到首个物理连杆。每个物理连杆需要有效的质量和正定惯量。URDF 的碰撞支持 STL、基础 OBJ、box、cylinder 和 sphere。网格碰撞使用凸包近似，凹槽和孔洞需要单独拆分凸件。未自动调节控制器或建立地面。浮动模型单独运行会自由落体。URDF 速度上限不会自动变成仿真器限速器。

补齐 UV 仅在仿真导出的副本上执行，已有 UV 优先。直接接入的常规底色图和切线法线图可直接输出。支持 Principled BSDF、Specular 或 Diffuse 直连材质输出，受支持输入的复杂连接在副本中用 Cycles 烘焙底色、金属度、粗糙度、切线法线。多层混合着色器、透明、发光、位移和 UDIM 不保证转换，Blender 工程保留原节点。仅导出 Blender 时保留原始 UV 状态。

## 范围和限制

运动副本用于几何和运动预览，合并同一 link 的 visual，不能恢复 CAD 时间线、原 UV 和物理参数。支持单根树的 fixed、revolute、continuous、prismatic。URDF 转换需要每个非占位 link 有 visual，零位在范围内。支持可解析的相对、绝对和 package:// 路径。本版不处理 Xacro 展开、DAE、闭环、多自由度和 mimic 耦合。名称建议只用 ASCII 字母、数字和下划线，保证转换前后 link 名及运动关节名相同。只处理可信工程，打开外部资源前请检查 URDF 的文件路径。

## 复测

脚本使用配套的 SCARA.blend 和 SCARA.urdf（含 meshes），无需提交工程或测试资产到仓库。样机具有 Base、Upper、Fore 三个物理件以及 Shoulder、Elbow 两个转轴。请使用未优化的输入样机。以下命令在 RobotExport 目录执行。

```sh
BLENDER="/Applications/Blender 4.5.app/Contents/MacOS/Blender"
"$BLENDER" -b --factory-startup --disable-autoexec /path/to/SCARA.blend --python-exit-code 1 -P tests/export_blender.py -- /tmp/robot-test
# 浮动基座测试在上一条命令末尾追加 --float
python3 -m venv .venv
.venv/bin/python -m pip install mujoco usd-core pillow numpy
.venv/bin/python tests/verify.py /tmp/robot-test/SCARA_YYYYMMDD_HHMMSS
"$BLENDER" -b --factory-startup --disable-autoexec /tmp/robot-test/SCARA_YYYYMMDD_HHMMSS/Blender/robot.blend --python-exit-code 1 -P tests/reopen.py
"$BLENDER" -b --factory-startup --disable-autoexec --python-exit-code 1 -P tests/mesh_check.py -- /path/to/link.STL
```

- 样机视觉面数从 40,310 变为 2,344，其中四边形 2,328 个。碰撞面数不变。外观网格三角化后共 6,228 面。
- OpenUSD 本机验收包括依赖、轴向、单位、根、刚体、关节对齐、质量、惯量、UV、法线数据和材质绑定。未在 Isaac Sim 运行。
- MuJoCo 实际编译、加载和执行 500 步，分别验证固定和浮动基座。Blender 重开后检查程序节点和内嵌图像。

## 技术参考

[SolidCraft 控制协议](https://github.com/tangency-labs/solidcraft/blob/main/docs/control-protocol.md#reading-the-solved-joint-pose) · [Blender BMesh](https://docs.blender.org/api/current/bmesh.ops.html) · [Blender 约束三角剖分](https://docs.blender.org/api/current/mathutils.geometry.html#mathutils.geometry.delaunay_2d_cdt) · [USD ArticulationRootAPI](https://openusd.org/release/api/class_usd_physics_articulation_root_a_p_i.html) · [MuJoCo MJCF](https://mujoco.readthedocs.io/en/stable/XMLreference.html)

调研的独立四边化项目包括 [QuadriFlow](https://github.com/hjwdzh/QuadriFlow)、[Instant Meshes](https://github.com/wjakob/instant-meshes) 和 [QuadWild](https://github.com/nicopietroni/quadwild)。插件使用本地轮廓重建和 Blender 自带的几何操作，没有捆绑这些外部工程。
