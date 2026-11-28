from types import SimpleNamespace
from unittest.mock import patch

from app import main
from app.config import RouterDef
from app.pdf_vouchers import generate_vouchers_pdf
from app.routeros import TYPED_WRITE_ALLOWLIST
from tests.test_app import H, client, login_as


def test_pdf_generator_25_per_a4():
    cards = [
        SimpleNamespace(username=f"KM{1000 + i}", password=f"P{2000 + i}")
        for i in range(25)
    ]
    pdf = generate_vouchers_pdf(cards, batch_code="B-2026-01", profile_name="10Mbps", price_iqd=5000, cols=5, rows=5)
    assert pdf.startswith(b"%PDF")
    assert len(pdf) > 5000


def test_routeros_allowlist_includes_user_control():
    assert "/ip/hotspot/active/remove" in TYPED_WRITE_ALLOWLIST
    assert "/ip/hotspot/ip-binding/add" in TYPED_WRITE_ALLOWLIST
    assert "/ip/hotspot/ip-binding/set" in TYPED_WRITE_ALLOWLIST
    assert "/ip/hotspot/ip-binding/enable" in TYPED_WRITE_ALLOWLIST
    assert "/ip/hotspot/ip-binding/disable" in TYPED_WRITE_ALLOWLIST
    assert "/ip/hotspot/ip-binding/remove" in TYPED_WRITE_ALLOWLIST
    assert "/tool/user-manager/user/enable" in TYPED_WRITE_ALLOWLIST
    assert "/tool/user-manager/user/disable" in TYPED_WRITE_ALLOWLIST
    assert "/user-manager/user/enable" in TYPED_WRITE_ALLOWLIST
    assert "/user-manager/user/disable" in TYPED_WRITE_ALLOWLIST


def test_ip_bindings_and_live_sync():
    old_routers = list(main.settings.routers)
    main.settings.routers = [
        RouterDef(id="km222-3011", name="RB3011 Test", host="127.0.0.1", port=8728, method="api", um="v6")
    ]
    try:
        with client() as c:
            login_as(c)
            # Live sync endpoint works cleanly without hanging
            with patch("app.main.collect_one", return_value={"online": True, "latency_ms": 12.0}), patch("app.main.store"):
                sync_res = c.post("/api/live-sync", headers=H)
                assert sync_res.status_code == 200
                assert sync_res.json()["ok"] is True

            # Add IP binding mocked
            old_flag = main.settings.allow_router_writes
            main.settings.allow_router_writes = True
            try:
                fake_rows = [{
                    ".id": "*1",
                    "mac-address": "AA:BB:CC:DD:EE:FF",
                    "address": "10.0.0.50",
                    "type": "bypassed",
                    "comment": "Abu Ali Shop",
                    "disabled": "false",
                }]
                with patch("app.main.manage_ip_binding", return_value={"ok": True, "detail": "added", "rows": fake_rows}):
                    add_res = c.post(
                        "/api/hotspot/ip-bindings/add",
                        json={
                            "router_id": "km222-3011",
                            "comment": "Abu Ali Shop",
                            "mac_address": "AA:BB:CC:DD:EE:FF",
                            "address": "10.0.0.50",
                            "type": "bypassed",
                        },
                        headers=H,
                    )
                    assert add_res.status_code == 200
                    assert add_res.json()["ok"] is True

                list_res = c.get("/api/hotspot/ip-bindings?q=Abu")
                assert list_res.status_code == 200
                data = list_res.json()
                assert data["count"] == 1
                assert data["items"][0]["comment"] == "Abu Ali Shop"
                assert data["items"][0]["type"] == "bypassed"
            finally:
                main.settings.allow_router_writes = old_flag
    finally:
        main.settings.routers = old_routers


def test_push_umweb_and_api_no_500():
    old_routers = list(main.settings.routers)
    old_flag = main.settings.allow_router_writes
    old_ru, old_rp = main.settings.router_user, main.settings.router_password
    main.settings.routers = [
        RouterDef(id="km3", name="Mall 3", host="192.168.0.249", port=800, method="umweb", um="v6"),
        RouterDef(id="km222-l009", name="L009", host="172.17.25.1", port=8728, method="api", um="v7"),
    ]
    main.settings.allow_router_writes = True
    main.settings.router_user = "admin"
    main.settings.router_password = "secret"
    try:
        with client() as c:
            login_as(c)
            for rid in ("km3", "km222-l009"):
                b_res = c.post(
                    "/api/vouchers/batches",
                    json={
                        "router_id": rid,
                        "profile_name": "Monthly",
                        "count": 2,
                        "prefix": "gn",
                        "user_len": 5,
                        "pass_len": 5,
                        "digits_only": True,
                        "price_iqd": 5000,
                        "notes": "test lowercase push",
                    },
                    headers=H,
                )
                assert b_res.status_code == 200
                bid = b_res.json()["id"]

                # Even when underlying um_web/api fails with a non-OSError exception, endpoint must return 502, NEVER 500
                with patch("app.vouchers.um_web_push_vouchers", side_effect=RuntimeError("boom")), \
                     patch("app.vouchers._connect_api", side_effect=RuntimeError("boom")):
                    fail_res = c.post(
                        f"/api/vouchers/batches/{bid}/push",
                        json={"approved": True, "confirm_router_id": rid},
                        headers=H,
                    )
                    assert fail_res.status_code == 502

                # And when mocked push succeeds, umweb & api both succeed without AttributeError
                if rid == "km3":
                    with patch("app.vouchers.um_web_push_vouchers", return_value=2) as m_um:
                        ok_res = c.post(
                            f"/api/vouchers/batches/{bid}/push",
                            json={"approved": True, "confirm_router_id": rid},
                            headers=H,
                        )
                        assert ok_res.status_code == 200, ok_res.text
                        m_um.assert_called_once()
    finally:
        main.settings.routers = old_routers
        main.settings.allow_router_writes = old_flag
        main.settings.router_user, main.settings.router_password = old_ru, old_rp


def test_pdf_endpoint_and_user_action():
    old_routers = list(main.settings.routers)
    main.settings.routers = [
        RouterDef(id="km222-l009", name="L009 Test", host="127.0.0.1", port=8728, method="api", um="v7")
    ]
    try:
        with client() as c:
            login_as(c)
            r = c.post(
                "/api/vouchers/batches",
                json={
                    "router_id": "km222-l009",
                    "profile_name": "5Mbps",
                    "count": 25,
                    "prefix": "KM",
                    "user_len": 6,
                    "pass_len": 6,
                    "digits_only": True,
                    "price_iqd": 5000,
                    "notes": "test 25 A4",
                },
                headers=H,
            )
            assert r.status_code == 200, r.text
            batch_id = r.json()["id"]

            # Download 25-per-A4 PDF
            pdf_res = c.get(f"/api/vouchers/batches/{batch_id}/pdf?cols=5&rows=5")
            assert pdf_res.status_code == 200
            assert pdf_res.headers["content-type"] == "application/pdf"
            assert pdf_res.content.startswith(b"%PDF")

            # User action blocked when ALLOW_ROUTER_WRITES=false
            act_blocked = c.post(
                "/api/hotspot/user-action",
                json={"router_id": "km222-l009", "username": "KM1234", "action": "kick"},
                headers=H,
            )
            assert act_blocked.status_code == 403

            # User action succeeds when ALLOW_ROUTER_WRITES=true
            old_flag = main.settings.allow_router_writes
            main.settings.allow_router_writes = True
            try:
                with patch("app.main.manage_hotspot_user", return_value={"ok": True, "detail": "kicked"}) as m:
                    act_ok = c.post(
                        "/api/hotspot/user-action",
                        json={"router_id": "km222-l009", "username": "KM1234", "action": "kick"},
                        headers=H,
                    )
                    assert act_ok.status_code == 200
                    assert act_ok.json()["ok"] is True
                    m.assert_called_once()
            finally:
                main.settings.allow_router_writes = old_flag
    finally:
        main.settings.routers = old_routers
