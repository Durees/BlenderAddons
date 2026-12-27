# urdf2mesh

作者 [Yangzhi (@Durees)](https://github.com/Durees) · [GPL-3.0-or-later](LICENSE)

用 Python 调用后台 Blender，为目录中的 OBJ 模型批量展开 UV。

## 批量展开 OBJ

请在本目录运行，处理器会读取 `blender_script_template.py`，生成 `temp_blender_script.py` 并交给 Blender 执行。需要调整处理逻辑时修改模板，生成脚本会在下次运行时重写。

1. 运行 `python3 uv_processor.py --check` 检查 Blender 路径。如需指定可执行文件，运行 `python3 uv_processor.py --set-blender "/path/to/blender"`。
2. 将 OBJ 放入 `Input/`，执行 `python3 uv_processor.py`，从 `Output/` 获取结果。
3. 文件较多时可用 `python3 uv_processor.py --batch 20` 分批处理。运行 `python3 uv_processor.py --config` 可查看当前配置。

更多环境选项见 [原始使用说明](readme.txt)。

## 许可证

本项目采用 [GNU GPL 第 3 版或任何后续版本](LICENSE)（`GPL-3.0-or-later`）。
