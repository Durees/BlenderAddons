# Author: Yangzhi
# SPDX-License-Identifier: GPL-3.0-or-later

"""One zero-pose link graph, shared by USD and MJCF writers."""

import json
import re
import math
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace as Item

import numpy as np
from mathutils import Matrix, Vector
from .bridge import vec, pose
from .convert import triangles


def identifier(value):
    clean = re.sub("[^A-Za-z0-9_]", "_", value)
    return ("L_" + clean if clean[:1].isdigit() else clean) or "unnamed"


def table(scene):
    result = {}
    if not scene.get("sc_uid"):
        raise ValueError("请先连接并导入 SolidCraft 模型")
    for o in scene.objects:
        if o.get("sc_uid") != scene["sc_uid"]:
            continue
        key = tuple(json.loads(o["sc_key"]))
        if key in result:
            raise ValueError("重复同步 ID " + str(key))
        result[key] = o
    return result


def rest(o):
    result = Matrix.Identity(4)
    while o is not None:
        result = o.matrix_parent_inverse @ o.matrix_basis @ result
        o = o.parent
    return result


def mass_properties(link):
    i = link.find("inertial")
    if i is None:
        return None
    t = i.find("inertia")
    M = pose(i)
    R = np.array(M.to_3x3())
    inertia = np.array(
        [[float(t.get("i" + "".join(sorted((a, b))))) for a in "xyz"] for b in "xyz"]
    )
    d, v = np.linalg.eigh(R @ inertia @ R.T)
    if np.linalg.det(v) < 0:
        v[:, -1] *= -1
    mass = float(i.find("mass").get("value"))
    if mass <= 0 or not math.isfinite(mass) or min(d) <= 0 or d[2] > d[0] + d[1] + 1.0e-10:
        raise ValueError("无效质量或惯量 " + link.get("name"))
    return Item(
        mass=mass, center=M.translation, moments=d, orientation=Matrix(v.tolist()).to_quaternion()
    )


def geom_from_tri(tri):
    points, indices = np.unique(tri.reshape(-1, 3), axis=0, return_inverse=True)
    return points, indices.reshape(-1, 3)


def collision(c, folder, embedded):
    g = c.find("geometry")
    kind = next(iter(g)).tag
    if kind not in ("mesh", "box", "sphere", "cylinder"):
        raise ValueError("不支持的碰撞体 " + kind)
    points = faces = size = None
    if kind == "mesh":
        if folder:
            points, faces = geom_from_tri(triangles(g, folder))
        elif embedded:
            mesh = embedded.data
            mesh.calc_loop_triangles()
            points = np.array([p.co[:] for p in mesh.vertices])
            faces = np.array([p.vertices[:] for p in mesh.loop_triangles])
        else:
            raise ValueError("未找到碰撞网格，请指定源 URDF")
    elif kind == "box":
        size = vec(g.find(kind), "size")
    elif kind == "cylinder":
        size = (float(g.find(kind).get("radius")), float(g.find(kind).get("length")))
    else:
        size = (float(g.find(kind).get("radius")),)
    return Item(kind=kind, transform=pose(c), points=points, faces=faces, size=size)


def parse(scene, source, fixed):
    objects = table(scene)
    if source:
        path = Path(source)
        xml = ET.parse(path).getroot()
        folder = path.parent
    else:
        if not scene.get("sc_xml") or ".preview" in scene.get("sc_bound", ""):
            raise ValueError("请指定原始 URDF，或对原生装配体先点更新模型")
        xml = ET.fromstring(scene["sc_xml"])
        folder = None
    links = {l.get("name"): l for l in xml.findall("link")}
    if not links or len(links) != len(xml.findall("link")):
        raise ValueError("Link 缺失或同名")
    joints = {}
    for j in xml.findall("joint"):
        name = j.get("name")
        kind = j.get("type")
        if (
            kind not in ("fixed", "revolute", "continuous", "prismatic")
            or j.find("mimic") is not None
        ):
            raise ValueError("暂不支持多自由度或耦合关节 " + name)
        parent, child = [j.find(k).get("link") for k in ("parent", "child")]
        if child in joints or child not in links or parent not in links:
            raise ValueError("无效关节树 " + name)
        axis = Vector(vec(j.find("axis"), "xyz", "1 0 0"))
        if not axis.length:
            raise ValueError("关节轴为零 " + name)
        limit = j.find("limit")
        bounds = None
        if kind in ("prismatic", "revolute"):
            if limit is None:
                raise ValueError("关节缺少限位 " + name)
            bounds = [float(limit.attrib[k]) for k in ("lower", "upper")]
            if bounds[0] >= bounds[1]:
                raise ValueError("限位无效 " + name)
        dyn = j.find("dynamics")
        joints[child] = Item(
            name=name,
            kind=kind,
            parent=parent,
            child=child,
            origin=pose(j),
            axis=axis.normalized(),
            bounds=bounds,
            effort=float(limit.get("effort", "0")) if limit is not None else 0,
            speed=float(limit.get("velocity", "0")) if limit is not None else 0,
            damping=float(dyn.get("damping", "0")) if dyn is not None else 0,
            friction=float(dyn.get("friction", "0")) if dyn is not None else 0,
        )
    roots = set(links) - set(joints)
    if len(roots) != 1:
        raise ValueError("机器人必须为单根树")
    base = roots.pop()
    frames = {base: Matrix.Identity(4)}
    order = [base]
    for name in order:
        for j in joints.values():
            if j.parent == name:
                order.append(j.child)
                frames[j.child] = frames[name] @ j.origin
    if len(order) != len(links):
        raise ValueError("URDF 环路或断链")
    # SolidCraft emits an empty base_link above a grounded occurrence.
    if (
        all(links[base].find(k) is None for k in ("visual", "collision", "inertial"))
        and sum(j.parent == base for j in joints.values()) == 1
        and joints[order[1]].kind == "fixed"
    ):
        order.pop(0)
        base = order[0]
        joints.pop(base)
    active = {
        o.get("sc_joint")
        for key, o in objects.items()
        if key[1] == "link" and o.get("joint/type") in ("revolute", "continuous", "prismatic")
    }
    if active != {j.name for j in joints.values() if j.kind != "fixed"}:
        raise ValueError("源 URDF 运动关节名称与场景不一致，请核对绑定")
    if len({identifier(n) for n in order}) != len(order):
        raise ValueError("USD 名称规范化后有重名")
    if len({identifier(j.name) for j in joints.values()}) != len(joints):
        raise ValueError("关节名称冲突")
    nodes = {}
    for n in order:
        link = links[n]
        mass = mass_properties(link)
        if mass is None:
            raise ValueError(f"{n} 缺少惯量，请补充原 URDF 的 inertial")
        cols = [
            collision(c, folder, objects.get((n, "collision", i)))
            for i, c in enumerate(link.findall("collision"))
        ]
        nodes[n] = Item(
            name=n, frame=frames[n], mass=mass, collisions=cols, visuals=[], joint=joints.get(n)
        )
    sources = []
    for (n, role, i), o in objects.items():
        if role != "visual":
            continue
        if n not in nodes:
            raise ValueError("视觉 link 无法匹配源 URDF " + n)
        if o.parent != objects.get((n, "link", 0)):
            raise ValueError("视觉层级已改变 " + o.name)
        sources.append((n, i, o, frames[n].inverted() @ rest(o)))
    for n in order:
        if links[n].findall("visual") and not any(s[0] == n for s in sources):
            raise ValueError("缺少 visual " + n)
    if not sources:
        raise ValueError("缺少视觉网格")
    return Item(
        name=identifier(xml.get("name", "Robot")),
        nodes=nodes,
        base=base,
        fixed=fixed,
        sources=sources,
        joints=joints,
        warnings=[],
    )


def extract(o, transform, tag, materials):
    mesh = o.data
    mesh.calc_loop_triangles()
    uv = mesh.uv_layers.active
    normal_transform = transform.to_3x3().inverted().transposed()
    for slot in sorted(set(t.material_index for t in mesh.loop_triangles)):
        faces = [t for t in mesh.loop_triangles if t.material_index == slot]
        ids = np.array([list(t.loops) for t in faces], dtype=int)
        if transform.to_3x3().determinant() < 0:
            ids = ids[:, ::-1]
        loops = ids.ravel()
        vertices, index = np.unique(
            [mesh.loops[int(i)].vertex_index for i in loops], return_inverse=True
        )
        points = np.array([tuple(transform @ mesh.vertices[int(i)].co) for i in vertices])
        normals = np.array(
            [
                tuple((normal_transform @ mesh.corner_normals[int(i)].vector).normalized())
                for i in loops
            ]
        )
        coords = np.array([uv.data[int(i)].uv[:] for i in loops]) if uv else None
        mat = (
            materials[slot]
            if materials
            else Item(base=(0.55, 0.55, 0.55), roughness=0.45, metallic=0.0, maps={})
        )
        if mat.maps and coords is None:
            raise ValueError("贴图缺少 UV " + o.name)
        yield Item(
            id=tag + "_" + str(slot),
            points=points,
            faces=index.reshape(-1, 3),
            normals=normals,
            uv=coords,
            material=mat,
        )
