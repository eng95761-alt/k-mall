from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
from collections import defaultdict, deque

SESSION_COOKIE = "km_s"
SESSION_TTL = 7 * 24 * 3600


class Config:
    def __init__(self) -> None:
        self.secret = os.environ.get("SECRET_KEY", "")
        if len(self.secret) < 32:
            raise RuntimeError("SECRET_KEY must be set (32+ characters)")
        self.admin_user = (os.environ.get("ADMIN_USERNAME") or "admin").strip()
        self.admin_password = os.environ.get("ADMIN_PASSWORD") or ""
        self.public_url = (os.environ.get("PUBLIC_URL") or "").rstrip("/")
        self.https_only = os.environ.get("HTTPS_ONLY", "true").lower() == "true"

    def key(self, purpose: str) -> bytes:
        return hmac.new(self.secret.encode(), purpose.encode(), hashlib.sha256).digest()

    def agent_token(self, rid: str) -> str:
        return hmac.new(self.key("agent"), rid.encode(), hashlib.sha256).hexdigest()[:40]

    def check_agent(self, rid: str, token: str) -> bool:
        return hmac.compare_digest(self.agent_token(rid), token or "")

    def check_login(self, user: str, password: str) -> bool:
        if not self.admin_password:
            return False
        ok_user = hmac.compare_digest(user.strip().lower().encode(), self.admin_user.lower().encode())
        ok_pass = hmac.compare_digest(password.encode(), self.admin_password.encode())
        return ok_user and ok_pass

    def make_session(self, user: str) -> str:
        body = base64.urlsafe_b64encode(json.dumps({"u": user, "e": int(time.time()) + SESSION_TTL}).encode()).decode()
        sig = hmac.new(self.key("session"), body.encode(), hashlib.sha256).hexdigest()
        return f"{body}.{sig}"

    def read_session(self, value: str | None) -> str | None:
        if not value or "." not in value:
            return None
        body, sig = value.rsplit(".", 1)
        want = hmac.new(self.key("session"), body.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(want, sig):
            return None
        try:
            data = json.loads(base64.urlsafe_b64decode(body.encode()))
        except ValueError:
            return None
        if data.get("e", 0) < time.time():
            return None
        return data.get("u")


class LoginLimiter:
    """At most 8 failed logins per IP per 10 minutes."""

    def __init__(self, limit: int = 8, window: int = 600) -> None:
        self.limit, self.window = limit, window
        self.fails: dict[str, deque] = defaultdict(deque)

    def blocked(self, ip: str) -> bool:
        q = self.fails[ip]
        now = time.time()
        while q and now - q[0] > self.window:
            q.popleft()
        return len(q) >= self.limit

    def fail(self, ip: str) -> None:
        self.fails[ip].append(time.time())

    def clear(self, ip: str) -> None:
        self.fails.pop(ip, None)
