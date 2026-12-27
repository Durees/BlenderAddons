# Author: Yangzhi
# SPDX-License-Identifier: GPL-3.0-or-later

"""Phobos imports the rig once. Refresh preserves objects and animation."""

import hashlib
import json
import math
from pathlib import Path
import uuid
import xml.etree.ElementTree as ET

import bpy
from mathutils import Euler, Matrix, Vector
from .client import limits

REBUILD = "模型结构或关节轴发生变化，请另开空白 Blender 文件重新导入"
BOUND = ("revolute", "prismatic")


def vec(node, key, default="0 0 0"):
    return (
        tuple(map(float, node.get(key, default).split()))
        if node is not None
        else tuple(map(float, default.split()))
    )


def pose(node):
    p = node.find("origin")
    return (
        Matrix.Translation(Vector(vec(p, "xyz"))) @ Euler(vec(p, "rpy"), "XYZ").to_matrix().to_4x4()
    )


def near(a, b):
    return len(a) == len(b) and all(
        math.isclose(x, y, abs_tol=1e-6, rel_tol=1e-6) for x, y in zip(a, b)
    )


def read_model(path):
    root = ET.parse(path).getroot()
    parts, signatures, hashes = {}, [], {}
    joints = {j.find("child").get("link"): j for j in root.findall("joint")}
    for link in root.findall("link"):
        name = link.get("name")
        j = joints.get(name)
        parent = None
        if j is not None:
            parent = j.find("parent").get("link")
            signatures.append(
                (name, parent, j.get("name"), j.get("type"), vec(j.find("axis"), "xyz", "1 0 0"))
            )
        parts[name, "link", 0] = (j, None, None)
        for role in ("visual", "collision", "inertial"):
            for idx, node in enumerate(link.findall(role)):
                file = digest = None
                if role != "inertial":
                    mesh = node.find("geometry/mesh")
                    if mesh is None or vec(mesh, "scale", "1 1 1") != (1.0, 1.0, 1.0):
                        raise ValueError("仅支持 SolidCraft 原生单位的 STL 网格")
                    file = (path.parent / mesh.get("filename")).resolve()
                    if (
                        file.suffix.lower() != ".stl"
                        or file.parent != (path.parent / "meshes").resolve()
                    ):
                        raise ValueError("网格路径超出本次导出目录")
                    if file not in hashes:
                        hashes[file] = hashlib.sha256(file.read_bytes()).hexdigest()
                    digest = hashes[file]
                parts[name, role, idx] = (node, file, digest)
    if not any(k[1] == "visual" for k in parts):
        raise ValueError("没有可同步的可视网格")
    signature = json.dumps([sorted(signatures), sorted(parts)])
    return parts, signature


def constraint(o):
    kind = "LIMIT_ROTATION" if o.get("joint/type") == "revolute" else "LIMIT_LOCATION"
    items = [c for c in o.pose.bones[0].constraints if c.type == kind and c.owner_space == "LOCAL"]
    if len(items) != 1:
        raise ValueError(o.name + " 缺少唯一的 Phobos 关节约束")
    return items[0]


def local_limits(o):
    c = constraint(o)
    bone = [c.min_y, c.max_y]
    props = [o["joint/limits/lower"], o["joint/limits/upper"]]
    base = list(o["sc_limits"])
    if near(props, base):
        return bone if not near(bone, base) else base
    if not near(bone, base) and not near(props, bone):
        raise ValueError(o.name + " 的 Phobos 属性与骨骼约束冲突")
    return props


def set_limits(o, pair):
    c = constraint(o)
    c.min_y, c.max_y = pair
    o["joint/limits/lower"], o["joint/limits/upper"] = pair
    o["sc_limits"] = list(pair)


def joint_limits(node):
    lim = node.find("limit")
    if (
        node.get("type") in BOUND
        and lim is not None
        and "lower" in lim.attrib
        and "upper" in lim.attrib
    ):
        return [float(lim.get(k)) for k in ("lower", "upper")]


def assign_joint(o, node, joints):
    name = node.get("name")
    o["sc_joint"] = name
    o["sc_id"] = -1
    lim = node.find("limit")
    if lim is not None:
        for k in ("effort", "velocity"):
            if k in lim.attrib:
                o["joint/limits/" + k] = float(lim.get(k))
    if node.get("type") == "continuous" and node.find("mimic") is None:
        matches = [
            j
            for j in joints
            if j["name"] == name and not j["suppressed"] and j["type"] == "revolute"
        ]
        if len(matches) == 1:
            o["sc_id"] = matches[0]["id"]
    pair = joint_limits(node)
    if pair:
        set_limits(o, pair)
        matches = [j for j in joints if j["name"] == name and not j["suppressed"]]
        expected = "revolute" if node.get("type") == "revolute" else "slider"
        if len(matches) == 1 and matches[0]["type"] == expected and node.find("mimic") is None:
            j = matches[0]
            vals = j["values"][0].get("limits")
            if vals and None not in vals and near(limits(j), pair):
                o["sc_id"] = j["id"]


def find_link(ctx):
    o = ctx.active_object
    while o and o.parent and o.type != "ARMATURE":
        o = o.parent
    if o and o.get("sc_uid") == ctx.scene.get("sc_uid", "") and o.get("sc_limits") is not None:
        return o


def push_request(o, pair):
    if not o or o.get("sc_id", -1) < 0:
        raise ValueError("仅支持同名且唯一的旋转或滑动关节")
    return dict(
        name=o["sc_joint"],
        id=o["sc_id"],
        type="revolute" if o["joint/type"] == "revolute" else "slider",
        before=list(o["sc_limits"]),
        after=list(pair),
    )


def first(ctx, path, parts, meta):
    names = [k[0] for k in parts if k[1] == "link"]
    if any(n in bpy.data.objects or len(n.encode()) > 63 for n in names):
        raise ValueError("Link 名称已存在或过长。请使用空白文件与简短名称")
    before = set(bpy.data.objects)
    try:
        if "FINISHED" not in bpy.ops.phobos.import_robot_model(filepath=str(path)):
            raise ValueError("Phobos 导入失败")
        pool = set(ctx.scene.objects) - before
        uid = uuid.uuid4().hex
        for key, (node, file, digest) in parts.items():
            name, role, idx = key
            if role == "link":
                o = bpy.data.objects[name]
                if o not in pool or o.phobostype != "link":
                    raise ValueError("无法定位 Phobos link " + name)
                if node is not None:
                    assign_joint(o, node, meta["joints"])
                else:
                    o["model/name"] = Path(meta["source"]).stem
            else:
                choices = [
                    x for x in pool if x.parent == bpy.data.objects[name] and x.phobostype == role
                ]
                if file:
                    choices = [
                        x for x in choices if Path(x.data.get("input_file", "")).resolve() == file
                    ]
                if not choices:
                    raise ValueError("Phobos 未生成预期对象 " + str(key))
                o = min(choices, key=lambda x: x.name)
                o.name = f"{name}.{role}.{idx:02d}"
                if digest:
                    o["sc_hash"] = digest
                if role == "visual" and o.active_material:
                    color = node.find("material/color")
                    if color is not None:
                        o.active_material.diffuse_color = vec(color, "rgba")
                if role != "visual":
                    o.hide_render = True
                    o.hide_set(True)
            pool.remove(o)
            o["sc_uid"] = uid
            o["sc_key"] = json.dumps(key)
        ctx.scene["sc_uid"] = uid
    except Exception:
        for o in set(ctx.scene.objects) - before:
            bpy.data.objects.remove(o, do_unlink=True)
        raise


def mesh_data(file, old):
    if "FINISHED" not in bpy.ops.wm.stl_import(filepath=str(file)):
        raise ValueError("STL 读取失败 " + file.name)
    tmp = bpy.context.active_object
    new = tmp.data
    bpy.data.objects.remove(tmp, do_unlink=True)
    if not new.vertices:
        raise ValueError("STL 没有顶点")
    new.name = old.name + ".sync"
    for m in old.materials:
        new.materials.append(m)
    return new


def refresh(ctx, parts, meta, force):
    table = {}
    for o in ctx.scene.objects:
        if o.get("sc_uid") != ctx.scene["sc_uid"]:
            continue
        key = tuple(json.loads(o["sc_key"]))
        if key in table:
            raise ValueError("存在重复同步对象 " + o.name)
        table[key] = o
    if set(table) != set(parts):
        raise ValueError(REBUILD)
    changed = []
    for key, (node, file, digest) in parts.items():
        name, role, _ = key
        o = table[key]
        parent = (
            (node.find("parent").get("link") if node is not None else None)
            if role == "link"
            else name
        )
        if parent and o.parent != table[parent, "link", 0]:
            raise ValueError(REBUILD)
        if role == "link" and node is not None and joint_limits(node):
            constraint(o)
            if not force and "sc_limits" in o and not near(local_limits(o), o["sc_limits"]):
                raise ValueError(o.name + " 有未回写限位，请先回写或选择放弃本地限位")
        if digest and digest != o.get("sc_hash") and not o.sc_keep_mesh:
            if (
                o.data.shape_keys
                or o.data.uv_layers
                or o.vertex_groups
                or len(o.data.materials) > 1
            ):
                raise ValueError(o.name + " 有 UV、形态键、权重或多材质，请先锁定网格")
            changed.append((o, file, digest))
    # Stage STL imports before replacing any existing datablocks.
    previous = ctx.view_layer.objects.active
    selected = list(ctx.selected_objects)
    meshes = {}
    try:
        for o, file, digest in changed:
            k = (file, o.data)
            if k not in meshes:
                meshes[k] = mesh_data(file, o.data)
    finally:
        bpy.ops.object.select_all(action="DESELECT")
        for o in selected:
            o.select_set(True)
        ctx.view_layer.objects.active = previous
    old = set()
    for o, file, digest in changed:
        old.add(o.data)
        o.data = meshes[file, o.data]
        o["sc_hash"] = digest
    for m in old:
        if m.users == 0 and not m.use_fake_user:
            bpy.data.meshes.remove(m)
    for key, (node, file, digest) in parts.items():
        o = table[key]
        if node is None:
            continue
        role = key[1]
        # Phobos bone parenting encodes the rest transform in parent inverse.
        o.matrix_basis = o.matrix_parent_inverse.inverted() @ pose(node)
        if role == "link":
            assign_joint(o, node, meta["joints"])
        elif role == "inertial":
            o["mass"] = float(node.find("mass").get("value"))
            t = node.find("inertia")
            o["inertia"] = [float(t.get(k)) for k in ("ixx", "ixy", "ixz", "iyy", "iyz", "izz")]
    return len(changed)


def apply(ctx, folder, meta, force=False):
    if ctx.mode != "OBJECT" or not hasattr(bpy.types.Object, "phobostype"):
        raise ValueError("请启用 Phobos 并切至物体模式")
    scene = ctx.scene
    path = Path(folder) / "robot.urdf"
    parts, sig = read_model(path)
    is_refresh = bool(scene.get("sc_uid"))
    previous = {o: o.data for o in scene.objects if o.type == "MESH"} if is_refresh else {}
    if is_refresh:
        if sig != scene["sc_signature"]:
            raise ValueError(REBUILD)
        n = refresh(ctx, parts, meta, force)
        msg = f"已同步 · 更新 {n} 个网格对象"
    else:
        first(ctx, path, parts, meta)
        scene["sc_signature"] = sig
        scene["sc_bound"] = meta["source"]
        msg = f"已导入 {sum(k[1] == 'link' for k in parts)} 个 Link"
    from .panel import clean

    changed = {o for o in scene.objects if o.type == "MESH" and previous.get(o) != o.data}
    reports = clean(scene, only=changed)
    if reports:
        msg += f" · 优化 {len(reports)} 件"
    scene["sc_xml"] = path.read_text(encoding="utf8")
    scene["sc_revision"] = meta["version"]
    scene["sc_warnings"] = "\n".join(meta["warnings"])
    ctx.view_layer.update()
    return msg
