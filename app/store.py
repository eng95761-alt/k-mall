"""In-memory state. The routers are the source of truth: everything here is rebuilt
from their reports within a minute of a restart, so no database is needed."""
from __future__ import annotations

import itertools
import threading
import time
from collections import deque
from dataclasses import dataclass, field

from . import proto

ONLINE_AFTER = 60          # seconds without a poll before a router shows offline
SYNC_EVERY = 300           # full users sync at least this often
CMD_TIMEOUT = 180          # a sent command with no result after this is "timeout"
SYNC_STALE = 120           # a sync that never finished is dropped after this

_ids = itertools.count(1)


@dataclass
class Command:
    id: str
    action: str
    args: list[str]
    label: str
    batch: str = ""
    status: str = "pending"          # pending | sent | ok | err | timeout
    created: float = field(default_factory=time.time)
    sent_at: float = 0.0
    done_at: float = 0.0


@dataclass
class RouterState:
    rid: str
    um: str = ""
    identity: str = ""
    version: str = ""
    board: str = ""
    uptime: str = ""
    cpu: int = 0
    free_mem: int = 0
    total_mem: int = 0
    last_seen: float = 0.0
    last_ip: str = ""
    polls: int = 0
    active: list[dict] = field(default_factory=list)
    users: list[dict] = field(default_factory=list)
    profiles: list[dict] = field(default_factory=list)
    bindings: list[dict] = field(default_factory=list)
    synced_at: float = 0.0
    want_sync: bool = True
    staging: dict | None = None
    queue: deque = field(default_factory=lambda: deque(maxlen=5000))

    def online(self, now: float | None = None) -> bool:
        return ((now or time.time()) - self.last_seen) < ONLINE_AFTER

    def summary(self) -> dict:
        now = time.time()
        pending = sum(1 for c in self.queue if c.status in ("pending", "sent"))
        return {
            "rid": self.rid, "um": self.um, "identity": self.identity, "version": self.version,
            "board": self.board, "uptime": self.uptime, "cpu": self.cpu,
            "free_mem": self.free_mem, "total_mem": self.total_mem,
            "online": self.online(now), "last_seen": self.last_seen, "last_ip": self.last_ip,
            "active_count": len(self.active), "users_count": len(self.users),
            "bindings_count": len(self.bindings), "synced_at": self.synced_at,
            "pending": pending, "syncing": self.staging is not None,
        }


@dataclass
class Batch:
    id: str
    rid: str
    profile: str
    label: str
    mode: str
    created: float
    cards: list[dict]               # {"u","p","cmd"}


class Store:
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.routers: dict[str, RouterState] = {}
        self.batches: dict[str, Batch] = {}
        self.log: deque = deque(maxlen=500)

    # ---------- agent side ----------
    def router(self, rid: str) -> RouterState:
        r = self.routers.get(rid)
        if r is None:
            r = self.routers[rid] = RouterState(rid=rid)
        return r

    def handle(self, rid: str, header: list[str], records: list[list[str]], ip: str) -> str:
        """Apply one agent request and return the response body."""
        now = time.time()
        with self.lock:
            r = self.router(rid)
            r.um = proto.field(header, 3)
            r.identity = proto.field(header, 4)
            r.version = proto.field(header, 5)
            r.board = proto.field(header, 6)
            r.uptime = proto.field(header, 7)
            r.cpu = proto.to_int(proto.field(header, 8))
            r.free_mem = proto.to_int(proto.field(header, 9))
            r.total_mem = proto.to_int(proto.field(header, 10))
            kind = proto.field(header, 11) or "poll"
            r.last_seen = now
            r.last_ip = ip
            r.polls += 1

            active: list[dict] = []
            saw_active_block = kind == "poll"
            for rec in records:
                t = rec[0]
                if t == "R":
                    self._result(r, proto.field(rec, 1), proto.field(rec, 2), now)
                elif t == "A":
                    active.append({
                        "user": proto.field(rec, 1), "address": proto.field(rec, 2),
                        "mac": proto.field(rec, 3), "uptime": proto.field(rec, 4),
                        "bytes_in": proto.to_int(proto.field(rec, 5)),
                        "bytes_out": proto.to_int(proto.field(rec, 6)),
                        "login_by": proto.field(rec, 7),
                    })
                elif t == "SB":
                    r.staging = {"started": now, "profiles": [], "bindings": [], "users": []}
                elif t == "P" and r.staging is not None:
                    r.staging["profiles"].append({
                        "name": proto.field(rec, 1), "validity": proto.field(rec, 2),
                        "price": proto.field(rec, 3), "name_for_users": proto.field(rec, 4),
                    })
                elif t == "B" and r.staging is not None:
                    r.staging["bindings"].append({
                        "mac": proto.field(rec, 1).upper(), "address": proto.field(rec, 2),
                        "to_address": proto.field(rec, 3), "type": proto.field(rec, 4) or "regular",
                        "comment": proto.field(rec, 5), "disabled": proto.field(rec, 6) == "true",
                        "server": proto.field(rec, 7) or "all", "id": proto.field(rec, 8),
                    })
                elif t == "U" and r.staging is not None:
                    r.staging["users"].append({
                        "name": proto.field(rec, 1), "password": proto.field(rec, 2),
                        "profile": proto.field(rec, 3), "disabled": proto.field(rec, 4) == "true",
                        "uptime": proto.ros_duration(proto.field(rec, 5)),
                        "down": proto.to_int(proto.field(rec, 6)), "up": proto.to_int(proto.field(rec, 7)),
                        "last_seen": proto.field(rec, 8), "sessions": proto.field(rec, 9),
                        "comment": proto.field(rec, 10), "state": proto.field(rec, 11),
                    })
                elif t == "SE" and r.staging is not None:
                    st = r.staging
                    r.profiles, r.bindings, r.users = st["profiles"], st["bindings"], st["users"]
                    r.synced_at = now
                    r.staging = None
            if saw_active_block:
                r.active = active
            if r.staging is not None and now - r.staging["started"] > SYNC_STALE:
                r.staging = None

            self._expire(r, now)
            if kind != "poll":
                return ""
            return self._response(r, now)

    def _result(self, r: RouterState, cmd_id: str, status: str, now: float) -> None:
        for c in r.queue:
            if c.id == cmd_id:
                c.status = "ok" if status == "ok" else "err"
                c.done_at = now
                if c.action not in ("kick",):
                    r.want_sync = True
                self.log.appendleft({"t": now, "rid": r.rid, "label": c.label, "status": c.status})
                return

    def _expire(self, r: RouterState, now: float) -> None:
        for c in r.queue:
            if c.status == "sent" and now - c.sent_at > CMD_TIMEOUT:
                c.status = "timeout"
                c.done_at = now
                self.log.appendleft({"t": now, "rid": r.rid, "label": c.label, "status": "timeout"})

    def _response(self, r: RouterState, now: float) -> str:
        out, used, n = [], 0, 0
        for c in r.queue:
            if c.status != "pending":
                continue
            line = proto.encode_command(c.id, c.action, c.args)
            if n >= proto.MAX_COMMANDS_PER_RESPONSE or used + proto.size(line) > proto.MAX_RESPONSE_BYTES - 10:
                break
            out.append(line)
            used += proto.size(line)
            n += 1
            c.status, c.sent_at = "sent", now
        busy = any(c.status in ("pending", "sent") for c in r.queue)
        if r.staging is None and not busy and (r.want_sync or now - r.synced_at > SYNC_EVERY):
            r.want_sync = False
            out.append("Y" + proto.RS)
        return "".join(out)

    # ---------- UI side ----------
    def enqueue(self, rid: str, action: str, args: list[str], label: str, batch: str = "") -> Command:
        with self.lock:
            c = Command(id=str(next(_ids)), action=action, args=args, label=label, batch=batch)
            self.router(rid).queue.append(c)
            return c

    def request_sync(self, rid: str) -> None:
        with self.lock:
            self.router(rid).want_sync = True

    def forget(self, rid: str) -> None:
        with self.lock:
            self.routers.pop(rid, None)
