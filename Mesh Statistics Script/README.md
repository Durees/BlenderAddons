# Mesh Statistics Script

作者 [Yangzhi (@Durees)](https://github.com/Durees) · [MIT](LICENSE)

用独立 Python 脚本扫描模型，统计欧拉示性数、亏格和水密性。

## 扫描文件夹

在本目录运行以下命令，把 `/path/to/models` 换成待检查目录。脚本无需启动 Blender。

```sh
python3 -m pip install trimesh pandas tqdm
python3 mesh_topology_extractor.py /path/to/models -o report.csv
```

默认递归扫描 OBJ、STL、PLY、OFF 和 GLB。加上 `--no-recursive` 可只检查当前目录。解读亏格前应检查网格是否为单个连通、封闭且可定向的曲面。

## 许可证

本项目采用 [MIT 许可证](LICENSE)。
