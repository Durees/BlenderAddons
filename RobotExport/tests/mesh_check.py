# Author: Yangzhi
# SPDX-License-Identifier: GPL-3.0-or-later

"""Optional regression test on a local folder of STL files. No third-party data distributed."""

import bpy
import bmesh
import sys
import json
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sc_urdf_sync import cleanup, register

register()
for filename in sys.argv[sys.argv.index("--") + 1 :]:
    bpy.ops.wm.stl_import(filepath=str(Path(filename).resolve()))
    o = bpy.context.object
    src = bmesh.new()
    src.from_mesh(o.data)
    src.normal_update()
    report = cleanup.optimize(o)
    new = bmesh.new()
    new.from_mesh(o.data)
    new.normal_update()
    assert cleanup.signature(src) == cleanup.signature(new)
    if report and report["method"] == "quads":
        assert sorted(tuple(v.co) for v in src.verts) == sorted(tuple(v.co) for v in new.verts)
    if report and report["method"] == "profile":
        assert report["sampled_mm"] <= 0.05 and report["volume_change"] <= 0.001
    print(
        json.dumps(
            {"file": Path(filename).name, "result": report, "topology": cleanup.signature(new)}
        ),
        flush=True,
    )
    src.free()
    new.free()
