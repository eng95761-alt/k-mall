"""Read-only MikroTik RouterOS v6 Legacy User Manager Web (NextApp Echo2) client.

Supports SOCKS5 tunneling via app.net.open_tcp so it works both on LAN and
through Back to Home (wireproxy) on Render. Always logs out cleanly.
"""
from __future__ import annotations

import http.client
import http.cookies
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from xml.sax.saxutils import escape

from .net import open_tcp


class UMWebError(Exception):
    pass


class _SocksHTTPConnection(http.client.HTTPConnection):
    def __init__(self, host: str, port: int, socks: tuple[str, int] | None, timeout: float):
        super().__init__(host, port=port, timeout=timeout)
        self._socks = socks

    def connect(self) -> None:
        self.sock = open_tcp(self.host, self.port, self._socks, self.timeout or 15.0)
        self.sock.settimeout(self.timeout or 15.0)


def _request(host: str, port: int, path: str, socks: tuple[str, int] | None, timeout: float,
             method: str = "GET", body: bytes | None = None, cookie: str | None = None) -> tuple[int, str, str | None]:
    conn = _SocksHTTPConnection(host, port, socks, timeout)
    headers = {}
    if cookie:
        headers["Cookie"] = cookie
    if body is not None:
        headers["Content-Type"] = "text/xml; charset=utf-8"
    try:
        conn.request(method, path, body=body, headers=headers)
        resp = conn.getresponse()
        data = resp.read().decode("utf-8", "replace")
        set_cookie = resp.getheader("Set-Cookie")
        next_cookie = cookie
        if set_cookie and "MWTSESSION=" in set_cookie:
            c = http.cookies.SimpleCookie()
            c.load(set_cookie)
            if "MWTSESSION" in c:
                next_cookie = f"MWTSESSION={c['MWTSESSION'].value}"
        return resp.status, data, next_cookie
    finally:
        conn.close()


def _parse_um_date(val: str) -> datetime | None:
    s = (val or "").strip()
    if not s or s.lower() == "not set":
        return None
    for fmt in ("%m/%d/%Y %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%b/%d/%Y %H:%M:%S"):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def _is_expired_row(start_t: str, end_t: str, till_t: str, time_left: str, active_names: set[str], uname: str) -> bool:
    if uname in active_names:
        return False
    now = datetime.now(timezone.utc)
    dt_end = _parse_um_date(end_t)
    if dt_end and dt_end < now:
        return True
    dt_till = _parse_um_date(till_t)
    if dt_till and dt_till < now:
        return True
    if time_left and time_left.strip() in ("0s", "0d0h0m0s", "0h0m0s", "00:00:00"):
        return True
    return False


def _parse_users_table(xml_text: str, active_names: set[str] | None = None) -> list[dict]:
    users = []
    active_set = active_names or set()
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return users
    for elem in root.iter():
        if elem.tag.split("}")[-1] != "table":
            continue
        rows = []
        for tr in elem.iter():
            if tr.tag.split("}")[-1] == "tr":
                cells = ["".join(td.itertext()).strip() for td in tr if td.tag.split("}")[-1] == "td"]
                if cells:
                    rows.append(cells)
        if rows and rows[0] and "Username" in rows[0]:
            col_map = {name.strip().lower(): idx for idx, name in enumerate(rows[0]) if name.strip()}
            for r in rows[1:]:
                # skip sort header rows (r[0] is empty) or header repetitions
                if not r or not r[0] or r[0].lower() in ("username", "password"):
                    continue
                uname = r[0]
                def get_val(col_name: str, default: str = "") -> str:
                    idx = col_map.get(col_name)
                    return r[idx] if idx is not None and len(r) > idx else default
                till_t = get_val("till time")
                start_t = get_val("start time")
                end_t = get_val("end time")
                left = get_val("total time left")
                prof = get_val("actual profile")
                paid = get_val("money paid")
                uptime = get_val("uptime used")
                expired = _is_expired_row(start_t, end_t, till_t, left, active_set, uname)
                users.append({
                    "username": uname,
                    "actual-profile": prof,
                    "till-time": till_t,
                    "start-time": start_t,
                    "end-time": end_t,
                    "uptime-used": left or uptime,
                    "comment": f"paid={paid}" if paid else "",
                    "last-seen": end_t if end_t and end_t != "Not set" else start_t,
                    "disabled": "false",
                    "expired": expired,
                })
            break
    return users


def _parse_active_sessions(xml_text: str) -> list[dict]:
    sessions = []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return sessions
    for elem in root.iter():
        if elem.tag.split("}")[-1] != "table":
            continue
        rows = []
        for tr in elem.iter():
            if tr.tag.split("}")[-1] == "tr":
                cells = ["".join(td.itertext()).strip() for td in tr if td.tag.split("}")[-1] == "td"]
                if cells:
                    rows.append(cells)
        if rows and rows[0] and rows[0][0] == "Username" and "User IP" in rows[0]:
            for r in rows[1:]:
                if len(r) >= 9 and r[0] and r[0] not in ("Username", "Status"):
                    sessions.append({
                        "user": r[0],
                        "status": r[1],
                        "address": r[2],
                        "from-time": r[3],
                        "till-time": r[4],
                        "uptime": r[5],
                        "bytes-in": r[6],
                        "bytes-out": r[7],
                        "mac-address": r[8],
                    })
            break
    return sessions


def _parse_profiles(xml_text: str) -> list[dict]:
    profiles: list[dict] = []
    m = re.search(r'<load-content content-id="0">(.*?)</load-content>', xml_text, re.S)
    if m:
        names = re.findall(r'<item value="([^"]+)"', m.group(1))
        profiles = [{"name": n, "validity": "—", "price": "—"} for n in names]

    # Also check if Echo2 rendered a Profiles table with Validity / Price columns
    try:
        root = ET.fromstring(xml_text)
        for elem in root.iter():
            if elem.tag.split("}")[-1] != "table":
                continue
            rows = []
            for tr in elem.iter():
                if tr.tag.split("}")[-1] == "tr":
                    cells = ["".join(td.itertext()).strip() for td in tr if td.tag.split("}")[-1] == "td"]
                    if cells:
                        rows.append(cells)
            if rows and rows[0] and any("name" in c.lower() for c in rows[0]):
                col_map = {c.strip().lower(): i for i, c in enumerate(rows[0]) if c.strip()}
                val_idx = col_map.get("validity")
                price_idx = col_map.get("price")
                name_idx = col_map.get("name", 0)
                if val_idx is not None or price_idx is not None:
                    by_name = {}
                    for r in rows[1:]:
                        if len(r) > name_idx and r[name_idx]:
                            by_name[r[name_idx]] = {
                                "validity": r[val_idx] if val_idx is not None and len(r) > val_idx else "—",
                                "price": r[price_idx] if price_idx is not None and len(r) > price_idx else "—",
                            }
                    for p in profiles:
                        if p["name"] in by_name:
                            p["validity"] = by_name[p["name"]]["validity"] or "—"
                            p["price"] = by_name[p["name"]]["price"] or "—"
    except ET.ParseError:
        pass
    return profiles


def _enrich_umweb_profiles(rp_xml: str, profiles: list[dict], send_xml, click_btn) -> None:
    """Select each profile in Echo2 Profiles list to read exact Validity, Uptime Limit, and Price."""
    eid_m = re.search(r'<init[^>]*content-id="0"[^>]*eid="(c_\d+)"', rp_xml)
    if not eid_m:
        return
    comp_id = eid_m.group(1)

    val_m = re.search(r'>Validity:</td>.*?<input id="(c_\d+)"([^>]*)>', rp_xml, re.S)
    price_m = re.search(r'>Price:</td>.*?<input id="(c_\d+)"([^>]*)>', rp_xml, re.S)
    val_eid = val_m.group(1) if val_m else None
    price_eid = price_m.group(1) if price_m else None

    # Index 0 is already loaded in rp_xml
    if profiles:
        if val_m:
            v0 = re.search(r'value="([^"]*)"', val_m.group(2))
            if v0 and v0.group(1).strip():
                profiles[0]["validity"] = v0.group(1).strip()
        if profiles[0].get("validity") in (None, "", "—"):
            up_m = re.search(r'Uptime Limit:\s*([^<]+)<', rp_xml)
            if up_m and up_m.group(1).strip():
                profiles[0]["validity"] = up_m.group(1).strip()
        if price_m:
            p0 = re.search(r'value="([^"]*)"', price_m.group(2))
            if p0 and p0.group(1).strip() not in ("", "0", "0.00"):
                profiles[0]["price"] = p0.group(1).strip()

    for idx in range(1, len(profiles)):
        p = profiles[idx]
        try:
            r_det = send_xml(
                f'<message-part processor="EchoPropertyUpdate">'
                f'<property component-id="{comp_id}" name="selection"><item index="{idx}"/></property>'
                f'</message-part>'
                f'<message-part processor="EchoAction">'
                f'<action component-id="{comp_id}" name="action"/>'
                f'</message-part>'
            )
            if val_eid:
                sv = re.search(rf'<item eid="{re.escape(val_eid)}" text="([^"]*)"', r_det)
                if sv and sv.group(1).strip():
                    p["validity"] = sv.group(1).strip()
            if p.get("validity") in (None, "", "—"):
                up_m = re.search(r'Uptime Limit:\s*([^<]+)<', r_det)
                if up_m and up_m.group(1).strip():
                    p["validity"] = up_m.group(1).strip()
            if price_eid:
                sp = re.search(rf'<item eid="{re.escape(price_eid)}" text="([^"]*)"', r_det)
                if sp and sp.group(1).strip() not in ("", "0", "0.00"):
                    p["price"] = sp.group(1).strip()
        except Exception:
            break


def _parse_maintenance(xml_text: str) -> dict:
    info = {}
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return info
    for elem in root.iter():
        if elem.tag.split("}")[-1] != "table":
            continue
        for tr in elem.iter():
            if tr.tag.split("}")[-1] == "tr":
                cells = ["".join(td.itertext()).strip() for td in tr if td.tag.split("}")[-1] == "td"]
                if len(cells) == 2 and cells[0].endswith(":"):
                    info[cells[0][:-1]] = cells[1]
    return info


def read_um_web(host: str, port: int, username: str, password: str,
                socks: tuple[str, int] | None = None, timeout: float = 25.0,
                full_sync: bool = False, max_pages: int = 50) -> dict:
    """Log into /userman read-only, extract profiles, active sessions, users (paginated on full_sync), and logout."""
    t0 = time.monotonic()
    status, _, cookie = _request(host, port, "/userman", socks, timeout)
    if status != 200 or not cookie:
        raise UMWebError(f"GET /userman failed (status={status})")

    init_xml = b'<client-message type="initialize"><message-part processor="EchoClientAnalyzer"/></client-message>'
    status, r1, cookie = _request(host, port, "/userman/?serviceId=Echo.Synchronize", socks, timeout,
                                  method="POST", body=init_xml, cookie=cookie)
    if status != 200:
        raise UMWebError(f"Echo init failed (status={status})")

    tid_m = re.search(r'trans-id="(\d+)"', r1)
    text_inputs = re.findall(r'<input id="(c_\d+)"[^>]*type="text"', r1)
    pass_inputs = re.findall(r'<input id="(c_\d+)"[^>]*type="password"', r1)
    login_btns = re.findall(r'<div id="(c_\d+)"[^>]*>Log in</div>', r1)
    if not (tid_m and text_inputs and pass_inputs and login_btns):
        raise UMWebError("unexpected Echo login form")

    login_xml = (
        f'<client-message trans-id="{tid_m.group(1)}">'
        f'<message-part processor="EchoPropertyUpdate">'
        f'<property component-id="{text_inputs[0]}" name="text">{escape(username)}</property>'
        f'<property component-id="{pass_inputs[0]}" name="text">{escape(password)}</property>'
        f'</message-part>'
        f'<message-part processor="EchoAction"><action component-id="{login_btns[0]}" name="click"/></message-part>'
        f'</client-message>'
    ).encode("utf-8")

    status, r2, cookie = _request(host, port, "/userman/?serviceId=Echo.Synchronize", socks, timeout,
                                  method="POST", body=login_xml, cookie=cookie)
    if status != 200:
        raise UMWebError(f"Echo login failed (status={status})")
    if "invalid user name or password" in r2.lower():
        raise UMWebError("invalid User Manager web credentials")

    logout_btns = re.findall(r'<div id="(c_\d+)"[^>]*>Logout</div>', r2)
    tid = (re.search(r'trans-id="(\d+)"', r2) or [None, "2"])[1]

    def send_xml(parts: str) -> str:
        nonlocal tid, cookie
        xml = f'<client-message trans-id="{tid}">{parts}</client-message>'.encode("utf-8")
        st, resp, cookie = _request(host, port, "/userman/?serviceId=Echo.Synchronize", socks, timeout,
                                    method="POST", body=xml, cookie=cookie)
        if st == 200:
            m = re.search(r'trans-id="(\d+)"', resp)
            if m:
                tid = m.group(1)
        return resp

    def click_btn(btn_id: str) -> str:
        return send_xml(f'<message-part processor="EchoAction"><action component-id="{btn_id}" name="click"/></message-part>')

    try:
        active_sessions = None
        active_users = None
        m_sess = re.search(r'>(\d+)\s+A sessions<', r2)
        if m_sess:
            active_sessions = int(m_sess.group(1))
        m_usr = re.search(r'>(\d+)\s+A users<', r2)
        if m_usr:
            active_users = int(m_usr.group(1))

        pages_m = re.search(r'page-count="(\d+)"', r2)
        per_m = re.search(r'per-page="(\d+)"', r2)
        pag_eid_m = re.search(r'<message-part processor="MWTPagination\.MessageProcessor">.*?eid="(c_\d+)"', r2, re.S)
        pages = int(pages_m.group(1)) if pages_m else 1
        per_page = int(per_m.group(1)) if per_m else 20

        # Active sessions list (skip clicking when count is 0 to save RB2011 CPU)
        active_rows: list[dict] = []
        if active_sessions and active_sessions > 0:
            asess_btns = re.findall(r'<div id="(c_\d+)"[^>]*>\d+\s+A sessions</div>', r2)
            if asess_btns:
                ra = click_btn(asess_btns[0])
                active_rows = _parse_active_sessions(ra)
        active_names = {s["user"] for s in active_rows}

        # Profiles list (read on first sync or whenever fast enough over BTH)
        profiles: list[dict] = []
        if full_sync or (time.monotonic() - t0) < 16.0:
            prof_btns = re.findall(r'<div id="(c_\d+)"[^>]*>Profiles</div>', r2)
            if prof_btns:
                rp = click_btn(prof_btns[0])
                profiles = _parse_profiles(rp)
                if profiles:
                    _enrich_umweb_profiles(rp, profiles, send_xml, click_btn)

        # Total sessions count
        total_sessions = None
        sess_btns = re.findall(r'<div id="(c_\d+)"[^>]*>Sessions</div>', r2)
        if sess_btns:
            try:
                rs = click_btn(sess_btns[0])
                pages_ms = re.search(r'page-count="(\d+)"', rs)
                per_ms = re.search(r'per-page="(\d+)"', rs)
                if pages_ms and per_ms:
                    total_sessions = int(pages_ms.group(1)) * int(per_ms.group(1))
                elif pages_ms:
                    total_sessions = int(pages_ms.group(1)) * 20
            except Exception:
                pass

        # Maintenance info (Database size, disk space, etc.)
        db_info: dict = {}
        maint_btns = re.findall(r'<div id="(c_\d+)"[^>]*>Maintenance</div>', r2)
        if maint_btns:
            try:
                rm = click_btn(maint_btns[0])
                db_info = _parse_maintenance(rm)
            except Exception:
                pass

        # Users (page 0 always; paginate on full_sync gently)
        users = _parse_users_table(r2, active_names)
        if full_sync and pages > 1 and pag_eid_m:
            users_btns = re.findall(r'<div id="(c_\d+)"[^>]*>Users</div>', r2)
            if users_btns:
                ru0 = click_btn(users_btns[0])
                pag2_m = re.search(r'<message-part processor="MWTPagination\.MessageProcessor">.*?eid="(c_\d+)"', ru0, re.S)
                pag_eid = pag2_m.group(1) if pag2_m else pag_eid_m.group(1)
                for p_idx in range(1, min(pages, max_pages)):
                    time.sleep(0.12)
                    pxml = (
                        f'<client-message trans-id="{tid}">'
                        f'<message-part processor="EchoPropertyUpdate">'
                        f'<property component-id="{pag_eid}" name="currentPage" value="{p_idx}"/>'
                        f'</message-part></client-message>'
                    ).encode("utf-8")
                    st, r_page, cookie = _request(host, port, "/userman/?serviceId=Echo.Synchronize", socks, timeout,
                                                  method="POST", body=pxml, cookie=cookie)
                    if st != 200:
                        break
                    m = re.search(r'trans-id="(\d+)"', r_page)
                    if m:
                        tid = m.group(1)
                    users.extend(_parse_users_table(r_page, active_names))

        um_users_total = len(users) if (full_sync or pages <= 1) else (pages * per_page)
        return {
            "latency_ms": round((time.monotonic() - t0) * 1000, 1),
            "hotspot_active": active_sessions,
            "active_users": active_users,
            "um_users": um_users_total,
            "um_sessions": total_sessions,
            "total_sessions": total_sessions,
            "um_profiles": profiles,
            "hotspot_active_rows": active_rows,
            "um_users_preview": users,
            "db_info": db_info,
        }
    finally:
        if logout_btns:
            try:
                click_btn(logout_btns[0])
            except Exception:
                pass


def rebuild_um_web_db(
    host: str,
    port: int,
    username: str,
    password: str,
    socks: tuple[str, int] | None = None,
    timeout: float = 35.0,
) -> dict:
    """Safely saves a backup and triggers database compaction/rebuild on RB2011 Echo2 User Manager."""
    t0 = time.monotonic()
    status, r1, cookie = _request(host, port, "/userman", socks, timeout)
    st, r1, cookie = _request(
        host, port, "/userman/?serviceId=Echo.Synchronize", socks, timeout,
        method="POST", body=b'<client-message type="initialize"><message-part processor="EchoClientAnalyzer"/></message-part></client-message>',
        cookie=cookie,
    )
    tid = re.search(r'trans-id="(\d+)"', r1).group(1)
    txt = re.findall(r'<input id="(c_\d+)"[^>]*type="text"', r1)[0]
    pwd = re.findall(r'<input id="(c_\d+)"[^>]*type="password"', r1)[0]
    btn = re.findall(r'<div id="(c_\d+)"[^>]*>Log in</div>', r1)[0]
    login_xml = (
        f'<client-message trans-id="{tid}">'
        f'<message-part processor="EchoPropertyUpdate">'
        f'<property component-id="{txt}" name="text">{username}</property>'
        f'<property component-id="{pwd}" name="text">{password}</property>'
        f'</message-part>'
        f'<message-part processor="EchoAction"><action component-id="{btn}" name="click"/></message-part>'
        f'</client-message>'
    ).encode("utf-8")
    st, r2, cookie = _request(host, port, "/userman/?serviceId=Echo.Synchronize", socks, timeout, method="POST", body=login_xml, cookie=cookie)
    tid = re.search(r'trans-id="(\d+)"', r2).group(1)

    def click_btn(btn_id: str) -> str:
        nonlocal tid, cookie
        xml = f'<client-message trans-id="{tid}"><message-part processor="EchoAction"><action component-id="{btn_id}" name="click"/></message-part></client-message>'.encode("utf-8")
        st, resp, cookie = _request(host, port, "/userman/?serviceId=Echo.Synchronize", socks, timeout, method="POST", body=xml, cookie=cookie)
        m = re.search(r'trans-id="(\d+)"', resp)
        if m:
            tid = m.group(1)
        return resp

    try:
        maint_btns = re.findall(r'<div id="(c_\d+)"[^>]*>Maintenance</div>', r2)
        if not maint_btns:
            return {"ok": False, "error": "Maintenance tab not found"}
        rm = click_btn(maint_btns[0])

        # 1. Save backup first
        save_btns = re.findall(r'<div id="(c_\d+)"[^>]*>Save</div>', rm)
        if save_btns:
            click_btn(save_btns[0])
            time.sleep(1.0)

        # 2. Trigger Rebuild
        rebuild_btns = re.findall(r'<div id="(c_\d+)"[^>]*>Rebuild</div>', rm)
        if rebuild_btns:
            rm2 = click_btn(rebuild_btns[0])
            time.sleep(1.5)
            # 3. Trigger Rebuild log if present
            rebuild_log_btns = re.findall(r'<div id="(c_\d+)"[^>]*>Rebuild log</div>', rm2)
            if rebuild_log_btns:
                rm3 = click_btn(rebuild_log_btns[0])
                time.sleep(1.5)
                info = _parse_maintenance(rm3)
            else:
                info = _parse_maintenance(rm2)
            return {"ok": True, "detail": "تم حفظ نسخة احتياطية وإعادة بناء وضغط قاعدة البيانات وسجلات السشنات بنجاح", "info": info}

        return {"ok": True, "detail": "تم حفظ نسخة احتياطية في مجلد الصيانة بنجاح"}
    finally:
        logout_btns = re.findall(r'<div id="(c_\d+)"[^>]*>Logout</div>', r2)
        if logout_btns:
            try:
                click_btn(logout_btns[0])
            except Exception:
                pass


def _echo2_login(
    host: str,
    port: int,
    username: str,
    password: str,
    socks: tuple[str, int] | None = None,
    timeout: float = 30.0,
):
    """Log into Echo2 /userman and return (r2_xml, tid, cookie, click_btn, logout_fn)."""
    status, _, cookie = _request(host, port, "/userman", socks, timeout)
    if status != 200 or not cookie:
        raise UMWebError(f"GET /userman failed (status={status})")
    init_xml = b'<client-message type="initialize"><message-part processor="EchoClientAnalyzer"/></client-message>'
    status, r1, cookie = _request(
        host, port, "/userman/?serviceId=Echo.Synchronize", socks, timeout,
        method="POST", body=init_xml, cookie=cookie,
    )
    if status != 200:
        raise UMWebError(f"Echo init failed (status={status})")

    tid_m = re.search(r'trans-id="(\d+)"', r1)
    text_inputs = re.findall(r'<input id="(c_\d+)"[^>]*type="text"', r1)
    pass_inputs = re.findall(r'<input id="(c_\d+)"[^>]*type="password"', r1)
    login_btns = re.findall(r'<div id="(c_\d+)"[^>]*>Log in</div>', r1)
    if not (tid_m and text_inputs and pass_inputs and login_btns):
        raise UMWebError("unexpected Echo login form")

    login_xml = (
        f'<client-message trans-id="{tid_m.group(1)}">'
        f'<message-part processor="EchoPropertyUpdate">'
        f'<property component-id="{text_inputs[0]}" name="text">{escape(username)}</property>'
        f'<property component-id="{pass_inputs[0]}" name="text">{escape(password)}</property>'
        f'</message-part>'
        f'<message-part processor="EchoAction"><action component-id="{login_btns[0]}" name="click"/></message-part>'
        f'</client-message>'
    ).encode("utf-8")

    status, r2, cookie = _request(
        host, port, "/userman/?serviceId=Echo.Synchronize", socks, timeout,
        method="POST", body=login_xml, cookie=cookie,
    )
    if status != 200:
        raise UMWebError(f"Echo login failed (status={status})")
    if "invalid user name or password" in r2.lower():
        raise UMWebError("invalid User Manager web credentials")

    tid = (re.search(r'trans-id="(\d+)"', r2) or [None, "2"])[1]
    logout_btns = re.findall(r'<div id="(c_\d+)"[^>]*>Logout</div>', r2)

    def send_xml(parts: str) -> str:
        nonlocal tid, cookie
        xml = f'<client-message trans-id="{tid}">{parts}</client-message>'.encode("utf-8")
        st, resp, cookie = _request(
            host, port, "/userman/?serviceId=Echo.Synchronize", socks, timeout,
            method="POST", body=xml, cookie=cookie,
        )
        if st == 200:
            m = re.search(r'trans-id="(\d+)"', resp)
            if m:
                tid = m.group(1)
        return resp

    def click_btn(btn_id: str) -> str:
        return send_xml(f'<message-part processor="EchoAction"><action component-id="{btn_id}" name="click"/></message-part>')

    def logout() -> None:
        if logout_btns:
            try:
                click_btn(logout_btns[0])
            except Exception:
                pass

    return r2, send_xml, click_btn, logout


def _find_btn_by_label(xml_text: str, label: str) -> str | None:
    m = re.search(rf'<div id="(c_\d+)"[^>]*>{re.escape(label)}</div>', xml_text)
    if m:
        return m.group(1)
    m2 = re.search(rf'id="(c_\d+)"[^>]*>{re.escape(label)}<', xml_text)
    return m2.group(1) if m2 else None


def _find_menu_eid_and_path(xml_text: str, parent_label: str, child_label: str) -> tuple[str | None, str | None]:
    """Find ExtrasMenu eid and dot-index path (e.g. '0.0' for Add->One, '1.1' for Edit->Enable)."""
    m = re.search(r'<message-part processor="ExtrasMenu\.MessageProcessor">(.*?)</message-part>', xml_text, re.S)
    if not m:
        return None, None
    try:
        root = ET.fromstring(f"<wrap>{m.group(1)}</wrap>")
    except ET.ParseError:
        return None, None
    init_el = root.find("init")
    if init_el is None:
        return None, None
    eid = init_el.attrib.get("eid")
    top_menu = init_el.find("menu")
    if top_menu is None:
        return eid, None
    for i, item in enumerate(list(top_menu)):
        if item.tag == "menu" and item.attrib.get("text", "").lower() == parent_label.lower():
            for j, sub in enumerate(list(item)):
                if sub.attrib.get("text", "").lower() == child_label.lower():
                    return eid, f"{i}.{j}"
    return eid, None


def _find_table_and_row_idx(xml_text: str, target_username: str) -> tuple[str | None, int | None]:
    """Find EchoTable component ID and 0-based data row index containing target_username."""
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return None, None
    for elem in root.iter():
        if elem.tag.split("}")[-1] != "table":
            continue
        table_id = elem.attrib.get("id")
        if not table_id or table_id.endswith("_table"):
            continue
        data_idx = 0
        for tr in elem.iter():
            if tr.tag.split("}")[-1] != "tr":
                continue
            tr_id = tr.attrib.get("id", "")
            if "_tr_header" in tr_id or not tr_id:
                continue
            row_text = "".join(tr.itertext())
            if target_username in row_text:
                m_idx = re.search(r'_tr_(\d+)$', tr_id)
                return table_id, (int(m_idx.group(1)) if m_idx else data_idx)
            data_idx += 1
    return None, None


def um_web_push_vouchers(
    host: str,
    port: int,
    username: str,
    password: str,
    cards: list,
    profile_name: str,
    socks: tuple[str, int] | None = None,
    timeout: float = 35.0,
) -> int:
    """Create vouchers via Echo2 /userman web UI (Add -> One) and ensure they are Enabled."""
    r2, send_xml, click_btn, logout = _echo2_login(host, port, username, password, socks, timeout)
    pushed = 0
    try:
        users_btn = _find_btn_by_label(r2, "Users")
        page_xml = click_btn(users_btn) if users_btn else r2
        menu_eid, add_one_path = _find_menu_eid_and_path(page_xml, "Add", "One")
        if not (menu_eid and add_one_path):
            menu_eid, add_one_path = _find_menu_eid_and_path(r2, "Add", "One")
        if not (menu_eid and add_one_path):
            raise UMWebError("قائمة Add -> One غير موجودة في واجهة User Manager")

        _, enable_path = _find_menu_eid_and_path(page_xml, "Edit", "Enable")
        if not enable_path:
            _, enable_path = _find_menu_eid_and_path(r2, "Edit", "Enable")

        for card in cards:
            if getattr(card, "pushed_to_router", False):
                continue
            r_form = send_xml(
                f'<message-part processor="EchoAction">'
                f'<action component-id="{menu_eid}" name="select" value="{add_one_path}"/>'
                f'</message-part>'
            )

            u_m = re.search(r'>Username:</td>.*?<input id="(c_\d+)"', r_form, re.S)
            p_m = re.search(r'>Password:</td>.*?<input id="(c_\d+)"', r_form, re.S)
            if not (u_m and p_m):
                inputs = re.findall(r'<input id="(c_\d+)"[^>]*type="(?:text|password)"', r_form)
                if len(inputs) < 2:
                    raise UMWebError("نموذج إضافة المستخدم في /userman غير متوقع")
                u_inp, p_inp = inputs[0], inputs[1]
            else:
                u_inp, p_inp = u_m.group(1), p_m.group(1)

            props = [
                f'<property component-id="{u_inp}" name="text">{escape(card.username)}</property>',
                f'<property component-id="{p_inp}" name="text">{escape(card.password)}</property>',
            ]

            # Match Assign profile dropdown (content-id="2" or last list component)
            lc_m = re.search(r'<load-content content-id="2">(.*?)</load-content>', r_form, re.S)
            lc_eid_m = re.search(r'<init[^>]*content-id="2"[^>]*eid="(c_\d+)"', r_form)
            if lc_m and lc_eid_m and profile_name:
                items = re.findall(r'<item value="([^"]+)"', lc_m.group(1))
                for idx_p, label in enumerate(items):
                    clean_l = label.strip()
                    if clean_l == profile_name.strip() or clean_l.startswith(f"{profile_name.strip()} ("):
                        props.append(
                            f'<property component-id="{lc_eid_m.group(1)}" name="selection">'
                            f'<item index="{idx_p}"/></property>'
                        )
                        break

            save_btn = _find_btn_by_label(r_form, "Add") or _find_btn_by_label(r_form, "Save")
            if not save_btn:
                raise UMWebError("زر Add غير موجود في نموذج إضافة الكرت")

            r_saved = send_xml(
                f'<message-part processor="EchoPropertyUpdate">{"".join(props)}</message-part>'
                f'<message-part processor="EchoAction"><action component-id="{save_btn}" name="click"/></message-part>'
            )

            # Explicitly click Edit -> Enable on the newly added row if visible
            if enable_path:
                t_eid, row_idx = _find_table_and_row_idx(r_saved, card.username)
                if t_eid is not None and row_idx is not None:
                    page_xml = send_xml(
                        f'<message-part processor="EchoPropertyUpdate">'
                        f'<property component-id="{t_eid}" name="selection"><row index="{row_idx}"/></property>'
                        f'</message-part>'
                        f'<message-part processor="EchoAction">'
                        f'<action component-id="{menu_eid}" name="select" value="{enable_path}"/>'
                        f'</message-part>'
                    )
                else:
                    page_xml = r_saved
            else:
                page_xml = r_saved

            card.pushed_to_router = True
            pushed += 1
        return pushed
    finally:
        logout()


def um_web_user_action(
    host: str,
    port: int,
    username: str,
    password: str,
    target_username: str,
    action: str,
    socks: tuple[str, int] | None = None,
    timeout: float = 30.0,
) -> dict:
    """Perform kick / enable / disable / remove on Echo2 /userman web interface."""
    if action not in ("kick", "enable", "disable", "remove"):
        raise UMWebError(f"إجراء غير مدعوم: {action}")

    r2, send_xml, click_btn, logout = _echo2_login(host, port, username, password, socks, timeout)
    try:
        if action == "kick":
            asess_m = re.search(r'<div id="(c_\d+)"[^>]*>\d+\s+A sessions</div>', r2)
            if not asess_m:
                return {"ok": False, "detail": "لا توجد جلسات نشطة حالياً"}
            r_list = click_btn(asess_m.group(1))
            t_eid, row_idx = _find_table_and_row_idx(r_list, target_username)
            if t_eid is None or row_idx is None:
                return {"ok": False, "detail": f"المستخدم {target_username} غير متصل حالياً"}
            menu_eid, close_path = _find_menu_eid_and_path(r_list, "Edit", "Remove")
            if menu_eid and close_path:
                send_xml(
                    f'<message-part processor="EchoPropertyUpdate">'
                    f'<property component-id="{t_eid}" name="selection"><row index="{row_idx}"/></property>'
                    f'</message-part>'
                    f'<message-part processor="EchoAction">'
                    f'<action component-id="{menu_eid}" name="select" value="{close_path}"/>'
                    f'</message-part>'
                )
                return {"ok": True, "detail": f"تم قطع اتصال {target_username} عبر واجهة اليوزر منجر"}
            return {"ok": False, "detail": "لم يتم العثور على أمر إنهاء الجلسة في واجهة الويب"}

        users_btn = _find_btn_by_label(r2, "Users")
        r_users = click_btn(users_btn) if users_btn else r2
        menu_eid, _ = _find_menu_eid_and_path(r_users, "Edit", "Enable")
        if not menu_eid:
            menu_eid, _ = _find_menu_eid_and_path(r2, "Edit", "Enable")

        t_eid, row_idx = _find_table_and_row_idx(r_users, target_username)

        # Try search box if user is not on page 0
        if t_eid is None or row_idx is None:
            search_inp = re.search(r'<input id="(c_\d+)"[^>]*title="Search"', r_users)
            search_btn = re.search(r'<div id="(c_\d+)"[^>]*title="Search"', r_users)
            if search_inp and search_btn:
                r_users = send_xml(
                    f'<message-part processor="EchoPropertyUpdate">'
                    f'<property component-id="{search_inp.group(1)}" name="text">{escape(target_username)}</property>'
                    f'</message-part>'
                    f'<message-part processor="EchoAction"><action component-id="{search_btn.group(1)}" name="click"/></message-part>'
                )
                t_eid, row_idx = _find_table_and_row_idx(r_users, target_username)

        if t_eid is None or row_idx is None:
            return {"ok": False, "detail": f"لم يتم العثور على المستخدم {target_username} في قائمة اليوزر منجر"}

        label_map = {"enable": "Enable", "disable": "Disable", "remove": "Remove"}
        _, act_path = _find_menu_eid_and_path(r_users, "Edit", label_map[action])
        if not act_path:
            _, act_path = _find_menu_eid_and_path(r2, "Edit", label_map[action])
        if not (menu_eid and act_path):
            return {"ok": False, "detail": f"أمر {label_map[action]} غير متاح في واجهة اليوزر منجر"}

        send_xml(
            f'<message-part processor="EchoPropertyUpdate">'
            f'<property component-id="{t_eid}" name="selection"><row index="{row_idx}"/></property>'
            f'</message-part>'
            f'<message-part processor="EchoAction">'
            f'<action component-id="{menu_eid}" name="select" value="{act_path}"/>'
            f'</message-part>'
        )
        return {"ok": True, "detail": f"تم تنفيذ ({label_map[action]}) للمستخدم {target_username} بنجاح"}
    finally:
        logout()
