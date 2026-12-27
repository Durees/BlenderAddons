# Author: Yangzhi
# SPDX-License-Identifier: MIT OR GPL-3.0-or-later

"""在独立 Blender 后台进程中逐个测试两个单文件版本。"""

import importlib
from pathlib import Path
import sys
from unittest.mock import Mock

import bpy


PROPERTIES = (
    "material_validator_results",
    "material_validator_active_index",
    "material_validator_show_details",
)


def check_validation(addon):
    scene = bpy.context.scene
    ops = bpy.ops.material
    assert scene.material_validator_active_index == 0
    assert not scene.material_validator_show_details
    assert not scene.material_validator_results

    material = bpy.data.materials.new("Single file test")
    material.use_nodes = True
    tree = material.node_tree
    tree.nodes.clear()
    output = tree.nodes.new("ShaderNodeOutputMaterial")
    shader = tree.nodes.new("ShaderNodeBsdfDiffuse")
    unused = tree.nodes.new("ShaderNodeValue")
    tree.links.new(shader.outputs[0], output.inputs["Surface"])

    assert ops.validate_connections() == {'FINISHED'}
    results = scene.material_validator_results
    assert any(r.material_name == material.name and r.node_name == shader.name
               and r.socket_name == "Color" and r.issue_type == "缺失连接" for r in results)
    assert any(r.node_name == unused.name and r.issue_type == "未使用节点" for r in results)
    # 后台没有可绘制的区域，记录面板传给 Blender 的列表绑定。
    panel = Mock()
    addon.MATERIAL_PT_connection_validator.draw(panel, bpy.context)
    panel.layout.template_list.assert_called_once_with(
        "MATERIAL_UL_validation_results", "", scene, "material_validator_results",
        scene, "material_validator_active_index",
    )
    assert ops.fix_missing_connections() == {'FINISHED'}
    assert shader.inputs["Color"].links[0].from_node.type == 'RGB'
    assert ops.validate_connections() == {'FINISHED'}
    assert not any(r.issue_type == "缺失连接" for r in results)
    assert len(results) == 1
    assert ops.clear_validation_results() == {'FINISHED'}
    assert not results

    panel.reset_mock()
    addon.MATERIAL_PT_connection_validator.draw(panel, bpy.context)
    panel.layout.template_list.assert_not_called()

    tree.nodes.remove(unused)
    assert ops.validate_connections() == {'FINISHED'}
    assert not results
    bpy.data.materials.remove(material)


def main():
    if not bpy.app.background or bpy.data.filepath:
        raise RuntimeError("请使用 --background --factory-startup 在空白后台进程中运行")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    for name in ("material_connection_validator_single", "material_validator_single"):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        addon = importlib.import_module(name)
        addon.register()
        try:
            assert bpy.types.MATERIAL_PT_connection_validator is addon.MATERIAL_PT_connection_validator
            assert bpy.types.MATERIAL_UL_validation_results is addon.MATERIAL_UL_validation_results
            check_validation(addon)
        finally:
            addon.unregister()
        assert not any(hasattr(bpy.types.Scene, prop) for prop in PROPERTIES)
        assert not any(cls.is_registered for cls in addon.classes)
        print(f"PASS {name} on Blender {bpy.app.version_string}")


if __name__ == "__main__":
    main()
