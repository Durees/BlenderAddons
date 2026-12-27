# Author: Yangzhi
# SPDX-License-Identifier: GPL-3.0-or-later

"""Private, read-only MCP session. Stream numeric poses on a local pipe."""

import json
import math
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from client import Client
from pose import Preview
from contextlib import closing


def stream(source, bindings):
    parent = os.getppid()
    with (
        tempfile.TemporaryDirectory(prefix="scpose-") as folder,
        Client(folder, source) as c,
        closing(Preview()) as preview,
    ):

        def resolve():
            matched = [
                t
                for t in c.command("document.list")["documents"]
                if t["path"] and os.path.realpath(t["path"]) == source
            ]
            if len(matched) != 1:
                raise ValueError("请保持绑定的 .sc 在 SolidCraft 中打开")
            return matched[0]["document_id"]

        doc = resolve()
        check = time.monotonic() + 2
        revision = None
        joints = {}
        while os.getppid() == parent:
            start = time.monotonic()
            if start >= check:
                if doc != resolve():
                    raise ValueError("源文档已重新打开，请刷新模型")
                check = start + 2
            live = preview.read()
            if live["document_id"] != doc:
                raise ValueError("请激活绑定的 SolidCraft 标签页并重新跟随")
            if revision != live["revision"] or not joints:
                state = c.command("joint.list", doc, moving_only=True)
                joints = {str(j["id"]): j for j in state["joints"]}
                if state["conflicts"] or state["errors"]:
                    raise ValueError("SolidCraft 装配冲突")
                revision = live["revision"]
            pending = {str(j["joint"]): j for j in (live.get("pose") or {}).get("joints", [])}
            pose = {}
            for key, (name, kind) in bindings.items():
                j = joints.get(key)
                if not j or j["name"] != name or j["type"] != kind:
                    raise ValueError("关节已变化，请更新模型")
                v = pending.get(key, j)["values"][0]
                pose[key] = math.radians(v["value"]) if v["unit"] == "deg" else v["value"] * 0.001
            print(json.dumps([start, time.monotonic(), pose]), flush=True)
            time.sleep(max(0, 1 / 45 - (time.monotonic() - start)))


if __name__ == "__main__":
    try:
        stream(**json.loads(sys.stdin.readline()))
    except BrokenPipeError:
        pass
    except Exception as e:
        print(json.dumps({"error": str(e)}), flush=True)
