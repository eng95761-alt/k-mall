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
    assert "/tool/user-manager/user/enable" in TYPED_WRITE_ALLOWLIST
    assert "/tool/user-manager/user/disable" in TYPED_WRITE_ALLOWLIST
    assert "/user-manager/user/enable" in TYPED_WRITE_ALLOWLIST
    assert "/user-manager/user/disable" in TYPED_WRITE_ALLOWLIST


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
