# Author: Yangzhi
# SPDX-License-Identifier: GPL-3.0-or-later

"""Conservative cleanup of CAD visual meshes. All distances are metres."""

import math
from collections import Counter
import bmesh
import bpy
import numpy as np
from mathutils.bvhtree import BVHTree


def signature(bm):
    return (
        len(bm.verts) - len(bm.edges) + len(bm.faces),
        sum(not e.is_manifold or not e.is_contiguous for e in bm.edges),
    )


def sampled_distance(a, b):
    # Test every vertex, edge midpoint and face centre, in both directions.
    def directed(x, y):
        y.verts.index_update()
        tris = [[l.vert.index for l in t] for t in y.calc_loop_triangles()]
        tree = BVHTree.FromPolygons([v.co * 1000 for v in y.verts], tris, all_triangles=True)
        return (
            max(
                max(tree.find_nearest(v.co * 1000)[3] for v in x.verts),
                max(tree.find_nearest((e.verts[0].co + e.verts[1].co) * 500)[3] for e in x.edges),
                max(
                    tree.find_nearest(
                        sum((l.vert.co for l in tri), tri[0].vert.co * 0) * (1000 / 3)
                    )[3]
                    for tri in x.calc_loop_triangles()
                ),
            )
            / 1000
        )

    return max(directed(a, b), directed(b, a))


def extrusion(src, axis):
    # Recover one planar end cap, including holes, from the original triangles.
    # Bridge the two identical profiles with strips, then simplify cap interiors.
    z = src[:, axis]
    low, high = z.min(), z.max()
    if high - low <= 1e-7:
        return
    for end, other in [(high, low), (low, high)]:
        cap = np.abs(z - end) < 1.0e-7
        yield cap, other


def profile_rings(v, tri, cap, axis, other):
    """Inset rings on both caps, matching quad walls and constrained planar fill."""
    from mathutils.geometry import delaunay_2d_cdt
    from mathutils import Vector

    faces = tri[cap[tri].all(axis=1)]
    if not len(faces):
        return None
    directed = faces[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2).tolist()
    count = Counter(tuple(sorted(edge)) for edge in directed)
    edges = [(a, b) for a, b in directed if count[tuple(sorted((a, b)))] == 1]
    if not edges:
        return None
    cols = [(axis + 1) % 3, (axis + 2) % 3]
    height = v[edges[0][0], axis]
    if height < other:
        edges = [(b, a) for a, b in edges]
    top, bottom = max(height, other), min(height, other)
    # Subdivide long spans on the straight walls. Keep all original arc samples.
    maxspan = max(0.00001, (top - bottom) * 0.55)
    pts = []
    ids = {}
    arcs = []
    for a, b in edges:
        ids[a] = len(pts)
        count = max(1, math.ceil(np.linalg.norm(v[a] - v[b]) / maxspan))
        if count > 128:
            return None
        for j in range(count):
            pts.append(v[a, cols] + (v[b, cols] - v[a, cols]) * j / count)
            arcs.append((len(pts) - 1, len(pts) if j + 1 < count else -1, b))
    n = len(pts)
    if n > 30000:
        return None
    arcs = [(a, b if b >= 0 else ids[end]) for a, b, end in arcs]
    p = np.array(pts)
    dest = dict(arcs)
    prev = {b: a for a, b in arcs}
    if len(prev) != n or len(dest) != n:
        return None
    loops = []
    remain = set(dest)
    while remain:
        j = min(remain)
        loop = []
        while j in remain:
            remain.remove(j)
            loop.append(j)
            j = dest[j]
        loops.append(loop)
    tangents = p[[dest[i] for i in range(n)]] - p
    lengths = np.linalg.norm(tangents, axis=1)
    if lengths.min() < 1.0e-9:
        return None
    directions = tangents / lengths[:, None]
    normals = np.stack((-directions[:, 1], directions[:, 0]), axis=-1)
    bisector = normals + normals[[prev[i] for i in range(n)]]
    dot = (bisector * normals).sum(axis=1)
    if dot.min() < 0.25:
        return None
    width = min((top - bottom) * 0.075, np.median(lengths) * 1.1)
    for scale in (1.0, 0.4, 0.15):
        inner = p + width * scale * bisector / dot[:, None]
        newedges = inner[[dest[i] for i in range(n)]] - inner
        if ((newedges * directions).sum(axis=1) < lengths * 0.25).any():
            continue
        uv, e, polys, orig, _, _ = delaunay_2d_cdt([Vector(x) for x in inner], [], loops, 5, 1.0e-8)
        if len(uv) != n or not polys or any(len(x) != 1 for x in orig):
            continue
        bm = bmesh.new()
        try:

            def layer(points, z):
                verts = []
                for pt in points:
                    co = [0.0] * 3
                    co[axis] = z
                    co[cols[0]], co[cols[1]] = pt
                    verts.append(bm.verts.new(co))
                return verts

            hi = layer(p, top)
            lo = layer(p, bottom)
            for a, b in arcs:
                bm.faces.new([lo[a], lo[b], hi[b], hi[a]])
            for outer, z in ((hi, top), (lo, bottom)):
                ring = layer(inner, z)
                for a, b in arcs:
                    f = [outer[a], outer[b], ring[b], ring[a]]
                    bm.faces.new(f if z == top else f[::-1])
                for poly in polys:
                    f = [ring[orig[i][0]] for i in poly]
                    bm.faces.new(f if z == top else f[::-1])
            bm.normal_update()
            if signature(bm)[1] or any(f.calc_area() < 1.0e-15 for f in bm.faces):
                raise ValueError()
            bm.faces.ensure_lookup_table()
            tree = BVHTree.FromBMesh(bm)
            if any(
                not set(bm.faces[a].verts).intersection(bm.faces[b].verts)
                for a, b in tree.overlap(tree)
                if a < b
            ):
                raise ValueError()
            return bm
        except (ValueError, RuntimeError):
            bm.free()
    return None


def candidate(src, mesh, tol):
    sign = signature(src)
    volume = abs(src.calc_volume(signed=True))
    if sign[1] or volume < 1e-15:
        return None
    v = np.array([p.co[:] for p in mesh.vertices])
    tri = np.array([p.vertices[:] for p in mesh.loop_triangles])
    for axis in (2, 1, 0):
        for cap, other in extrusion(v, axis):
            if cap.sum() < 3:
                continue
            result = None
            try:
                result = profile_rings(v, tri, cap, axis, other)
                if result is None:
                    continue
                if len(result.faces) >= len(src.faces) or signature(result) != sign:
                    continue
                if abs(abs(result.calc_volume(signed=True)) / volume - 1) > 0.001:
                    continue
                rv = np.array([p.co[:] for p in result.verts])
                if max(abs(rv.max(0) - v.max(0)).max(), abs(rv.min(0) - v.min(0)).max()) > tol:
                    continue
                dist = sampled_distance(src, result)
                if dist <= tol:
                    good, result = result, None
                    return good, dist
            except (ValueError, RuntimeError, TypeError, KeyError):
                continue
            finally:
                if result is not None:
                    result.free()
    return None


def optimize(o, mode="AUTO", tolerance=0.05, angle=35):
    old = o.data
    if o.type != "MESH" or not len(old.polygons) or o.sc_keep_mesh:
        return None
    if (
        old.uv_layers
        or old.shape_keys
        or o.vertex_groups
        or old.color_attributes
        or old.has_custom_normals
        or len(old.materials) > 1
    ):
        return None
    if old.get("sc_cleanup") or any(e.use_seam for e in old.edges):
        return None
    src = bmesh.new()
    src.from_mesh(old)
    src.normal_update()
    src.verts.index_update()
    bm = None
    try:
        quality = None
        if mode == "AUTO" and all(len(f.verts) == 3 for f in src.faces) and len(src.faces) < 250000:
            old.calc_loop_triangles()
            quality = candidate(src, old, tolerance * 0.001)
        if quality:
            bm, dist = quality
            kind = "profile"
        else:
            bm = src.copy()
            kind = "quads"
            dist = None
            faces = [f for f in bm.faces if len(f.verts) == 3]
            if faces:
                # A nonplanar quad can flip its triangulation on export. Bound the
                # change by restricting the opposite corners' plane distance.
                for e in bm.edges:
                    if not e.is_contiguous or not e.smooth:
                        continue
                    a, b = e.link_faces
                    if len(a.verts) != 3 or len(b.verts) != 3:
                        continue
                    p = e.verts[0].co
                    da = abs((next(v for v in a.verts if v not in e.verts).co - p).dot(b.normal))
                    db = abs((next(v for v in b.verts if v not in e.verts).co - p).dot(a.normal))
                    if max(da, db) > tolerance * 0.001:
                        e.smooth = False
                bmesh.ops.join_triangles(
                    bm,
                    faces=faces,
                    cmp_seam=True,
                    cmp_sharp=True,
                    cmp_uvs=True,
                    cmp_materials=True,
                    topology_influence=1.0,
                    angle_face_threshold=math.radians(min(angle, 14)),
                    angle_shape_threshold=math.radians(55),
                )
            # Blender may choose a different diagonal on export. Reject a warped
            # or concave pair by restoring the original diagonal in-place.
            source_edges = {tuple(sorted(v.index for v in edge.verts)) for edge in src.edges}
            bm.verts.index_update()
            for f in list(bm.faces):
                if len(f.verts) != 4:
                    continue
                q = list(f.verts)
                if tuple(sorted((q[1].index, q[3].index))) in source_edges:
                    q = q[1:] + q[:1]
                if tuple(sorted((q[0].index, q[2].index))) not in source_edges:
                    continue
                bad = any(not loop.is_convex for loop in f.loops)
                for k in range(4):
                    a, b, c, d = (q[(k + j) % 4].co for j in range(4))
                    normal = (b - a).cross(c - a)
                    if (
                        normal.length < 1.0e-16
                        or abs((d - a).dot(normal.normalized())) > tolerance * 0.001
                    ):
                        bad = True
                        break
                if bad:
                    bmesh.utils.face_split(f, q[0], q[2])
            bm.normal_update()
            if signature(src) != signature(bm):
                return None
        for f in bm.faces:
            f.smooth = True
        for e in bm.edges:
            e.smooth = e.is_manifold and e.calc_face_angle(math.pi) < math.radians(angle)
        fresh = bpy.data.meshes.new(old.name + ".visual")
        bm.to_mesh(fresh)
        if fresh.validate():
            bpy.data.meshes.remove(fresh)
            return None
        for m in old.materials:
            fresh.materials.append(m)
        fresh.update()
        o.data = fresh
        fresh["sc_cleanup"] = mode
        o["sc_clean_hash"] = o.get("sc_hash", "")
        report = dict(
            method=kind,
            before=len(src.faces),
            after=len(bm.faces),
            quads=sum(len(f.verts) == 4 for f in bm.faces),
            sampled_mm=dist * 1000 if dist is not None else None,
            volume_change=abs(bm.calc_volume() / src.calc_volume() - 1)
            if abs(src.calc_volume()) > 1e-14
            else None,
        )
        if not old.users and not old.use_fake_user:
            bpy.data.meshes.remove(old)
        return report
    finally:
        if bm is not None:
            bm.free()
        src.free()
