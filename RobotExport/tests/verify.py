# Author: Yangzhi
# SPDX-License-Identifier: GPL-3.0-or-later

"""Offline acceptance checks for the sample. No Blender or Isaac Sim required."""

import json
from pathlib import Path
import sys
import mujoco as mj
import numpy as np
from pxr import Usd, UsdGeom, UsdShade, UsdPhysics as P, UsdUtils, Gf
from PIL import Image

folder = Path(sys.argv[1]).resolve()
report = json.loads((folder / "manifest.json").read_text())
fixed = report["fixed_base"]


def close(a, b, tol=1.0e-6):
    np.testing.assert_allclose(a, b, rtol=0, atol=tol)


stagepath = str(folder / "Isaac/robot.usda")
stage = Usd.Stage.Open(stagepath)
assert stage.GetDefaultPrim().GetPath() == "/Robot"
assert UsdGeom.GetStageUpAxis(stage) == "Z" and UsdGeom.GetStageMetersPerUnit(stage) == 1.0
layers, assets, unresolved = UsdUtils.ComputeAllDependencies(stagepath)
assert not unresolved, unresolved
prims = list(stage.Traverse())
assert len([p for p in prims if p.HasAPI(P.RigidBodyAPI)]) == 3
assert len([p for p in prims if p.HasAPI(P.CollisionAPI)]) == 3
assert len([p for p in prims if p.HasAPI(P.ArticulationRootAPI)]) == 1
assert len([p for p in prims if p.IsA(P.FixedJoint)]) == int(fixed)
assert len([p for p in prims if p.IsA(P.RevoluteJoint)]) == 2
cache = UsdGeom.XformCache()
m = mj.MjModel.from_xml_path(str(folder / "MuJoCo/robot.xml"))
d = mj.MjData(m)
mj.mj_forward(m, d)
assert m.nbody == 4 and m.njnt == (2 if fixed else 3) and m.nu == 2 and m.ntex == 2
assert m.nmesh == 6 and m.ngeom == 6 and d.ncon == 0
for name, xyz, mass in [
    ("Base", [0, 0, 0], 0.15339167685),
    ("Upper", [0, 0, 0.023], 0.0986948165),
    ("Fore", [0.11, 0, 0.04], 0.05891003),
]:
    path = "/Robot/Links/" + name
    body = stage.GetPrimAtPath(path)
    w = cache.GetLocalToWorldTransform(body)
    close(w.ExtractTranslation(), xyz)
    close(P.MassAPI(body).GetMassAttr().Get(), mass)
    close(m.body(name).mass, mass)
    close(d.body(name).xpos, xyz)
    close(
        sorted(P.MassAPI(body).GetDiagonalInertiaAttr().Get()), sorted(m.body(name).inertia), 1e-9
    )
    visual = stage.GetPrimAtPath(path + "/visual_" + name + "_0_0")
    binding = UsdShade.MaterialBindingAPI(visual).ComputeBoundMaterial()[0]
    assert binding
    mesh = UsdGeom.Mesh(visual)
    st = UsdGeom.PrimvarsAPI(mesh).GetPrimvar("st")
    points = np.array(mesh.GetPointsAttr().Get())
    tri = np.array(mesh.GetFaceVertexIndicesAttr().Get()).reshape(-1, 3)
    normals = np.array(mesh.GetNormalsAttr().Get())
    assert normals.shape == (tri.size, 3)
    close(np.linalg.norm(normals, axis=1), 1.0, 5e-5)
    assert mesh.GetNormalsInterpolation() == "faceVarying"
    uv = np.array(st.Get()).reshape(-1, 3, 2)
    assert len(uv) == len(tri) and np.isfinite(uv).all()
    assert np.all(np.abs(np.linalg.det(uv[:, 1:] - uv[:, 0:1])) > 1e-13), "degenerate UV " + name
    a, b, c = np.moveaxis(points[tri], 1, 0)
    assert np.min(np.linalg.norm(np.cross(b - a, c - a), axis=1)) > 1.0e-14
    gid = m.geom("vis_" + name + "_0_0").id
    assert not m.geom_contype[gid] and not m.geom_conaffinity[gid]
    mid = m.geom_dataid[gid]
    assert m.mesh_texcoordnum[mid] > 0
    mp = m.mesh_vert[m.mesh_vertadr[mid] : m.mesh_vertadr[mid] + m.mesh_vertnum[mid]]
    mp = mp @ d.geom_xmat[gid].reshape(3, 3).T + d.geom_xpos[gid]
    wp = points @ np.array(w)[:3, :3] + xyz
    close(mp.min(0), wp.min(0), 1e-5)
    close(mp.max(0), wp.max(0), 1e-5)
    print(name, len(tri), "triangles, UV OK")
for name, limit in [("Shoulder", 90), ("Elbow", 105)]:
    j = P.RevoluteJoint(stage.GetPrimAtPath("/Robot/Joints/" + name))
    close([j.GetLowerLimitAttr().Get(), j.GetUpperLimitAttr().Get()], [-limit, limit])
    close(m.joint(name).range, np.radians([-limit, limit]))
    transforms = []
    for i in (0, 1):
        parent = stage.GetPrimAtPath(getattr(j, f"GetBody{i}Rel")().GetTargets()[0])
        frame = Gf.Matrix4d(1)
        frame.SetRotate(Gf.Quatd(getattr(j, f"GetLocalRot{i}Attr")().Get()))
        frame.SetTranslateOnly(Gf.Vec3d(getattr(j, f"GetLocalPos{i}Attr")().Get()))
        transforms.append(np.array(frame * cache.GetLocalToWorldTransform(parent)))
    close(*transforms)
    close(transforms[0][0, :3], [0, 0, 1])
assert len(assets) == 5
for p in folder.glob("Isaac/textures/*png"):
    assert (folder / "MuJoCo/textures" / p.name).read_bytes() == p.read_bytes()
    if p.name.startswith("Fore") and "base" in p.name:
        im = Image.open(p)
        assert np.std(np.array(im)) > 20
for i in range(500):
    d.ctrl[:] = np.sin(i * 0.05) * 0.0004
    mj.mj_step(m, d)
assert np.isfinite(d.qpos).all() and np.linalg.norm(d.qpos[-2:]) > 1.0e-5
assert d.time > 0.99 and not any(w.number for w in d.warning)
print(
    "Verified",
    folder.name,
    "fixed" if fixed else "floating",
    "USD layers",
    len(layers),
    "assets",
    len(assets),
    "MJ steps 500, q=",
    d.qpos,
)
