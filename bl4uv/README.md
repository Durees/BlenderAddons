# bl4uv

作者 [Yangzhi (@Durees)](https://github.com/Durees) · [GPL-3.0-or-later](LICENSE)

在 Blender 面板或命令行中批量执行 Smart UV Project。

## 选择入口

- **插件**　安装 `uv_unwrap_tool_enhanced.py`，在 3D 视图按 N 打开「UV工具」。
- **当前场景**　在 Blender 文本编辑器运行 `batch_smart_uv_project.py`，逐个处理选中的网格。
- **批处理**　在本目录用以下命令预览 OBJ 和 FBX 文件列表，确认后去掉 `--dry-run`。

```sh
blender --background --python batch_smart_uv_project_cli.py -- /path/to/models --recursive --dry-run
```

增强版工具基于 URDF2Mesh Team 的 UV 处理器。参数说明见 [角度限制说明](角度限制说明.md) 和 [角度转换分析](角度转换分析.md)。

## 许可证

本项目采用 [GNU GPL 第 3 版或任何后续版本](LICENSE)（`GPL-3.0-or-later`）。
