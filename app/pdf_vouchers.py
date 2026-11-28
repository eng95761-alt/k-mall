"""Print-ready A4 PDF voucher sheet generator (default 5x5 = 25 cards per A4 page)."""
from __future__ import annotations

import io
from typing import Iterable

import qrcode
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas


def _make_qr_reader(payload: str) -> ImageReader:
    qr = qrcode.QRCode(version=1, box_size=4, border=1)
    qr.add_data(payload)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white").convert("RGB")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return ImageReader(buf)


def generate_vouchers_pdf(
    cards: Iterable,
    batch_code: str,
    profile_name: str,
    price_iqd: int = 0,
    cols: int = 5,
    rows: int = 5,
    brand_title: str = "K-MALL WiFi",
    user_label: str = "USERNAME",
    pass_label: str = "PASSWORD",
    footer_text: str = "",
    login_url: str = "http://kmall.wifi/login",
) -> bytes:
    """Render a print-ready A4 PDF with `cols * rows` cards per page (default 5x5 = 25)."""
    cols = max(2, min(6, cols))
    rows = max(3, min(8, rows))
    per_page = cols * rows

    page_w, page_h = A4  # 210mm x 297mm
    margin_x = 8 * mm
    margin_y = 10 * mm
    gap_x = 2.5 * mm
    gap_y = 2.5 * mm

    usable_w = page_w - 2 * margin_x - (cols - 1) * gap_x
    usable_h = page_h - 2 * margin_y - (rows - 1) * gap_y
    card_w = usable_w / cols
    card_h = usable_h / rows

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setTitle(f"K-Mall Vouchers {batch_code}")

    card_list = list(cards)
    total_pages = max(1, (len(card_list) + per_page - 1) // per_page)

    def draw_page_chrome(page_num: int) -> None:
        c.setFont("Helvetica-Bold", 8)
        c.setFillColor(colors.HexColor("#334155"))
        c.drawString(margin_x, page_h - 6.5 * mm, f"{brand_title}  |  Batch: {batch_code}  |  Plan: {profile_name}")
        c.setFont("Helvetica", 7.5)
        c.drawRightString(page_w - margin_x, page_h - 6.5 * mm, f"Page {page_num} / {total_pages}  ({cols}x{rows} = {per_page}/A4)")

    draw_page_chrome(1)

    for idx, card in enumerate(card_list):
        if idx > 0 and idx % per_page == 0:
            c.showPage()
            draw_page_chrome((idx // per_page) + 1)

        pos = idx % per_page
        col = pos % cols
        row = pos // cols

        x = margin_x + col * (card_w + gap_x)
        y = page_h - margin_y - (row + 1) * card_h - row * gap_y

        # Outer dashed cut border
        c.saveState()
        c.setStrokeColor(colors.HexColor("#94a3b8"))
        c.setLineWidth(0.6)
        c.setDash(2, 2)
        c.roundRect(x, y, card_w, card_h, 2 * mm, stroke=1, fill=0)
        c.restoreState()

        # Header accent bar
        header_h = 5.8 * mm
        c.saveState()
        c.setFillColor(colors.HexColor("#0f172a"))
        c.roundRect(x + 0.6 * mm, y + card_h - header_h - 0.6 * mm, card_w - 1.2 * mm, header_h, 1.2 * mm, stroke=0, fill=1)
        c.setFillColor(colors.white)
        c.setFont("Helvetica-Bold", 6.5)
        c.drawString(x + 2 * mm, y + card_h - 4.4 * mm, brand_title)
        if price_iqd and price_iqd > 0:
            c.setFillColor(colors.HexColor("#34d399"))
            c.setFont("Helvetica-Bold", 6.2)
            c.drawRightString(x + card_w - 2 * mm, y + card_h - 4.4 * mm, f"{price_iqd:,} IQD")
        c.restoreState()

        # QR Code on the right side of card
        qr_size = min(card_h * 0.48, card_w * 0.36)
        qr_x = x + card_w - qr_size - 1.8 * mm
        qr_y = y + (card_h - header_h - qr_size) / 2 + 1.2 * mm
        uname = getattr(card, "username", "")
        pwd = getattr(card, "password", "") or ""
        qr_payload = f"{login_url}?username={uname}&password={pwd}"
        c.drawImage(_make_qr_reader(qr_payload), qr_x, qr_y, width=qr_size, height=qr_size, preserveAspectRatio=True)

        # Credentials on the left side
        text_x = x + 2.2 * mm
        top_y = y + card_h - header_h - 4.8 * mm

        c.setFillColor(colors.HexColor("#64748b"))
        c.setFont("Helvetica", 5.5)
        c.drawString(text_x, top_y, (user_label or "USERNAME")[:16])
        c.setFillColor(colors.HexColor("#0f172a"))
        c.setFont("Courier-Bold", 8.5 if len(uname) <= 10 else 7.2)
        c.drawString(text_x, top_y - 3.6 * mm, uname)

        c.setFillColor(colors.HexColor("#64748b"))
        c.setFont("Helvetica", 5.5)
        c.drawString(text_x, top_y - 8.0 * mm, (pass_label or "PASSWORD")[:16])
        c.setFillColor(colors.HexColor("#059669"))
        c.setFont("Courier-Bold", 8.5 if len(pwd) <= 10 else 7.2)
        c.drawString(text_x, top_y - 11.6 * mm, pwd or uname)

        # Profile badge & serial footer
        c.setStrokeColor(colors.HexColor("#e2e8f0"))
        c.setLineWidth(0.4)
        c.line(x + 1.5 * mm, y + 4.4 * mm, x + card_w - 1.5 * mm, y + 4.4 * mm)

        c.setFillColor(colors.HexColor("#475569"))
        c.setFont("Helvetica-Bold", 5.5)
        prof_label = (footer_text.strip() or profile_name)[:20]
        c.drawString(x + 2 * mm, y + 1.7 * mm, prof_label)
        c.setFont("Helvetica", 5.2)
        c.drawRightString(x + card_w - 2 * mm, y + 1.7 * mm, f"#{idx + 1:02d}")

    c.save()
    return buf.getvalue()
