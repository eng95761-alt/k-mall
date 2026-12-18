"""Wire format between the RouterOS agent script and the server.

Records are separated by 0x1E and fields by 0x1F. Both bytes can be written in a
RouterOS string as "\\1E" / "\\1F" and never occur in names, passwords or comments.

Router -> server (POST /agent, body):
    H  rid token um identity version board uptime cpu freemem totalmem kind
    R  cmd_id ok|err                         result of a command
    A  user address mac uptime bytes_in bytes_out login_by      hotspot active
    SB                                       sync begins (profiles, bindings, users follow)
    P  name validity price name_for_users    User Manager profile
    B  mac address to_address type comment disabled server      ip-binding
    U  name password profile disabled uptime down up last_seen active comment state
    SE count                                 sync complete

Server -> router (response body, always HTTP 200):
    C  cmd_id action arg1 arg2 arg3 arg4     command to run
    Y                                        send a full sync now
    E  message                               error (bad token, ...)
"""
from __future__ import annotations

import re

FS = "\x1f"
RS = "\x1e"

# RouterOS v6 returns at most 4 KiB from fetch output=user: stay well below it.
MAX_RESPONSE_BYTES = 3500
MAX_COMMANDS_PER_RESPONSE = 40


def decode(raw: bytes) -> str:
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1256", errors="replace")


def parse(raw: bytes) -> list[list[str]]:
    text = decode(raw)
    out = []
    for rec in text.split(RS):
        rec = rec.strip("\r\n")
        if rec:
            out.append(rec.split(FS))
    return out


def field(rec: list[str], i: int) -> str:
    return rec[i] if i < len(rec) else ""


SAFE_VALUE = re.compile(r"^[A-Za-z0-9@._:\-]{1,64}$")
ROW_ID = re.compile(r"^\*[0-9A-Fa-f]{1,8}$")
MAC = re.compile(r"^[0-9A-F]{2}(:[0-9A-F]{2}){5}$")


def clean_text(value: str, limit: int = 80) -> str:
    """Free text sent to a router (comments): printable ASCII-safe, no separators."""
    value = "".join(ch for ch in value if ch.isprintable() and ch not in (FS, RS, '"', "\\", "$"))
    return value.strip()[:limit]


def encode_command(cmd_id: str, action: str, args: list[str]) -> str:
    for a in [cmd_id, action, *args]:
        if FS in a or RS in a:
            raise ValueError("separator in command field")
    return FS.join(["C", cmd_id, action, *args]) + RS


def size(s: str) -> int:
    return len(s.encode("utf-8"))


_UNITS = {"w": 604800, "d": 86400, "h": 3600, "m": 60, "s": 1}


def ros_duration(value: str) -> int:
    """'1w2d03:04:05', '4w2d', '01:29:47', '1h58m2s', '00:00:00' -> seconds."""
    if not value:
        return 0
    total = 0
    m = re.match(r"^((?:\d+[wdhms])*)(?:(\d+):(\d+):(\d+))?$", value.strip())
    if not m:
        return 0
    for num, unit in re.findall(r"(\d+)([wdhms])", m.group(1) or ""):
        total += int(num) * _UNITS[unit]
    if m.group(2) is not None:
        total += int(m.group(2)) * 3600 + int(m.group(3)) * 60 + int(m.group(4))
    return total


def to_int(value: str) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0
