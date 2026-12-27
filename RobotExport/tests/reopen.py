# Author: Yangzhi
# SPDX-License-Identifier: GPL-3.0-or-later

import bpy

s = bpy.context.scene
parts = [o for o in s.objects if "visual" in o.get("sc_key", "")]
assert len(parts) == 3 and all(len(o.data.uv_layers) for o in parts)
assert bpy.data.images["Anodized"].packed_file
assert any(n.type == "TEX_CHECKER" for n in bpy.data.materials["Baked enamel"].node_tree.nodes)
print("BLEND verified", len(parts), "UV sets and packed image")
