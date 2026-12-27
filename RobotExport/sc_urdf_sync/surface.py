# Author: Yangzhi
# SPDX-License-Identifier: GPL-3.0-or-later

"""UV preparation and texture extraction in a disposable Blender process."""

from types import SimpleNamespace as Item
import bpy
import math
from .model import extract, identifier


def active(o):
    bpy.ops.object.select_all(action="DESELECT")
    o.hide_viewport = False
    o.hide_set(False)
    o.select_set(True)
    bpy.context.view_layer.objects.active = o


def prepare(model, auto_uv, apply_modifiers=False):
    for n, i, o, local in model.sources:
        active(o)
        if apply_modifiers and o.modifiers:
            dg = bpy.context.evaluated_depsgraph_get()
            mesh = bpy.data.meshes.new_from_object(
                o.evaluated_get(dg), depsgraph=dg, preserve_all_data_layers=True
            )
            o.modifiers.clear()
            o.data = mesh
        elif o.data.users > 1:
            o.data = o.data.copy()
        if not o.data.uv_layers and auto_uv:
            bpy.ops.object.mode_set(mode="EDIT")
            bpy.ops.mesh.select_all(action="SELECT")
            bpy.ops.uv.smart_project(angle_limit=math.radians(66), island_margin=0.008)
            bpy.ops.object.mode_set(mode="OBJECT")
        if o.data.uv_layers:
            layer = next((x for x in o.data.uv_layers if x.active_render), o.data.uv_layers.active)
            o.data.uv_layers.active = layer
        if not o.data.polygons:
            raise ValueError("空网格 " + o.name)


def descriptor(mat):
    entry = Item(
        base=tuple(mat.diffuse_color[:3]) if mat else (0.55, 0.55, 0.55),
        roughness=float(mat.roughness) if mat else 0.45,
        metallic=float(mat.metallic) if mat else 0.0,
        maps={},
    )
    if not mat or not mat.use_nodes:
        return entry, None
    out = next(
        (n for n in mat.node_tree.nodes if n.type == "OUTPUT_MATERIAL" and n.is_active_output), None
    )
    if not out or not out.inputs["Surface"].links:
        raise ValueError("材质未连接输出 " + mat.name)
    bsdf = out.inputs["Surface"].links[0].from_node
    if bsdf.type not in ("BSDF_PRINCIPLED", "EEVEE_SPECULAR", "BSDF_DIFFUSE"):
        raise ValueError(mat.name + " 需要 Principled BSDF、Specular 或 Diffuse 直连输出")
    return entry, bsdf


def write_image(image, path):
    # Re-encode so packed/generated/edited pixels all travel with the package.
    old = image.filepath_raw
    fmt = image.file_format
    try:
        if image.source == "FILE" and not image.packed_file:
            from pathlib import Path

            if not Path(bpy.path.abspath(image.filepath, library=image.library)).is_file():
                raise ValueError("缺少图片 " + image.name)
        if not image.has_data:
            _ = image.pixels[0]
        if not image.has_data:
            raise ValueError("图像未加载 " + image.name)
        image.filepath_raw = str(path)
        image.file_format = "PNG"
        image.save()
        if not path.is_file():
            raise ValueError("未能写入 " + path.name)
    finally:
        image.filepath_raw = old
        image.file_format = fmt


def bake(obj, slot, channel, tree, bsdf, socket, res):
    # Separate image targets on all slots. Only the requested slot is retained.
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 1
    scene.cycles.use_denoising = False
    scene.render.bake.margin = max(2, res // 128)
    scene.render.bake.use_clear = True
    scene.render.bake.use_selected_to_active = False
    scene.render.bake.normal_space = "TANGENT"
    out = next(n for n in tree.nodes if n.type == "OUTPUT_MATERIAL" and n.is_active_output)
    previous = out.inputs["Surface"].links[0].from_socket
    emitter = None
    targets = []
    try:
        for i, s in enumerate(obj.material_slots):
            m = s.material
            if not m or not m.use_nodes:
                continue
            t = m.node_tree
            node = t.nodes.new("ShaderNodeTexImage")
            image = bpy.data.images.new("ExportBake", width=res, height=res, alpha=False)
            image.colorspace_settings.name = "sRGB" if channel == "base" else "Non-Color"
            node.image = image
            t.nodes.active = node
            targets.append((t, node))
            if i == slot:
                target = image
        typ = "NORMAL" if channel == "normal" else "EMIT"
        if typ == "EMIT":
            emitter = tree.nodes.new("ShaderNodeEmission")
            tree.links.new(socket.links[0].from_socket, emitter.inputs["Color"])
            tree.links.new(emitter.outputs[0], out.inputs["Surface"])
        if "FINISHED" not in bpy.ops.object.bake(type=typ):
            raise ValueError("Cycles 烘焙失败 " + obj.name)
        return target
    finally:
        if emitter:
            tree.nodes.remove(emitter)
            tree.links.new(previous, out.inputs["Surface"])
        for t, node in targets:
            t.nodes.remove(node)


def materials(o, tag, folders, res):
    for s in o.material_slots:
        if s.material:
            s.material = s.material.copy()
    result = []
    for i, slot in enumerate(o.material_slots):
        m = slot.material
        item, node = descriptor(m)
        result.append(item)
        if not node:
            continue
        for key, label in [
            ("base", "Base Color"),
            ("roughness", "Roughness"),
            ("metallic", "Metallic"),
            ("normal", "Normal"),
        ]:
            sock = node.inputs.get(
                label if key != "base" or node.type != "BSDF_DIFFUSE" else "Color"
            )
            if not sock:
                continue
            if not sock.is_linked:
                if key != "normal":
                    setattr(
                        item,
                        key,
                        tuple(sock.default_value[:3])
                        if key == "base"
                        else float(sock.default_value),
                    )
                continue
            if not o.data.uv_layers:
                raise ValueError(o.name + " 缺少 UV，请开启自动展开")
            link = sock.links[0]
            direct = link.from_node
            if (
                key == "normal"
                and direct.type == "NORMAL_MAP"
                and direct.inputs["Color"].is_linked
                and direct.inputs["Strength"].default_value == 1
                and not direct.inputs["Strength"].is_linked
                and direct.space == "TANGENT"
            ):
                link = direct.inputs["Color"].links[0]
                direct = link.from_node
            plain = (
                direct.type == "TEX_IMAGE"
                and direct.image
                and direct.image.source in ("FILE", "GENERATED")
                and not direct.inputs["Vector"].is_linked
                and direct.projection == "FLAT"
                and link.from_socket.name == "Color"
                and key in ("base", "normal")
            )
            im = direct.image if plain else bake(o, i, key, m.node_tree, node, sock, res)
            name = f"{tag}_{i}_{key}.png"
            write_image(im, folders[0] / name)
            for d in folders[1:]:
                import shutil

                shutil.copyfile(folders[0] / name, d / name)
            item.maps[key] = name
    return result


def gather(model, targets, res):
    folders = [p / "textures" for p in targets]
    for folder in folders:
        folder.mkdir(parents=True, exist_ok=True)
    for n, i, o, transform in model.sources:
        active(o)
        tag = f"{identifier(n)}_{i}"
        mats = materials(o, tag, folders, res)
        model.nodes[n].visuals.extend(extract(o, transform, tag, mats))
