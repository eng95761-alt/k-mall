"""A stand-in for a RouterOS router running the K-Mall agent, for local testing.

    python tools/fake_router.py http://127.0.0.1:8000 mall222 <token> 6

It speaks the same wire format as the RouterOS script and keeps its own users,
profiles and ip-bindings in memory.
"""
from __future__ import annotations

import sys
import time
import urllib.request

FS, RS = "\x1f", "\x1e"


class FakeRouter:
    def __init__(self, base: str, rid: str, token: str, um: str = "6"):
        self.url, self.rid, self.token, self.um = base.rstrip("/") + "/agent", rid, token, um
        self.users = {"waqar": {"p": "123", "prof": "VIP", "dis": False, "comment": ""},
                      "ali": {"p": "123", "prof": "VIP", "dis": False, "comment": ""}}
        self.profiles = [("VIP", "0s", "0", ""), ("month", "4w2d00:00:00", "5000", "4w2d")]
        # keyed by RouterOS row id; the same MAC may appear on several rows, as on real routers
        self.bindings = {"*1": {"mac": "F2:12:08:90:17:FD", "type": "bypassed", "comment": "d31-ipad", "dis": False}}
        self.next_id = 2
        self.hosts = {"F2:12:08:90:17:FD"}
        self.active = [("waqar", "10.0.0.53", "96:AC:19:C3:95:36", "01:29:47", "4184211", "82052892", "mac-cookie")]
        self.results = ""
        self.sync = False
        self.log: list[str] = []

    def header(self, kind: str) -> str:
        return FS.join(["H", self.rid, self.token, self.um, "Fake " + self.rid, "6.49.21", "RB3011UiAS",
                        "1d02:03:04", "3", "900000000", "1024000000", kind]) + RS

    def post(self, body: str) -> str:
        req = urllib.request.Request(self.url, data=body.encode(), method="POST")
        with urllib.request.urlopen(req, timeout=15) as r:
            if r.status != 200:
                raise RuntimeError(f"HTTP {r.status}")
            data = r.read()
        if len(data) > 4096:
            raise RuntimeError(f"response too big for RouterOS v6: {len(data)} bytes")
        return data.decode()

    def run_once(self) -> None:
        more, loops = True, 0
        while more and loops < 10:
            loops += 1
            more = False
            body = self.header("poll") + self.results
            body += "".join(FS.join(["A", *a]) + RS for a in self.active)
            data = self.post(body)
            self.results = ""
            for rec in [r for r in data.split(RS) if r]:
                f = rec.split(FS)
                if f[0] == "Y":
                    self.sync = True
                elif f[0] == "E":
                    raise RuntimeError("server error: " + f[1])
                elif f[0] == "C":
                    more = True
                    st = self.execute(f[2], (f[3:] + ["", "", "", ""])[:4])
                    self.log.append(f"{f[2]} {f[3]} -> {st}")
                    self.results += FS.join(["R", f[1], st]) + RS
        if self.sync:
            self.sync = False
            buf = self.header("sync") + "SB" + RS
            buf += "".join(FS.join(["P", *p]) + RS for p in self.profiles)
            for i, b in self.bindings.items():
                buf += FS.join(["B", b["mac"], "", "", b["type"], b["comment"], "true" if b["dis"] else "false",
                                "hotspot1", i]) + RS
            for n, u in self.users.items():
                buf += FS.join(["U", n, u["p"], u["prof"], "true" if u["dis"] else "false", "1h2m3s", "1000", "200",
                                "never", "", u["comment"], ""]) + RS
            buf += FS.join(["SE", str(len(self.users))]) + RS
            self.post(buf)

    def execute(self, act: str, a: list[str]) -> str:
        a1, a2, a3, a4 = a
        if not a1:
            return "err"
        if act == "uadd":
            if a1 in self.users:
                return "err"
            self.users[a1] = {"p": a2, "prof": a3, "dis": False, "comment": a4}
        elif act == "udel":
            self.users.pop(a1, None)
            self.active = [x for x in self.active if x[0] != a1]
        elif act in ("uen", "udis"):
            if a1 in self.users:
                self.users[a1]["dis"] = act == "udis"
        elif act == "uprof":
            if a1 in self.users:
                self.users[a1]["prof"] = a2
        elif act == "upass":
            if a1 in self.users:
                self.users[a1]["p"] = a2
        elif act == "kick":
            self.active = [x for x in self.active if x[0] != a1]
        elif act == "badd":
            if any(b["mac"] == a1 for b in self.bindings.values()):
                return "err"
            self.bindings[f"*{self.next_id:X}"] = {"mac": a1, "type": a2, "comment": a3, "dis": False}
            self.next_id += 1
        elif act in ("bdel", "ben", "bdis", "bcom"):
            b = self.bindings.get(a1)
            if not b or b["mac"] != a2:
                return "err"
            was_on = not b["dis"]
            if act == "bdel":
                del self.bindings[a1]
            elif act == "bcom":
                b["comment"] = a3
            else:
                b["dis"] = act == "bdis"
            if act in ("bdel", "bdis") and was_on and not any(
                    x["mac"] == a2 and not x["dis"] for x in self.bindings.values()):
                self.hosts.discard(a2)
        elif act == "hkick":
            pass
        else:
            return "err"
        return "ok"


if __name__ == "__main__":
    base, rid, token = sys.argv[1:4]
    um = sys.argv[4] if len(sys.argv) > 4 else "6"
    fr = FakeRouter(base, rid, token, um)
    while True:
        try:
            fr.run_once()
            for line in fr.log:
                print(rid, line)
            fr.log.clear()
        except Exception as e:  # noqa: BLE001
            print(rid, "error:", e)
        time.sleep(15)
