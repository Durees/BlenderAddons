# Author: Yangzhi
# SPDX-License-Identifier: GPL-3.0-or-later

"""One OBJ per visual material. Dynamics come only from the source rigid bodies."""

import xml.etree.ElementTree as ET
from .model import identifier


def fmt(seq):
    return " ".join(f"{float(v):.12g}" for v in seq)


def transform(m):
    return dict(pos=fmt(m.translation), quat=fmt(m.to_quaternion()))


def obj(path, part, visual):
    with path.open("w", encoding="ascii") as f:
        for v in part.points:
            f.write("v " + fmt(v) + "\n")
        if visual:
            for n in part.normals:
                f.write("vn " + fmt(n) + "\n")
            if part.uv is not None:
                for uv in part.uv:
                    f.write("vt " + fmt(uv) + "\n")
        for i, face in enumerate(part.faces):
            items = []
            for j, vi in enumerate(face):
                k = i * 3 + j + 1
                item = str(int(vi) + 1)
                if visual:
                    item += f"/{k if part.uv is not None else ''}/{k}"
                items.append(item)
            f.write("f " + " ".join(items) + "\n")


def write(model, folder):
    meshdir = folder / "meshes"
    meshdir.mkdir()
    root = ET.Element("mujoco", model=model.name)
    add = ET.SubElement
    add(
        root,
        "compiler",
        angle="radian",
        meshdir="meshes",
        texturedir="textures",
        inertiafromgeom="false",
        autolimits="true",
        fusestatic="false",
    )
    add(root, "option", timestep="0.002")
    assets = add(root, "asset")
    world = add(root, "worldbody")
    bodies = {}
    drives = []
    for n, node in model.nodes.items():
        joint = node.joint
        key = identifier(n)
        parent = bodies[joint.parent] if joint else world
        body = add(parent, "body", name=n, **transform(joint.origin if joint else node.frame))
        bodies[n] = body
        if joint and joint.kind != "fixed":
            attrs = dict(
                name=joint.name,
                type="slide" if joint.kind == "prismatic" else "hinge",
                axis=fmt(joint.axis),
                damping=str(joint.damping),
                frictionloss=str(joint.friction),
            )
            if joint.bounds:
                attrs.update(limited="true", range=fmt(joint.bounds))
            add(body, "joint", **attrs)
            drives.append(joint)
        elif not joint and not model.fixed:
            add(body, "freejoint", name="root_free")
        m = node.mass
        add(
            body,
            "inertial",
            mass=str(m.mass),
            pos=fmt(m.center),
            quat=fmt(m.orientation),
            diaginertia=fmt(m.moments),
        )
        for v in node.visuals:
            mat = v.material
            mesh = "vis_" + v.id
            obj(meshdir / (mesh + ".obj"), v, True)
            add(assets, "mesh", name=mesh, file=mesh + ".obj", inertia="shell")
            attrs = dict(
                name=mesh,
                rgba=fmt((*mat.base, 1)),
                shininess=str(max(0.0, min(1.0, 1.0 - mat.roughness))),
                specular=str(min(1.0, 0.25 + 0.75 * mat.metallic)),
            )
            if "base" in mat.maps:
                add(assets, "texture", name=mesh, type="2d", file=mat.maps["base"])
                attrs.update(texture=mesh, rgba="1 1 1 1")
            add(assets, "material", **attrs)
            add(
                body,
                "geom",
                name=mesh,
                type="mesh",
                mesh=mesh,
                material=mesh,
                group="2",
                contype="0",
                conaffinity="0",
                density="0",
            )
        for i, c in enumerate(node.collisions):
            tag = f"col_{key}_{i}"
            args = transform(c.transform)
            if c.kind == "mesh":
                obj(meshdir / (tag + ".obj"), c, False)
                add(assets, "mesh", name=tag, file=tag + ".obj")
                args.update(mesh=tag)
            elif c.kind == "box":
                args.update(size=fmt(x * 0.5 for x in c.size))
            elif c.kind == "cylinder":
                args.update(size=fmt([c.size[0], c.size[1] * 0.5]))
            else:
                args.update(size=fmt(c.size))
            add(body, "geom", name=tag, type=c.kind, group="3", rgba="0.2 0.4 0.7 0", **args)
    if drives:
        motors = add(root, "actuator")
        for j in drives:
            attrs = {}
            if j.effort > 0:
                attrs.update(ctrllimited="true", ctrlrange=fmt([-j.effort, j.effort]))
            add(motors, "motor", name=j.name, joint=j.name, **attrs)
    ET.indent(root)
    ET.ElementTree(root).write(folder / "robot.xml", encoding="utf-8", xml_declaration=True)
