import os
import re
import sys
from pathlib import Path

os.environ.setdefault("SECRET_KEY", "t" * 64)
os.environ.setdefault("ADMIN_USERNAME", "owner")
os.environ.setdefault("ADMIN_PASSWORD", "secret-pass-1")
os.environ.setdefault("HTTPS_ONLY", "false")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import main, proto, scripts  # noqa: E402
from tools.fake_router import FakeRouter  # noqa: E402


@pytest.fixture()
def client():
    main.store.routers.clear()
    main.store.batches.clear()
    main.limiter.fails.clear()
    return TestClient(main.app)


def login(c):
    r = c.post("/api/login", json={"username": "owner", "password": "secret-pass-1"})
    assert r.status_code == 200, r.text


def fake(c, rid="mall222", um="6"):
    fr = FakeRouter("http://testserver", rid, main.cfg.agent_token(rid), um)

    def post(body: str) -> str:
        r = c.post("/agent", content=body.encode())
        assert r.status_code == 200
        assert len(r.content) <= 4096, "response too big for RouterOS v6"
        return r.text

    fr.post = post
    return fr


# ---------- protocol ----------
def test_durations():
    assert proto.ros_duration("01:29:47") == 5387
    assert proto.ros_duration("1h58m2s") == 7082
    assert proto.ros_duration("4w2d") == 4 * 604800 + 2 * 86400
    assert proto.ros_duration("15w3d7h15m38s") == 15 * 604800 + 3 * 86400 + 7 * 3600 + 15 * 60 + 38
    assert proto.ros_duration("1w2d03:04:05") == 604800 + 2 * 86400 + 3 * 3600 + 4 * 60 + 5
    assert proto.ros_duration("") == 0
    assert proto.ros_duration("garbage") == 0


def test_parse_and_cp1256():
    raw = ("H" + proto.FS + "a" + proto.RS + "U" + proto.FS + "x").encode() + "\x1fمحل".encode("cp1256")
    recs = proto.parse(raw)
    assert recs[0] == ["H", "a"]
    assert recs[1] == ["U", "x", "محل"]


def test_clean_text_strips_separators():
    assert proto.clean_text('a\x1fb\x1ec"d$e\\f') == "abcdef"


# ---------- auth ----------
def test_login_required(client):
    assert client.get("/api/state").status_code == 401
    assert client.post("/api/login", json={"username": "owner", "password": "bad"}).status_code == 401
    login(client)
    assert client.get("/api/state").status_code == 200


def test_login_rate_limited(client):
    for _ in range(8):
        client.post("/api/login", json={"username": "owner", "password": "bad"})
    r = client.post("/api/login", json={"username": "owner", "password": "secret-pass-1"})
    assert r.status_code == 429


def test_agent_rejects_bad_token(client):
    body = proto.FS.join(["H", "mall222", "wrong", "6"]) + proto.RS
    r = client.post("/agent", content=body.encode())
    assert r.status_code == 200 and r.text.startswith("E")
    assert "mall222" not in main.store.routers


# ---------- end to end with a fake router ----------
def test_poll_sync_and_commands(client):
    login(client)
    fr = fake(client)
    fr.run_once()                     # first poll: server asks for a sync
    d = client.get("/api/router/mall222").json()
    assert d["online"] and d["identity"] == "Fake mall222"
    assert {u["name"] for u in d["users"]} == {"waqar", "ali"}
    assert d["profiles"][1]["name"] == "month"
    assert d["bindings"][0]["mac"] == "F2:12:08:90:17:FD"
    assert d["active"][0]["user"] == "waqar"

    assert client.post("/api/router/mall222/user",
                       json={"username": "new1", "password": "p1", "profile": "month", "comment": "x"}).status_code == 200
    assert client.post("/api/router/mall222/cmd", json={"action": "udis", "target": "ali"}).status_code == 200
    assert client.post("/api/router/mall222/cmd", json={"action": "kick", "target": "waqar"}).status_code == 200
    assert client.post("/api/router/mall222/binding",
                       json={"mac": "aa-bb-cc-dd-ee-ff", "comment": "cam", "type": "bypassed"}).status_code == 200
    fr.run_once()
    assert fr.users["new1"] == {"p": "p1", "prof": "month", "dis": False, "comment": "x"}
    assert fr.users["ali"]["dis"] is True
    assert fr.active == []
    assert any(b["mac"] == "AA:BB:CC:DD:EE:FF" for b in fr.bindings.values())
    fr.run_once()                     # results delivered -> resync
    d = client.get("/api/router/mall222").json()
    assert all(c["status"] == "ok" for c in d["queue"])
    assert "new1" in {u["name"] for u in d["users"]}
    assert any(b["mac"] == "AA:BB:CC:DD:EE:FF" for b in d["bindings"])


def test_failed_command_reported(client):
    login(client)
    fr = fake(client)
    fr.run_once()
    client.post("/api/router/mall222/user", json={"username": "waqar2", "password": "x"})
    fr.users["waqar2"] = {"p": "x", "prof": "", "dis": False, "comment": ""}   # already exists on router
    fr.run_once()
    q = client.get("/api/router/mall222").json()["queue"]
    assert q[-1]["status"] == "err"


def test_validation(client):
    login(client)
    fake(client).run_once()
    bad = [
        ("/api/router/mall222/user", {"username": "a b", "password": "x"}),
        ("/api/router/mall222/user", {"username": "ok", "password": "x;y"}),
        ("/api/router/mall222/user", {"username": "ok", "password": "x", "profile": "nope"}),
        ("/api/router/mall222/user", {"username": "waqar", "password": "x"}),
        ("/api/router/mall222/binding", {"mac": "zz", "comment": "c"}),
        ("/api/router/mall222/binding", {"mac": "f2:12:08:90:17:fd", "comment": "dup"}),
        ("/api/router/mall222/cmd", {"action": "bdel", "target": "F2:12:08:90:17:FD"}),
        ("/api/router/mall222/cmd", {"action": "bdel", "target": "*99"}),
        ("/api/router/mall222/cmd", {"action": "rm-rf", "target": "x"}),
        ("/api/router/nope/cmd", {"action": "kick", "target": "x"}),
    ]
    for path, body in bad:
        assert client.post(path, json=body).status_code in (400, 404), (path, body)


def test_binding_actions_touch_one_row_only(client):
    """Duplicate rows for one MAC exist on the real router: removing or disabling a
    disabled duplicate must not touch the enabled row nor kick the device."""
    login(client)
    fr = fake(client)
    cam = "30:BE:29:3B:48:E1"
    fr.bindings = {
        "*1": {"mac": cam, "type": "bypassed", "comment": "cam-old", "dis": True},
        "*1B": {"mac": cam, "type": "bypassed", "comment": "cam-live", "dis": False},
        "*1C": {"mac": cam, "type": "bypassed", "comment": "cam-old2", "dis": True},
    }
    fr.hosts = {cam}
    fr.run_once()
    rows = {b["id"]: b for b in client.get("/api/router/mall222").json()["bindings"]}
    assert set(rows) == {"*1", "*1B", "*1C"}

    assert client.post("/api/router/mall222/cmd", json={"action": "bdel", "target": "*1"}).status_code == 200
    assert client.post("/api/router/mall222/cmd", json={"action": "bcom", "target": "*1C", "value": "old"}).status_code == 200
    fr.run_once()
    assert set(fr.bindings) == {"*1B", "*1C"}
    assert fr.bindings["*1B"]["dis"] is False and fr.bindings["*1C"]["comment"] == "old"
    assert cam in fr.hosts                       # live device untouched

    assert client.post("/api/router/mall222/cmd", json={"action": "bdis", "target": "*1B"}).status_code == 200
    fr.run_once()
    assert fr.bindings["*1B"]["dis"] is True
    assert cam not in fr.hosts                   # last enabled row disabled -> host re-evaluated


def test_batch_of_cards_fits_v6_response_limit(client):
    login(client)
    fr = fake(client)
    fr.run_once()
    r = client.post("/api/batches", json={"rid": "mall222", "profile": "month", "count": 150, "length": 6,
                                          "charset": "mixed", "prefix": "km", "mode": "same", "label": "test"})
    assert r.status_code == 200, r.text
    bid = r.json()["id"]
    for _ in range(3):
        fr.run_once()
    created = [n for n, u in fr.users.items() if u["comment"] == f"KM:{bid}"]
    assert len(created) == 150
    assert all(re.match(r"^km[a-z2-9]{6}$", n) and fr.users[n]["p"] == n for n in created)
    b = client.get(f"/api/batches/{bid}").json()
    assert b["counts"] == {"ok": 150}


def test_v7_router_and_two_routers(client):
    login(client)
    a, b = fake(client, "mall222", "6"), fake(client, "l009", "7")
    a.run_once()
    b.run_once()
    st = client.get("/api/state").json()
    assert [r["rid"] for r in st["routers"]] == ["l009", "mall222"]
    assert {r["um"] for r in st["routers"]} == {"6", "7"}


# ---------- install script ----------
def test_install_flow(client):
    login(client)
    r = client.post("/api/setup", json={"rid": "mall222", "um": "6"}).json()
    url = re.search(r'url="([^"]+)"', r["install"]).group(1)
    path = url.replace("http://testserver", "")
    rsc = client.get(path)
    assert rsc.status_code == 200
    assert '/system script add name="kmall-agent"' in rsc.text
    assert "interval=15s" in rsc.text
    assert client.get(path.replace("/6.rsc", "/9.rsc")).status_code == 404
    assert client.get("/install/mall222/" + "0" * 40 + "/6.rsc").status_code == 404


def unescape_ros(source: str) -> str:
    """Undo install_rsc's escaping, as RouterOS /import would."""
    source = re.sub(r"\\\n\s*", "", source)
    out, i = [], 0
    while i < len(source):
        ch = source[i]
        if ch == "\\":
            nxt = source[i + 1]
            out.append({"r": "\r", "n": "\n", "t": "\t"}.get(nxt, nxt) if nxt in 'rnt"$?\\' else "\\" + nxt)
            i += 2
        else:
            out.append(ch)
            i += 1
    return "".join(out)


@pytest.mark.parametrize("um", ["6", "7"])
def test_agent_source_roundtrip_and_balance(um):
    src = scripts.agent_source("https://k.example/agent", "mall222", "abc", um)
    rsc = scripts.install_rsc("https://k.example/agent", "mall222", "abc", um)
    m = re.search(r'source="(.*?)"\n/system scheduler', rsc, re.S)
    assert unescape_ros(m.group(1)).replace("\r\n", "\n").strip() == src.strip()
    # braces, brackets and parentheses balanced outside string literals
    code = re.sub(r'"(?:\\.|[^"\\])*"', '""', src)
    for o, c in ("{}", "[]", "()"):
        assert code.count(o) == code.count(c), (o, um)
    assert ("/tool user-manager" in src) == (um == "6")
    assert ("/user-manager user-profile" in src) == (um == "7")
    assert "\\1F" in src and "\\1E" in src
