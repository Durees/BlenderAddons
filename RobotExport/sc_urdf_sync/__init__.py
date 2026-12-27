# Author: Yangzhi
# SPDX-License-Identifier: GPL-3.0-or-later

bl_info = {
    "name": "SolidCraft URDF Sync",
    "author": "Yangzhi",
    "version": (1, 2, 0),
    "blender": (4, 5, 0),
    "location": "3D Viewport > Sidebar > SolidCraft",
    "description": "SolidCraft motion, CAD mesh cleanup and Robot Export for USD, MJCF and Blender",
    "category": "Import-Export",
}

import bpy
import json
import math
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path
from bpy.app.handlers import persistent
from bpy.props import StringProperty, BoolProperty, FloatProperty
from . import bridge, panel

_watching = None
_job = None
_status = "选择 SolidCraft 已打开的 .sc 文件"


def status(msg):
    global _status
    _status = msg
    print("[SC Sync]", msg)
    for win in bpy.context.window_manager.windows:
        for a in win.screen.areas:
            if a.type == "VIEW_3D":
                a.tag_redraw()


def source(scene):
    selected = str(Path(bpy.path.abspath(scene.sc_path)).resolve())
    if not scene.sc_path or not Path(selected).is_file():
        raise ValueError("请选择已打开的 .sc 文件")
    if scene.get("sc_uid") and str(Path(bpy.path.abspath(scene["sc_bound"])).resolve()) != selected:
        raise ValueError("文件与绑定源不一致，请用新场景导入另一项目")
    return selected


def command():
    return [sys.executable, "-I", str(Path(__file__).with_name("client.py"))]


def result(raw):
    if not raw:
        raise ValueError("未收到 MCP 响应，请检查 Blender 内置 Python")
    data = json.loads(raw)
    if "error" in data:
        raise ValueError(data["error"])
    return data


def exchange(folder, scene, edit=None):
    job = dict(folder=folder, source=source(scene), edit=edit)
    p = subprocess.run(
        command(), input=json.dumps(job), capture_output=True, text=True, timeout=100
    )
    if p.returncode:
        raise RuntimeError(p.stderr[-500:])
    return result(p.stdout)


def view_apply(ctx, folder, meta, force=False):
    a = next(a for a in ctx.screen.areas if a.type == "VIEW_3D")
    region = next(r for r in a.regions if r.type == "WINDOW")
    with ctx.temp_override(area=a, region=region):
        return bridge.apply(bpy.context, folder, meta, force)


def failed(op, e):
    traceback.print_exc()
    status(str(e))
    op.report({"ERROR"}, str(e))
    return {"CANCELLED"}


class SCURDF_OT_convert(bpy.types.Operator):
    bl_idname = "scurdf.convert"
    bl_label = "将 URDF 转成 SolidCraft 运动副本"
    bl_description = "在原文件旁新建 .sc 并打开。只转换外观与运动，不替换原机器人的碰撞、惯量、材质"
    filepath: StringProperty(subtype="FILE_PATH")
    filter_glob: StringProperty(default="*.urdf;*.URDF", options={"HIDDEN"})

    def invoke(self, ctx, event):
        ctx.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, ctx):
        try:
            if ctx.scene.get("sc_uid"):
                raise ValueError("请在新的空白 Blender 文件中导入")
            src = Path(bpy.path.abspath(self.filepath)).resolve()
            dest = src.with_suffix(".preview.sc")
            i = 1
            while dest.exists():
                dest = src.with_suffix(f".preview-{i}.sc")
                i += 1
            run = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    str(Path(__file__).with_name("convert.py")),
                    str(src),
                    str(dest),
                ],
                capture_output=True,
                text=True,
                timeout=260,
            )
            if run.returncode:
                raise ValueError(run.stderr.strip()[-450:])
            ctx.scene.sc_path = str(dest)
            ctx.scene.sc_source = str(src)
            subprocess.Popen(["/usr/bin/open", "-a", "/Applications/SolidCraft.app", str(dest)])
            status("运动副本已生成，等待 SolidCraft 打开后点击连接并导入")
            self.report({"INFO"}, run.stdout.strip())
            return {"FINISHED"}
        except Exception as e:
            return failed(self, e)


class SCURDF_OT_pull(bpy.types.Operator):
    bl_idname = "scurdf.pull"
    bl_label = "从 SolidCraft 同步"
    bl_options = {"UNDO"}
    force: BoolProperty(default=False, options={"SKIP_SAVE", "HIDDEN"})

    def invoke(self, ctx, event):
        if self.force:
            return ctx.window_manager.invoke_confirm(self, event, title="放弃本地关节限位并拉取？")
        return self.execute(ctx)

    def execute(self, ctx):
        stop()
        try:
            with tempfile.TemporaryDirectory(prefix="scsync-") as folder:
                meta = exchange(folder, ctx.scene)
                status(view_apply(ctx, folder, meta, self.force))
            self.report({"INFO"}, _status)
            return {"FINISHED"}
        except Exception as e:
            return failed(self, e)


class SCURDF_OT_push(bpy.types.Operator):
    bl_idname = "scurdf.push"
    bl_label = "回写选中关节限位"
    bl_description = "仅修改 SolidCraft 内存中的一个关节，不保存 CAD 文件"
    lower: FloatProperty(name="下限", precision=4, options={"SKIP_SAVE"})
    upper: FloatProperty(name="上限", precision=4, options={"SKIP_SAVE"})
    target: StringProperty(options={"HIDDEN", "SKIP_SAVE"})

    def invoke(self, ctx, event):
        try:
            o = bridge.find_link(ctx)
            self.target = o["sc_joint"]
            factor = 180 / math.pi if o["joint/type"] == "revolute" else 1000
            self.lower, self.upper = [x * factor for x in bridge.local_limits(o)]
            return ctx.window_manager.invoke_props_dialog(self, width=345)
        except Exception as e:
            return failed(self, e)

    def draw(self, ctx):
        o = bridge.find_link(ctx)
        if o:
            self.layout.label(
                text=self.target + ("  (°)" if o["joint/type"] == "revolute" else "  (mm)")
            )
            self.layout.prop(self, "lower")
            self.layout.prop(self, "upper")
            self.layout.label(text="仅写入打开的 CAD，需在 SolidCraft 保存", icon="INFO")

    def execute(self, ctx):
        stop()
        try:
            o = bridge.find_link(ctx)
            if not o or (self.target and o["sc_joint"] != self.target):
                raise ValueError("请选择受支持的关节")
            bridge.constraint(o)
            factor = math.pi / 180 if o["joint/type"] == "revolute" else 0.001
            pair = [self.lower * factor, self.upper * factor]
            edit = bridge.push_request(o, pair)
            with tempfile.TemporaryDirectory(prefix="scpush-") as folder:
                data = exchange(folder, ctx.scene, edit)
                if "written" not in data:
                    raise RuntimeError("未能验证回写")
            bridge.set_limits(o, pair)
            ctx.scene["sc_revision"] = ""
            status(edit["name"] + " 已回写并复核，CAD 尚未保存")
            self.report({"INFO"}, _status)
            return {"FINISHED"}
        except Exception as e:
            return failed(self, e)


import os
from collections import deque
from mathutils import Matrix

_live = None


class Live:
    def __init__(self, ctx):
        self.scene = ctx.scene.as_pointer()
        self.uid = ctx.scene["sc_uid"]
        self.links = {}
        self.samples = deque(maxlen=150)
        self.changes = deque(maxlen=300)
        self.last = {}
        self.buf = b""
        self.received = time.monotonic()
        bindings = {}
        for o in ctx.scene.objects:
            if o.get("sc_uid") != self.uid or o.get("sc_id", -1) < 0:
                continue
            if o.animation_data or o.data.animation_data:
                raise ValueError(o.name + " 含动画，已阻止姿态覆盖")
            key = str(o["sc_id"])
            self.links[key] = o.name
            bindings[key] = [
                o["sc_joint"],
                "revolute" if o["joint/type"] in ("revolute", "continuous") else "slider",
            ]
        if not bindings:
            raise ValueError("没有匹配到可跟随的同名关节")
        settings = dict(source=source(ctx.scene), bindings=bindings)
        self.p = subprocess.Popen(
            [sys.executable, "-I", str(Path(__file__).with_name("stream.py"))],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        self.p.stdin.write(json.dumps(settings).encode())
        self.p.stdin.close()
        os.set_blocking(self.p.stdout.fileno(), False)

    def close(self):
        if self.p.poll() is None:
            self.p.terminate()
            try:
                self.p.wait(timeout=0.5)
            except subprocess.TimeoutExpired:
                self.p.kill()
                self.p.wait()
        self.p.stdout.close()

    def update(self, ctx):
        if ctx.scene.as_pointer() != self.scene or self.uid != ctx.scene.get("sc_uid"):
            raise ValueError("场景切换，已结束跟随")
        try:
            block = os.read(self.p.stdout.fileno(), 1024 * 1024)
        except BlockingIOError:
            if time.monotonic() - self.received > 12:
                raise ValueError("SolidCraft 长时间未返回姿态")
            return
        if not block:
            raise ValueError("姿态连接已结束")
        lines = (self.buf + block).split(b"\n")
        self.buf = lines.pop()
        if not lines:
            return
        data = json.loads(lines[-1])
        if isinstance(data, dict):
            raise ValueError(data["error"])
        t, reply, pose = data
        now = time.monotonic()
        self.received = now
        self.samples.append((t, reply, now))
        if ctx.mode != "OBJECT" or (ctx.screen and ctx.screen.is_animation_playing):
            self.last = {}
            return
        if self.last == pose:
            return
        for key, value in pose.items():
            o = ctx.scene.objects.get(self.links[key])
            if not o or o.get("sc_uid") != self.uid or o.animation_data or o.data.animation_data:
                raise ValueError("连杆改名、删除或含动画，已暂停")
            bone = o.pose.bones[0]
            bone.matrix_basis = (
                Matrix.Rotation(value, 4, "Y")
                if o["joint/type"] in ("revolute", "continuous")
                else Matrix.Translation((0, value, 0))
            )
        self.last = pose
        self.changes.append((t, now, pose))
        for win in ctx.window_manager.windows:
            for area in win.screen.areas:
                if area.type == "VIEW_3D":
                    area.tag_redraw()


def live_tick():
    global _live
    if not _live:
        return None
    try:
        _live.update(bpy.context)
        return 0.012
    except Exception as e:
        _live.close()
        _live = None
        status("跟随暂停 · " + str(e))
        return None


def end_live():
    global _live
    if bpy.app.timers.is_registered(live_tick):
        bpy.app.timers.unregister(live_tick)
    if _live:
        _live.close()
        _live = None


class SCURDF_OT_follow(bpy.types.Operator):
    bl_idname = "scurdf.follow"
    bl_label = "实时跟随 SolidCraft"
    bl_description = "只读关节位置，控制没有动画的 Phobos 骨骼。停止时保留当前姿态"

    def execute(self, ctx):
        global _live
        if _live:
            end_live()
            status("已停止跟随，保留当前姿态")
        else:
            try:
                stop()
                _live = Live(ctx)
                bpy.app.timers.register(live_tick, first_interval=0.02)
                status("关节跟随中 · 由 SolidCraft 驱动")
            except Exception as e:
                return failed(self, e)
        return {"FINISHED"}


class Job:
    def __init__(self, scene):
        self.temp = tempfile.TemporaryDirectory(prefix="scwatch-")
        self.out = tempfile.TemporaryFile()
        self.start = time.monotonic()
        self.src = source(scene)
        payload = dict(
            folder=self.temp.name, source=self.src, previous=scene.get("sc_revision", "")
        )
        self.p = subprocess.Popen(
            command(), stdin=subprocess.PIPE, stdout=self.out, stderr=subprocess.DEVNULL
        )
        self.p.stdin.write(json.dumps(payload).encode())
        self.p.stdin.close()

    def close(self):
        if self.p.poll() is None:
            self.p.terminate()
            try:
                self.p.wait(timeout=1)
            except subprocess.TimeoutExpired:
                self.p.kill()
                self.p.wait()
        self.out.close()
        self.temp.cleanup()


@persistent
def stop(*args):
    end_live()
    global _watching, _job, _status
    _status = "选择 SolidCraft 已打开的 .sc 文件"
    _watching = None
    if bpy.app.timers.is_registered(tick):
        bpy.app.timers.unregister(tick)
    if _job:
        _job.close()
        _job = None


def tick():
    global _job, _watching
    try:
        ctx = bpy.context
        if not _watching or ctx.scene.as_pointer() != _watching:
            raise ValueError("场景切换，已停止自动拉取")
        if (
            not ctx.screen
            or ctx.mode != "OBJECT"
            or ctx.screen.is_animation_playing
            or not any(a.type == "VIEW_3D" for a in ctx.screen.areas)
        ):
            return 1.0
        if _job is None:
            _job = Job(ctx.scene)
            return 0.4
        if time.monotonic() - _job.start > 100:
            raise ValueError("自动同步超时")
        if _job.p.poll() is None:
            return 0.4
        _job.out.seek(0)
        data = result(_job.out.read())
        if _job.src != source(ctx.scene):
            raise ValueError("来源变更")
        if not data.get("unchanged"):
            status(view_apply(ctx, _job.temp.name, data))
        _job.close()
        _job = None
        return 5.0
    except Exception as e:
        if _job:
            _job.close()
            _job = None
        _watching = None
        status("自动拉取暂停 · " + str(e))
        return None


class SCURDF_OT_watch(bpy.types.Operator):
    bl_idname = "scurdf.watch"
    bl_label = "自动拉取"
    bl_description = "每轮等待 5 秒，仅拉取新的 CAD 修订。手动操作或切换文件会停止"

    def execute(self, ctx):
        global _watching
        if _watching:
            stop()
            status("已停止自动拉取")
        elif ctx.scene.get("sc_uid"):
            end_live()
            _watching = ctx.scene.as_pointer()
            bpy.app.timers.register(tick, first_interval=0.1)
            status("正在监听 SolidCraft 修订")
        else:
            return {"CANCELLED"}
        return {"FINISHED"}


class SCURDF_PT_panel(bpy.types.Panel):
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "SolidCraft"
    bl_label = "URDF Sync"

    def draw(self, ctx):
        ui = self.layout
        scene = ctx.scene
        bound = scene.get("sc_uid")
        box = ui.box()
        box.label(text="SolidCraft  →  Phobos", icon="LINKED")
        if bound:
            box.label(text=Path(scene["sc_bound"]).name, icon="FILE_3D")
        else:
            box.operator("scurdf.convert", text="URDF → 运动副本 .sc", icon="IMPORT")
            box.prop(scene, "sc_path", text="")
        box.operator(
            "scurdf.pull", text="更新模型" if bound else "连接并导入", icon="FILE_REFRESH"
        ).force = False
        if bound:
            f = box.row()
            f.scale_y = 1.35
            f.operator(
                "scurdf.follow",
                text="停止关节跟随" if _live else "实时跟随旋转 / 滑动",
                icon="PAUSE" if _live else "PLAY",
                depress=bool(_live),
            )
            if _live:
                if ctx.mode != "OBJECT" or ctx.screen.is_animation_playing:
                    box.label(text="回到物体模式并停止播放后恢复", icon="INFO")
                elif not _live.last:
                    box.label(text="连接中…")
                else:
                    for key, x in _live.last.items():
                        item = scene.objects.get(_live.links[key])
                        if item:
                            val = (
                                f"{math.degrees(x):.2f}°"
                                if item["joint/type"] in ("revolute", "continuous")
                                else f"{1000 * x:.2f} mm"
                            )
                            row = box.row()
                            row.label(text=item.get("sc_joint", item.name))
                            row.label(text=val)
            box.operator(
                "scurdf.watch",
                text="停止几何同步" if _watching else "自动拉取几何",
                icon="PAUSE" if _watching else "PLAY",
            )
        msg = (
            "模型已绑定 · 可开启实时跟随"
            if bound and _status.startswith("选择 SolidCraft")
            else _status
        )
        for i in range(0, min(140, len(msg)), 22):
            ui.label(text=msg[i : i + 22])
        if not bound:
            return
        if scene.get("sc_warnings"):
            ui.label(text="导出有提示，请查看详情", icon="ERROR")
        o = bridge.find_link(ctx)
        b = ui.box()
        b.label(text="Phobos  →  SolidCraft", icon="BONE_DATA")
        if o:
            try:
                rot = o["joint/type"] == "revolute"
                lo, hi = [x * (180 / math.pi if rot else 1000) for x in bridge.local_limits(o)]
                b.label(text=o["sc_joint"])
                b.label(text=f"{lo:.3f}  …  {hi:.3f}  {'°' if rot else 'mm'}")
                if o.get("sc_id", -1) >= 0:
                    b.operator("scurdf.push", text="编辑并回写限位", icon="EXPORT")
                else:
                    b.label(text="关节未唯一匹配，只读")
            except Exception:
                b.label(text="关节约束冲突", icon="ERROR")
        else:
            b.label(text="选择转动或滑动连杆")
        if ctx.object and ctx.object.type == "MESH" and ctx.object.get("sc_hash"):
            ui.prop(ctx.object, "sc_keep_mesh", text="锁定选中网格")
        ui.prop(
            scene,
            "sc_details",
            text="详情与恢复",
            icon="TRIA_DOWN" if scene.sc_details else "TRIA_RIGHT",
            emboss=False,
        )
        if scene.sc_details:
            ui.label(text=scene.get("sc_revision", "").split(":")[-1] + " · CAD revision")
            ui.prop(scene, "sc_path", text="源")
            for line in scene.get("sc_warnings", "").splitlines():
                for i in range(0, len(line), 34):
                    ui.label(text=line[i : i + 34])
            ui.operator("scurdf.pull", text="放弃本地限位并拉取").force = True


classes = (
    SCURDF_OT_convert,
    SCURDF_OT_follow,
    SCURDF_OT_pull,
    SCURDF_OT_push,
    SCURDF_OT_watch,
    SCURDF_PT_panel,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.sc_path = StringProperty(name="SolidCraft 文件", subtype="FILE_PATH")
    bpy.types.Scene.sc_details = BoolProperty(default=False)
    bpy.types.Object.sc_keep_mesh = BoolProperty(
        default=False, description="保留此对象的本地网格，仍更新坐标"
    )
    bpy.app.handlers.load_pre.append(stop)
    panel.register()


def unregister():
    panel.unregister()
    stop()
    if stop in bpy.app.handlers.load_pre:
        bpy.app.handlers.load_pre.remove(stop)
    del bpy.types.Object.sc_keep_mesh, bpy.types.Scene.sc_details, bpy.types.Scene.sc_path
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
