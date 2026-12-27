# Author: Yangzhi
# SPDX-License-Identifier: GPL-3.0-or-later

"""One local SolidCraft MCP session. No HTTP, credentials or shell."""

import json
import os
import queue
import subprocess
import threading
from pathlib import Path

CLI = "/Applications/SolidCraft.app/Contents/MacOS/solidcraft-cli"


class Client:
    def __init__(self, folder, source, executable=CLI):
        self.args = [
            executable,
            "mcp",
            "--allow-path",
            os.fspath(folder),
            "--allow-path",
            str(Path(source).parent),
        ]
        self.inbox = queue.Queue()
        self.seq = 0

    def __enter__(self):
        self.p = subprocess.Popen(
            self.args,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf8",
        )
        threading.Thread(target=self._read, daemon=True).start()
        try:
            self.request(
                "initialize",
                {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {},
                    "clientInfo": {"name": "SC-URDF-Sync", "version": "1.0.0"},
                },
            )
            self.request("notifications/initialized", {}, False)
            return self
        except Exception:
            self.__exit__()
            raise

    def _read(self):
        try:
            for line in self.p.stdout:
                self.inbox.put(json.loads(line))
        finally:
            self.inbox.put(None)

    def __exit__(self, *args):
        self.p.stdin.close()
        try:
            self.p.wait(timeout=0.8)
        except subprocess.TimeoutExpired:
            self.p.kill()
            self.p.wait()

    def request(self, method, params, reply=True):
        self.seq += 1
        data = dict(jsonrpc="2.0", method=method, params=params)
        if reply:
            data["id"] = self.seq
        self.p.stdin.write(json.dumps(data) + "\n")
        self.p.stdin.flush()
        while reply:
            try:
                msg = self.inbox.get(timeout=40)
            except queue.Empty:
                raise RuntimeError("SolidCraft 超时，请检查窗口、操作结果后再试")
            if msg is None:
                raise RuntimeError("SolidCraft MCP 退出，请检查 CLI 版本和连接")
            if msg.get("id") == self.seq:
                if "error" in msg:
                    raise RuntimeError(str(msg["error"]))
                return msg["result"]

    def tool(self, name, **args):
        response = self.request("tools/call", {"name": name, "arguments": args})
        msg = response["content"][0]["text"]
        if response.get("isError"):
            raise RuntimeError(msg)
        try:
            return json.loads(msg)
        except ValueError:
            raise RuntimeError(msg)

    def command(self, name, document=None, **params):
        args = {"document": document} if document else {}
        return self.tool("call_command", id=name, params=params, **args)


def limits(j):
    import math

    v = j["values"][0]
    factor = math.pi / 180 if v["unit"] == "deg" else 0.001
    return [x * factor for x in v["limits"]]


def check_target(joints, edit):
    import math

    matches = [j for j in joints if j["name"] == edit["name"]]
    if len(matches) != 1:
        raise ValueError("关节不是唯一同名匹配，未写入")
    j = matches[0]
    if j["id"] != edit["id"] or j["suppressed"] or j["type"] != edit["type"]:
        raise ValueError("源关节已变更，请先刷新")
    if not all(math.isclose(a, b, abs_tol=1e-6) for a, b in zip(limits(j), edit["before"])):
        raise ValueError("SolidCraft 限位已变更，拒绝覆盖。请核对后重新拉取")
    lo, hi = edit["after"]
    if not (math.isfinite(lo) and math.isfinite(hi) and lo < hi):
        raise ValueError("下限必须小于上限")
    scale = 180 / math.pi if j["type"] == "revolute" else 1000
    return dict(joint=j["id"], min=round(lo * scale, 9), max=round(hi * scale, 9))


def exchange(folder, source="", edit=None, previous=""):
    """Only address a saved open tab. A headless fallback has no saved tab."""
    source = str(Path(source).resolve())
    if not source.lower().endswith(".sc") or not Path(source).is_file():
        raise ValueError("请选择已保存、在 SolidCraft 打开的 .sc 文件")
    with Client(folder, source) as c:
        tabs = c.command("document.list")["documents"]
        match = [t for t in tabs if t["path"] and str(Path(t["path"]).resolve()) == source]
        if len(match) != 1 or not match[0]["path"]:
            raise ValueError(
                "请在 SolidCraft 打开并保存目标 .sc，开启 Preferences → Assistant → Agents through MCP"
            )
        tab = match[0]
        doc, src = tab["document_id"], tab["path"]
        info = c.tool(
            "inspect_design",
            document=doc,
            bodies=False,
            measure=False,
            timeline=False,
            sketches=False,
            joints=False,
            limit=1,
        )
        if info.get("path") != src:
            raise ValueError("SolidCraft 文档已切换")
        version = doc + ":" + str(info["revision"])
        if previous == version and not edit:
            return dict(unchanged=True)

        def read():
            state = c.command("joint.list", doc)
            if state.get("errors") or state.get("conflicts"):
                raise ValueError("请先解决 SolidCraft 装配冲突")
            return state["joints"]

        joints = read()
        if edit:
            values = check_target(joints, edit)
            c.command("joint.limits", doc, **values)
            joints = read()
            check_target(joints, dict(edit, before=edit["after"]))
            return dict(written=values)
        path = Path(folder) / "robot.urdf"
        (path.parent / "meshes").mkdir(exist_ok=True)
        result = c.command(
            "file.export_urdf",
            doc,
            path=str(path),
            mimic=True,
            expand_linked=True,
            mesh_prefix="meshes/",
            place_meshes=True,
        )
        if not path.is_file():
            raise ValueError("未收到 URDF")
        return dict(source=src, version=version, joints=joints, warnings=result.get("warnings", []))


if __name__ == "__main__":
    import sys

    try:
        job = json.loads(sys.stdin.readline())
        print(json.dumps(exchange(**job)))
    except Exception as exc:
        print(json.dumps(dict(error=str(exc))))
