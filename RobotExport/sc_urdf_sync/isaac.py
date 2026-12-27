# Author: Yangzhi
# SPDX-License-Identifier: GPL-3.0-or-later

"""Portable OpenUSD robot, with a binary look layer and an editable physics layer."""

import math
import numpy as np
from mathutils import Matrix, Vector
from pxr import Usd, UsdGeom, UsdShade, UsdPhysics as P, Gf, Sdf, Vt
from .model import identifier

T = Sdf.ValueTypeNames


def quat(q):
    return Gf.Quatf(q.w, Gf.Vec3f(q.x, q.y, q.z))


def place(xform, m):
    xform.AddTranslateOp().Set(Gf.Vec3d(*m.translation))
    xform.AddOrientOp().Set(quat(m.to_quaternion()))


def shader(stage, path, kind):
    s = UsdShade.Shader.Define(stage, path)
    s.CreateIdAttr(kind)
    return s


def material(stage, part):
    d = part.material
    p = "/Robot/Looks/M_" + part.id
    mat = UsdShade.Material.Define(stage, p)
    surf = shader(stage, p + "/Surface", "UsdPreviewSurface")
    mat.CreateSurfaceOutput().ConnectToSource(surf.CreateOutput("surface", T.Token))
    surf.CreateInput("diffuseColor", T.Color3f).Set(Gf.Vec3f(*d.base))
    surf.CreateInput("roughness", T.Float).Set(d.roughness)
    surf.CreateInput("metallic", T.Float).Set(d.metallic)
    if d.maps:
        uv = shader(stage, p + "/UV", "UsdPrimvarReader_float2")
        uv.CreateInput("varname", T.String).Set("st")
        coords = uv.CreateOutput("result", T.Float2)
        for channel, name in d.maps.items():
            tex = shader(stage, p + "/" + channel, "UsdUVTexture")
            tex.CreateInput("file", T.Asset).Set(Sdf.AssetPath("./textures/" + name))
            tex.CreateInput("sourceColorSpace", T.Token).Set("sRGB" if channel == "base" else "raw")
            tex.CreateInput("st", T.Float2).ConnectToSource(coords)
            if channel == "normal":
                tex.CreateInput("scale", T.Float4).Set(Gf.Vec4f(2, 2, 2, 1))
                tex.CreateInput("bias", T.Float4).Set(Gf.Vec4f(-1, -1, -1, 0))
            color = channel in ("base", "normal")
            output = tex.CreateOutput("rgb" if color else "r", T.Float3 if color else T.Float)
            inp = (
                surf.CreateInput("normal", T.Normal3f)
                if channel == "normal"
                else surf.GetInput("diffuseColor" if channel == "base" else channel)
            )
            inp.ConnectToSource(output)
    return mat


def mesh(stage, path, data):
    m = UsdGeom.Mesh.Define(stage, path)
    points = Vt.Vec3fArray.FromNumpy(np.ascontiguousarray(data.points, dtype=np.float32))
    m.CreatePointsAttr(points)
    m.CreateFaceVertexCountsAttr(Vt.IntArray(len(data.faces), 3))
    m.CreateFaceVertexIndicesAttr(
        Vt.IntArray.FromNumpy(np.ascontiguousarray(data.faces.flatten(), dtype=np.int32))
    )
    m.CreateSubdivisionSchemeAttr("none")
    m.CreateExtentAttr(UsdGeom.PointBased.ComputeExtent(points))
    return m


def looks(model, folder):
    stage = Usd.Stage.CreateNew(str(folder / "visuals.usdc"))
    UsdGeom.SetStageMetersPerUnit(stage, 1.0)
    UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.z)
    stage.SetDefaultPrim(UsdGeom.Xform.Define(stage, "/Robot").GetPrim())
    UsdGeom.Scope.Define(stage, "/Robot/Looks")
    UsdGeom.Scope.Define(stage, "/Robot/Links")
    for n, node in model.nodes.items():
        path = "/Robot/Links/" + identifier(n)
        base = UsdGeom.Xform.Define(stage, path)
        place(base, node.frame)
        for part in node.visuals:
            m = mesh(stage, path + "/visual_" + part.id, part)
            m.CreateNormalsAttr(
                Vt.Vec3fArray.FromNumpy(np.ascontiguousarray(part.normals, dtype=np.float32))
            )
            m.SetNormalsInterpolation("faceVarying")
            if part.uv is not None:
                UsdGeom.PrimvarsAPI(m).CreatePrimvar("st", T.TexCoord2fArray, "faceVarying").Set(
                    Vt.Vec2fArray.FromNumpy(np.ascontiguousarray(part.uv, dtype=np.float32))
                )
            UsdShade.MaterialBindingAPI.Apply(m.GetPrim()).Bind(material(stage, part))
    stage.GetRootLayer().Save()


def collider(stage, path, c):
    if c.kind == "mesh":
        geom = mesh(stage, path, c)
        P.MeshCollisionAPI.Apply(geom.GetPrim()).CreateApproximationAttr("convexHull")
    elif c.kind == "sphere":
        geom = UsdGeom.Sphere.Define(stage, path)
        geom.CreateRadiusAttr(c.size[0])
    elif c.kind == "box":
        geom = UsdGeom.Cube.Define(stage, path)
        geom.CreateSizeAttr(1.0)
    else:
        geom = UsdGeom.Cylinder.Define(stage, path)
        geom.CreateRadiusAttr(c.size[0])
        geom.CreateHeightAttr(c.size[1])
        geom.CreateAxisAttr("Z")
    place(geom, c.transform)
    if c.kind == "box":
        geom.AddScaleOp().Set(Gf.Vec3f(*c.size))
    geom.CreatePurposeAttr("guide")
    geom.CreateVisibilityAttr("invisible")
    P.CollisionAPI.Apply(geom.GetPrim()).CreateCollisionEnabledAttr(True)


def joint_frame(j, index, mat):
    getattr(j, f"CreateLocalPos{index}Attr")(Gf.Vec3f(*mat.translation))
    getattr(j, f"CreateLocalRot{index}Attr")(quat(mat.to_quaternion()))


def write(model, folder):
    looks(model, folder)
    stage = Usd.Stage.CreateNew(str(folder / "robot.usda"))
    stage.GetRootLayer().subLayerPaths = ["./visuals.usdc"]
    UsdGeom.SetStageMetersPerUnit(stage, 1.0)
    UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.z)
    P.SetStageKilogramsPerUnit(stage, 1.0)
    stage.SetDefaultPrim(stage.GetPrimAtPath("/Robot"))
    UsdGeom.Scope.Define(stage, "/Robot/Joints")

    def target(n):
        return "/Robot/Links/" + identifier(n)

    for n, node in model.nodes.items():
        p = target(n)
        prim = stage.GetPrimAtPath(p)
        P.RigidBodyAPI.Apply(prim).CreateRigidBodyEnabledAttr(True)
        mass = P.MassAPI.Apply(prim)
        m = node.mass
        mass.CreateMassAttr(m.mass)
        mass.CreateCenterOfMassAttr(Gf.Vec3f(*m.center))
        mass.CreateDiagonalInertiaAttr(Gf.Vec3f(*map(float, m.moments)))
        mass.CreatePrincipalAxesAttr(quat(m.orientation))
        for i, c in enumerate(node.collisions):
            collider(stage, p + "/collision_" + str(i), c)
        j = node.joint
        if not j:
            if model.fixed:
                root = P.FixedJoint.Define(stage, "/Robot/WorldAnchor")
                root.CreateBody1Rel().SetTargets([p])
                joint_frame(root, 0, node.frame)
                joint_frame(root, 1, Matrix.Identity(4))
                P.ArticulationRootAPI.Apply(root.GetPrim())
            else:
                P.ArticulationRootAPI.Apply(prim)
            continue
        path = "/Robot/Joints/" + identifier(j.name)
        axis = Matrix.Identity(4)
        if j.kind == "fixed":
            joint = P.FixedJoint.Define(stage, path)
        else:
            rot = j.kind != "prismatic"
            joint = (P.RevoluteJoint if rot else P.PrismaticJoint).Define(stage, path)
            joint.CreateAxisAttr("X")
            axis = Vector((1, 0, 0)).rotation_difference(j.axis).to_matrix().to_4x4()
            if j.bounds:
                joint.CreateLowerLimitAttr(math.degrees(j.bounds[0]) if rot else j.bounds[0])
                joint.CreateUpperLimitAttr(math.degrees(j.bounds[1]) if rot else j.bounds[1])
            drive = P.DriveAPI.Apply(joint.GetPrim(), "angular" if rot else "linear")
            drive.CreateTypeAttr("force")
            drive.CreateDampingAttr(math.radians(j.damping) if rot else j.damping)
            drive.CreateStiffnessAttr(0.0)
            if j.effort > 0:
                drive.CreateMaxForceAttr(j.effort)
        joint.CreateBody0Rel().SetTargets([target(j.parent)])
        joint.CreateBody1Rel().SetTargets([p])
        joint_frame(joint, 0, j.origin @ axis)
        joint_frame(joint, 1, axis)
    stage.GetRootLayer().Save()
