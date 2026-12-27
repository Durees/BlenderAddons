# Author: Yangzhi
# SPDX-License-Identifier: GPL-3.0-or-later

"""Non-destructive export entry point. Production assets are made in a clean process."""

import bpy
import json
import subprocess
import tempfile
import time
from pathlib import Path
from bpy.props import StringProperty, BoolProperty, EnumProperty, FloatProperty
from . import cleanup

TARGETS = ("Isaac", "MuJoCo", "Blender")
running = None
message = ""
latest = ""


def show(text):
    global message
    message = text
    print("[Robot Export]", text)
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == "VIEW_3D":
                area.tag_redraw()


def absolute(path):
    return Path(bpy.path.abspath(path)).expanduser().resolve()


def clean(scene, only=None):
    if scene.sc_topology == "OFF":
        return []
    reports = []
    for o in scene.objects:
        if only is not None and o not in only:
            continue
        if not scene.get("sc_uid") or o.get("sc_uid") != scene["sc_uid"]:
            continue
        if json.loads(o["sc_key"])[1] != "visual":
            continue
        try:
            result = cleanup.optimize(o, scene.sc_topology, scene.sc_tolerance, scene.sc_angle)
            if result:
                reports.append(result)
        except Exception as e:
            print("[Robot Export] 跳过网格", o.name, str(e))
    return reports


class SCURDF_OT_clean(bpy.types.Operator):
    bl_idname = "scurdf.optimize"
    bl_label = "优化视觉网格"
    bl_options = {"UNDO"}
    selected: BoolProperty(default=False, options={"HIDDEN"})

    def execute(self, ctx):
        if ctx.mode != "OBJECT":
            return {"CANCELLED"}
        reports = clean(ctx.scene, list(ctx.selected_objects) if self.selected else None)
        before = sum(x["before"] for x in reports)
        after = sum(x["after"] for x in reports)
        msg = (
            f"{len(reports)} 件 · {before:,} → {after:,} 面"
            if reports
            else "没有可处理的新网格，已保留受保护对象"
        )
        show(msg)
        self.report({"INFO"}, msg)
        return {"FINISHED"}


class SCURDF_OT_wire(bpy.types.Operator):
    bl_idname = "scurdf.wire"
    bl_label = "切换视觉布线"

    def execute(self, ctx):
        obs = [
            o
            for o in ctx.scene.objects
            if o.get("sc_uid") == ctx.scene.get("sc_uid", "") and "visual" in o.get("sc_key", "")
        ]
        on = not any(o.show_wire for o in obs)
        for o in obs:
            o.show_wire = o.show_all_edges = on
        for a in ctx.screen.areas:
            if a.type == "VIEW_3D":
                v = a.spaces.active
                v.overlay.show_wireframes = False
                if on:
                    v.overlay.show_overlays = True
                    v.overlay.wireframe_threshold = 1.0
        return {"FINISHED"}


class Export:
    def __init__(self, scene, target):
        dirty = [
            img.name
            for img in bpy.data.images
            if img.is_dirty and img.users and img.source in {"FILE", "GENERATED"}
        ]
        if dirty:
            raise ValueError("请先保存或打包改过的图像 " + ", ".join(dirty[:3]))
        if not bpy.data.filepath and scene.sc_output.startswith("//"):
            raise ValueError("请先保存工程或选择绝对输出目录")
        if not scene.sc_output:
            raise ValueError("请选择输出目录")
        root = absolute(scene.sc_output)
        root.mkdir(exist_ok=True, parents=True)
        source = str(absolute(scene.sc_source)) if scene.sc_source else ""
        if target != "Blender":
            if source and not Path(source).is_file():
                raise ValueError("找不到源 URDF")
            if not source and (not scene.get("sc_xml") or ".preview" in scene.get("sc_bound", "")):
                raise ValueError("请指定原始 URDF 或先更新原生 .sc 模型")
        self.root = root
        self.temp = tempfile.TemporaryDirectory(prefix=".robot-export-", dir=root)
        tmp = Path(self.temp.name)
        self.stage = tmp / "result"
        self.stage.mkdir()
        self.stem = Path(bpy.data.filepath).stem or "Robot"
        spec = tmp / "job.json"
        spec.write_text(
            json.dumps(
                dict(
                    folder=str(self.stage),
                    targets=list(TARGETS) if target == "ALL" else [target],
                    uv=scene.sc_uv,
                    source=source,
                    resolution=int(scene.sc_bake),
                    fixed=scene.sc_fixed,
                )
            ),
            encoding="utf8",
        )
        copy = tmp / "snapshot.blend"
        if "FINISHED" not in bpy.ops.wm.save_as_mainfile(
            filepath=str(copy), copy=True, relative_remap=True
        ):
            raise RuntimeError("无法创建临时快照")
        self.log = tmp / "run.log"
        with self.log.open("wb") as log:
            self.p = subprocess.Popen(
                [
                    bpy.app.binary_path,
                    "--background",
                    "--factory-startup",
                    "--disable-autoexec",
                    str(copy),
                    "--python-exit-code",
                    "1",
                    "--python",
                    str(Path(__file__).with_name("worker.py")),
                    "--",
                    str(spec),
                ],
                stdout=log,
                stderr=subprocess.STDOUT,
            )
        self.start = time.monotonic()

    def finish(self):
        global latest
        try:
            if self.p.returncode or not (self.stage / "manifest.json").exists():
                error = self.stage.parent / "job.error"
                tail = self.log.read_text(encoding="utf8", errors="replace")[-1600:]
                print(tail)
                raise ValueError(
                    error.read_text(encoding="utf8")
                    if error.exists()
                    else "后台导出失败，查看控制台"
                )
            name = self.stem + "_" + time.strftime("%Y%m%d_%H%M%S")
            dest = self.root / name
            i = 2
            while dest.exists():
                dest = self.root / (name + "_" + str(i))
                i += 1
            self.stage.rename(dest)
            latest = str(dest)
            show("完成 · " + dest.name)
        finally:
            self.temp.cleanup()


def wait_export():
    global running
    if running is None:
        return None
    if running.p.poll() is None:
        return 0.4
    try:
        running.finish()
    except Exception as exc:
        show("失败 · " + str(exc))
    running = None
    return None


class SCURDF_OT_export(bpy.types.Operator):
    bl_idname = "scurdf.export_robot"
    bl_label = "Robot Export"
    bl_description = "在独立 Blender 进程中处理场景副本，每次新建输出目录"
    target: EnumProperty(
        items=[(v, v, "") for v in (*TARGETS, "ALL")], default="ALL", options={"SKIP_SAVE"}
    )

    def invoke(self, ctx, event):
        return self.start(ctx, True)

    def execute(self, ctx):
        return self.start(ctx, False)

    def start(self, ctx, asynchronous):
        global running
        try:
            if running:
                raise ValueError("已有导出任务运行中")
            if ctx.mode != "OBJECT":
                raise ValueError("请切换到物体模式")
            job = Export(ctx.scene, self.target)
            if asynchronous:
                running = job
                show("后台导出中 · " + self.target)
                bpy.app.timers.register(wait_export, first_interval=0.5, persistent=True)
            else:
                job.p.wait()
                job.finish()
            return {"FINISHED"}
        except Exception as exc:
            show(str(exc))
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}


class SCURDF_PT_mesh(bpy.types.Panel):
    bl_label = "Visual Mesh · 网格优化"
    bl_category = "SolidCraft"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"

    def draw(self, ctx):
        s = ctx.scene
        ui = self.layout
        ui.prop(s, "sc_topology", text="")
        if s.sc_topology != "OFF":
            ui.prop(s, "sc_tolerance", text="偏差阈值 (mm)")
            ui.prop(s, "sc_angle", text="锐边角度 (°)")
            ui.label(text="自动跳过 UV、权重与锁定网格", icon="INFO")
            row = ui.row(align=True)
            row.operator("scurdf.optimize", text="仅选中").selected = True
            row.operator("scurdf.optimize", text="全部视觉件").selected = False
        ui.operator("scurdf.wire", icon="SHADING_WIRE")


class SCURDF_PT_export(bpy.types.Panel):
    bl_label = "Robot Export"
    bl_category = "SolidCraft"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"

    def draw(self, ctx):
        ui = self.layout
        s = ctx.scene
        col = ui.column()
        col.enabled = running is None
        col.label(text="物理源 · URDF", icon="BONE_DATA")
        col.prop(s, "sc_source", text="")
        if not s.sc_source:
            col.label(
                text="使用最近同步的 .sc 参数"
                if s.get("sc_xml") and ".preview" not in s.get("sc_bound", "")
                else "请选择原始 URDF",
                icon="INFO",
            )
        col.label(text="输出目录", icon="FILE_FOLDER")
        col.prop(s, "sc_output", text="")
        col.prop(s, "sc_fixed", text="固定基座  ·  关闭为浮动")
        col.prop(s, "sc_uv", text="补齐缺失 UV")
        col.prop(s, "sc_bake", text="烘焙尺寸")
        col.separator()
        row = col.row()
        row.scale_y = 1.45
        row.operator("scurdf.export_robot", text="导出全部", icon="EXPORT").target = "ALL"
        for target, label in zip(
            TARGETS, ("Isaac Sim   ·   USD", "MuJoCo   ·   MJCF", "Blender   ·   Pack")
        ):
            col.operator("scurdf.export_robot", text=label).target = target
        if message:
            for i in range(0, min(160, len(message)), 25):
                ui.label(text=message[i : i + 25])
        if latest:
            ui.operator("wm.path_open", text="打开最近输出", icon="FILE_FOLDER").filepath = latest


classes = (SCURDF_OT_clean, SCURDF_OT_wire, SCURDF_OT_export, SCURDF_PT_mesh, SCURDF_PT_export)
props = {
    "sc_source": StringProperty(name="原始 URDF", subtype="FILE_PATH"),
    "sc_output": StringProperty(name="输出目录", subtype="DIR_PATH", default="//RobotExports/"),
    "sc_fixed": BoolProperty(default=True),
    "sc_uv": BoolProperty(default=True),
    "sc_bake": EnumProperty(
        items=[(str(i), str(i) + " px", "") for i in (256, 512, 1024, 2048, 4096)], default="1024"
    ),
    "sc_topology": EnumProperty(
        items=[
            ("AUTO", "自动 · 轮廓边环 / 曲面合并", ""),
            ("SOFT", "保守 · 曲面合并", ""),
            ("OFF", "关闭 · 保留原网格", ""),
        ],
        default="AUTO",
    ),
    "sc_tolerance": FloatProperty(default=0.05, min=0.001, max=2, precision=3),
    "sc_angle": FloatProperty(default=35, min=1, max=89, precision=1),
}


def register():
    for k, v in props.items():
        setattr(bpy.types.Scene, k, v)
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    if running:
        running.p.wait()
        wait_export()
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
    for k in props:
        delattr(bpy.types.Scene, k)
