# Author: Yangzhi
# SPDX-License-Identifier: GPL-3.0-or-later

"""Read-only preview on SolidCraft's documented local desktop control channel."""

import socket
import json
from pathlib import Path


class Preview:
    def __init__(self):
        folder = Path.home() / "Library/Application Support/SolidCraft/control"
        port = int((folder / "current.port").read_text())
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=5)
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.reader = self.sock.makefile("rb")
        self.seq = 0
        self.auth = {"token": (folder / f"{port}.token").read_text().strip()}

    def read(self):
        self.seq += 1
        msg = dict(id=self.seq, method="control.joint_pose", params={}, **self.auth)
        self.auth.clear()
        self.sock.sendall(json.dumps(msg).encode() + b"\n")
        data = json.loads(self.reader.readline(8388608))
        if not data.get("ok") or data["id"] != self.seq:
            raise RuntimeError(data.get("error", "姿态接口不可用"))
        return data["result"]

    def close(self):
        self.reader.close()
        self.sock.close()
