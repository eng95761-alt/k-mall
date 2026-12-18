from __future__ import annotations

import re
import time
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import cards, proto, scripts
from .security import SESSION_COOKIE, SESSION_TTL, Config, LoginLimiter
from .store import Batch, Store

STATIC = Path(__file__).parent / "static"
RID = re.compile(r"^[a-z0-9][a-z0-9-]{0,30}$")
MAX_AGENT_BODY = 512 * 1024

cfg = Config()
store = Store()
limiter = LoginLimiter()
app = FastAPI(title="K-Mall", docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


def client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for", "")
    return (fwd.split(",")[0].strip() if fwd else (request.client.host if request.client else "")) or "?"


def base_url(request: Request) -> str:
    if cfg.public_url:
        return cfg.public_url
    proto_ = request.headers.get("x-forwarded-proto", request.url.scheme)
    host = request.headers.get("x-forwarded-host", request.headers.get("host", request.url.netloc))
    return f"{proto_}://{host}"


def auth(request: Request) -> str:
    user = cfg.read_session(request.cookies.get(SESSION_COOKIE))
    if not user:
        raise HTTPException(401, "يجب تسجيل الدخول")
    return user


def check_rid(rid: str) -> str:
    if not RID.match(rid):
        raise HTTPException(400, "معرّف راوتر غير صالح")
    return rid


def known_router(rid: str):
    r = store.routers.get(check_rid(rid))
    if r is None:
        raise HTTPException(404, "الراوتر غير متصل بعد")
    return r


# ---------------- pages ----------------
@app.get("/")
def index():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})


@app.get("/healthz")
def healthz():
    return {"ok": True, "routers": len(store.routers)}


# ---------------- agent ----------------
@app.post("/agent")
async def agent(request: Request):
    raw = await request.body()
    if len(raw) > MAX_AGENT_BODY:
        return PlainTextResponse("E" + proto.FS + "body too large" + proto.RS)
    recs = proto.parse(raw)
    if not recs or recs[0][0] != "H":
        return PlainTextResponse("E" + proto.FS + "bad request" + proto.RS)
    header = recs[0]
    rid, token = proto.field(header, 1), proto.field(header, 2)
    if not RID.match(rid) or not cfg.check_agent(rid, token):
        return PlainTextResponse("E" + proto.FS + "bad token" + proto.RS)
    body = store.handle(rid, header, recs[1:], client_ip(request))
    return PlainTextResponse(body)


@app.get("/install/{rid}/{token}/{um}.rsc")
def install(rid: str, token: str, um: str, request: Request):
    check_rid(rid)
    if not cfg.check_agent(rid, token) or um not in ("6", "7"):
        raise HTTPException(404)
    text = scripts.install_rsc(base_url(request) + "/agent", rid, token, um)
    return PlainTextResponse(text, headers={"Cache-Control": "no-store"})


# ---------------- session ----------------
class LoginIn(BaseModel):
    username: str = Field(max_length=64)
    password: str = Field(max_length=128)


@app.post("/api/login")
def login(body: LoginIn, request: Request, response: Response):
    ip = client_ip(request)
    if limiter.blocked(ip):
        raise HTTPException(429, "محاولات كثيرة، انتظر 10 دقائق")
    if not cfg.admin_password:
        raise HTTPException(503, "لم يتم ضبط ADMIN_PASSWORD في Render بعد")
    if not cfg.check_login(body.username, body.password):
        limiter.fail(ip)
        raise HTTPException(401, "اسم المستخدم أو كلمة المرور غير صحيحة")
    limiter.clear(ip)
    response.set_cookie(SESSION_COOKIE, cfg.make_session(cfg.admin_user), max_age=SESSION_TTL,
                        httponly=True, secure=cfg.https_only, samesite="strict")
    return {"ok": True, "user": cfg.admin_user}


@app.post("/api/logout")
def logout(response: Response):
    response.delete_cookie(SESSION_COOKIE)
    return {"ok": True}


@app.get("/api/me")
def me(user: str = Depends(auth)):
    return {"user": user}


# ---------------- read ----------------
@app.get("/api/state")
def state(_: str = Depends(auth)):
    with store.lock:
        routers = sorted((r.summary() for r in store.routers.values()), key=lambda x: x["rid"])
        log = list(store.log)[:100]
    return {"now": time.time(), "routers": routers, "log": log}


@app.get("/api/router/{rid}")
def router_detail(rid: str, _: str = Depends(auth)):
    r = known_router(rid)
    with store.lock:
        queue = [vars(c) for c in list(r.queue)[-300:]]
        return {
            **r.summary(), "active": r.active, "users": r.users, "profiles": r.profiles,
            "bindings": r.bindings, "queue": queue,
        }


# ---------------- write ----------------
USER_ACTIONS = {"udel", "uen", "udis", "kick", "uprof", "upass"}
BIND_ACTIONS = {"bdel", "ben", "bdis", "hkick", "bcom"}
LABELS = {
    "udel": "حذف مشترك", "uen": "تفعيل مشترك", "udis": "إيقاف مشترك", "kick": "فصل جلسة",
    "uprof": "تجديد باقة", "upass": "تغيير كلمة مرور", "uadd": "إضافة مشترك",
    "badd": "إضافة جهاز (IP Binding)", "bdel": "حذف جهاز", "ben": "تفعيل جهاز",
    "bdis": "إيقاف جهاز", "hkick": "فصل جهاز", "bcom": "تعديل اسم جهاز",
}


def safe(value: str, what: str) -> str:
    value = (value or "").strip()
    if not proto.SAFE_VALUE.match(value):
        raise HTTPException(400, f"{what}: يسمح فقط بالأحرف الإنجليزية والأرقام و . _ - @ :")
    return value


def mac(value: str) -> str:
    value = (value or "").strip().upper().replace("-", ":")
    if not proto.MAC.match(value):
        raise HTTPException(400, "عنوان MAC غير صالح")
    return value


def check_profile(r, name: str) -> str:
    if not name:
        return ""
    if r.profiles and name not in {p["name"] for p in r.profiles}:
        raise HTTPException(400, "الباقة غير موجودة على هذا الراوتر")
    return safe(name, "الباقة")


class CmdIn(BaseModel):
    action: str
    target: str = ""
    value: str = ""


@app.post("/api/router/{rid}/cmd")
def command(rid: str, body: CmdIn, _: str = Depends(auth)):
    r = known_router(rid)
    a = body.action
    if a in USER_ACTIONS:
        target = safe(body.target, "اسم المستخدم")
        if a == "uprof":
            args = [target, check_profile(r, body.value), "", ""]
        elif a == "upass":
            args = [target, safe(body.value, "كلمة المرور"), "", ""]
        else:
            args = [target, "", "", ""]
        label = f"{LABELS[a]}: {target}"
    elif a == "hkick":
        target = mac(body.target)
        args = [target, "", "", ""]
        label = f"{LABELS[a]}: {target}"
    elif a in BIND_ACTIONS:
        # Act on one exact binding row (its RouterOS id), never on every row with the
        # same MAC: duplicates exist, and touching the enabled one would cut the device.
        rowid = (body.target or "").strip()
        b = next((x for x in r.bindings if x.get("id") and x["id"] == rowid), None) if proto.ROW_ID.match(rowid) else None
        if not b:
            raise HTTPException(400, "الجهاز غير موجود في آخر مزامنة — اضغط مزامنة ثم أعد المحاولة")
        args = [rowid, b["mac"], proto.clean_text(body.value) if a == "bcom" else "", ""]
        label = f"{LABELS[a]}: {b['mac']} {b['comment']}".strip()
    else:
        raise HTTPException(400, "إجراء غير معروف")
    c = store.enqueue(r.rid, a, args, label)
    return {"ok": True, "id": c.id}


class UserIn(BaseModel):
    username: str
    password: str
    profile: str = ""
    comment: str = ""


@app.post("/api/router/{rid}/user")
def add_user(rid: str, body: UserIn, _: str = Depends(auth)):
    r = known_router(rid)
    u = safe(body.username, "اسم المستخدم")
    p = safe(body.password, "كلمة المرور")
    if any(x["name"] == u for x in r.users):
        raise HTTPException(400, "اسم المستخدم موجود مسبقاً")
    c = store.enqueue(r.rid, "uadd", [u, p, check_profile(r, body.profile), proto.clean_text(body.comment)],
                      f"{LABELS['uadd']}: {u}")
    return {"ok": True, "id": c.id}


class BindIn(BaseModel):
    mac: str
    comment: str = ""
    type: str = "bypassed"
    server: str = ""


@app.post("/api/router/{rid}/binding")
def add_binding(rid: str, body: BindIn, _: str = Depends(auth)):
    r = known_router(rid)
    m = mac(body.mac)
    if body.type not in ("bypassed", "blocked", "regular"):
        raise HTTPException(400, "نوع غير صالح")
    server = safe(body.server, "السيرفر") if body.server else ""
    if any(x["mac"] == m for x in r.bindings):
        raise HTTPException(400, "هذا الـ MAC مضاف مسبقاً — عدّل أو فعّل الموجود بدل إضافة نسخة مكررة")
    c = store.enqueue(r.rid, "badd", [m, body.type, proto.clean_text(body.comment), server],
                      f"{LABELS['badd']}: {m} {proto.clean_text(body.comment)}")
    return {"ok": True, "id": c.id}


@app.post("/api/router/{rid}/sync")
def sync(rid: str, _: str = Depends(auth)):
    store.request_sync(known_router(rid).rid)
    return {"ok": True}


@app.post("/api/router/{rid}/forget")
def forget(rid: str, _: str = Depends(auth)):
    store.forget(check_rid(rid))
    return {"ok": True}


# ---------------- cards ----------------
class BatchIn(BaseModel):
    rid: str
    profile: str
    count: int = Field(ge=1, le=500)
    length: int = Field(ge=3, le=12)
    charset: str = "mixed"
    prefix: str = Field(default="", max_length=8)
    mode: str = "same"          # same: password = username | sep: separate password
    label: str = Field(default="", max_length=40)


@app.post("/api/batches")
def create_batch(body: BatchIn, _: str = Depends(auth)):
    r = known_router(body.rid)
    if not r.profiles:
        raise HTTPException(400, "انتظر حتى تكتمل مزامنة الراوتر (تظهر الباقات)")
    profile = check_profile(r, body.profile)
    prefix = body.prefix.strip()
    if prefix and not re.match(r"^[A-Za-z0-9]{1,8}$", prefix):
        raise HTTPException(400, "البادئة: أحرف إنجليزية وأرقام فقط")
    if body.mode not in ("same", "sep"):
        raise HTTPException(400, "نمط غير صالح")
    taken = {u["name"] for u in r.users}
    for b in store.batches.values():
        taken.update(c["u"] for c in b.cards)
    try:
        names = cards.make_codes(body.count, body.length, body.charset, prefix, taken)
    except ValueError as e:
        raise HTTPException(400, str(e))
    bid = cards.new_batch_id()
    comment = f"KM:{bid}"
    out = []
    for name in names:
        pw = name if body.mode == "same" else cards.make_codes(1, body.length, "digits", "", set())[0]
        c = store.enqueue(r.rid, "uadd", [name, pw, profile, comment], f"{LABELS['uadd']}: {name}", batch=bid)
        out.append({"u": name, "p": pw, "cmd": c.id})
    with store.lock:
        store.batches[bid] = Batch(id=bid, rid=r.rid, profile=profile, label=proto.clean_text(body.label),
                                   mode=body.mode, created=time.time(), cards=out)
    return {"ok": True, "id": bid}


def batch_view(b: Batch) -> dict:
    r = store.routers.get(b.rid)
    status = {}
    if r:
        status = {c.id: c.status for c in r.queue if c.batch == b.id}
    cards_ = [{**c, "status": status.get(c["cmd"], "unknown")} for c in b.cards]
    counts: dict[str, int] = {}
    for c in cards_:
        counts[c["status"]] = counts.get(c["status"], 0) + 1
    return {"id": b.id, "rid": b.rid, "profile": b.profile, "label": b.label, "mode": b.mode,
            "created": b.created, "count": len(cards_), "counts": counts, "cards": cards_}


@app.get("/api/batches")
def list_batches(_: str = Depends(auth)):
    with store.lock:
        items = [batch_view(b) for b in sorted(store.batches.values(), key=lambda b: -b.created)]
    for it in items:
        it.pop("cards")
    return {"batches": items}


@app.get("/api/batches/{bid}")
def get_batch(bid: str, _: str = Depends(auth)):
    with store.lock:
        b = store.batches.get(bid)
        if b is None:
            raise HTTPException(404, "الدفعة غير موجودة (ربما أُعيد تشغيل الخادم) — اطبعها من بيانات الراوتر")
        return batch_view(b)


# ---------------- routers setup ----------------
class SetupIn(BaseModel):
    rid: str
    um: str


@app.post("/api/setup")
def setup(body: SetupIn, request: Request, _: str = Depends(auth)):
    rid = check_rid(body.rid.strip().lower())
    if body.um not in ("6", "7"):
        raise HTTPException(400, "اختر إصدار User Manager")
    base = base_url(request)
    token = cfg.agent_token(rid)
    return {
        "rid": rid,
        "install": scripts.install_command(base, rid, token, body.um),
        "uninstall": scripts.UNINSTALL,
        "https": base.startswith("https://"),
    }


@app.exception_handler(HTTPException)
def http_error(_: Request, exc: HTTPException):
    return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
