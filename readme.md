# BlenderAddons

作者 [Yangzhi (@Durees)](https://github.com/Durees) · [许可证总览](LICENSING.md) · [反馈问题](https://github.com/Durees/BlenderAddons/issues)

这个仓库收录 Blender 插件、批处理脚本和独立的 Python 工具。点击项目名查看安装方法，点击许可证名称阅读对应条款。

| 子项目 | 用途 | 许可证 |
| --- | --- | --- |
| [Material](Material/README.md) | 检查 Blender 材质节点的连接、类型和循环依赖。 | [MIT](Material/LICENSE) OR [GPL-3.0-or-later](Material/LICENSE-GPL-3.0-or-later) |
| [Mesh Statistics](Mesh%20Statistics/README.md) | 在 Blender 中统计选中网格的顶点、边和面，支持 CSV 导出。 | [GPL-3.0-or-later](Mesh%20Statistics/LICENSE) |
| [Mesh Statistics Script](Mesh%20Statistics%20Script/README.md) | 用独立 Python 脚本扫描模型，统计欧拉示性数、亏格和水密性。 | [MIT](Mesh%20Statistics%20Script/LICENSE) |
| [MeshConvert](MeshConvert/README.md) | 通过 Blender 或独立 Python 环境批量减面。 | [GPL-3.0-or-later](MeshConvert/LICENSE) |
| [RobotExport](RobotExport/README.md) | 联动 SolidCraft 与 Blender，优化机器人网格并导出 USD、MJCF 和 Blender 工程。 | [GPL-3.0-or-later](RobotExport/LICENSE) |
| [bl4uv](bl4uv/README.md) | 在 Blender 面板或命令行中批量执行 Smart UV Project。 | [GPL-3.0-or-later](bl4uv/LICENSE) |
| [urdf2mesh](urdf2mesh/README.md) | 用 Python 调用后台 Blender，为目录中的 OBJ 模型批量展开 UV。 | [GPL-3.0-or-later](urdf2mesh/LICENSE) |

## 如何选择

- **检查模型**　已在 Blender 中选好对象时用 Mesh Statistics。需要遍历整个文件夹时用 Mesh Statistics Script。
- **处理 UV**　希望直接操作当前场景时用 bl4uv。希望从外部 Python 进程调度 Blender 处理 OBJ 时用 urdf2mesh。
- **制作机器人资产**　用 RobotExport 同步装配、检查关节并生成不同目标的资产包。需要单独减面或检查材质时，可搭配 MeshConvert 和 Material。

各目录独立授权。Material 提供两种许可选择，其余目录的许可范围见 [LICENSING.md](LICENSING.md)。
