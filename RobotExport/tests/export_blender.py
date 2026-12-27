# Author: Yangzhi
# SPDX-License-Identifier: GPL-3.0-or-later

"""Run after opening the example SCARA.blend, via Blender --python."""

import bpy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import sc_urdf_sync as plugin
from sc_urdf_sync import panel

plugin.register()
scene = bpy.context.scene
source = Path(bpy.data.filepath).with_suffix(".urdf")
scene.sc_source = str(source)
scene.sc_output = str(Path(sys.argv[sys.argv.index("--") + 1]).resolve())
scene.sc_bake = "256"
scene.sc_fixed = "--float" not in sys.argv
assert scene.get("sc_uid")
assert "FINISHED" in bpy.ops.scurdf.optimize()
visuals = [o for o in scene.objects if "visual" in o.get("sc_key", "")]
print(
    "TOPOLOGY",
    [(o.name, len(o.data.polygons), o.data.get("sc_cleanup")) for o in visuals],
    flush=True,
)
assert sum(len(o.data.polygons) for o in visuals) == 2344
assert (
    sum(len(o.data.polygons) for o in scene.objects if "collision" in o.get("sc_key", "")) == 40310
)
# Make a procedural base color so the copy must run an actual Cycles bake.
o = next(o for o in visuals if o.name.startswith("Fore"))
mat = bpy.data.materials.new("Baked enamel")
mat.use_nodes = True
o.data.materials[0] = mat
tree = mat.node_tree
bsdf = next(n for n in tree.nodes if n.type == "BSDF_PRINCIPLED")
bsdf.inputs["Metallic"].default_value = 0.28
bsdf.inputs["Roughness"].default_value = 0.3
checker = tree.nodes.new("ShaderNodeTexChecker")
checker.inputs["Color1"].default_value = (0.01, 0.22, 0.35, 1)
checker.inputs["Color2"].default_value = (0.09, 0.55, 0.68, 1)
checker.inputs["Scale"].default_value = 6
tree.links.new(checker.outputs["Color"], bsdf.inputs["Base Color"])
noise = tree.nodes.new("ShaderNodeTexNoise")
noise.inputs["Scale"].default_value = 25
tree.links.new(noise.outputs["Fac"], bsdf.inputs["Roughness"])
tree.links.new(checker.outputs["Fac"], bsdf.inputs["Metallic"])
bump = tree.nodes.new("ShaderNodeBump")
bump.inputs["Distance"].default_value = 0.0003
tree.links.new(noise.outputs["Fac"], bump.inputs["Height"])
tree.links.new(bump.outputs[0], bsdf.inputs["Normal"])
# The other link exercises packed image extraction.
o = next(o for o in visuals if o.name.startswith("Upper"))
mat = o.active_material
shader = next(n for n in mat.node_tree.nodes if n.type == "EEVEE_SPECULAR")
im = bpy.data.images.new("Anodized", width=32, height=32)
im.pixels[:] = [0.95, 0.59, 0.19, 1.0] * 1024
im.pack()
tex = mat.node_tree.nodes.new("ShaderNodeTexImage")
tex.image = im
mat.node_tree.links.new(tex.outputs["Color"], shader.inputs["Base Color"])
original = bpy.data.filepath
assert "FINISHED" in bpy.ops.scurdf.export_robot(target="ALL")
assert original == bpy.data.filepath and not any(o.data.uv_layers for o in visuals)
print("OUTPUT:", panel.latest)
assert (Path(panel.latest) / "manifest.json").exists()
