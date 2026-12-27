# MeshConvert

作者 [Yangzhi (@Durees)](https://github.com/Durees) · [GPL-3.0-or-later](LICENSE)

通过 Blender 或独立 Python 环境批量减面。

## 运行批处理

在本目录选择一种运行方式。两种模式使用同一个 `decimate_batch.py`，均采用 GPL-3.0-or-later。

**使用 Blender 的 Decimate 修改器**

```sh
blender --background --python decimate_batch.py
```

**使用 Python 的网格简化库**

```sh
python3 -m pip install trimesh numpy fast_simplification
python3 decimate_batch.py
```

按提示选择输入目录、输出目录、保留比例和格式。建议先输出到新目录，确认结果后再替换原模型。

## 许可证

本项目采用 [GNU GPL 第 3 版或任何后续版本](LICENSE)（`GPL-3.0-or-later`）。
