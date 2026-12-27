# Author: Yangzhi
# SPDX-License-Identifier: GPL-3.0-or-later

"""Create a SolidCraft display/kinematics copy. Never rewrite a source URDF."""

from pathlib import Path
import math
import sys
import json
import subprocess
import tempfile
import shutil
import xml.etree.ElementTree as ET
import numpy as np

CLI = "/Applications/SolidCraft.app/Contents/MacOS/solidcraft-cli"
STL = np.dtype([("n", "<f4", (3,)), ("v", "<f4", (3, 3)), ("tag", "<u2")])


def vec(text):
    v = np.array(list(map(float, text.split())))
    if v.shape != (3,) or not np.isfinite(v).all():
        raise ValueError("非法三维向量")
    return v


def origin(node):
    mat = np.eye(4)
    o = node.find("origin")
    if o is None:
        return mat
    r, p, y = vec(o.get("rpy", "0 0 0"))
    cr, cp, cy = np.cos([r, p, y])
    sr, sp, sy = np.sin([r, p, y])
    mat[:3, 3] = vec(o.get("xyz", "0 0 0"))
    mat[:3, :3] = [
        [cy * cp, cy * sp * sr - sy * cr, cy * sp * cr + sy * sr],
        [sy * cp, sy * sp * sr + cy * cr, sy * sp * cr - cy * sr],
        [-sp, cp * sr, cp * cr],
    ]
    return mat


def locate(folder, name):
    if name.startswith("package://"):
        path = Path(name[10:])
        for d in (folder, *folder.parents):
            if (d / path).is_file():
                return (d / path).resolve()
    else:
        path = folder / name.removeprefix("file://")
        if path.is_file():
            return path.resolve()
    raise ValueError("不能解析网格路径 " + name)


def triangles(geo, folder):
    m = geo.find("mesh")
    if m is None:
        box = geo.find("box")
        if box is not None:
            v = (
                np.array([[x, y, z] for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)])
                * vec(box.get("size"))
                / 2
            )
            q = np.array(
                [[0, 1, 3, 2], [4, 6, 7, 5], [0, 4, 5, 1], [2, 3, 7, 6], [0, 2, 6, 4], [1, 5, 7, 3]]
            )
            return v[q[:, [0, 1, 2, 0, 2, 3]].reshape(-1, 3)]
        cyl = geo.find("cylinder")
        sphere = geo.find("sphere")
        if cyl is None and sphere is None:
            raise ValueError("不支持的几何类型")
        if cyl is not None:
            r = float(cyl.get("radius"))
            h = float(cyl.get("length")) / 2
            section = [(0, -h), (r, -h), (r, h), (0, h)]
        else:
            r = float(sphere.get("radius"))
            section = [
                (r * math.cos(a), r * math.sin(a))
                for a in np.linspace(-math.pi / 2, math.pi / 2, 25)
            ]
        a = np.arange(48) * math.pi / 24
        rings = np.array(
            [
                np.stack([rho * np.cos(a), rho * np.sin(a), np.full(48, z)], axis=1)
                for rho, z in section
            ]
        )
        out = []
        for i in range(len(rings) - 1):
            b, t = rings[i : i + 2]
            if i:
                out.append(np.stack([b, np.roll(b, -1, 0), t], axis=1))
            if i < len(rings) - 2:
                out.append(np.stack([t, np.roll(b, -1, 0), np.roll(t, -1, 0)], axis=1))
        return np.concatenate(out)
    path = locate(folder, m.get("filename"))
    suffix = path.suffix.lower()
    if suffix == ".stl":
        raw = path.read_bytes()
        count = int.from_bytes(raw[80:84], "little")
        if len(raw) == 84 + 50 * count:
            tri = np.frombuffer(raw, STL, offset=84)["v"].astype(float)
        else:
            tri = np.array(
                [
                    vec(line.split(maxsplit=1)[1])
                    for line in raw.decode().splitlines()
                    if line.strip().lower().startswith("vertex ")
                ]
            ).reshape(-1, 3, 3)
    elif suffix == ".obj":
        v, faces = [], []
        with path.open(encoding="utf8", errors="replace") as f:
            for line in f:
                fields = line.partition("#")[0].split()
                if not fields:
                    continue
                if fields[0] == "v":
                    v.append(vec(" ".join(fields[1:4])))
                elif fields[0] == "f":
                    ids = [int(x.split("/")[0]) for x in fields[1:]]
                    ix = [x - 1 if x > 0 else len(v) + x for x in ids]
                    for i in range(1, len(ix) - 1):
                        faces.append((ix[0], ix[i], ix[i + 1]))
        tri = np.array(v)[faces]
    else:
        raise ValueError("仅支持 STL、OBJ 或基础几何，遇到 " + path.name)
    scale = vec(m.get("scale", "1 1 1"))
    if np.prod(scale) < 0:
        tri = tri[:, ::-1]
    return tri * scale


def write_stl(file, tri):
    if not len(tri) or not np.isfinite(tri).all():
        raise ValueError("网格为空或含非有限坐标")
    normals = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    length = np.linalg.norm(normals, axis=1)
    valid = length > 1e-18
    if not valid.any():
        raise ValueError("网格退化")
    records = np.zeros(valid.sum(), STL)
    records["v"] = tri[valid]
    records["n"] = normals[valid] / length[valid, None]
    with file.open("wb") as f:
        f.write(bytes(80) + len(records).to_bytes(4, "little"))
        records.tofile(f)


def convert(src, dest):
    if src.suffix.lower() != ".urdf" or dest.suffix.lower() != ".sc" or dest.exists():
        raise ValueError("需要 .urdf 输入与未占用的 .sc 输出路径")
    root = ET.parse(src).getroot()
    links = {l.get("name"): l for l in root.findall("link")}
    joints = root.findall("joint")
    if not links or len(links) != len(root.findall("link")):
        raise ValueError("缺少 link 或 link 名称重复")
    children = {j.find("child").get("link") for j in joints}
    roots = set(links) - children
    if len(roots) != 1 or len(joints) != len(links) - 1:
        raise ValueError("仅支持单根 URDF 树")
    base = next(iter(roots))
    frames = {base: np.eye(4)}
    order = []
    todo = [base]
    names = set()
    for parent in todo:
        for j in joints:
            if j.find("parent").get("link") != parent:
                continue
            child = j.find("child").get("link")
            name = j.get("name")
            if child in frames or child not in links or name in names:
                raise ValueError("URDF 环路、重复关节或无效 link")
            names.add(name)
            if j.find("mimic") is not None or j.get("type") not in (
                "fixed",
                "revolute",
                "continuous",
                "prismatic",
            ):
                raise ValueError("尚不支持耦合或多自由度关节 " + name)
            frames[child] = frames[parent] @ origin(j)
            todo.append(child)
            order.append((parent, child, j))
    if len(frames) != len(links):
        raise ValueError("URDF 有孤立 link")
    skip = None
    if (
        not links[base].findall("visual")
        and len([t for t in order if t[0] == base]) == 1
        and order[0][2].get("type") == "fixed"
    ):
        skip = base
        base = order[0][1]
    commands = []

    def add(command, **params):
        commands.append(dict(command=command, params=params))

    with tempfile.TemporaryDirectory(prefix="urdf-sc-") as tmp:
        tmp = Path(tmp)
        for i, name in enumerate(todo):
            if name == skip:
                continue
            visuals = links[name].findall("visual")
            if not visuals:
                raise ValueError("缺少 visual 的 link " + name)
            shapes = []
            for visual in visuals:
                pose = frames[name] @ origin(visual)
                shapes.append(
                    triangles(visual.find("geometry"), src.parent) @ pose[:3, :3].T + pose[:3, 3]
                )
            path = tmp / f"part_{i:04d}.stl"
            write_stl(path, np.concatenate(shapes))
            add("file.insert_mesh", path=str(path), name=name, units="m")
            color = visuals[0].find("material/color")
            if color is not None:
                rgb = [
                    max(0, min(255, round(float(x) * 255))) for x in color.get("rgba").split()[:3]
                ]
                add("appearance.assign", bodies=[path.stem], color="#%02x%02x%02x" % tuple(rgb))
        add("occurrence.ground", occurrence=base + ":1", grounded=True)
        for parent, child, j in order:
            if parent == skip:
                continue
            frame = frames[child]
            typ = j.get("type")
            axis = frame[:3, :3] @ vec(
                j.find("axis").get("xyz") if j.find("axis") is not None else "1 0 0"
            )
            if np.linalg.norm(axis) < 1e-10:
                raise ValueError("关节轴为零")
            params = dict(
                type=dict(fixed="rigid", prismatic="slider").get(typ, "revolute"),
                name=j.get("name"),
                a=parent,
                b=child,
                at=dict(
                    occurrence=parent,
                    point=(frame[:3, 3] * 1000).tolist(),
                    z=(axis / np.linalg.norm(axis)).tolist(),
                ),
            )
            lim = j.find("limit")
            if typ in ("prismatic", "revolute") and lim is not None:
                k = 1000 if typ == "prismatic" else 180 / math.pi
                pair = [float(lim.get(x, "0")) * k for x in ("lower", "upper")]
                if not pair[0] <= 0 <= pair[1]:
                    raise ValueError("当前版本要求关节零位在范围内 " + j.get("name"))
                params["limits"] = [pair]
            add("joint.as_built", **params)
        add("joint.list")
        stage = tmp / "assembly.sc"
        p = subprocess.run(
            [CLI, "run", "-", "--save", str(stage), "--results"],
            input=json.dumps(commands),
            capture_output=True,
            text=True,
            timeout=240,
        )
        if p.returncode:
            raise ValueError((p.stdout or p.stderr)[-650:])
        last = json.loads(p.stdout)[-1]
        if last["errors"] or last["conflicts"] or last["floating"]:
            raise ValueError("装配校验失败 " + str(last["errors"]))
        with stage.open("rb") as f, dest.open("xb") as g:
            shutil.copyfileobj(f, g)
        return len(last["joints"])


if __name__ == "__main__":
    try:
        n = convert(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
        print(f"已创建运动预览副本，共 {n} 个关节")
    except Exception as e:
        sys.exit(str(e))
