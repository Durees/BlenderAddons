# Author: Yangzhi
# SPDX-License-Identifier: GPL-3.0-or-later

"""Run only on a temporary .blend copy with factory defaults and autoexec off."""

import bpy
import sys
import traceback
import json
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from sc_urdf_sync import model, surface


def main(spec):
    scene = bpy.context.scene
    targets = spec["targets"]
    folder = Path(spec["folder"])
    report = {"targets": targets, "fixed_base": spec["fixed"], "warnings": []}
    data = None
    sims = [folder / k for k in targets if k != "Blender"]
    for k in targets:
        (folder / k).mkdir()
    if sims:
        data = model.parse(scene, spec["source"], spec["fixed"])
        surface.prepare(data, spec["uv"])
        report["robot"] = data.name
        report["links"] = list(data.nodes)
        report["joints"] = [j.name for j in data.joints.values()]
        report["warnings"].extend(
            [
                "Convex hull mesh collision. Check concave parts.",
                "URDF effort drives are not tuned controllers. Check limits before simulation.",
            ]
        )
    if "Blender" in targets:
        for img in bpy.data.images:
            if img.source == "GENERATED" and img.has_data and not img.packed_file:
                img.pack()
        bpy.ops.file.pack_all()
        missing = [
            img.name
            for img in bpy.data.images
            if img.users and img.source == "FILE" and not img.packed_file
        ]
        if missing:
            raise ValueError("无法打包图片 " + ", ".join(missing))
        bpy.ops.wm.save_as_mainfile(
            filepath=str(folder / "Blender" / "robot.blend"),
            compress=True,
            copy=True,
            relative_remap=True,
        )
    if sims:
        surface.prepare(data, spec["uv"], apply_modifiers=True)
        surface.gather(data, sims, spec["resolution"])
        report["visuals"] = [
            dict(
                link=n, mesh=v.id, triangles=len(v.faces), uv=v.uv is not None, maps=v.material.maps
            )
            for n, node in data.nodes.items()
            for v in node.visuals
        ]
        if "MuJoCo" in targets:
            from sc_urdf_sync import mjcf

            mjcf.write(data, folder / "MuJoCo")
        if "Isaac" in targets:
            from sc_urdf_sync import isaac

            isaac.write(data, folder / "Isaac")
    (folder / "manifest.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf8"
    )


if __name__ == "__main__":
    spec = Path(sys.argv[sys.argv.index("--") + 1])
    try:
        main(json.loads(spec.read_text(encoding="utf8")))
    except Exception as exc:
        spec.with_suffix(".error").write_text(str(exc), encoding="utf8")
        traceback.print_exc()
        raise
